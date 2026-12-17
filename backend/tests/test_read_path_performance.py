"""Regression tests for Track 1 read-path performance and connection-pooling refactors."""

from __future__ import annotations

import hashlib
import json
import uuid
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

pytestmark = pytest.mark.no_db


def test_neo4j_driver_and_sync_engine_are_pooled(monkeypatch):
    from app.services import graph_storage

    graph_storage.close_shared_graph_resources()
    created_drivers = []

    def fake_driver(*args, **kwargs):
        d = Mock(name=f"driver-{len(created_drivers)}")
        created_drivers.append((args, kwargs, d))
        return d

    # Simulate production identity match so pooling activates
    monkeypatch.setattr(graph_storage.GraphDatabase, "driver", fake_driver)
    monkeypatch.setattr(graph_storage, "_REAL_DRIVER_FACTORY", fake_driver)

    cfg = SimpleNamespace(
        neo4j_uri="bolt://pooled:7687",
        neo4j_user="neo4j",
        neo4j_password="secret",
        neo4j_database="neo4j",
    )
    with graph_storage.Neo4jStore(cfg) as s1:
        with graph_storage.Neo4jStore(cfg) as s2:
            assert s1.driver is s2.driver
    assert len(created_drivers) == 1
    # Pooled close() must not tear down the shared driver
    created_drivers[0][2].close.assert_not_called()

    graph_storage.close_shared_graph_resources()
    created_drivers[0][2].close.assert_called_once()


def test_knowledge_graph_schema_caches_hashes_and_clears_on_model_copy(monkeypatch):
    from app.services.knowledge_graph import schema

    calls = 0
    real_digest = schema.digest

    def counted_digest(value):
        nonlocal calls
        calls += 1
        return real_digest(value)

    monkeypatch.setattr(schema, "digest", counted_digest)
    ev = schema.Evidence(quote="q", locator={"page": 1}, review_id="r1")
    fact = schema.Fact(subject="a", object="b", predicate="uses", evidence=[ev])
    pub = schema.Publication(
        source_type="video",
        external_id="1",
        native_build_id="nb1",
        source_fingerprint="fp1",
        extractor_version="v1",
        title="t",
        url="u",
        entities=[
            schema.Entity(id="a", name="Drone", entity_type="product", scope="global"),
            schema.Entity(id="b", name="GPS", entity_type="technology", scope="global"),
        ],
        facts=[fact],
    )

    first_build = pub.build_id
    first_calls = calls
    assert first_calls == 2  # payload_hash + build_id
    # Repeated accesses must hit cached_property
    for _ in range(10):
        assert pub.build_id == first_build
        assert pub.payload_hash
    assert calls == first_calls

    # model_copy must clear cached hashes and preserve Entity.id
    copied = pub.model_copy(update={"native_build_id": "nb2"})
    assert copied.build_id != first_build
    copied_fact = fact.model_copy(update={"assertion": "negated"})
    assert copied_fact.id != fact.id
    copied_ent = pub.entities[0].model_copy(update={"name": "Drone 2"})
    assert copied_ent.id == "a"


def test_knowledge_graph_retrieve_skips_readback_verify_by_default(monkeypatch):
    from app.services.knowledge_graph import queries

    def forbidden_verify(*_args, **_kwargs):
        raise AssertionError("online retrieve() must not invoke full verify() by default")

    monkeypatch.setattr(queries, "verify", forbidden_verify)
    store = Mock()
    store.read.return_value = []
    result = queries.retrieve(store, "GPS")
    assert result == {"items": [], "limit": 20, "offset": 0}
    # Only the single main Cypher query runs (no pre/post sources() scans)
    assert store.read.call_count == 1


def test_forum_graph_retrieve_skips_verify_by_default(monkeypatch):
    from app.services.forum_graph import queries as forum_queries
    from app.services.knowledge_graph import queries as kg_queries

    def forbidden(*_args, **_kwargs):
        raise AssertionError("online forum retrieve() must not invoke verify() by default")

    monkeypatch.setattr(forum_queries, "verify", forbidden)
    monkeypatch.setattr(kg_queries, "verify", forbidden)
    store = Mock()
    store.read.return_value = []
    result = forum_queries.retrieve(store, None, "GPS")
    assert result == {"items": [], "limit": 20, "offset": 0}
    assert store.read.call_count == 1


def test_document_graph_asset_and_retrieve_skip_disk_sha256_and_pymupdf(tmp_path, monkeypatch):
    from app.services.document_graph import queries, source
    from app.services.video_graph.identity import stable_hash

    root = tmp_path / "bundle"
    img = source.add_asset(root, b"fake png bytes", ".png", "image/png")
    pdf = source.add_asset(root, b"fake pdf bytes", ".pdf", "application/pdf")
    sid = "a" * 64
    manual = {
        "id": sid,
        "sha256": sid,
        "model": "Test Drone",
        "title": "Test Manual",
        "manual_version": "1",
        "source_url": "https://example.invalid/m.pdf",
        "pdf_asset_id": pdf["id"],
        "pages": {
            "1": {
                "id": f"{sid[:16]}:p1",
                "number": 1,
                "asset_id": img["id"],
                "lines": [],
                "regions": [
                    {"id": f"{sid[:16]}:p1:r0", "bbox": [0, 0, 10, 10], "asset_id": img["id"]}
                ],
            }
        },
    }
    bundle = {
        "manuals": [manual],
        "cases": [{"id": "C1", "group_id": "C1", "source_id": sid, "kind": "parts", "pages": [1]}],
        "assets": {img["id"]: img, pdf["id"]: pdf},
    }
    bundle["source_hash"] = stable_hash(bundle)
    source.save_json(root / "source.json", bundle)

    output = {
        "cases": {
            "C1": {
                "entities": [{"key": "e0", "id": "ent-0", "canonical_name": "Test Drone"}],
                "facts": [],
                "review": {"result_hash": "rh"},
            }
        }
    }

    class FakeStore:
        artifacts_root = tmp_path

        def status(self, source_id):
            if source_id != sid:
                return None
            return {
                "s": {"id": sid, "withdrawn": False, "active_build_id": "b1"},
                "b": {
                    "id": "b1",
                    "source_hash": bundle["source_hash"],
                    "bundle_key": "bundle",
                    "status": "success",
                    "policy": "p1",
                    "output_json": json.dumps(output),
                },
            }

    def forbid_sha256(_data):
        raise AssertionError("online asset/retrieve must not SHA-256 hash disk assets")

    def forbid_validate(*_args, **_kwargs):
        raise AssertionError("online asset/retrieve must not run PyMuPDF validate_result")

    def forbid_verify(*_args, **_kwargs):
        raise AssertionError("online retrieve must not run full verify() by default")

    monkeypatch.setattr(source, "sha256", forbid_sha256)
    monkeypatch.setattr(queries, "validate_result", forbid_validate)
    monkeypatch.setattr(queries, "verify", forbid_verify)

    path, record = queries.asset(FakeStore(), sid, img["id"])
    assert path.is_file()
    assert record["id"] == img["id"]

    res = queries.retrieve(FakeStore(), "Test", source_id=sid)
    assert res == {"items": [], "limit": 10}


def test_ifixit_asset_file_serves_without_hashing_bytes(tmp_path, monkeypatch):
    from app.services import ifixit_media

    monkeypatch.setenv("IFIXIT_MEDIA_DIR", str(tmp_path))
    raw = b"not-even-matching-sha-when-served"
    sha = hashlib.sha256(b"original-ingest-time-bytes").hexdigest()
    (tmp_path / "blobs").mkdir()
    blob = tmp_path / "blobs" / f"{sha}.jpg"
    blob.write_bytes(raw)

    result = ifixit_media.asset_file(sha)
    assert result == (blob.resolve(), "image/jpeg")


def test_literature_artifacts_for_run_defers_large_columns():
    from app.models.literature import LiteratureArtifact
    from app.repositories.literature import LiteratureRepository
    from sqlalchemy.dialects import postgresql

    captured = {}

    class FakeSession:
        async def scalars(self, stmt):
            captured["sql"] = str(stmt.compile(dialect=postgresql.dialect()))
            return []

    import asyncio

    repo = LiteratureRepository(FakeSession())  # type: ignore[arg-type]
    assert asyncio.run(repo.artifacts_for_run(uuid.uuid4())) == []
    sql = captured["sql"]
    assert "binary_data" not in sql
    assert "text_data" not in sql
    assert "json_data" not in sql
    assert LiteratureArtifact.__tablename__ in sql


def test_video_graph_retrieve_context_batches_in_three_queries():
    from app.schemas.video_graph import GraphRetrieveRequest
    from app.services.video_graph.queries import GraphQueries

    e1 = {"id": str(uuid.uuid4()), "name": "PX4", "canonical_name": "PX4", "entity_type": "system"}
    e2 = {
        "id": str(uuid.uuid4()),
        "name": "GPS",
        "canonical_name": "GPS",
        "entity_type": "component",
    }
    rel_id = str(uuid.uuid4())
    content_id = str(uuid.uuid4())
    chunk_id = str(uuid.uuid4())

    calls = []

    class FakeStore:
        def read(self, cypher, **params):
            calls.append(cypher)
            if "MATCH (a:VGAlias)" in cypher:
                return [{"alias": "px4", "entity": e1}, {"alias": "gps", "entity": e2}]
            if "WHERE (s.id IN $frontier OR o.id IN $frontier)" in cypher:
                return [
                    {
                        "r": {"id": rel_id, "predicate": "uses", "qualifiers_json": "{}"},
                        "s": e1,
                        "o": e2,
                        "count": 1,
                        "asserted": 1,
                        "uncertain": 0,
                        "negated": 0,
                    }
                ]
            if "WHERE r.id IN $ids" in cypher:
                return [
                    {
                        "ev": {
                            "id": str(uuid.uuid4()),
                            "chunk_id": chunk_id,
                            "quote": "PX4 uses GPS",
                            "assertion": "asserted",
                            "confidence": 0.9,
                            "timestamp_start": 0,
                            "timestamp_end": 5,
                            "evidence_type": "transcript_segment",
                        },
                        "b": {"extractor_version": "v2"},
                        "v": {"id": content_id, "title": "PX4 Video", "url": "https://youtu.be/x"},
                        "r": {"id": rel_id},
                    }
                ]
            return []

    resp = GraphQueries(FakeStore()).retrieve_context(None, GraphRetrieveRequest(query="PX4 GPS"))
    assert len(calls) == 3  # 1 alias query + 1 batched 1-hop query + 1 evidence query
    assert len(resp.graph.nodes) == 2
    assert len(resp.graph.edges) == 1
    assert len(resp.evidence) == 1


def test_online_embedding_fails_fast_instead_of_long_sleep(monkeypatch):
    import httpx
    from app.services.embeddings import SiliconFlowEmbeddingService

    sleeps: list[float] = []
    monkeypatch.setattr("app.services.embeddings.time.sleep", lambda s: sleeps.append(s))
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(429, headers={"Retry-After": "60"})

    svc = SiliconFlowEmbeddingService(
        model_name="BAAI/bge-m3",
        api_key="test-key",
        base_url="https://api.siliconflow.cn/v1",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        online=True,
    )
    with pytest.raises(httpx.HTTPStatusError):
        svc.embed("Mavic 3 Pro")
    assert calls == 2
    assert sleeps == [1.0]


def test_rerank_evidence_reuses_chunk_texts_without_db_query(monkeypatch):
    import asyncio

    from app.core.config import Settings
    from app.schemas.search import EvidenceObject
    from app.services import reranking

    cid = uuid.uuid4()
    iid = uuid.uuid4()
    item = EvidenceObject(
        chunk_id=cid,
        content_item_id=iid,
        raw_page_id=uuid.uuid4(),
        source_site_id=uuid.uuid4(),
        title="Test",
        snippet="short",
        canonical_url="https://example.invalid/1",
        source_site_name="Docs",
        author_name=None,
        published_at=None,
        thread_summary=None,
        item_type="article",
        score=0.9,
        matched_by="keyword",
    )

    class ForbidDBSession:
        async def scalars(self, *_args, **_kwargs):
            raise AssertionError("rerank_evidence must not query PG when chunk_texts provided")

    captured = {}

    async def fake_rerank(self, query, evidence, texts):
        captured["texts"] = texts
        return reranking.RerankResult(evidence, {"status": "reranked"})

    monkeypatch.setattr(reranking.SiliconFlowReranker, "rerank", fake_rerank)
    cfg = Settings(
        _env_file=None,
        RERANKER_PROVIDER="siliconflow",
        RERANKER_API_KEY="k",
    )
    res = asyncio.run(
        reranking.rerank_evidence(
            ForbidDBSession(),  # type: ignore[arg-type]
            "query",
            [item],
            cfg,
            chunk_texts={str(cid): "full display text from retrieval"},
        )
    )
    assert res.trace["status"] == "reranked"
    assert captured["texts"] == {str(cid): "full display text from retrieval"}


def test_contents_get_detail_uses_pk_first_and_list_defers_large_columns():
    import asyncio

    from app.repositories.contents import ContentsRepository
    from sqlalchemy.dialects import postgresql

    executed: list[str] = []

    class FakeResult:
        def __init__(self, row=None):
            self._row = row

        def one_or_none(self):
            return self._row

        def all(self):
            return []

    class FakeSession:
        async def scalar(self, _stmt):
            return 0

        async def execute(self, stmt):
            sql = str(stmt.compile(dialect=postgresql.dialect()))
            executed.append(sql)
            return FakeResult(None)

    repo = ContentsRepository(FakeSession())  # type: ignore[arg-type]
    asyncio.run(
        repo.list_contents(limit=10, offset=0, source_site_id=None, item_type=None, q=None)
    )
    list_sql = executed[-1]
    assert "raw_text" not in list_sql
    assert "cleaned_text" not in list_sql
    assert "metadata_json" not in list_sql
    assert "search_tsv" not in list_sql

    executed.clear()
    assert asyncio.run(repo.get_content_detail(uuid.uuid4())) is None
    assert len(executed) == 2
    # First query must be pure PK lookup (no JSONB OR predicate)
    assert "@>" not in executed[0]
    assert "content_items.id =" in executed[0]
    # Second query runs legacy JSONB fallback only on PK miss
    assert "@>" in executed[1]


def test_chunking_lead_segment_and_article_chunks():
    from app.services.chunking import build_chunks

    text = "  First paragraph line.\n\nSecond paragraph content.\n\nThird paragraph.  "
    chunks = build_chunks(
        item_type="article",
        title="Title",
        cleaned_text=text,
        summary_text=None,
        tags=["px4"],
        max_chars=100,
    )
    assert len(chunks) == 2
    assert chunks[0].display_text == "Title\n\nFirst paragraph line."
    assert chunks[0].start_char == 2
    assert "Second paragraph content." in chunks[1].display_text


def test_video_material_caches_fingerprint_and_extraction_chunks(monkeypatch):
    from app.services.video_graph import material as mat_mod

    calls = 0
    real_digest = mat_mod.digest

    def counted_digest(value):
        nonlocal calls
        calls += 1
        return real_digest(value)

    monkeypatch.setattr(mat_mod, "digest", counted_digest)
    chunk = mat_mod.VideoChunk(
        id=uuid.uuid4(),
        text="DJI Mini 4 Pro uses O4 transmission.",
        evidence_type="transcript_segment",
        start_seconds=0.0,
        end_seconds=5.0,
    )
    material = mat_mod.VideoMaterial(
        id=uuid.uuid4(),
        source_key="yt:1",
        title="Mini 4 Pro",
        url="https://youtu.be/1",
        summary="",
        caption_source="manual",
        caption_language="en",
        chunks=(chunk,),
    )
    fp1 = material.fingerprint
    fp2 = material.fingerprint
    assert fp1 == fp2
    assert calls == 1
    assert material.extraction_chunks is material.extraction_chunks


def test_video_graph_publish_batches_with_unwind_and_renew_lease_skips_output_json():
    from app.services.video_graph.material import VideoChunk, VideoMaterial
    from app.services.video_graph.storage import GraphStore

    from backend.tests.video_graph_fixtures import extraction_for, reviewed_fixture

    chunk_id = uuid.uuid4()
    chunk = VideoChunk(
        id=chunk_id,
        text="PX4 uses GPS navigation in flight.",
        evidence_type="transcript_segment",
        start_seconds=0.0,
        end_seconds=4.0,
    )
    material = VideoMaterial(
        id=uuid.uuid4(),
        source_key="yt:batch",
        title="PX4 GPS",
        url="https://youtu.be/batch",
        summary="",
        caption_source="manual",
        caption_language="en",
        chunks=(chunk,),
    )
    reviewed = reviewed_fixture(material, chunk, extraction_for(chunk.text))
    output = {
        "assessment": {"relevant": True, "reason": "UAV"},
        "chunks": {str(chunk_id): reviewed.model_dump()},
    }

    executed: list[tuple[str, dict]] = []

    class FakeResult:
        def consume(self):
            return None

    class FakeTx:
        def run(self, cypher, **params):
            executed.append((cypher, params))
            return FakeResult()

    GraphStore.publish(FakeTx(), material, "build-1", output)
    # 1 delete + 5 UNWIND statements (entities, aliases, mentions, relations, evidences)
    assert len(executed) == 6
    assert sum(1 for cypher, _ in executed if "UNWIND $rows AS row" in cypher) == 5

    # Verify renew_lease never writes output_json
    lease_cyphers: list[str] = []

    class FakeLeaseTx:
        def run(self, cypher, **_params):
            lease_cyphers.append(cypher)
            return FakeResult()

    from contextlib import contextmanager

    store = object.__new__(GraphStore)
    store.lock = lambda _tx, _vid: {"id": "v1"}
    store.owned = lambda _tx, _bid, _tok: {"id": "b1"}

    @contextmanager
    def fake_tx():
        yield FakeLeaseTx()

    store.transaction = fake_tx
    store.renew_lease("b1", "v1", "tok")
    assert len(lease_cyphers) == 1
    assert "lease_until" in lease_cyphers[0]
    assert "output_json" not in lease_cyphers[0]


def test_grounding_terms_and_display_graph_optimizations():
    from app.schemas.video_graph import GraphData, GraphEdge, GraphNode
    from app.services.graph_display import connected_display_graph
    from app.services.video_graph.grounding import _normalize_span_text, source_span
    from app.services.video_graph.terms import canonical_term, source_terms

    _normalize_span_text.cache_clear()
    text = "DJI Mini 4 Pro — uses O4 video transmission and DJI RC 2."
    assert source_span(text, "DJI Mini 4 Pro") == "DJI Mini 4 Pro"
    assert source_span(text, "DJI RC 2") == "DJI RC 2"
    info = _normalize_span_text.cache_info()
    assert info.hits >= 1

    terms = source_terms(text)
    assert any(row["canonical_name"] == "DJI Mini 4 Pro" for row in terms)
    assert canonical_term("DJI Mini 4 Pro", "product") == "DJI Mini 4 Pro"

    nodes = [
        GraphNode(id=f"n{i}", label=f"N{i}", kind="entity", entity_type="product")
        for i in range(12)
    ]
    # Component A: n0..n5 (size 6), Component B: n6..n10 (size 5), isolated n11
    edges = [
        GraphEdge(
            id=f"ea{i}", source=f"n{i}", target=f"n{i + 1}", predicate="uses", kind="relation"
        )
        for i in range(5)
    ] + [
        GraphEdge(
            id=f"eb{i}", source=f"n{i}", target=f"n{i + 1}", predicate="uses", kind="relation"
        )
        for i in range(6, 10)
    ]
    out = connected_display_graph(GraphData(nodes=nodes, edges=edges), min_component_size=5)
    assert {n.id for n in out.nodes} == {f"n{i}" for i in range(6)}


def test_document_graph_batch_writes_and_policy_id_caching():
    from types import SimpleNamespace

    from app.services.document_graph import extraction as doc_ext
    from app.services.document_graph.storage import DocumentGraphStore
    from app.services.forum_graph import extraction as forum_ext

    doc_ext._policy_code_hash.cache_clear()
    assert doc_ext.policy_id() == doc_ext.policy_id()
    assert doc_ext._policy_code_hash.cache_info().hits >= 1

    forum_ext._policy_file_digests.cache_clear()
    settings = SimpleNamespace(
        llm_model="m", forum_graph_max_topic_chars=1000, base_url="https://example.invalid"
    )
    assert forum_ext.policy_id(settings) == forum_ext.policy_id(settings)
    assert forum_ext._policy_file_digests.cache_info().hits >= 1

    executed: list[str] = []

    class FakeRes:
        def consume(self):
            return None

    class FakeTx:
        def run(self, cypher, **_params):
            executed.append(cypher)
            return FakeRes()

    bundle = {"assets": {"a1": {"sha256": "s1"}, "a2": {"sha256": "s2"}}}
    page = {
        "id": "p1",
        "number": 1,
        "asset_id": "a1",
        "lines": [{"id": f"l{i}", "text": f"line {i}", "bbox": [0, 0, 1, 1]} for i in range(25)],
        "regions": [
            {"id": f"r{i}", "bbox": [0, 0, 1, 1], "asset_id": "a2"} for i in range(10)
        ],
    }
    DocumentGraphStore._source_page(FakeTx(), "b1", page, bundle)
    # 1 DGPage + 1 UNWIND DGLine + 1 UNWIND DGRegion = 3 queries (not 36!)
    assert len(executed) == 3
    assert sum(1 for c in executed if "UNWIND $rows AS row" in c) == 2


def test_qdrant_indexer_upsert_chunks_uses_embed_batch_and_single_upsert():
    from app.services.retrieval import QdrantIndexer

    embed_batches: list[list[str]] = []
    upsert_calls: list[int] = []

    class BatchEmbedding:
        dimension = 3

        def embed(self, _text: str) -> list[float]:
            raise AssertionError("should call embed_batch")

        def embed_batch(self, texts: list[str]) -> list[list[float]]:
            embed_batches.append(list(texts))
            return [[0.1, 0.2, 0.3] for _ in texts]

    class FakeQdrant:
        def upsert(self, *, collection_name, points, wait):
            assert collection_name == "chunks" and wait is True
            upsert_calls.append(len(points))

    indexer = QdrantIndexer("http://fake-qdrant:6333", "chunks", BatchEmbedding())
    indexer._client = FakeQdrant()
    ids = [uuid.uuid4() for _ in range(5)]
    out = indexer.upsert_chunks([(cid, f"text {i}", {"idx": i}) for i, cid in enumerate(ids)])
    assert out == [str(cid) for cid in ids]
    assert embed_batches == [[f"text {i}" for i in range(5)]]
    assert upsert_calls == [5]
