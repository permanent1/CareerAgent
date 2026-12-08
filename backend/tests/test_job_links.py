import json
import socket

import pytest

from app.domain.accounts import AccountError
from app.domain.jobs import parse_job, safe_display_url
from app.integrations import job_links


def test_job_sections_accept_annotated_headings_and_intro_inside_description():
    job = parse_job(
        "岗位职责\n关于我们\n团队建设高性能系统。\n1. 开发 Python 服务。\n"
        "【任职要求（满足其一即可）】\n1. 熟悉 Python 或 Go。"
    )
    assert "1. 开发 Python 服务。" in job.responsibilities
    assert job.requirements == ("1. 熟悉 Python 或 Go。",)


def test_proxy_dns_uses_public_answer_and_pins_the_connection(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **kw: addresses(["198.18.0.206"]))
    captured = {}

    def resolve(url, **kwargs):
        captured.update(url=url, **kwargs)
        return job_links.httpx.Response(
            200,
            json={"Status": 0, "Answer": [{"type": 1, "data": "212.129.159.36"}]},
            request=job_links.httpx.Request("GET", url),
        )

    monkeypatch.setattr(job_links.httpx, "get", resolve)
    assert job_links._pinned_address("job.xiaohongshu.com") == "212.129.159.36"
    assert captured["params"] == {"name": "job.xiaohongshu.com", "type": "A"}
    assert captured["trust_env"] is False


@pytest.mark.parametrize("answers", [[], ["127.0.0.1"], ["1.1.1.1", "10.0.0.1"]])
def test_proxy_dns_rejects_empty_or_non_public_answers(monkeypatch, answers):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **kw: addresses(["198.18.0.206"]))
    monkeypatch.setattr(
        job_links.httpx,
        "get",
        lambda url, **kw: job_links.httpx.Response(
            200,
            json={"Status": 0, "Answer": [{"type": 1, "data": ip} for ip in answers]},
            request=job_links.httpx.Request("GET", url),
        ),
    )
    with pytest.raises(AccountError):
        job_links._pinned_address("careers.example.com")


def addresses(resolved):
    return [
        (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (ip, 443)) for ip in resolved
    ]


@pytest.mark.parametrize(
    "blocked", ["127.0.0.1", "169.254.169.254", "10.1.0.5", "100.64.4.2", "224.0.0.1"]
)
def test_link_rejects_any_non_global_dns_answer_even_with_public_ip(monkeypatch, blocked):
    monkeypatch.setattr(
        socket, "getaddrinfo", lambda *args, **kwargs: addresses(["1.1.1.1", blocked])
    )
    with pytest.raises(AccountError, match="JOB_LINK_UNAVAILABLE|无法从链接"):
        job_links.fetch_job_link("https://careers.example.com/role")


def test_link_disallows_credentials_and_fetching_http_or_alternate_port(monkeypatch):
    assert safe_display_url("https://user:password@careers.example.com/role") is None
    assert safe_display_url("javascript:alert(1)") is None

    def no_dns(*_args, **_kwargs):
        raise AssertionError("Invalid URL must be rejected before DNS lookup")

    monkeypatch.setattr(socket, "getaddrinfo", no_dns)
    for url in ("http://careers.example.com/jobs", "https://careers.example.com:9243/jobs"):
        with pytest.raises(AccountError):
            job_links.fetch_job_link(url)


def test_private_import_parses_jobposting_and_ignores_active_html(monkeypatch):
    job = {
        "@type": ["Thing", "JobPosting"],
        "title": "Software engineer",
        "hiringOrganization": {"name": "Fixture employer"},
        "jobLocation": [{"address": {"addressLocality": "上海"}}],
        "description": (
            "<h2>Requirements</h2><p>Experience with Python.</p><script>hidden()</script>"
        ),
        "datePosted": "2026-11-24T15:00:00+08:00",
    }
    payload = json.dumps({"@graph": [job]}).replace("<", r"\u003c")
    document = '<script type="application/ld+json">' + payload + "</script>"
    monkeypatch.setattr(job_links, "_download", lambda _: (document.encode(), "text/html", "utf-8"))
    result = job_links.fetch_job_link("https://careers.example.com/jobs")
    assert result.record.title == "Software engineer"
    assert result.record.location_text == "上海" and result.record.posted_at.hour == 7
    assert result.record.requirements == ("Experience with Python.",)
    assert "hidden" not in result.record.description
    assert result.raw == document.encode()
