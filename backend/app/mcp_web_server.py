import hmac
import logging
from ipaddress import ip_address
from urllib.parse import urlsplit

import uvicorn
from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.datastructures import Headers
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.types import Receive, Scope, Send

from app.core.config import Settings
from app.domain.research import ResearchFailure
from app.integrations.web_research import (
    WEB_ARGUMENT_MODELS,
    WebResult,
    WebSearchArguments,
    fetch_web,
    search_web,
    validate_web_arguments,
)

TOOL_DESCRIPTIONS = {
    "web_search": "Search public webpages using company, role, or technology keywords.",
    "web_fetch": "Read text from a public HTTPS webpage.",
}


class _WebEndpoint:
    def __init__(self, manager: StreamableHTTPSessionManager, token: str) -> None:
        self.manager = manager
        self.authorization = f"Bearer {token}".encode() if token else b""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        provided = Headers(scope=scope).get("authorization", "").encode("latin-1")
        if self.authorization and not hmac.compare_digest(provided, self.authorization):
            response = PlainTextResponse(
                "Unauthorized", status_code=401, headers={"WWW-Authenticate": "Bearer"}
            )
            await response(scope, receive, send)
            return
        await self.manager.handle_request(scope, receive, send)


def _loopback(host: str) -> bool:
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return host.lower() == "localhost"


def create_app(settings: Settings) -> Starlette:
    host = settings.mcp_web_host
    token = settings.mcp_web_token.get_secret_value() if settings.mcp_web_token else ""
    if not token.strip() and not _loopback(host):
        raise ValueError("Set MCP_WEB_TOKEN when MCP_WEB_HOST is not a loopback address")
    if token and (not token.isascii() or any(char.isspace() for char in token)):
        raise ValueError("MCP_WEB_TOKEN must be an ASCII token without whitespace")

    # The SDK's debug message includes the complete tools/call arguments.
    logging.getLogger("mcp.server.lowlevel.server").addFilter(
        lambda record: record.msg != "Received message: %s"
    )
    server = Server("CareerAgent Web")

    @server.list_tools()
    async def list_tools() -> list[types.Tool]:
        return [
            types.Tool(
                name=name,
                description=TOOL_DESCRIPTIONS[name],
                inputSchema=model.model_json_schema(),
                outputSchema=WebResult.model_json_schema(),
            )
            for name, model in WEB_ARGUMENT_MODELS.items()
        ]

    @server.call_tool(validate_input=False)
    async def call_tool(name: str, arguments: dict) -> dict | types.CallToolResult:
        try:
            params = validate_web_arguments(name, arguments)
            if isinstance(params, WebSearchArguments):
                result = await search_web(settings, params.query, params.limit)
            else:
                result = await fetch_web(params.url)
            return result.model_dump(mode="json")
        except ResearchFailure as exc:
            return types.CallToolResult(
                isError=True, content=[types.TextContent(type="text", text=exc.code)]
            )

    allowed_hosts = {"localhost", "127.0.0.1", "[::1]", "mcp-web"}
    endpoint_host = urlsplit(settings.mcp_web_url or "").hostname
    for name in (host, endpoint_host):
        if name and name not in {"0.0.0.0", "::"}:
            allowed_hosts.add(f"[{name}]" if ":" in name else name)
    manager = StreamableHTTPSessionManager(
        app=server,
        json_response=True,
        stateless=True,
        security_settings=TransportSecuritySettings(
            allowed_hosts=sorted(allowed_hosts | {f"{name}:*" for name in allowed_hosts})
        ),
        max_request_body_size=16 * 1024,
    )
    return Starlette(
        routes=[Route("/mcp", endpoint=_WebEndpoint(manager, token))],
        lifespan=lambda _app: manager.run(),
    )


def main() -> None:
    settings = Settings()
    uvicorn.run(
        create_app(settings),
        host=settings.mcp_web_host,
        port=settings.mcp_web_port,
        access_log=False,
    )


if __name__ == "__main__":
    main()
