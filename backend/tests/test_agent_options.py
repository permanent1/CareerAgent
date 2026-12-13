import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api.research_contracts import ResearchRequest, WebResearchSource
from app.core.config import Settings
from app.main import create_app


def test_legacy_research_does_not_authorize_team_reasoning_or_web():
    value = ResearchRequest(question="比较岗位要求", allow_external_model=True)
    assert value.allow_agent_reasoning is False
    assert value.allow_web_access is False


def test_team_reasoning_requires_external_model_consent():
    with pytest.raises(ValidationError):
        ResearchRequest(question="比较岗位要求", allow_agent_reasoning=True)


@pytest.mark.parametrize(
    "url", ["file:///tmp/server", "https://user:secret@host/mcp", "https://host/mcp#token"]
)
def test_mcp_endpoint_rejects_unsafe_operator_configuration(url):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, mcp_web_url=url)


def test_mcp_remote_http_requires_tls_but_loopback_and_compose_are_supported():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, mcp_web_url="http://example.com/mcp")
    for url in [
        "http://127.0.0.1:8010/mcp",
        "http://mcp-web:8010/mcp",
        "https://mcp.example.org/mcp",
    ]:
        assert Settings(_env_file=None, mcp_web_url=url).mcp_web_url == url


def test_options_report_operator_capabilities_without_revealing_endpoints_or_keys():
    settings = Settings(
        _env_file=None, _env_prefix="EMPTY_AGENT_OPTIONS_", mcp_web_url="http://127.0.0.1:8010/mcp"
    )
    with TestClient(create_app(settings)) as client:
        data = client.get("/api/v1/research/options").json()["data"]
    assert data["autonomous_agents_enabled"] is False
    assert data["web_tools_enabled"] is True
    assert "127.0.0.1" not in str(data)


def test_team_limits_reject_unbounded_configuration():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, research_team_max_rounds=100)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, research_agent_max_steps=0)


@pytest.mark.parametrize(
    "url", ["javascript:alert(1)", "https://u:p@example.com/doc", "http://example.com/doc"]
)
def test_online_source_contract_rejects_unsafe_reference_urls(url):
    with pytest.raises(ValidationError):
        WebResearchSource(
            id="web-1",
            url=url,
            title="Reference",
            excerpt="Text",
            fetched_at="2026-12-11T08:00:00Z",
            content_hash="a" * 64,
        )


def test_online_source_requires_traceable_timezone():
    with pytest.raises(ValidationError):
        WebResearchSource(
            id="web-1",
            url="https://example.com/doc",
            title="Reference",
            excerpt="Text",
            fetched_at="2026-12-11T08:00:00",
            content_hash="a" * 64,
        )
