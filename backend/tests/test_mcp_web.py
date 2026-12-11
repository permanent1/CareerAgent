import asyncio
import json
import socket
from contextlib import asynccontextmanager
from hashlib import sha256

import httpx
import pytest
import uvicorn
from starlette.applications import Starlette
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Route

from app.core.config import Settings
from app.domain.research import ResearchFailure
from app.integrations import job_links, mcp_web, web_research
from app.mcp_web_server import create_app


def settings(**kwargs):
    return Settings(_env_file=None, _env_prefix="TEST_MCP_UNUSED_", **kwargs)


@pytest.mark.parametrize(
    "query",
    [
        "Python https://example.com/cv",
        "Python www.example.com/cv",
        "Python example.com/cv",
        "contact alice@example.com for jobs",
        "联系 alice＠example.com",
        "找工作 +86 138-0013-8000",
        "Python api_key=token-value",
        "Python Bearer example-token",
        "Python ghp_exampleexamplesecret",
    ],
)
def test_sensitive_search_query_is_refused_before_mcp_connection(query):
    with pytest.raises(ResearchFailure, match="WEB_ARGUMENT_INVALID"):
        asyncio.run(
            mcp_web.call_web_tool(
                settings(mcp_web_url="http://localhost:8010/mcp"),
                "web_search",
                {"query": query},
            )
        )


@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        ("run_shell", {}),
        ("web_fetch", {"url": "http://example.com"}),
        ("web_fetch", {"url": "https://user:password@example.com"}),
        ("web_fetch", {"url": "https://example.com:8043/"}),
        ("web_fetch", {"url": "https://169.254.169.254/"}),
        ("web_fetch", {"url": "https://example.com/?access_token=private"}),
        ("web_fetch", {"url": "https://example.com/", "headers": {"Cookie": "private"}}),
        ("web_search", {"query": "Python", "limit": "3"}),
        ("web_search", {"query": "Python", "limit": 6}),
    ],
)
def test_web_client_refuses_unlisted_tools_and_arguments(name, arguments):
    with pytest.raises(ResearchFailure, match="WEB_ARGUMENT_INVALID"):
        asyncio.run(
            mcp_web.call_web_tool(
                settings(mcp_web_url="http://localhost:8010/mcp"), name, arguments
            )
        )


def test_brave_search_sends_only_public_parameters_and_normalizes_sources(monkeypatch, caplog):
    original_client = httpx.AsyncClient

    def respond(request):
        assert str(request.url) == "https://api.search.brave.com/res/v1/web/search"
        assert request.method == "POST"
        assert request.headers["X-Subscription-Token"] == "fixture"
        assert json.loads(request.content) == {"q": "Python backend jobs", "count": 5}
        return httpx.Response(
            200,
            json={
                "web": {
                    "results": [
                        {"url": "https://127.0.0.1/admin", "title": "private"},
                        {
                            "url": "https://example.com/jobs#detail",
                            "title": "Python &amp; <strong>Go</strong>",
                            "description": "<strong>Backend</strong> positions",
                        },
                        {"url": "https://example.com/jobs", "title": "duplicate"},
                    ]
                }
            },
        )

    monkeypatch.setattr(
        web_research.httpx,
        "AsyncClient",
        lambda **kwargs: original_client(transport=httpx.MockTransport(respond), **kwargs),
    )
    caplog.set_level("INFO", logger="httpx")
    result = asyncio.run(
        web_research.search_web(settings(web_search_api_key="fixture"), " Python  backend jobs ", 5)
    )
    (source,) = result.sources
    assert source.url == "https://example.com/jobs"
    assert source.title == "Python & Go"
    assert source.excerpt == "Backend positions"
    assert source.content_hash == sha256(b"Backend positions").hexdigest()
    assert source.fetched_at.utcoffset().total_seconds() == 0
    assert "Python backend jobs" not in caplog.text
    assert "fixture" not in caplog.text


def test_fetch_uses_pinned_dns_and_checks_each_redirect(monkeypatch):
    resolved = []

    def resolve(host, *_args, **_kwargs):
        resolved.append(host)
        ip = "10.0.0.2" if host == "private.example.com" else "1.1.1.1"
        return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (ip, 443))]

    class RedirectResponse:
        status = 302

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def getheader(self, name, default=None):
            assert name == "Location"
            return "https://private.example.com/manager"

    class Connection:
        def __init__(self, hostname, address, _timeout):
            assert (hostname, address) == ("public.example.com", "1.1.1.1")
            self.sock = object()

        def connect(self):
            pass

        def request(self, method, path, *, headers):
            assert (method, path) == ("GET", "/page")
            assert headers["Accept-Encoding"] == "identity"

        def getresponse(self):
            return RedirectResponse()

        def close(self):
            pass

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    monkeypatch.setattr(job_links, "_PinnedHTTPS", Connection)
    with pytest.raises(ResearchFailure, match="WEB_FETCH_UNAVAILABLE"):
        asyncio.run(web_research.fetch_web("https://public.example.com/page"))
    assert resolved == ["public.example.com", "private.example.com"]


@asynccontextmanager
async def serve(app):
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(5):
                while not server.started:
                    await asyncio.sleep(0.01)
            yield f"http://127.0.0.1:{sock.getsockname()[1]}/mcp"
        finally:
            server.should_exit = True
            await task


def test_mcp_server_and_client_handshake_with_bearer_and_structured_fetch(monkeypatch):
    document = "<h1>Python</h1><script>private()</script><p>" + ("ê" * 15_000) + "</p>"

    def download(url, *, normalize_url):
        assert normalize_url(url) == "https://example.com/start"
        return job_links.PublicPage(
            document.encode(), "text/html", "utf-8", "https://example.com/final"
        )

    monkeypatch.setattr(job_links, "download_public_page", download)

    async def scenario():
        app = create_app(settings(mcp_web_token="test-token"))
        async with serve(app) as url:
            async with httpx.AsyncClient() as client:
                response = await client.post(url, json={})
                assert response.status_code == 401
            params = {"url": "https://example.com/start"}
            config = settings(mcp_web_url=url, mcp_web_token="test-token")
            result = await mcp_web.call_web_tool(config, "web_fetch", params)
            (source,) = result["sources"]
            assert source["url"] == "https://example.com/final"
            assert source["excerpt"].startswith("Python")
            assert "private()" not in source["excerpt"]
            assert len(source["excerpt"]) == 12_000
            assert source["content_hash"] == sha256(source["excerpt"].encode()).hexdigest()
            with pytest.raises(ResearchFailure, match="WEB_SEARCH_DISABLED"):
                await mcp_web.call_web_tool(config, "web_search", {"query": "Python jobs"})

    asyncio.run(scenario())


def test_mcp_source_hash_must_match_persisted_excerpt():
    from mcp import types

    source = {
        "id": "web-1",
        "url": "https://example.com/page",
        "title": "Source",
        "excerpt": "Changed content",
        "fetched_at": "2026-12-11T08:00:00Z",
        "content_hash": "a" * 64,
    }
    result = types.CallToolResult(content=[], structuredContent={"sources": [source]})
    with pytest.raises(ResearchFailure, match="MCP_WEB_INVALID_RESPONSE"):
        mcp_web._web_result(result, maximum=1, fetch=True)


@pytest.mark.parametrize(
    ("behavior", "error"),
    [
        ("schema", "MCP_WEB_INVALID_RESPONSE"),
        ("not_json", "MCP_WEB_INVALID_RESPONSE"),
        ("oversize", "MCP_WEB_INVALID_RESPONSE"),
        ("timeout", "MCP_WEB_TIMEOUT"),
    ],
)
def test_mcp_rejects_bad_wire_responses(behavior, error):
    async def respond(request):
        message = await request.json()
        if message["method"] == "notifications/initialized":
            return JSONResponse({}, status_code=202)
        if message["method"] == "initialize":
            if behavior == "timeout":
                await asyncio.sleep(1.1)
            result = {
                "protocolVersion": message["params"]["protocolVersion"],
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "fixture", "version": "1"},
            }
        elif message["method"] == "tools/list":
            properties = {"query": {"type": "string"}, "limit": {"type": "integer"}}
            if behavior == "schema":
                properties["secret"] = {"type": "string"}
            result = {
                "tools": [
                    {
                        "name": "web_search",
                        "inputSchema": {
                            "type": "object",
                            "properties": properties,
                            "required": ["query"],
                        },
                    }
                ]
            }
        else:
            assert message["method"] == "tools/call" and behavior != "schema"
            if behavior == "oversize":
                chunks = iter([b"a" * (64 * 1024)] * 8)
                return StreamingResponse(chunks, media_type="application/json")
            result = {"content": [{"type": "text", "text": "not a JSON document"}]}
        return JSONResponse({"jsonrpc": "2.0", "id": message["id"], "result": result})

    async def scenario():
        app = Starlette(routes=[Route("/mcp", respond, methods=["POST"])])
        async with serve(app) as url:
            config = settings(mcp_web_url=url, mcp_web_timeout_seconds=1)
            with pytest.raises(ResearchFailure, match=error):
                await mcp_web.call_web_tool(config, "web_search", {"query": "Python jobs"})

    asyncio.run(scenario())
