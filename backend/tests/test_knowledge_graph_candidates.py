import pytest
from app.services.knowledge_graph.candidates import (
    CachedEmbedder,
    compatible_types,
    generate_candidates,
)
from app.services.knowledge_graph.schema import Entity, Evidence, Publication

EV = Evidence(quote="x", locator={"chunk": 1}, review_id="r")


class FakeEmbedder:
    model_name = "fake-bge-m3"

    def __init__(self, table):
        self.table = table
        self.calls = 0
        self.dim = len(next(iter(table.values()))) if table else 3

    def embed_batch(self, texts):
        self.calls += 1
        default = [0.0] * (self.dim - 1) + [1.0]
        return [self.table.get(t, default) for t in texts]


def _pub(source_type, ext_id, title, entities, *, model=None):
    return Publication(
        source_type=source_type,
        external_id=ext_id,
        native_build_id="b1",
        source_fingerprint="fp",
        extractor_version="v",
        title=title,
        url="",
        metadata={"model": model} if model else {},
        entities=entities,
        facts=[],
    )


def test_type_compatibility_guards():
    assert compatible_types("product", "component") is True
    assert compatible_types("technology", "software") is True
    assert compatible_types("technology", "fault") is True
    assert compatible_types("technology", "protocol") is True
    assert compatible_types("organization", "product") is False
    assert compatible_types("product", "fault") is False
    assert compatible_types("component", "protocol") is False


def test_blocking_isolates_unrelated_models_and_competing_prefixes():
    doc_a = _pub(
        "document",
        "d_a",
        "DJI Air 2S Manual",
        [
            Entity(id="d_air", name="DJI Air 2S", entity_type="product", scope="v2:global"),
            Entity(
                id="d_air_bat",
                name="DJI Air 2S 电池",
                entity_type="component",
                scope="v2:product:DJI Air 2S",
            ),
        ],
        model="DJI Air 2S",
    )
    doc_b = _pub(
        "document",
        "d_b",
        "DJI Mini 3 Manual",
        [
            Entity(id="d_mini", name="DJI Mini 3", entity_type="product", scope="v2:global"),
            Entity(
                id="d_mini_bat",
                name="DJI Mini 3 电池",
                entity_type="component",
                scope="v2:product:DJI Mini 3",
            ),
        ],
        model="DJI Mini 3",
    )
    vid_a = _pub(
        "video",
        "v_a",
        "DJI Air 2S | Guide",
        [
            Entity(id="d_air", name="DJI Air 2S", entity_type="product", scope="v2:global"),
            Entity(id="v_bat", name="battery", entity_type="component", scope="v2:video:v_a"),
            Entity(
                id="v_mini_bat",
                name="DJI Mini 3 battery",
                entity_type="component",
                scope="v2:video:v_a",
            ),
            Entity(id="v_org", name="DJI", entity_type="organization", scope="v2:global"),
        ],
    )
    fake = FakeEmbedder(
        {
            "battery": [1.0, 0.0, 0.0],
            "DJI Mini 3 battery": [1.0, 0.0, 0.0],
            "电池": [0.99, 0.05, 0.0],
            "DJI Air 2S": [0.0, 1.0, 0.0],
            "DJI Mini 3": [0.0, 1.0, 0.0],
            "DJI": [0.0, 1.0, 0.0],
        }
    )
    embedder = CachedEmbedder(fake)
    cands, stats = generate_candidates(
        [doc_a, doc_b, vid_a], embedder=embedder, top_k=5, min_cosine=0.5
    )
    id_pairs = {(c.left_id, c.right_id) for c in cands}
    # Video A mentions DJI Air 2S (not Mini 3), so battery pairs ONLY with Air 2S 电池, not Mini 3 电池.
    assert ("v_bat", "d_air_bat") in id_pairs
    assert ("v_bat", "d_mini_bat") not in id_pairs
    # Explicit competing-model prefix "DJI Mini 3 battery" must not pair with Air 2S 电池.
    assert ("v_mini_bat", "d_air_bat") not in id_pairs
    # Organization "DJI" must not pair with product/component.
    assert all(c.left_id != "v_org" for c in cands)
    assert stats.reduction_ratio > 0


def test_lexical_opencc_acronym_and_disk_cache_replay(tmp_path):
    doc = _pub(
        "document",
        "d1",
        "Lito X1 Manual",
        [
            Entity(id="d_m", name="Lito X1", entity_type="product", scope="v2:global"),
            Entity(
                id="d_rc",
                name="Lito X1 remote controller",
                entity_type="component",
                scope="v2:product:Lito X1",
            ),
            Entity(
                id="d_gimbal",
                name="Lito X1 云台",
                entity_type="component",
                scope="v2:product:Lito X1",
            ),
        ],
        model="Lito X1",
    )
    vid = _pub(
        "video",
        "v1",
        "Lito X1 Review",
        [
            Entity(id="d_m", name="Lito X1", entity_type="product", scope="v2:global"),
            Entity(id="v_rc", name="RC", entity_type="component", scope="v2:video:v1"),
            Entity(id="v_gimbal", name="雲台", entity_type="component", scope="v2:video:v1"),
        ],
    )
    fake = FakeEmbedder({})
    emb = CachedEmbedder(fake, tmp_path)
    cands, stats = generate_candidates([doc, vid], embedder=emb, top_k=2, min_cosine=0.95)
    by_ids = {(c.left_id, c.right_id): c for c in cands}
    assert ("v_rc", "d_rc") in by_ids
    assert "lexical" in by_ids[("v_rc", "d_rc")].channels
    assert ("v_gimbal", "d_gimbal") in by_ids
    assert "lexical" in by_ids[("v_gimbal", "d_gimbal")].channels
    assert fake.calls == 1

    # Replay strictly offline from disk cache.
    replay = CachedEmbedder(None, tmp_path, model_name="fake-bge-m3", cache_only=True)
    cands2, stats2 = generate_candidates([doc, vid], embedder=replay, top_k=2, min_cosine=0.95)
    assert [(c.left_id, c.right_id) for c in cands2] == [(c.left_id, c.right_id) for c in cands]
    assert stats2.embed_api_calls == 0
    assert stats2.embed_cache_hits == stats2.embed_unique_texts

    # Missing text in cache_only mode raises clearly.
    with pytest.raises(ValueError, match="缺少"):
        replay.embed_texts(["never-cached-entity"])


def test_bilingual_uav_glossary_hyphen_codes_cosine_tiebreak_and_dedup():
    doc = _pub(
        "document",
        "d1",
        "Air 2S Manual",
        [
            Entity(id="d_m", name="Air 2S", entity_type="product", scope="v2:global"),
            Entity(id="d_gimbal", name="Air 2S 云台", entity_type="component", scope="v2:product:Air 2S"),
            Entity(id="d_props", name="Air 2S 螺旋桨", entity_type="component", scope="v2:product:Air 2S"),
            Entity(id="d_rcn3", name="DJI RC-N3 遥控器", entity_type="component", scope="v2:global"),
            Entity(id="d_bat_a", name="Air 2S 电池扣", entity_type="component", scope="v2:product:Air 2S"),
            Entity(id="d_bat_b", name="Air 2S 电池", entity_type="component", scope="v2:product:Air 2S"),
        ],
        model="Air 2S",
    )
    vid1 = _pub(
        "video",
        "v1",
        "Air 2S Review 1",
        [
            Entity(id="d_m", name="Air 2S", entity_type="product", scope="v2:global"),
            Entity(id="v_gimbal", name="gimbal", entity_type="component", scope="v2:video:v1"),
            Entity(id="v_props", name="props", entity_type="component", scope="v2:video:v1"),
            Entity(id="v_rcn3", name="RCN3", entity_type="component", scope="v2:global"),
            Entity(id="v_bat", name="battery", entity_type="component", scope="v2:video:v1"),
            Entity(id="v_bat2", name="battery buckle", entity_type="component", scope="v2:video:v1"),
        ],
    )
    # Second video mentions the same global canonical entity v_rcn3 -> must deduplicate to 1 canonical pair.
    vid2 = _pub(
        "video",
        "v2",
        "Air 2S Review 2",
        [
            Entity(id="d_m", name="Air 2S", entity_type="product", scope="v2:global"),
            Entity(id="v_rcn3", name="RCN3", entity_type="component", scope="v2:global"),
        ],
    )
    fake = FakeEmbedder(
        {
            "Air 2S": [0.0, 0.0, 0.0, 1.0],
            "gimbal": [1.0, 0.0, 0.0, 0.0],
            "云台": [0.38, 0.0, 0.0, 0.92],  # below min_cosine, rescued by bilingual concept
            "props": [0.0, 1.0, 0.0, 0.0],
            "螺旋桨": [0.0, 0.43, 0.0, 0.90],  # below min_cosine, rescued by bilingual concept
            "RCN3": [0.0, 0.0, 1.0, 0.0],
            "DJI RC-N3 遥控器": [0.0, 0.0, 0.6, 0.8],  # rescued by de-hyphenated token rcn3
            "battery": [0.5, 0.5, 0.0, 0.7],
            "battery buckle": [0.5, 0.0, 0.5, 0.7],
            "电池扣": [0.5, 0.0, 0.5, 0.7],  # exact cosine match with battery buckle
            "电池": [0.5, 0.5, 0.0, 0.7],  # exact cosine match with battery
        }
    )
    emb = CachedEmbedder(fake)
    cands, stats = generate_candidates(
        [doc, vid1, vid2], embedder=emb, top_k=2, min_cosine=0.999, lexical_top_k=1
    )
    by_ids = {(c.left_id, c.right_id): c for c in cands}
    assert ("v_gimbal", "d_gimbal") in by_ids
    assert ("v_props", "d_props") in by_ids
    assert ("v_rcn3", "d_rcn3") in by_ids
    # Cosine tie-break pairs battery<->电池 and battery buckle<->电池扣 cleanly when lexical_top_k=1.
    assert ("v_bat", "d_bat_b") in by_ids
    assert ("v_bat2", "d_bat_a") in by_ids
    assert ("v_bat", "d_bat_a") not in by_ids
    # Canonical pair ("v_rcn3", "d_rcn3") appears exactly once despite two video publications.
    assert sum(1 for c in cands if (c.left_id, c.right_id) == ("v_rcn3", "d_rcn3")) == 1
    assert stats.total_candidates == len(cands)


def test_local_fault_method_noise_gate_and_incremental_embed_flush(tmp_path):
    forum = _pub(
        "forum",
        "t1",
        "Topic 1",
        [
            Entity(id="f_fault", name="motor error 404", entity_type="fault", scope="forum-v2:topic:1"),
            Entity(id="f_method", name="restart esc", entity_type="method", scope="forum-v2:topic:1"),
            Entity(id="f_global_fault", name="compass interference", entity_type="fault", scope="v2:global"),
            Entity(id="f_sw", name="PX4", entity_type="software", scope="v2:global"),
        ],
    )
    vid = _pub(
        "video",
        "v1",
        "PX4 Guide",
        [
            Entity(id="v_sw", name="PX4 autopilot", entity_type="software", scope="v2:global"),
            Entity(id="v_region", name="Shenzhen", entity_type="region", scope="v2:global"),
            Entity(id="v_comp", name="motor", entity_type="component", scope="v2:video:v1"),
        ],
    )
    assert compatible_types("region", "component") is False
    assert compatible_types("document", "software") is False
    assert compatible_types("event", "fault") is False
    assert compatible_types("region", "region") is True

    fake = FakeEmbedder(
        {
            "PX4": [1.0, 0.0, 0.0],
            "PX4 autopilot": [0.95, 0.31, 0.0],
            "compass interference": [0.0, 1.0, 0.0],
        }
    )
    # batch_size=1 forces incremental flush per text!
    emb = CachedEmbedder(fake, tmp_path, batch_size=1)
    cands, stats = generate_candidates([forum, vid], embedder=emb, top_k=3, min_cosine=0.6)
    assert stats.skipped_local_noise_nodes == 2
    assert all(c.left_id not in {"f_fault", "f_method"} and c.right_id not in {"f_fault", "f_method"} for c in cands)
    assert any({c.left_id, c.right_id} == {"v_sw", "f_sw"} for c in cands)
    assert fake.calls >= 2
    # Disk cache file has all flushed lines ready for offline replay.
    cache_file = tmp_path / "fake-bge-m3.jsonl"
    assert len(cache_file.read_text(encoding="utf-8").splitlines()) == stats.embed_unique_texts


def test_chunked_retrieval_handles_100m_cartesian_pairs_fast():
    import time
    import numpy as np
    from app.services.knowledge_graph.candidates import EntityNode, _retrieve_vector_block

    n_l, n_r, dim = 4000, 4000, 32  # 16M pairs in unit test (tests multi-chunk tiles 8x2)
    rng = np.random.default_rng(42)
    mat_l = rng.standard_normal((n_l, dim)).astype(np.float32)
    mat_l /= np.linalg.norm(mat_l, axis=1, keepdims=True)
    mat_r = rng.standard_normal((n_r, dim)).astype(np.float32)
    mat_r /= np.linalg.norm(mat_r, axis=1, keepdims=True)
    # Plant an exact high-similarity match across chunk boundary (index 3500 <-> 3700).
    mat_r[3700] = mat_l[3500]

    left_reps = [
        EntityNode(
            ref=f"v/{i}", source_id="v", source_type="video", external_id="v",
            original_id=f"l{i}", canonical_id=f"l{i}", name=f"e{i}",
            normalized_name=f"e{i}", entity_type="component", scope="v2:global",
            scope_kind="global", model="", pub_models=frozenset(), pub_title_norm="",
        )
        for i in range(n_l)
    ]
    right_reps = [
        EntityNode(
            ref=f"f/{j}", source_id="f", source_type="forum", external_id="f",
            original_id=f"r{j}", canonical_id=f"r{j}", name=f"r{j}",
            normalized_name=f"r{j}", entity_type="component", scope="v2:global",
            scope_kind="global", model="", pub_models=frozenset(), pub_title_norm="",
        )
        for j in range(n_r)
    ]
    t0 = time.monotonic()
    hits = _retrieve_vector_block(
        list(range(n_l)), list(range(n_r)), left_reps, right_reps, mat_l, mat_r,
        top_k=5, min_cosine=0.80,
    )
    elapsed = time.monotonic() - t0
    assert (3500, 3700) in hits
    assert hits[(3500, 3700)] >= 0.999
    assert elapsed < 5.0
