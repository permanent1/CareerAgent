import asyncio
import logging
from collections.abc import AsyncIterator
from hashlib import sha256

import httpx
from mcp import ClientSession, types
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import McpError
from pydantic import ValidationError

from app.core.config import Settings
from app.domain.research import ResearchFailure
from app.integrations.web_research import (
    WEB_TOOL_ERRORS,
    WebResult,
    WebSearchArguments,
    validate_web_arguments,
)

MAX_MCP_RESPONSE_BYTES = 256 * 1024
_TOOL_PROPERTIES = {
    "web_search": {"query": "string", "limit": "integer"},
    "web_fetch": {"url": "string"},
}
_SCHEMA_KEYS = {"type", "properties", "required", "additionalProperties", "title", "description"}
_PROPERTY_KEYS = {
    "type",
    "title",
    "description",
    "minLength",
    "maxLength",
    "minimum",
    "maximum",
    "default",
    "format",
}

# The SDK logs full requests and malformed response bodies. Surface only the
# integration's fixed error codes in the worker.
logging.getLogger("mcp.client.streamable_http").addFilter(lambda _record: False)


def _invalid_response() -> ResearchFailure:
    return ResearchFailure("MCP_WEB_INVALID_RESPONSE")


class _BoundedStream(httpx.AsyncByteStream):
    def __init__(self, upstream: httpx.AsyncByteStream) -> None:
        self.upstream = upstream

    async def __aiter__(self) -> AsyncIterator[bytes]:
        size = 0
        async for chunk in self.upstream:
            size += len(chunk)
            if size > MAX_MCP_RESPONSE_BYTES:
                raise _invalid_response()
            yield chunk

    async def aclose(self) -> None:
        await self.upstream.aclose()


class _MCPTransport(httpx.AsyncHTTPTransport):
    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        response = await super().handle_async_request(request)
        if response.is_redirect:
            await response.aclose()
            raise ResearchFailure("MCP_WEB_UNAVAILABLE")
        declared = response.headers.get("content-length")
        if response.headers.get("content-encoding", "identity").lower() != "identity" or (
            declared is not None
            and (
                not declared.isascii()
                or not declared.isdecimal()
                or len(declared) > 9
                or int(declared) > MAX_MCP_RESPONSE_BYTES
            )
        ):
            await response.aclose()
            raise _invalid_response()
        assert isinstance(response.stream, httpx.AsyncByteStream)
        response.stream = _BoundedStream(response.stream)
        return response


def _check_tool_schema(name: str, tools: list[types.Tool]) -> None:
    matches = [tool.inputSchema for tool in tools if tool.name == name]
    if len(matches) != 1:
        raise _invalid_response()
    schema = matches[0]
    properties = schema.get("properties")
    expected = _TOOL_PROPERTIES[name]
    if (
        schema.get("type") != "object"
        or schema.keys() - _SCHEMA_KEYS
        or not isinstance(properties, dict)
        or properties.keys() != expected.keys()
    ):
        raise _invalid_response()
    required = schema.get("required")
    mandatory = next(iter(expected))
    if (
        not isinstance(required, list)
        or mandatory not in required
        or any(not isinstance(key, str) or key not in expected for key in required)
        or any(
            not isinstance(rule, dict)
            or rule.get("type") != expected[key]
            or rule.keys() - _PROPERTY_KEYS
            for key, rule in properties.items()
        )
    ):
        raise _invalid_response()


def _web_result(result: types.CallToolResult, *, maximum: int, fetch: bool) -> dict:
    text = result.content[0] if len(result.content) == 1 else None
    if result.isError:
        code = text.text if isinstance(text, types.TextContent) else None
        raise ResearchFailure(code if code in WEB_TOOL_ERRORS else "MCP_WEB_TOOL_ERROR")
    try:
        if result.structuredContent is not None:
            parsed = WebResult.model_validate(result.structuredContent)
        elif isinstance(text, types.TextContent):
            parsed = WebResult.model_validate_json(text.text)
        else:
            raise _invalid_response()
    except ValidationError:
        raise _invalid_response() from None
    if len(parsed.sources) > maximum or (fetch and len(parsed.sources) != 1):
        raise _invalid_response()
    if len({source.id for source in parsed.sources}) != len(parsed.sources):
        raise _invalid_response()
    if any(
        sha256(source.excerpt.encode()).hexdigest() != source.content_hash
        for source in parsed.sources
    ):
        raise _invalid_response()
    return parsed.model_dump(mode="json")


def _error_code(error: Exception) -> str:
    if isinstance(error, ExceptionGroup):
        codes = [_error_code(item) for item in error.exceptions]
        return next(
            (code for code in codes if code != "MCP_WEB_UNAVAILABLE"), "MCP_WEB_UNAVAILABLE"
        )
    if isinstance(error, ResearchFailure):
        return error.code
    if isinstance(error, (TimeoutError, httpx.TimeoutException)):
        return "MCP_WEB_TIMEOUT"
    if isinstance(error, (ValidationError, ValueError, RecursionError)):
        return "MCP_WEB_INVALID_RESPONSE"
    return "MCP_WEB_UNAVAILABLE"


async def call_web_tool(settings: Settings, name: str, arguments: dict) -> dict:
    """Run an allowlisted public-web tool over an operator-configured MCP session."""
    params = validate_web_arguments(name, arguments)
    url = settings.mcp_web_url
    if not url:
        raise ResearchFailure("MCP_WEB_DISABLED")
    time_limit = settings.mcp_web_timeout_seconds
    headers = {"Accept-Encoding": "identity"}
    if settings.mcp_web_token:
        headers["Authorization"] = f"Bearer {settings.mcp_web_token.get_secret_value()}"
    protocol_error = False

    async def stop_on_malformed_message(message: object) -> None:
        nonlocal protocol_error
        if isinstance(message, Exception):
            protocol_error = True
            raise _invalid_response()

    try:
        async with (
            asyncio.timeout(time_limit),
            httpx.AsyncClient(
                headers=headers,
                timeout=time_limit + 1,
                trust_env=False,
                transport=_MCPTransport(trust_env=False),
            ) as client,
            streamable_http_client(url, http_client=client) as (read, write, _),
            ClientSession(read, write, message_handler=stop_on_malformed_message) as session,
        ):
            await session.initialize()
            discovered = await session.list_tools()
            _check_tool_schema(name, discovered.tools)
            # Use the local result contract. The SDK's call_tool() also evaluates
            # the server's advertised output schema, which may contain remote references.
            result = await session.send_request(
                types.ClientRequest(
                    types.CallToolRequest(
                        params=types.CallToolRequestParams(
                            name=name, arguments=params.model_dump(mode="json")
                        )
                    )
                ),
                types.CallToolResult,
            )
            is_search = isinstance(params, WebSearchArguments)
            return _web_result(
                result, maximum=params.limit if is_search else 1, fetch=not is_search
            )
    except (
        ResearchFailure,
        TimeoutError,
        httpx.HTTPError,
        McpError,
        ValueError,
        ExceptionGroup,
    ) as exc:
        code = "MCP_WEB_INVALID_RESPONSE" if protocol_error else _error_code(exc)
        raise ResearchFailure(code) from None
