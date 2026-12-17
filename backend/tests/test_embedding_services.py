from __future__ import annotations

import json

import httpx
import pytest
from app.core.config import Settings
from app.services.embeddings import (
    SILICONFLOW_BGE_M3_DIMENSION,
    SiliconFlowEmbeddingService,
    build_embedding_service,
)

pytestmark = pytest.mark.no_db


def test_embedding_settings_default_to_siliconflow_bge_m3() -> None:
    settings = Settings()

    assert settings.embedding_provider == "siliconflow"
    assert settings.embedding_model == "BAAI/bge-m3"
    assert settings.embedding_dimension == 1024


def test_build_embedding_service_returns_siliconflow_bge_m3_by_default() -> None:
    service = build_embedding_service(Settings(VLM_API_KEY="test-key"))

    assert isinstance(service, SiliconFlowEmbeddingService)
    assert service.model_name == "BAAI/bge-m3"
    assert service.dimension == 1024


def test_unsupported_embedding_provider_raises_clear_error() -> None:
    settings = Settings(EMBEDDING_PROVIDER="unknown-provider")

    with pytest.raises(ValueError, match="Unsupported EMBEDDING_PROVIDER"):
        build_embedding_service(settings)


@pytest.mark.parametrize("provider", ["deterministic", "fake", "sentence-transformers"])
def test_removed_embedding_providers_raise_clear_error(provider: str) -> None:
    settings = Settings(EMBEDDING_PROVIDER=provider)

    with pytest.raises(ValueError, match="Unsupported EMBEDDING_PROVIDER"):
        build_embedding_service(settings)


def _vec(val: float) -> list[float]:
    return [val] * SILICONFLOW_BGE_M3_DIMENSION


def test_embed_batch_chunks_and_orders_by_index() -> None:
    seen_inputs: list[object] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        inp = body["input"]
        seen_inputs.append(inp)
        items = [inp] if isinstance(inp, str) else inp
        # Return reverse order to verify index sorting
        data = [
            {"index": i, "embedding": _vec(float(len(items) - i))}
            for i in reversed(range(len(items)))
        ]
        return httpx.Response(200, json={"data": data})

    svc = SiliconFlowEmbeddingService(
        model_name="BAAI/bge-m3",
        api_key="test-key",
        base_url="https://api.siliconflow.cn/v1",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    out = svc.embed_batch(["a", "b", "c"], batch_size=2)
    assert seen_inputs == [["a", "b"], "c"]
    assert len(out) == 3
    assert out[0][0] == 2.0 and out[1][0] == 1.0 and out[2][0] == 1.0


def test_embed_retries_on_429_and_503_then_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr("app.services.embeddings.time.sleep", lambda s: sleeps.append(s))

    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(429, headers={"Retry-After": "12"})
        if attempts == 2:
            return httpx.Response(503)
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": _vec(0.5)}]})

    svc = SiliconFlowEmbeddingService(
        model_name="BAAI/bge-m3",
        api_key="test-key",
        base_url="https://api.siliconflow.cn/v1",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    vec = svc.embed("hello")
    assert vec[0] == 0.5
    assert sleeps == [12.0, 4.0]


def test_embed_fails_immediately_on_auth_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr("app.services.embeddings.time.sleep", lambda s: sleeps.append(s))

    for status in (401, 403):
        calls = 0

        def handler(request: httpx.Request, code: int = status) -> httpx.Response:
            nonlocal calls
            calls += 1
            return httpx.Response(code)

        svc = SiliconFlowEmbeddingService(
            model_name="BAAI/bge-m3",
            api_key="test-key",
            base_url="https://api.siliconflow.cn/v1",
            client=httpx.Client(transport=httpx.MockTransport(handler)),
        )
        with pytest.raises(httpx.HTTPStatusError):
            svc.embed("hello")
        assert calls == 1
        assert sleeps == []


def test_embed_batch_splits_on_413_and_truncates_oversize_single_item() -> None:
    seen: list[object] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        inp = body["input"]
        seen.append(inp)
        if isinstance(inp, list):
            return httpx.Response(413)
        if len(inp) > 1500:
            return httpx.Response(400)
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": _vec(0.25)}]})

    svc = SiliconFlowEmbeddingService(
        model_name="BAAI/bge-m3",
        api_key="test-key",
        base_url="https://api.siliconflow.cn/v1",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    res = svc.embed_batch(["short", "x" * 3000], batch_size=2)
    assert len(res) == 2
    assert res[0][0] == 0.25 and res[1][0] == 0.25
    assert seen == [["short", "x" * 3000], "short", "x" * 3000, "x" * 1500]
