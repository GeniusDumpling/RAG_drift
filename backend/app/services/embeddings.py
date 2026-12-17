from __future__ import annotations

import threading
import time
from typing import Protocol

import httpx

from app.core.config import Settings

DEFAULT_SILICONFLOW_MODEL = "BAAI/bge-m3"
SILICONFLOW_BGE_M3_DIMENSION = 1024
MAX_SILICONFLOW_INPUT_CHARS = 6000
SILICONFLOW_MAX_BATCH_SIZE = 32
RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})

_REAL_HTTPX_CLIENT = httpx.Client
_CLIENT_LOCK = threading.RLock()
_SHARED_HTTP_CLIENTS: dict[float, httpx.Client] = {}
_SERVICE_CACHE: dict[tuple[str, str, str, bool], SiliconFlowEmbeddingService] = {}


def _shared_http_client(*, timeout: float = 60.0) -> httpx.Client:
    if httpx.Client is not _REAL_HTTPX_CLIENT:
        return httpx.Client(timeout=timeout)
    with _CLIENT_LOCK:
        client = _SHARED_HTTP_CLIENTS.get(timeout)
        if client is None or client.is_closed:
            client = httpx.Client(timeout=timeout)
            _SHARED_HTTP_CLIENTS[timeout] = client
        return client


def close_shared_embedding_clients() -> None:
    with _CLIENT_LOCK:
        clients = list(_SHARED_HTTP_CLIENTS.values())
        _SHARED_HTTP_CLIENTS.clear()
        _SERVICE_CACHE.clear()
    for client in clients:
        if not client.is_closed:
            client.close()


def _prepare_input(text: str, *, max_chars: int = MAX_SILICONFLOW_INPUT_CHARS) -> str:
    cleaned = text.strip()
    if not cleaned:
        return " "
    if len(cleaned) > max_chars:
        return cleaned[:max_chars]
    return cleaned


def _retry_after_seconds(response: httpx.Response, attempt: int) -> float:
    raw = response.headers.get("retry-after")
    if raw is not None:
        try:
            parsed = float(raw.strip())
        except ValueError:
            parsed = 0.0
        if parsed > 0:
            return max(1.0, min(120.0, parsed))
    return min(65.0, float(5.0 * (2**attempt)))


class EmbeddingService(Protocol):
    @property
    def model_name(self) -> str: ...

    @property
    def dimension(self) -> int: ...

    def embed(self, text: str) -> list[float]: ...


class SiliconFlowEmbeddingService:
    def __init__(
        self,
        *,
        model_name: str,
        api_key: str,
        base_url: str,
        client: httpx.Client | None = None,
        online: bool = False,
    ) -> None:
        if model_name.strip() != DEFAULT_SILICONFLOW_MODEL:
            raise ValueError(f"model_name must be {DEFAULT_SILICONFLOW_MODEL}")
        if not api_key.strip():
            raise ValueError("SiliconFlow embedding API key must not be blank")
        if not base_url.strip():
            raise ValueError("SiliconFlow embedding base URL must not be blank")
        self.model_name = model_name.strip()
        self._api_key = api_key.strip()
        self._base_url = base_url.rstrip("/")
        self._online = online
        self._max_attempts = 2 if online else 8
        self._max_rate_limit_retries = 1 if online else 7
        self._max_transient_retries = 1 if online else 4
        self._max_backoff_seconds = 1.0 if online else None
        self._client = client or _shared_http_client(timeout=8.0 if online else 60.0)

    @property
    def dimension(self) -> int:
        return SILICONFLOW_BGE_M3_DIMENSION

    def _sleep_backoff(self, seconds: float) -> None:
        if self._max_backoff_seconds is not None:
            seconds = min(seconds, self._max_backoff_seconds)
        time.sleep(seconds)

    def _request_embeddings(
        self, batch: list[str], *, max_chars: int = MAX_SILICONFLOW_INPUT_CHARS
    ) -> list[list[float]]:
        if not batch:
            return []
        prepared = [_prepare_input(text, max_chars=max_chars) for text in batch]
        payload_input: str | list[str] = prepared[0] if len(prepared) == 1 else prepared
        for attempt in range(self._max_attempts):
            try:
                response = self._client.post(
                    f"{self._base_url}/embeddings",
                    headers={"Authorization": f"Bearer {self._api_key}"},
                    json={"model": self.model_name, "input": payload_input},
                )
                response.raise_for_status()
            except httpx.HTTPStatusError as exc:
                status = exc.response.status_code
                if status in {401, 402, 403}:
                    raise
                if status in {400, 413}:
                    if len(batch) > 1:
                        mid = len(batch) // 2
                        return self._request_embeddings(
                            batch[:mid], max_chars=max_chars
                        ) + self._request_embeddings(batch[mid:], max_chars=max_chars)
                    if max_chars > 1500 and len(batch[0].strip()) > 1500:
                        return self._request_embeddings(batch, max_chars=1500)
                    raise
                if status == 429:
                    if attempt >= self._max_rate_limit_retries:
                        raise
                    self._sleep_backoff(_retry_after_seconds(exc.response, attempt))
                    continue
                if status in RETRYABLE_STATUS_CODES:
                    if attempt >= self._max_transient_retries:
                        raise
                    self._sleep_backoff(min(30.0, 2.0 * (attempt + 1)))
                    continue
                raise
            except httpx.TransportError:
                if attempt >= self._max_transient_retries:
                    raise
                self._sleep_backoff(min(30.0, 2.0 * (attempt + 1)))
                continue

            try:
                rows = response.json()["data"]
                if not isinstance(rows, list) or len(rows) != len(prepared):
                    raise KeyError("unexpected embedding data length")
                ordered = sorted(
                    enumerate(rows),
                    key=lambda pair: pair[1].get("index", pair[0]),
                )
                vectors = [pair[1]["embedding"] for pair in ordered]
            except (IndexError, KeyError, TypeError, ValueError) as exc:
                raise RuntimeError(
                    "SiliconFlow embedding response did not contain data[0].embedding"
                ) from exc
            result: list[list[float]] = []
            for vector in vectors:
                if not isinstance(vector, list) or len(vector) != self.dimension:
                    raise RuntimeError(
                        f"Invalid embedding dimension for {self.model_name}: "
                        f"expected {self.dimension}, "
                        f"got {len(vector) if isinstance(vector, list) else 'non-list'}"
                    )
                result.append([float(value) for value in vector])
            return result
        raise RuntimeError("SiliconFlow embedding request failed after retries")

    def embed_batch(
        self, texts: list[str], *, batch_size: int = SILICONFLOW_MAX_BATCH_SIZE
    ) -> list[list[float]]:
        if batch_size < 1:
            raise ValueError("batch_size must be >= 1")
        if not texts:
            return []
        vectors: list[list[float]] = []
        for start in range(0, len(texts), batch_size):
            vectors.extend(self._request_embeddings(texts[start : start + batch_size]))
        return vectors

    def embed(self, text: str) -> list[float]:
        return self._request_embeddings([text])[0]


def build_embedding_service(settings: Settings, *, online: bool = False) -> EmbeddingService:
    provider = settings.embedding_provider.strip().casefold().replace("_", "-")
    if provider != "siliconflow":
        raise ValueError(
            "Unsupported EMBEDDING_PROVIDER "
            f"{settings.embedding_provider!r}; expected siliconflow"
        )
    if settings.embedding_dimension != SILICONFLOW_BGE_M3_DIMENSION:
        raise ValueError(
            f"EMBEDDING_DIMENSION must be {SILICONFLOW_BGE_M3_DIMENSION} for "
            f"{DEFAULT_SILICONFLOW_MODEL}"
        )
    model_name = settings.embedding_model.strip() or DEFAULT_SILICONFLOW_MODEL
    if model_name != DEFAULT_SILICONFLOW_MODEL:
        raise ValueError(f"EMBEDDING_MODEL must be {DEFAULT_SILICONFLOW_MODEL} for siliconflow")
    api_key = settings.embedding_api_key or settings.vlm_api_key
    if api_key is None or not api_key.strip():
        raise ValueError(
            "EMBEDDING_API_KEY or VLM_API_KEY is required for siliconflow embeddings"
        )
    base_url = settings.embedding_base_url or settings.vlm_base_url
    key = (model_name, api_key.strip(), base_url.rstrip("/"), online)
    if httpx.Client is _REAL_HTTPX_CLIENT:
        shared_client = _shared_http_client(timeout=8.0 if online else 60.0)
        with _CLIENT_LOCK:
            cached = _SERVICE_CACHE.get(key)
            if cached is not None:
                return cached
            service = SiliconFlowEmbeddingService(
                model_name=model_name,
                api_key=api_key,
                base_url=base_url,
                client=shared_client,
                online=online,
            )
            _SERVICE_CACHE[key] = service
            return service
    return SiliconFlowEmbeddingService(
        model_name=model_name,
        api_key=api_key,
        base_url=base_url,
        online=online,
    )
