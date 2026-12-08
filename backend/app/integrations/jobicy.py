import json
import re
from collections.abc import Callable, Iterator, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from email.message import Message
from email.utils import parsedate_to_datetime
from http.client import HTTPException
from math import ceil
from time import monotonic, sleep
from typing import Annotated, Any, Literal, Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from app.domain.jobs import JobRecord, html_job_text, parse_job, safe_display_url

JOBICY_ORIGIN = "https://jobicy.com"
JOBICY_DOCS = f"{JOBICY_ORIGIN}/jobs-rss-feed"
MAPPING_VERSION = "jobicy-public-v1"
INDUSTRY = "engineering"
MIN_POLL_INTERVAL_SECONDS = 3600
PAGE_SIZE = 50
MAX_PAGES = 3
STATUS_BATCH_SIZE = 100
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
TIMEOUT_SECONDS = 12

_ROLE_FIELD = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=300, pattern=r"^[^\x00]+$"),
]
_LOCATION = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=300, pattern=r"^[^\x00]*$")
]
_SALARY_BOUND = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=2)]
_ID = Annotated[int, Field(strict=True, gt=0, le=2**63 - 1)]
_STATUS = Literal["active", "closed", "unknown"]
_EMPLOYMENT_TYPES = {
    "full-time": "full_time",
    "part-time": "part_time",
    "contract": "contract",
    "internship": "internship",
    "temporary": "temporary",
    "freelance": "freelance",
}
_CATEGORIES = {
    "software engineering": "software_engineering",
    "devops & infrastructure": "devops",
    "data science & analytics": "data",
}


class JobicyError(Exception):
    def __init__(self, code: str, summary: str, retry_after_seconds: int | None = None):
        super().__init__(summary)
        self.code = code
        self.retry_after_seconds = retry_after_seconds


class _JobicyJob(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: _ID
    url: Annotated[str, StringConstraints(max_length=2048)]
    jobTitle: _ROLE_FIELD
    companyName: _ROLE_FIELD
    jobDescription: Annotated[str, StringConstraints(min_length=1, max_length=120_000)]
    jobGeo: _LOCATION | None = None
    jobType: list[str] = Field(default_factory=list, max_length=10)
    jobIndustry: list[str] = Field(default_factory=list, max_length=10)
    pubDate: datetime | None = None
    salaryMin: _SALARY_BOUND | None = None
    salaryMax: _SALARY_BOUND | None = None
    salaryCurrency: str | None = None
    salaryPeriod: str | None = None


class _JobicyStatus(BaseModel):
    id: _ID
    status: _STATUS


@dataclass(frozen=True, slots=True)
class Listing:
    source_job_id: str
    record: JobRecord
    raw: bytes


@dataclass(frozen=True, slots=True)
class FeedPage:
    listings: tuple[Listing, ...]
    rejected_count: int


class _Response(Protocol):
    headers: Message

    def read(self, amount: int, /) -> bytes: ...


class _OpenRequest(Protocol):
    def __call__(
        self, request: Request, *, timeout: float
    ) -> AbstractContextManager[_Response]: ...


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _listing_url(value: str) -> str | None:
    safe = safe_display_url(value)
    if safe is None:
        return None
    url = urlsplit(safe)
    if (
        url.scheme == "https"
        and url.netloc == "jobicy.com"
        and url.path.startswith("/jobs/")
        and len(url.path) > len("/jobs/")
    ):
        return safe
    return None


def _parse_listing(raw: object) -> Listing:
    job = _JobicyJob.model_validate(raw)
    source_url = _listing_url(job.url)
    description = html_job_text(job.jobDescription)
    if source_url is None or not description:
        raise ValueError("Missing source listing URL or description")
    posted_at = job.pubDate
    if posted_at is not None:
        if posted_at.tzinfo is None:
            posted_at = posted_at.replace(tzinfo=UTC)
        posted_at = posted_at.astimezone(UTC)
    employment_types = {_EMPLOYMENT_TYPES.get(kind.strip().lower()) for kind in job.jobType}
    employment_type = next(iter(employment_types)) if len(employment_types) == 1 else None
    currency = (job.salaryCurrency or "").strip().upper()
    period = (job.salaryPeriod or "").strip().lower()
    salary_min, salary_max = job.salaryMin, job.salaryMax
    if salary_min is not None and salary_max is not None and salary_max < salary_min:
        salary_min = salary_max = None
    cent = Decimal("0.01")
    salary_min = salary_min.quantize(cent) if salary_min is not None else None
    salary_max = salary_max.quantize(cent) if salary_max is not None else None
    has_salary = salary_min is not None or salary_max is not None
    category = next(
        (
            name.strip()
            for name in job.jobIndustry
            if 0 < len(name.strip()) <= 64 and "\0" not in name
        ),
        None,
    )
    record = parse_job(
        description,
        title=job.jobTitle,
        source_url=source_url,
        company_name=job.companyName,
        location_text=job.jobGeo or None,
        job_category=_CATEGORIES.get(category.lower(), category) if category else None,
        employment_type=employment_type,
        posted_at=posted_at,
        salary_min=salary_min,
        salary_max=salary_max,
        salary_currency=currency if has_salary and re.fullmatch(r"[A-Z]{3}", currency) else None,
        salary_period=period if has_salary and re.fullmatch(r"[a-z_]{1,12}", period) else None,
    )
    source_data = json.dumps(raw, ensure_ascii=False, allow_nan=False).encode("utf-8")
    return Listing(str(job.id), record, source_data)


def _retry_after(value: str | None) -> int | None:
    if not value:
        return None
    try:
        return max(1, int(value))
    except ValueError:
        try:
            until = parsedate_to_datetime(value)
        except (ValueError, TypeError, OverflowError):
            return None
        if until.tzinfo is None:
            until = until.replace(tzinfo=UTC)
        return max(1, ceil((until - datetime.now(UTC)).total_seconds()))


def _invalid_response() -> JobicyError:
    return JobicyError("invalid_response", "Jobicy returned an unexpected response format")


class JobicyConnector:
    def __init__(
        self,
        *,
        open_request: _OpenRequest | None = None,
        monotonic: Callable[[], float] = monotonic,
        sleep: Callable[[float], None] = sleep,
    ) -> None:
        self._open = open_request or build_opener(_NoRedirects()).open
        self._monotonic = monotonic
        self._sleep = sleep
        self._next_request_at = 0.0

    def _get_json(self, path: str, params: dict[str, str]) -> dict[str, Any]:
        delay = self._next_request_at - self._monotonic()
        if delay > 0:
            self._sleep(delay)
        self._next_request_at = self._monotonic() + 1.0
        request = Request(
            f"{JOBICY_ORIGIN}{path}?{urlencode(params)}",
            headers={"Accept": "application/json", "User-Agent": "CareerAgent/0.1 (job ingestion)"},
        )
        try:
            with self._open(request, timeout=TIMEOUT_SECONDS) as response:
                if response.headers.get_content_type() != "application/json":
                    raise _invalid_response()
                data = response.read(MAX_RESPONSE_BYTES + 1)
        except HTTPError as error:
            error.close()
            retry_after = _retry_after(error.headers.get("Retry-After"))
            code = {429: "rate_limited", 503: "upstream_unavailable"}.get(
                error.code, "upstream_http_error"
            )
            raise JobicyError(code, f"Jobicy returned HTTP {error.code}", retry_after) from None
        except (URLError, OSError, HTTPException):
            raise JobicyError("fetch_failed", "Jobicy request could not be completed") from None
        if len(data) > MAX_RESPONSE_BYTES:
            raise JobicyError("response_too_large", "Jobicy response exceeded the size limit")
        try:
            document = json.loads(data)
        except (ValueError, RecursionError):
            raise _invalid_response() from None
        if not isinstance(document, dict) or document.get("success", True) is not True:
            raise _invalid_response()
        return document

    def pages(self) -> Iterator[FeedPage]:
        params = {"count": str(PAGE_SIZE), "industry": INDUSTRY}
        encountered_cursors: set[str] = set()
        for _ in range(MAX_PAGES):
            document = self._get_json("/api/jobs", params)
            jobs = document.get("jobs")
            cursor = document.get("nextCursor")
            if not isinstance(jobs, list) or len(jobs) > PAGE_SIZE:
                raise _invalid_response()
            if cursor is not None and (
                not isinstance(cursor, str)
                or not 0 < len(cursor) <= 4096
                or cursor in encountered_cursors
            ):
                raise _invalid_response()
            listings: list[Listing] = []
            for raw_job in jobs:
                try:
                    listings.append(_parse_listing(raw_job))
                except (ValueError, RecursionError):
                    continue
            yield FeedPage(tuple(listings), len(jobs) - len(listings))
            if cursor is None:
                return
            encountered_cursors.add(cursor)
            params["cursor"] = cursor

    def statuses(self, source_ids: Sequence[str]) -> dict[str, _STATUS]:
        if not source_ids:
            return {}
        document = self._get_json("/api/jobs/status", {"ids": ",".join(source_ids)})
        jobs = document.get("jobs")
        if not isinstance(jobs, list) or len(jobs) != len(source_ids):
            raise _invalid_response()
        try:
            validated = [_JobicyStatus.model_validate(raw) for raw in jobs]
        except ValidationError:
            raise _invalid_response() from None
        statuses = {str(job.id): job.status for job in validated}
        if statuses.keys() != set(source_ids):
            raise _invalid_response()
        return statuses
