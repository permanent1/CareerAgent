import asyncio
import json
import re
from collections.abc import Callable
from datetime import UTC, datetime
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.core.telemetry import tracer
from app.domain.research import ModelFailure, RunInterrupted
from app.services import model_budget
from app.services.research import Claim

MAX_RESPONSE_BYTES = 1_048_576


class ModelToolCall(BaseModel):
    id: str = Field(pattern=r"^[A-Za-z0-9_.:-]{1,128}$")
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,47}$")
    arguments: dict

    def wire(self) -> dict:
        return {
            "id": self.id,
            "type": "function",
            "function": {
                "name": self.name,
                "arguments": json.dumps(self.arguments, ensure_ascii=False),
            },
        }


class ToolTurn(BaseModel):
    calls: list[ModelToolCall] = Field(min_length=1, max_length=4)


def parse_tool_turn(message: dict) -> ToolTurn:
    raw = message["tool_calls"]
    if not isinstance(raw, list) or not 1 <= len(raw) <= 4:
        raise ValueError("Invalid number of tool calls")
    calls = []
    for item in raw:
        fn = item["function"]
        if item["type"] != "function" or len(fn["arguments"]) > 4096:
            raise ValueError("Invalid function call")
        calls.append(
            ModelToolCall(id=item["id"], name=fn["name"], arguments=json.loads(fn["arguments"]))
        )
    if len({call.id for call in calls}) != len(calls):
        raise ValueError("Duplicate tool call id")
    return ToolTurn(calls=calls)


def structured_body(
    settings: Settings, system: str, context: str, output: type[BaseModel], maximum: int
) -> bytes:
    schema = output.model_json_schema()
    deepseek = urlsplit(settings.llm_api_base_url or "").hostname == "api.deepseek.com"
    body = {
        "model": settings.llm_model_id,
        "messages": [
            {
                "role": "system",
                "content": system
                + "\nReturn JSON matching this schema:\n"
                + json.dumps(schema, ensure_ascii=False),
            },
            {"role": "user", "content": context},
        ],
        "max_tokens" if deepseek else "max_completion_tokens": maximum,
        "response_format": {"type": "json_object"}
        if deepseek
        else {
            "type": "json_schema",
            "json_schema": {
                "name": "careeragent_result",
                "schema": schema,
                "strict": False,
            },
        },
    }
    if deepseek:
        body["thinking"] = {"type": "disabled"}
    return json.dumps(body, ensure_ascii=False).encode()


class ModelGateway:
    def __init__(self, settings: Settings, factory: sessionmaker[Session], http: httpx.AsyncClient):
        self.settings = settings
        self.factory = factory
        self.http = http

    async def structured_output[T: BaseModel](
        self,
        claim: Claim,
        task_id: str,
        call_id: str,
        *,
        system: str,
        context: str,
        output: type[T],
        max_output_tokens: int = 512,
        timeout_seconds: float | None = None,
    ) -> T:
        body = structured_body(self.settings, system, context, output, max_output_tokens)
        return await self._complete(
            claim,
            task_id,
            call_id,
            body,
            lambda msg: output.model_validate_json(msg["content"], strict=True),
            max_output_tokens,
            timeout_seconds,
        )

    async def tool_turn(
        self,
        claim: Claim,
        task_id: str,
        call_id: str,
        *,
        messages: list[dict],
        tools: list[dict],
        max_output_tokens: int = 480,
    ) -> ToolTurn:
        deepseek = urlsplit(self.settings.llm_api_base_url or "").hostname == "api.deepseek.com"
        payload = {
            "model": self.settings.llm_model_id,
            "messages": messages,
            "tools": tools,
            "tool_choice": "required",
            "max_tokens" if deepseek else "max_completion_tokens": max_output_tokens,
        }
        if deepseek:
            payload["thinking"] = {"type": "disabled"}
        return await self._complete(
            claim,
            task_id,
            call_id,
            json.dumps(payload, ensure_ascii=False).encode(),
            parse_tool_turn,
            max_output_tokens,
            None,
        )

    async def _complete[T: BaseModel](
        self,
        claim: Claim,
        task_id: str,
        call_id: str,
        body: bytes,
        parse: Callable[[dict], T],
        max_output_tokens: int,
        timeout_seconds: float | None,
    ) -> T:
        settings = self.settings
        if not settings.llm_api_base_url or not settings.llm_model_id:
            raise ModelFailure("MODEL_NOT_CONFIGURED")
        if not all(re.fullmatch(r"[\w-]{1,40}", key, re.ASCII) for key in (task_id, call_id)):
            raise ValueError("Model task and call IDs must be fixed ASCII identifiers.")
        if not 1 <= max_output_tokens <= 8192:
            raise ValueError("Invalid model output token bound.")
        if timeout_seconds is not None and not 1 <= timeout_seconds <= 120:
            raise ValueError("Invalid model timeout bound.")

        prompt_limit = len(body) + 256
        code = "MODEL_RETRY_LIMIT"
        for attempt in range(1, settings.llm_max_attempts + 1):
            key = f"{claim.run_id}:{task_id}:{call_id}:{attempt}"

            def reserve(request_key: str) -> UUID | None:
                with self.factory() as db:
                    return model_budget.reserve(
                        db, settings, claim, task_id, request_key, prompt_limit, max_output_tokens
                    )

            identifier = await asyncio.to_thread(reserve, key)
            if identifier is None:
                continue
            with tracer.start_as_current_span(
                "research.model_call",
                attributes={
                    "careeragent.run_id": str(claim.run_id),
                    "careeragent.task_id": task_id,
                    "careeragent.model_attempt": attempt,
                },
                record_exception=False,
                set_status_on_exception=False,
            ):
                result, code = await self._attempt(claim, identifier, body, parse, timeout_seconds)
            if result is not None:
                return result
            if attempt < settings.llm_max_attempts:
                await asyncio.sleep(min(0.25 * attempt, 1))
        raise ModelFailure(code)

    async def _settle(
        self,
        identifier: UUID,
        status: str,
        tokens: tuple[int, int] | None = None,
        provider_id: str | None = None,
    ) -> None:
        def commit() -> bool:
            with self.factory() as db:
                return model_budget.settle(
                    db, self.settings, identifier, status, tokens, provider_id
                )

        if await asyncio.to_thread(commit):
            raise ModelFailure("MODEL_BUDGET_EXCEEDED")

    async def _attempt[T: BaseModel](
        self,
        claim: Claim,
        identifier: UUID,
        body: bytes,
        parse: Callable[[dict], T],
        timeout_seconds: float | None = None,
    ) -> tuple[T | None, str]:
        settings = self.settings
        deadline = (claim.deadline - datetime.now(UTC)).total_seconds()
        if deadline <= 0:
            await self._settle(identifier, "rejected", (0, 0))
            raise RunInterrupted()
        try:
            async with asyncio.timeout(
                min(deadline, timeout_seconds or settings.llm_timeout_seconds)
            ):
                status, provider_id, payload = await read_chat_response(
                    settings, self.http, body, timeout_seconds=timeout_seconds
                )
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
            await self._settle(identifier, "rejected", (0, 0))
            return None, "MODEL_UNAVAILABLE"
        except (TimeoutError, httpx.TimeoutException) as exc:
            await self._settle(identifier, "unknown")
            raise ModelFailure("MODEL_TIMEOUT") from exc
        except (httpx.HTTPError, ValueError) as exc:
            await self._settle(identifier, "unknown")
            raise ModelFailure("MODEL_RESPONSE_UNAVAILABLE") from exc

        if status == 429:
            await self._settle(identifier, "rejected", (0, 0), provider_id)
            return None, "MODEL_RATE_LIMITED"
        if not 200 <= status < 300:
            if status in (400, 401, 403, 404, 422):
                await self._settle(identifier, "rejected", (0, 0), provider_id)
            else:
                await self._settle(identifier, "unknown", provider_id=provider_id)
            raise ModelFailure("MODEL_PROVIDER_ERROR")

        try:
            data = json.loads(payload)
            usage = data["usage"]
            counts = (usage["prompt_tokens"], usage["completion_tokens"])
            if any(type(count) is not int or not 0 <= count <= 10_000_000 for count in counts):
                raise ValueError("Invalid provider token usage")
        except (ValueError, KeyError, TypeError) as exc:
            await self._settle(identifier, "unknown", provider_id=provider_id)
            raise ModelFailure("MODEL_USAGE_UNAVAILABLE") from exc
        try:
            message = data["choices"][0]["message"]
            if message.get("refusal"):
                await self._settle(identifier, "refused", counts, provider_id)
                raise ModelFailure("MODEL_REFUSED")
            result = parse(message)
        except (AttributeError, IndexError, KeyError, TypeError, ValueError):
            await self._settle(identifier, "invalid_output", counts, provider_id)
            return None, "MODEL_INVALID_OUTPUT"
        await self._settle(identifier, "completed", counts, provider_id)
        return result, ""


async def read_chat_response(
    settings: Settings,
    http: httpx.AsyncClient,
    body: bytes,
    *,
    timeout_seconds: float | None = None,
) -> tuple[int, str | None, bytes]:
    assert settings.llm_api_base_url is not None
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if settings.llm_api_key:
        headers["Authorization"] = f"Bearer {settings.llm_api_key.get_secret_value()}"
    url = settings.llm_api_base_url.rstrip("/") + "/chat/completions"
    async with http.stream(
        "POST",
        url,
        content=body,
        headers=headers,
        follow_redirects=False,
        timeout=timeout_seconds or settings.llm_timeout_seconds,
    ) as response:
        request_id = response.headers.get("x-request-id", "")
        provider_id = request_id if re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", request_id) else None
        if not response.is_success:
            return response.status_code, provider_id, b""
        payload = bytearray()
        async for chunk in response.aiter_bytes():
            if len(payload) + len(chunk) > MAX_RESPONSE_BYTES:
                raise ValueError("Provider response exceeds byte limit")
            payload.extend(chunk)
        return response.status_code, provider_id, bytes(payload)
