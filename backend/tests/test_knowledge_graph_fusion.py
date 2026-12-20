from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from app.services.knowledge_graph import queries
from app.services.knowledge_graph.candidates import CachedEmbedder
from app.services.knowledge_graph.fusion import (
    FUSION_PIPELINE_VERSION,
    FusionConfig,
    canonicalize_facts,
    format_fusion_report,
    fuse_store,
    run_fusion,
    source_builds_hash,
)
from app.services.knowledge_graph.schema import Entity, Evidence, Fact, Publication, encode
from app.services.knowledge_graph.storage import publish_alignment

pytestmark = pytest.mark.no_db

EV_V = Evidence(quote="video quote", locator={"type": "video", "chunk": 1}, review_id="rv1")
EV_D = Evidence(quote="doc quote", locator={"type": "document", "page": 2}, review_id="rd1")


class FakeEmbedder:
    model_name = "fake-bge-m3"

    def __init__(self, table):
        self.table = table

    def embed_batch(self, texts):
        return [self.table.get(t, [0.0, 0.0, 1.0]) for t in texts]


class FakeLLMClient:
    def __init__(self):
        self.calls = []
        self.usage = SimpleNamespace(snapshot=lambda: {"alignment": {"http_responses": len(self.calls)}})

    async def request(self, stage, prompt, payload):
        self.calls.append((stage, payload))
        if stage == "alignment":
            same = [
                row["id"]
                for row in payload["pairs"]
                if ("gimbal" in row["a"].lower() and "云台" in row["b"])
                or ("battery" in row["a"].lower() and "电池" in row["b"])
            ]
            return {"same": same, "uncertain": []}
        if stage == "alignment_verify":
            return {"same": [row["id"] for row in payload["pairs"]]}
        if stage == "alignment_cluster":
            return {"groups": [list(range(1, len(payload["members"]) + 1))]}
        raise AssertionError(stage)


def _sample_publications():
    doc = Publication(
        source_type="document",
        external_id="m_air2s",
        native_build_id="db1",
        source_fingerprint="dfp",
        extractor_version="v1",
        title="DJI Air 2S Manual",
        url="https://example.com/manual",
        metadata={"model": "DJI Air 2S"},
        entities=[
            Entity(id="d_air", name="DJI Air 2S", entity_type="product", scope="v2:global", mentions=[EV_D]),
            Entity(id="d_gimbal", name="DJI Air 2S 云台", entity_type="component", scope="v2:product:DJI Air 2S", mentions=[EV_D]),
            Entity(id="d_bat", name="DJI Air 2S 电池", entity_type="component", scope="v2:product:DJI Air 2S", mentions=[EV_D]),
        ],
        facts=[
            Fact(subject="d_air", predicate="has_component", object="d_gimbal", evidence=[EV_D]),
            Fact(subject="d_air", predicate="has_component", object="d_bat", evidence=[EV_D]),
        ],
    )
    vid = Publication(
        source_type="video",
        external_id="v_air2s",
        native_build_id="vb1",
        source_fingerprint="vfp",
        extractor_version="v1",
        title="DJI Air 2S | Beginner Guide",
        url="https://example.com/video",
        entities=[
            Entity(id="d_air", name="DJI Air 2S", entity_type="product", scope="v2:global", mentions=[EV_V]),
            Entity(id="v_air", name="DJI Air 2S", entity_type="product", scope="v2:video:v_air2s", mentions=[EV_V]),
            Entity(id="v_aircraft", name="aircraft", entity_type="product", scope="v2:video:v_air2s", mentions=[EV_V]),
            Entity(id="v_gimbal", name="gimbal", entity_type="component", scope="v2:video:v_air2s", mentions=[EV_V]),
            Entity(id="v_bat", name="battery", entity_type="component", scope="v2:video:v_air2s", mentions=[EV_V]),
        ],
        facts=[
            # Will corroborate doc's (d_air, has_component, d_gimbal) after entity alignment!
            Fact(subject="v_air", predicate="has_component", object="v_gimbal", evidence=[EV_V]),
            # Will become a self-loop if v_aircraft and v_air both align to d_air!
            Fact(subject="v_aircraft", predicate="same_as", object="v_air", evidence=[EV_V]),
        ],
    )
    return [doc, vid]


def test_canonicalize_facts_deduplicates_corroborates_and_suppresses_self_loops():
    pubs = _sample_publications()
    mapping = {
        "v_air": "d_air",
        "v_aircraft": "d_air",
        "v_gimbal": "d_gimbal",
        "v_bat": "d_bat",
    }
    summary = canonicalize_facts(pubs, mapping, name_by_id={"d_air": "DJI Air 2S", "d_gimbal": "DJI Air 2S 云台"})
    assert summary.raw_facts == 4
    assert summary.self_loop_suppressed == 1
    assert summary.deduplicated_facts == 1
    assert summary.canonical_facts == 2
    assert summary.cross_source_corroborated == 1
    assert summary.corroborated_samples[0]["subject"] == "DJI Air 2S"
    assert summary.corroborated_samples[0]["object"] == "DJI Air 2S 云台"
    assert summary.corroborated_samples[0]["source_types"] == ["document", "video"]


async def test_run_fusion_composes_v1_and_semantic_clusters_and_facts(tmp_path):
    pubs = _sample_publications()
    embedder = CachedEmbedder(
        FakeEmbedder(
            {
                "DJI Air 2S": [1.0, 0.0, 0.0],
                "aircraft": [0.9, 0.1, 0.0],
                "gimbal": [0.0, 1.0, 0.0],
                "云台": [0.0, 0.98, 0.05],
                "battery": [0.0, 0.0, 1.0],
                "电池": [0.0, 0.05, 0.99],
            }
        ),
        tmp_path / "embed-cache",
    )
    client = FakeLLMClient()
    settings = SimpleNamespace(embedding_model="fake-bge-m3")
    result = await run_fusion(
        pubs,
        settings=settings,
        config=FusionConfig(cache_dir=tmp_path, dry_run=True),
        embedder=embedder,
        client=client,
    )
    assert result.status == "dry_run"
    assert result.source_count == 2
    assert result.v1_mapped_count >= 1
    # Both V1 (v_air -> d_air) and semantic (v_gimbal -> d_gimbal, v_bat -> d_bat) are composed!
    assert result.raw_to_canonical["v_air"] == "d_air"
    assert result.raw_to_canonical["v_gimbal"] == "d_gimbal"
    assert result.raw_to_canonical["v_bat"] == "d_bat"
    assert result.cluster_count >= 3
    assert result.fact_summary is not None
    assert result.fact_summary.cross_source_corroborated >= 1
    md = format_fusion_report(result, label="Test")
    assert "跨源互证事实" in md
    assert "DJI Air 2S 云台" in md


async def test_fuse_store_smart_skips_when_already_current_and_publishes_atomically(tmp_path):
    pubs = _sample_publications()
    builds_hash = source_builds_hash(pubs)

    class FakeStore:
        def __init__(self, active_run):
            self.active_run = active_run
            self.tx_calls = 0

        def read(self, query, **params):
            if "KGBuild" in query:
                return [{"payload_json": p.model_dump_json()} for p in pubs]
            if "KGAlignmentRun" in query:
                return [self.active_run] if self.active_run else []
            return []

        @contextmanager
        def transaction(self):
            self.tx_calls += 1
            tx = MagicMock()

            def _run(cypher, **kwargs):
                res = MagicMock()
                if "KG_ALIGNED_TO" in cypher and "RETURN count(rel)" in cypher:
                    res.single.return_value = {"n": len(kwargs["rows"])}
                return res

            tx.run.side_effect = _run
            yield tx

    settings = SimpleNamespace(embedding_model="fake-bge-m3")
    # 1) Smart skip when active run matches source_builds_hash & pipeline_version
    store_skip = FakeStore(
        {
            "id": "existing_run",
            "pipeline_version": FUSION_PIPELINE_VERSION,
            "source_builds_hash": builds_hash,
            "source_count": 2,
            "entity_count": 7,
            "cluster_count": 3,
            "aligned_entity_count": 6,
        }
    )
    res_skip = await fuse_store(
        store_skip,
        settings=settings,
        config=FusionConfig(cache_dir=tmp_path),
    )
    assert res_skip.status == "already_current"
    assert store_skip.tx_calls == 0

    # 2) Dry run never opens a write transaction even without an active run
    embedder = CachedEmbedder(
        FakeEmbedder({"gimbal": [0.0, 1.0, 0.0], "云台": [0.0, 0.99, 0.0]}),
        tmp_path / "embed-cache",
    )
    store_dry = FakeStore(None)
    res_dry = await fuse_store(
        store_dry,
        settings=settings,
        config=FusionConfig(cache_dir=tmp_path, dry_run=True),
        embedder=embedder,
        client=FakeLLMClient(),
    )
    assert res_dry.status == "dry_run"
    assert store_dry.tx_calls == 0

    # 3) Live publish atomically writes inside 1 transaction
    store_live = FakeStore(None)
    res_live = await fuse_store(
        store_live,
        settings=settings,
        config=FusionConfig(cache_dir=tmp_path, dry_run=False),
        embedder=embedder,
        client=FakeLLMClient(),
    )
    assert res_live.status == "published"
    assert store_live.tx_calls == 1


def test_publish_alignment_raises_when_entity_node_missing():
    tx = MagicMock()

    def _run(cypher, **kwargs):
        res = MagicMock()
        if "RETURN count(rel)" in cypher:
            res.single.return_value = {"n": 0}
        return res

    tx.run.side_effect = _run
    with pytest.raises(ValueError, match="实体缺失"):
        publish_alignment(
            tx,
            dict(
                id="r1",
                created_at="2026-12-18T00:00:00Z",
                pipeline_version="v3",
                source_builds_hash="h",
                source_count=1,
                entity_count=2,
                cluster_count=1,
                aligned_entity_count=2,
                stats={},
            ),
            canonical_rows=[
                dict(
                    id="c1",
                    name="DJI Air 2S 云台",
                    normalized_name="dji air 2s 云台",
                    entity_type="component",
                    scope="v2:product:DJI Air 2S",
                    aliases_json=encode(["gimbal"]),
                    aliases_search="dji air 2s 云台 gimbal",
                    member_count=2,
                    source_types_json=encode(["document", "video"]),
                )
            ],
            link_rows=[dict(entity_id="missing_id", canonical_id="c1", method="semantic")],
        )


def test_queries_alignment_status_canonical_entities_and_enriched_retrieve():
    class MockReadStore:
        def read(self, cypher, **params):
            if "KGAlignmentRun" in cypher:
                return [
                    {
                        "r": {
                            "id": "run1",
                            "active": True,
                            "pipeline_version": FUSION_PIPELINE_VERSION,
                            "source_count": 2,
                            "cluster_count": 1,
                            "stats_json": encode({"facts": {"raw_facts": 4}}),
                        }
                    }
                ]
            if "MATCH (c:KGCanonicalEntity)" in cypher:
                return [
                    {
                        "c": {
                            "id": "d_gimbal",
                            "name": "DJI Air 2S 云台",
                            "normalized_name": "dji air 2s 云台",
                            "entity_type": "component",
                            "scope": "v2:product:DJI Air 2S",
                            "aliases_json": encode(["gimbal"]),
                            "source_types_json": encode(["document", "video"]),
                            "member_count": 2,
                            "run_id": "run1",
                        },
                        "member_ids": ["v_gimbal", "d_gimbal"],
                    }
                ]
            # retrieve query
            assert params["use_alignment"] is True
            return [
                {
                    "f": {
                        "id": "f1",
                        "data_json": encode(
                            dict(subject="v_air", predicate="has_component", object="v_gimbal", kind="relation", assertion="asserted")
                        ),
                    },
                    "s": {"id": "v_air", "name": "DJI Air 2S", "entity_type": "product", "scope": "v2:video:v1"},
                    "o": {"id": "v_gimbal", "name": "gimbal", "entity_type": "component", "scope": "v2:video:v1"},
                    "cs": None,
                    "co": {
                        "id": "d_gimbal",
                        "name": "DJI Air 2S 云台",
                        "entity_type": "component",
                        "scope": "v2:product:DJI Air 2S",
                        "aliases_json": encode(["gimbal", "3-axis gimbal"]),
                    },
                    "src": {
                        "id": "video:v1",
                        "source_type": "video",
                        "external_id": "v1",
                        "title": "Video",
                        "url": "https://example.com",
                        "metadata_json": "{}",
                    },
                    "native_build_id": "vb1",
                    "evidence": [{"id": "ev1", "data_json": encode(EV_V.model_dump())}],
                }
            ]

    store = MockReadStore()
    status = queries.alignment_status(store)
    assert status["active"] is True
    assert status["stats"]["facts"]["raw_facts"] == 4

    ents = queries.canonical_entities(store, q="gimbal")
    assert len(ents["items"]) == 1
    assert ents["items"][0]["aliases"] == ["gimbal"]

    ret = queries.retrieve(store, query="云台")
    assert len(ret["items"]) == 1
    assert ret["items"][0]["subject_entity"]["name"] == "DJI Air 2S"
    assert "canonical_id" not in ret["items"][0]["subject_entity"]
    obj = ret["items"][0]["object_entity"]
    assert obj["id"] == "v_gimbal"
    assert obj["canonical_id"] == "d_gimbal"
    assert obj["canonical_name"] == "DJI Air 2S 云台"
    assert "3-axis gimbal" in obj["aliases"]


def test_load_online_context_sources_reads_manual_sections_from_artifacts(tmp_path):
    import json
    from app.services.knowledge_graph.fusion import load_online_context_sources

    run_dir = tmp_path / "dji-manuals-full" / "source"
    run_dir.mkdir(parents=True)
    (run_dir / "source.json").write_text(
        json.dumps(
            {
                "manuals": [
                    {
                        "id": "m_air2s",
                        "pages": {
                            "p2": {"number": 2, "section_path": "飞行器 / 智能飞行电池"},
                        },
                    }
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    pubs = _sample_publications()
    settings = SimpleNamespace(
        sync_database_url=None,
        document_graph_artifacts_dir=tmp_path,
    )
    chunks, sections = load_online_context_sources(pubs, settings)
    assert chunks == {}
    assert sections == {("m_air2s", 2): "飞行器 / 智能飞行电池"}
