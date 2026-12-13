import asyncio
import re
from datetime import UTC, datetime
from hashlib import sha256
from http.client import HTTPException
from ipaddress import ip_address
from unicodedata import category, normalize
from urllib.parse import unquote, urlsplit

import httpx
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.core.config import Settings
from app.domain.accounts import AccountError
from app.domain.jobs import clean_job_text, html_job_text, safe_display_url
from app.domain.research import ResearchFailure
from app.integrations import job_links

MAX_SEARCH_RESULTS = 5
MAX_FETCH_CHARS = 12_000
MAX_TITLE_CHARS = 500
MAX_QUERY_CHARS = 300
MAX_SEARCH_BYTES = 512 * 1024
BRAVE_SEARCH_URL = "https://api.search.brave.com/res/v1/web/search"

URL_IN_QUERY = re.compile(
    r"(?i)(?:[a-z][a-z0-9+.-]*://|www\.|"
    r"(?<![\w.])(?:[a-z0-9-]+\.)+[a-z]{2,63}(?=[/:?#\s]|$))"
)
CONTACT_IN_QUERY = re.compile(r"(?i)(?:[^\s@]+@[^\s@]+|\+?\d(?:[ .()\-]*\d){6,})")
CREDENTIAL_IN_QUERY = re.compile(
    r"(?i)\b(?:api[ _-]?key|access[ _-]?token|refresh[ _-]?token|secret|password|"
    r"passwd|credential|authorization|token)\b\s*[:=]"
    r"|\b(?:bearer|basic)\s+[a-z0-9._~+/-]{4,}"
    r"|\b(?:gh[pousr]_|github_pat_|sk-|AKIA)[a-z0-9_-]{8,}"
    r"|(?:密码|密钥|令牌)\s*[:=]"
)
PRIVATE_PARAMETER = re.compile(
    r"(?i)(?:^|[&;])(?:auth(?:orization)?|cookie|api[_-]?key|key|passwd|password|"
    r"credential|secret|(?:access[_-]?|refresh[_-]?)token|signature|sig|session(?:id)?|"
    r"x-amz-[^=&;]+|x-goog-[^=&;]+)="
)


def public_https_url(value: str) -> str | None:
    url = safe_display_url(value)
    if url is None:
        return None
    parts = urlsplit(url)
    host = (parts.hostname or "").rstrip(".")
    if parts.scheme != "https" or parts.port not in {None, 443} or not host:
        return None
    if PRIVATE_PARAMETER.search(unquote(parts.query)) or "@" in unquote(parts.query):
        return None
    try:
        address = ip_address(host)
    except ValueError:
        if "." not in host or host.endswith((".localhost", ".local", ".internal", ".home.arpa")):
            return None
    else:
        if not job_links.is_global_address(address):
            return None
    return url


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class WebSearchArguments(_StrictModel):
    query: str = Field(min_length=1, max_length=MAX_QUERY_CHARS)
    limit: int = Field(default=MAX_SEARCH_RESULTS, ge=1, le=MAX_SEARCH_RESULTS)

    @field_validator("query")
    @classmethod
    def check_public_query(cls, value: str) -> str:
        normalized = normalize("NFKC", value)
        normalized = "".join(char for char in normalized if category(char) != "Cf")
        query = " ".join(normalized.split())
        if (
            not query
            or len(query) > MAX_QUERY_CHARS
            or any(category(char) in {"Cc", "Cs"} for char in query)
            or URL_IN_QUERY.search(unquote(query))
            or CONTACT_IN_QUERY.search(unquote(query))
            or CREDENTIAL_IN_QUERY.search(unquote(query))
        ):
            raise ValueError("Only public research keywords are accepted")
        return query


class WebFetchArguments(_StrictModel):
    url: str = Field(min_length=1, max_length=2048)

    @field_validator("url")
    @classmethod
    def check_public_url(cls, value: str) -> str:
        url = public_https_url(value)
        if url is None:
            raise ValueError("A public HTTPS URL is required")
        return url


WEB_ARGUMENT_MODELS = {"web_search": WebSearchArguments, "web_fetch": WebFetchArguments}
WEB_TOOL_ERRORS = frozenset(
    {
        "WEB_ARGUMENT_INVALID",
        "WEB_SEARCH_DISABLED",
        "WEB_SEARCH_UNAVAILABLE",
        "WEB_FETCH_UNAVAILABLE",
    }
)


def validate_web_arguments(name: str, arguments: dict) -> WebSearchArguments | WebFetchArguments:
    model = WEB_ARGUMENT_MODELS.get(name)
    if model is None:
        raise ResearchFailure("WEB_ARGUMENT_INVALID")
    try:
        return model.model_validate(arguments)
    except ValidationError:
        raise ResearchFailure("WEB_ARGUMENT_INVALID") from None


class WebSource(_StrictModel):
    id: str = Field(min_length=1, max_length=100)
    url: str = Field(min_length=1, max_length=2048)
    title: str = Field(min_length=1, max_length=MAX_TITLE_CHARS)
    excerpt: str = Field(max_length=MAX_FETCH_CHARS)
    fetched_at: AwareDatetime = Field(strict=False)
    content_hash: str = Field(pattern=r"^[a-f0-9]{64}$")

    @field_validator("url")
    @classmethod
    def check_public_url(cls, value: str) -> str:
        return WebFetchArguments(url=value).url

    @field_validator("fetched_at")
    @classmethod
    def normalize_timestamp(cls, value: datetime) -> datetime:
        return value.astimezone(UTC)


class WebResult(_StrictModel):
    sources: list[WebSource] = Field(max_length=MAX_SEARCH_RESULTS)


def _source(url: str, title: str, excerpt: str, fetched_at: datetime, kind: str) -> WebSource:
    content_hash = sha256(excerpt.encode("utf-8")).hexdigest()
    source_id = sha256(f"{kind}\n{url}\n{content_hash}".encode()).hexdigest()
    return WebSource(
        id=source_id,
        url=url,
        title=(title or urlsplit(url).hostname or url)[:MAX_TITLE_CHARS],
        excerpt=excerpt,
        fetched_at=fetched_at,
        content_hash=content_hash,
    )


def _web_text(value: object, *, html: bool = True) -> str:
    if not isinstance(value, str):
        return ""
    valid_unicode = value.encode("utf-8", errors="replace").decode("utf-8")
    return html_job_text(valid_unicode) if html else clean_job_text(valid_unicode)


def _search_results(value: object, limit: int) -> WebResult:
    if not isinstance(value, dict):
        raise ValueError("Expected search response object")
    web = value.get("web", {})
    if not isinstance(web, dict) or not isinstance(results := web.get("results", []), list):
        raise ValueError("Expected web results")
    fetched_at = datetime.now(UTC)
    sources = []
    seen = set()
    for hit in results:
        if not isinstance(hit, dict) or not isinstance(hit.get("url"), str):
            continue
        url = public_https_url(hit["url"])
        if not url or url in seen:
            continue
        seen.add(url)
        title = _web_text(hit.get("title"))
        excerpt = _web_text(hit.get("description"))[:MAX_FETCH_CHARS]
        sources.append(_source(url, title, excerpt, fetched_at, "search"))
        if len(sources) == limit:
            break
    return WebResult(sources=sources)


async def search_web(settings: Settings, query: str, limit: int) -> WebResult:
    arguments = validate_web_arguments("web_search", {"query": query, "limit": limit})
    assert isinstance(arguments, WebSearchArguments)
    key = settings.web_search_api_key.get_secret_value() if settings.web_search_api_key else ""
    if not key.strip():
        raise ResearchFailure("WEB_SEARCH_DISABLED")
    try:
        async with (
            asyncio.timeout(10),
            httpx.AsyncClient(follow_redirects=False, trust_env=False) as client,
            client.stream(
                "POST",
                BRAVE_SEARCH_URL,
                headers={
                    "Accept": "application/json",
                    "Accept-Encoding": "identity",
                    "X-Subscription-Token": key,
                },
                json={"q": arguments.query, "count": arguments.limit},
            ) as response,
        ):
            response.raise_for_status()
            if response.headers.get("content-encoding", "identity").lower() != "identity":
                raise ValueError("Unexpected search response encoding")
            body = bytearray()
            async for chunk in response.aiter_bytes():
                if len(body) + len(chunk) > MAX_SEARCH_BYTES:
                    raise ValueError("Search response exceeds byte limit")
                body.extend(chunk)
        return _search_results(httpx.Response(200, content=bytes(body)).json(), arguments.limit)
    except (httpx.HTTPError, OSError, ValueError, RecursionError):
        raise ResearchFailure("WEB_SEARCH_UNAVAILABLE") from None


async def fetch_web(url: str) -> WebResult:
    arguments = validate_web_arguments("web_fetch", {"url": url})
    assert isinstance(arguments, WebFetchArguments)
    try:
        async with asyncio.timeout(job_links.DOWNLOAD_TIMEOUT_SECONDS):
            page = await asyncio.to_thread(
                job_links.download_public_page, arguments.url, normalize_url=public_https_url
            )
        excerpt = _web_text(page.text(), html=page.mime == "text/html")[:MAX_FETCH_CHARS]
        if not excerpt:
            raise ValueError("Empty page")
        title = excerpt.split("\n", 1)[0]
        return WebResult(sources=[_source(page.url, title, excerpt, datetime.now(UTC), "fetch")])
    except (AccountError, HTTPException, OSError, ValueError, RecursionError):
        raise ResearchFailure("WEB_FETCH_UNAVAILABLE") from None
