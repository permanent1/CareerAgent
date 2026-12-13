import json
import socket
import ssl
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from html.parser import HTMLParser
from http.client import HTTPException, HTTPSConnection
from ipaddress import IPv4Address, IPv4Network, IPv6Address, IPv6Network, ip_address
from threading import Timer
from time import monotonic
from urllib.parse import urljoin, urlsplit

import httpx

from app.domain.accounts import AccountError
from app.domain.jobs import JobRecord, html_job_text, parse_job, safe_display_url

MAX_LINK_BYTES = 768 * 1024
DOWNLOAD_TIMEOUT_SECONDS = 10
JD_MAX_CHARS = 60_000
NAT64_PREFIXES = (IPv6Network("64:ff9b::/96"), IPv6Network("64:ff9b:1::/48"))
PROXY_DNS_RANGE = IPv4Network("198.18.0.0/15")


@dataclass(frozen=True, slots=True)
class LinkedJob:
    record: JobRecord
    raw: bytes
    mime: str


@dataclass(frozen=True, slots=True)
class PublicPage:
    raw: bytes
    mime: str
    charset: str | None
    url: str

    def text(self) -> str:
        try:
            return self.raw.decode(self.charset or "utf-8-sig", errors="replace")
        except LookupError:
            return self.raw.decode("utf-8-sig", errors="replace")


def _unavailable() -> AccountError:
    return AccountError(
        422, "JOB_LINK_UNAVAILABLE", "无法从链接读取职位信息。请粘贴 JD 文本后重新导入。"
    )


def is_global_address(ip: IPv4Address | IPv6Address) -> bool:
    if isinstance(ip, IPv6Address) and (
        ip.ipv4_mapped
        or ip.sixtofour
        or ip.teredo
        or any(ip in prefix for prefix in NAT64_PREFIXES)
    ):
        return False
    return ip.is_global and not ip.is_multicast and not ip.is_reserved


def _pinned_address(host: str) -> str:
    addresses = [
        ip_address(result[4][0])
        for result in socket.getaddrinfo(
            host,
            443,
            type=socket.SOCK_STREAM,
            proto=socket.IPPROTO_TCP,
        )
    ]
    if addresses and all(address in PROXY_DNS_RANGE for address in addresses):
        try:
            response = httpx.get(
                "https://1.1.1.1/dns-query",
                params={"name": host, "type": "A"},
                headers={"Accept": "application/dns-json"},
                timeout=3,
                follow_redirects=False,
                trust_env=False,
            )
            response.raise_for_status()
            answer = response.json()
            if answer.get("Status") != 0:
                raise _unavailable()
            addresses = [
                ip_address(item["data"])
                for item in answer.get("Answer", [])
                if item.get("type") == 1
            ]
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            raise _unavailable() from exc
    if not addresses or any(not is_global_address(address) for address in addresses):
        raise _unavailable()
    # Use IPv4 when present, since IPv6 is unavailable in some deployments.
    return str(next((address for address in addresses if address.version == 4), addresses[0]))


class _PinnedHTTPS(HTTPSConnection):
    def __init__(self, hostname: str, address: str, timeout: float) -> None:
        super().__init__(hostname, 443, timeout=timeout, context=ssl.create_default_context())
        self.address = address

    def connect(self) -> None:
        raw = socket.create_connection((self.address, 443), self.timeout)
        try:
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
        except BaseException:
            raw.close()
            raise


def _interrupt(connection: socket.socket) -> None:
    try:
        connection.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


def download_public_page(
    url: str,
    *,
    normalize_url: Callable[[str], str | None] = safe_display_url,
    probe: bool = False,
) -> PublicPage:
    deadline = monotonic() + DOWNLOAD_TIMEOUT_SECONDS
    for _ in range(3):
        url = normalize_url(url)
        if not url:
            raise _unavailable()
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.port not in {None, 443} or not parts.hostname:
            raise _unavailable()
        address = _pinned_address(parts.hostname)
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise _unavailable()
        connection = _PinnedHTTPS(parts.hostname, address, remaining)
        try:
            connection.connect()
            assert connection.sock is not None
            timer = Timer(max(0, deadline - monotonic()), _interrupt, (connection.sock,))
            timer.daemon = True
            timer.start()
            try:
                target = (parts.path or "/") + ("?" + parts.query if parts.query else "")
                connection.request(
                    "GET",
                    target,
                    headers={
                        "Accept": "text/html,text/plain,application/ld+json",
                        "Accept-Encoding": "identity",
                        "User-Agent": "CareerAgent/0.1 (job link import)",
                    },
                )
                with connection.getresponse() as response:
                    if response.status in {301, 302, 303, 307, 308}:
                        next_url = normalize_url(urljoin(url, response.getheader("Location", "")))
                        if not next_url or next_url == url:
                            raise _unavailable()
                        url = next_url
                        continue
                    mime = response.headers.get_content_type()
                    if probe and 200 <= response.status < 300:
                        return PublicPage(b"", mime, response.headers.get_content_charset(), url)
                    if (
                        response.status != 200
                        or mime not in {"text/html", "text/plain", "application/ld+json"}
                        or response.getheader("Content-Encoding", "identity").lower() != "identity"
                    ):
                        raise _unavailable()
                    declared = response.getheader("Content-Length")
                    if declared is not None and (
                        not declared.isascii()
                        or not declared.isdecimal()
                        or len(declared) > 9
                        or int(declared) > MAX_LINK_BYTES
                    ):
                        raise _unavailable()
                    raw = response.read(MAX_LINK_BYTES + 1)
                    if not raw or len(raw) > MAX_LINK_BYTES or monotonic() > deadline:
                        raise _unavailable()
                    return PublicPage(raw, mime, response.headers.get_content_charset(), url)
            finally:
                timer.cancel()
        finally:
            connection.close()
    raise _unavailable()


def _download(url: str, *, probe: bool = False) -> tuple[bytes, str, str | None]:
    page = download_public_page(url, probe=probe)
    return page.raw, page.mime, page.charset


class _JobData(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[str] = []
        self.current: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "script" and (dict(attrs).get("type") or "").lower() == "application/ld+json":
            self.current = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self.current is not None:
            self.blocks.append("".join(self.current))
            self.current = None

    def handle_data(self, data: str) -> None:
        if self.current is not None:
            self.current.append(data)


def _posting(document: str, mime: str) -> dict:
    if mime == "text/html":
        parser = _JobData()
        parser.feed(document)
        parser.close()
        blocks = parser.blocks
    else:
        blocks = [document]
    for block in blocks[:30]:
        try:
            items = [json.loads(block)]
            while items:
                item = items.pop()
                if isinstance(item, list):
                    items.extend(item)
                elif isinstance(item, dict):
                    kinds = item.get("@type")
                    if kinds == "JobPosting" or (isinstance(kinds, list) and "JobPosting" in kinds):
                        return item
                    items.append(item.get("@graph"))
        except (ValueError, RecursionError):
            continue
    raise _unavailable()


def _given_text(value: object, limit: int = 200) -> str | None:
    return value.strip()[:limit] or None if isinstance(value, str) else None


def _published(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        result = datetime.fromisoformat(value)
        return result.astimezone(UTC) if result.tzinfo else result.replace(tzinfo=UTC)
    except ValueError:
        return None


def _from_document(document: str, mime: str, url: str) -> JobRecord:
    if mime == "text/plain":
        if not document.strip():
            raise _unavailable()
        return parse_job(document[:JD_MAX_CHARS], source_url=url, source_kind="user_link")
    job = _posting(document, mime)
    description = _given_text(job.get("description"), JD_MAX_CHARS)
    html = html_job_text(description) if description else ""
    if not html:
        raise _unavailable()
    org = job.get("hiringOrganization")
    places = job.get("jobLocation")
    if not isinstance(places, list):
        places = [places]
    cities: list[str] = []
    for place in places:
        address = place.get("address") if isinstance(place, dict) else None
        city = _given_text(address.get("addressLocality")) if isinstance(address, dict) else None
        if city and city not in cities:
            cities.append(city)
    employment = {
        "FULL_TIME": "full_time",
        "PART_TIME": "part_time",
        "CONTRACTOR": "contract",
        "INTERN": "internship",
        "TEMPORARY": "temporary",
    }
    return parse_job(
        html,
        title=_given_text(job.get("title")) or "导入的岗位",
        source_url=url,
        source_kind="user_link",
        company_name=_given_text(org.get("name")) if isinstance(org, dict) else None,
        location_text=" / ".join(cities)[:200] or None,
        employment_type=employment.get(str(job.get("employmentType"))),
        posted_at=_published(job.get("datePosted")),
        deadline_at=_published(job.get("validThrough")),
    )


def fetch_job_link(url: str) -> LinkedJob:
    url = safe_display_url(url)
    if not url:
        raise _unavailable()
    try:
        raw, mime, charset = _download(url)
        try:
            document = raw.decode(charset or "utf-8-sig", errors="replace")
        except LookupError:
            document = raw.decode("utf-8-sig", errors="replace")
        return LinkedJob(_from_document(document, mime, url), raw, mime)
    except (OSError, HTTPException, ValueError) as exc:
        raise _unavailable() from exc


def check_job_link(url: str) -> bool:
    """Use the same pinned DNS, redirect and response limits as JD ingestion."""
    url = safe_display_url(url)
    if not url:
        return False
    try:
        _download(url, probe=True)
        return True
    except (AccountError, OSError, HTTPException, ValueError):
        return False
