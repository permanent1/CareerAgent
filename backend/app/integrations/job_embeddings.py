import json
from dataclasses import dataclass
from math import hypot, isfinite
from time import monotonic
from typing import Protocol

import httpx
from pydantic import SecretStr

from app.core.config import Settings
from app.domain.jobs import safe_display_url

REQUEST_TIMEOUT_SECONDS = 3.0
MAX_RESPONSE_BYTES = 1_048_576
MAX_FLOAT32 = 3.4028234663852886e38


class EmbeddingUnavailable(Exception):
    pass


class JobEmbedder(Protocol):
    @property
    def model(self) -> str: ...

    @property
    def dimension(self) -> int: ...

    def embed(self, content: str, /) -> list[float]: ...


def validated_embedding(raw: object, dimension: int) -> list[float]:
    if not isinstance(raw, list) or len(raw) != dimension:
        raise EmbeddingUnavailable("Unexpected job embedding dimension")
    values = []
    for component in raw:
        if (
            isinstance(component, bool)
            or not isinstance(component, int | float)
            or not -MAX_FLOAT32 <= component <= MAX_FLOAT32
        ):
            raise EmbeddingUnavailable("Invalid job embedding component")
        values.append(float(component))
    magnitude = hypot(*values)
    if not isfinite(magnitude) or magnitude == 0:
        raise EmbeddingUnavailable("Invalid job embedding magnitude")
    return [value / magnitude for value in values]


@dataclass(frozen=True, slots=True)
class OpenAIJobEmbedder:
    url: str
    model: str
    dimension: int
    api_key: SecretStr | None

    def embed(self, content: str, /) -> list[float]:
        headers = {"Accept": "application/json", "Accept-Encoding": "identity"}
        if self.api_key is not None:
            headers["Authorization"] = f"Bearer {self.api_key.get_secret_value()}"
        try:
            start = monotonic()
            with (
                httpx.Client(timeout=REQUEST_TIMEOUT_SECONDS, follow_redirects=False) as client,
                client.stream(
                    "POST", self.url, headers=headers, json={"model": self.model, "input": content}
                ) as response,
            ):
                response.raise_for_status()
                if response.headers.get("Content-Encoding", "identity").lower() != "identity":
                    raise EmbeddingUnavailable("Unexpected job embedding response encoding")
                payload = bytearray()
                for chunk in response.iter_bytes():
                    if (
                        len(payload) + len(chunk) > MAX_RESPONSE_BYTES
                        or monotonic() - start > REQUEST_TIMEOUT_SECONDS
                    ):
                        raise EmbeddingUnavailable("Job embedding response exceeded limits")
                    payload.extend(chunk)
            data = json.loads(payload)["data"]
            if not isinstance(data, list) or len(data) != 1 or data[0]["index"] != 0:
                raise EmbeddingUnavailable("Unexpected job embedding response")
            return validated_embedding(data[0]["embedding"], self.dimension)
        except (httpx.HTTPError, httpx.InvalidURL, KeyError, TypeError, ValueError, RecursionError):
            raise EmbeddingUnavailable("Job embedding request failed") from None


def embedding_provider(settings: Settings, *, search: bool = False) -> JobEmbedder | None:
    if search and not settings.job_embedding_search_enabled:
        return None
    url = safe_display_url(settings.job_embedding_url)
    model = settings.job_embedding_model
    if not url or not url.startswith("https://") or not model:
        return None
    return OpenAIJobEmbedder(
        url, model, settings.job_embedding_dimension, settings.job_embedding_api_key
    )
