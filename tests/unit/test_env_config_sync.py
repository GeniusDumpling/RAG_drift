"""Verify unified .env / .env.example synchronization and conf.yaml LLM/VLM cleanup."""

import importlib
from pathlib import Path

import yaml
from app.core.config import Settings
from app.core.llm_config import LLMSettings
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]


def test_conf_yaml_has_no_llm_or_vlm_and_supplier_uses_defaults(monkeypatch):
    for rel in (
        "tools/supplier-information/conf.yaml",
        "tools/video-crawler/scripts/conf.yaml",
        "tools/web-crawler/conf.yaml",
    ):
        data = yaml.safe_load((ROOT / rel).read_text(encoding="utf-8")) or {}
        assert "llm" not in data, f"{rel} should not define llm config"
        assert "vlm" not in data, f"{rel} should not define vlm config"

    monkeypatch.syspath_prepend(str(ROOT / "tools/supplier-information"))
    supplier_config = importlib.import_module("supplier_config")
    llm_cfg_mod = importlib.import_module("llm_config")

    supplier_config.configure()
    conf = supplier_config.load_config()
    assert "llm" not in conf

    monkeypatch.setenv("BASE_URL", "https://example.invalid/v1")
    monkeypatch.setenv("LLM_API_KEY", "test-secret")
    monkeypatch.setenv("LLM_MODEL", "test-model")
    resolved = llm_cfg_mod.get_llm_config()
    assert resolved["api_base"] == "https://example.invalid/v1"
    assert resolved["api_key"] == "test-secret"
    assert resolved["model"] == "test-model"
    assert resolved["timeout"] == 240
    assert resolved["chunk_size"] == 10
    assert resolved["max_chunk_chars"] == 22000


def test_env_example_is_unified_clean_and_secret_free():
    example_path = ROOT / ".env.example"
    raw_keys = [
        line.split("=", 1)[0].strip()
        for line in example_path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#") and "=" in line
    ]
    assert len(raw_keys) == len(set(raw_keys)), "Duplicate keys in .env.example"

    parsed = dotenv_values(example_path, interpolate=False)
    assert list(parsed.keys()) == raw_keys

    for dead_or_internal in (
        "VIDEO_GRAPH_BACKEND",
        "BRAVE_SEARCH_API_KEY",
        "ALLOW_NONLOCAL_DEMO_SEED",
        "TEST_DATABASE_URL",
    ):
        assert dead_or_internal not in parsed

    for key in (
        "BASE_URL",
        "LLM_API_KEY",
        "LLM_MODEL",
        "VLM_BASE_URL",
        "VLM_API_KEY",
        "VLM_MODEL",
        "DOCUMENT_GRAPH_VLM_MODEL",
        "EMBEDDING_BASE_URL",
        "EMBEDDING_API_KEY",
        "VIDEO_GRAPH_NEXT_NEO4J_URI",
        "VIDEO_GRAPH_NEXT_NEO4J_PASSWORD",
        "DOCUMENT_GRAPH_NEO4J_URI",
        "DOCUMENT_GRAPH_NEO4J_PASSWORD",
    ):
        assert key in parsed

    for split_file in (
        ".env.document-graph",
        ".env.forum-graph",
        ".env.unified-graph",
        ".env.video-graph-next",
    ):
        assert not (ROOT / split_file).exists(), f"{split_file} should be removed"

    for key, val in parsed.items():
        if key.endswith("_PASSWORD") or key.endswith("_API_KEY"):
            assert val == "", f"{key} in .env.example must be blank"


def test_shared_dotenv_resolution(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "\n".join(
            [
                "BASE_URL=https://llm-file.example/v1",
                "LLM_API_KEY=file-llm-key",
                "LLM_MODEL=file-llm-model",
                "VLM_BASE_URL=https://vlm-file.example/v1",
                "VLM_API_KEY=file-vlm-key",
                "VLM_MODEL=file-vlm-model",
                "DOCUMENT_GRAPH_VLM_MODEL=file-doc-vlm",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    for key in (
        "BASE_URL",
        "LLM_API_KEY",
        "LLM_MODEL",
        "VLM_BASE_URL",
        "VLM_API_KEY",
        "VLM_MODEL",
        "DOCUMENT_GRAPH_VLM_MODEL",
    ):
        monkeypatch.delenv(key, raising=False)

    llm_cfg = LLMSettings(_env_file=env_file)
    app_cfg = Settings(_env_file=env_file)
    assert (llm_cfg.base_url, llm_cfg.llm_api_key, llm_cfg.llm_model) == (
        "https://llm-file.example/v1",
        "file-llm-key",
        "file-llm-model",
    )
    assert (
        app_cfg.vlm_base_url,
        app_cfg.vlm_api_key,
        app_cfg.vlm_model,
        app_cfg.document_graph_vlm_model,
    ) == (
        "https://vlm-file.example/v1",
        "file-vlm-key",
        "file-vlm-model",
        "file-doc-vlm",
    )

    monkeypatch.setenv("LLM_MODEL", "override-llm-model")
    monkeypatch.setenv("DOCUMENT_GRAPH_VLM_MODEL", "override-doc-vlm")
    overridden = Settings(_env_file=env_file)
    assert overridden.llm_model == "override-llm-model"
    assert overridden.document_graph_vlm_model == "override-doc-vlm"
