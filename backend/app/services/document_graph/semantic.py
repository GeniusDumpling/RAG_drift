"""Qdrant semantic entry points, Neo4j subgraph expansion, and parent-chunk hydration."""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass, field
from typing import Any

from qdrant_client import QdrantClient
from qdrant_client.http import models as qdrant_models

from app.services.video_graph.semantics import normalized_name

from .queries import _unchanged, active_build, verify
from .storage import fact_id
from .upstream import fetch_parent_chunks_from_bundle, fetch_parent_chunks_from_postgres

POINT_NAMESPACE = uuid.UUID("72a76f50-5e77-4f8f-a4a5-3c9f5b8f28d1")
RESERVED_COLLECTIONS = frozenset({"content_chunks_bge_m3_v1", "drone_document_chunks_bge_m3_v1"})


@dataclass
class _MemoryPoint:
    vector: list[float]
    payload: dict[str, Any]


@dataclass
class _MemoryCollection:
    dimension: int
    points: dict[str, _MemoryPoint] = field(default_factory=dict)


_MEMORY_COLLECTIONS: dict[tuple[str, str], _MemoryCollection] = {}


def _is_memory_url(url: str) -> bool:
    clean = (url or "").strip().casefold()
    return clean == ":memory:" or clean.startswith("memory://")


def _cosine(a: list[float], b: list[float]) -> float:
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(x * x for x in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return sum(x * y for x, y in zip(a, b, strict=True)) / (na * nb)


def _point_uuid(point_type: str, source_id: str, build_id: str, item_id: str) -> str:
    return str(uuid.uuid5(POINT_NAMESPACE, f"{point_type}:{source_id}:{build_id}:{item_id}"))


def _entity_text(manual: dict, entity: dict, surface_variants: list[str]) -> str:
    parts = [
        manual.get("model") or "",
        entity.get("canonical_name") or "",
        entity.get("entity_type") or "",
        " ".join(dict.fromkeys(v for v in surface_variants if v)),
    ]
    return " | ".join(p for p in parts if p)


def _fact_text(manual: dict, case_meta: dict, fact: dict, by_key: dict[str, dict]) -> str:
    p = fact["proposal"]
    subj = by_key[p["subject"]]["canonical_name"]
    obj = by_key[p["object"]]["canonical_name"] if p.get("object") else ""
    quals = " ".join(f"{k}={v}" for k, v in (p.get("qualifiers") or {}).items())
    led = " ".join(p.get("led_pattern") or [])
    op_state = p.get("operating_state") or ""
    quotes = " ".join(row.get("quote", "") for row in fact.get("source", []))
    sec = case_meta.get("section_path") or ""
    parts = [
        manual.get("model") or "",
        sec,
        subj,
        p["predicate"],
        obj,
        p.get("attribute") or "",
        p.get("value") or "",
        quals,
        op_state,
        led,
        quotes,
    ]
    return " | ".join(part for part in parts if part)


class DocumentGraphVectorIndex:
    """Semantic vector index for verified document graph entities and facts."""

    def __init__(
        self,
        url: str,
        collection: str,
        embedding: Any,
        *,
        timeout: int | None = None,
    ) -> None:
        if collection in RESERVED_COLLECTIONS:
            raise ValueError(f"文档图谱语义索引不能占用业务或切片 collection: {collection}")
        self.url = url
        self.collection = collection
        self.embedding = embedding
        self.backend_name = "memory" if _is_memory_url(url) else "qdrant"
        self._client: QdrantClient | None = None
        if self.backend_name == "qdrant":
            from app.services.retrieval import get_shared_qdrant_client

            self._client = get_shared_qdrant_client(url, timeout=timeout)

    def ensure_collection(self) -> None:
        if self.backend_name == "memory":
            key = (self.url, self.collection)
            existing = _MEMORY_COLLECTIONS.get(key)
            if existing is not None and existing.dimension != self.embedding.dimension:
                raise ValueError(
                    "Memory collection dimension mismatch: "
                    f"{existing.dimension} != {self.embedding.dimension}"
                )
            _MEMORY_COLLECTIONS.setdefault(
                key, _MemoryCollection(dimension=self.embedding.dimension)
            )
            return
        client = self._require_client()
        if not client.collection_exists(collection_name=self.collection):
            client.create_collection(
                collection_name=self.collection,
                vectors_config=qdrant_models.VectorParams(
                    size=self.embedding.dimension,
                    distance=qdrant_models.Distance.COSINE,
                ),
            )

    def _require_client(self) -> QdrantClient:
        if self._client is None:
            raise RuntimeError("Qdrant client is not initialized")
        return self._client

    def delete_source(self, source_id: str) -> None:
        if self.backend_name == "memory":
            col = _MEMORY_COLLECTIONS.get((self.url, self.collection))
            if col is not None:
                stale = [
                    pid
                    for pid, pt in col.points.items()
                    if pt.payload.get("source_id") == source_id
                ]
                for pid in stale:
                    del col.points[pid]
            return
        client = self._require_client()
        if not client.collection_exists(collection_name=self.collection):
            return
        client.delete(
            collection_name=self.collection,
            points_selector=qdrant_models.FilterSelector(
                filter=qdrant_models.Filter(
                    must=[
                        qdrant_models.FieldCondition(
                            key="source_id", match=qdrant_models.MatchValue(value=source_id)
                        )
                    ]
                )
            ),
        )

    def _embed_many(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        if hasattr(self.embedding, "embed_batch"):
            return self.embedding.embed_batch(texts)
        return [self.embedding.embed(text) for text in texts]

    def _is_source_current(self, source_id: str, build_id: str, expected_points: int) -> bool:
        if self.backend_name == "memory":
            col = _MEMORY_COLLECTIONS.get((self.url, self.collection))
            if col is None:
                return False
            existing = [
                pt for pt in col.points.values() if pt.payload.get("source_id") == source_id
            ]
            return len(existing) == expected_points and all(
                pt.payload.get("build_id") == build_id for pt in existing
            )

        client = self._require_client()
        if not client.collection_exists(collection_name=self.collection):
            return False
        source_cond = qdrant_models.FieldCondition(
            key="source_id", match=qdrant_models.MatchValue(value=source_id)
        )
        total_source = client.count(
            collection_name=self.collection,
            count_filter=qdrant_models.Filter(must=[source_cond]),
            exact=True,
        ).count
        if total_source != expected_points:
            return False
        if expected_points == 0:
            return True
        matching = client.count(
            collection_name=self.collection,
            count_filter=qdrant_models.Filter(
                must=[
                    source_cond,
                    qdrant_models.FieldCondition(
                        key="build_id", match=qdrant_models.MatchValue(value=build_id)
                    ),
                ]
            ),
            exact=True,
        ).count
        return matching == expected_points

    def _upsert_points(
        self, rows: list[tuple[str, list[float], dict[str, Any]]], *, batch_size: int = 256
    ) -> None:
        self.ensure_collection()
        if not rows:
            return
        if self.backend_name == "memory":
            col = _MEMORY_COLLECTIONS[(self.url, self.collection)]
            for pid, vec, payload in rows:
                col.points[pid] = _MemoryPoint(vector=vec, payload=payload)
            return
        client = self._require_client()
        for start in range(0, len(rows), batch_size):
            points = [
                qdrant_models.PointStruct(id=pid, vector=vec, payload=payload)
                for pid, vec, payload in rows[start : start + batch_size]
            ]
            client.upsert(collection_name=self.collection, points=points)

    def _sync_specs(
        self,
        source_id: str,
        build_id: str,
        entity_specs: list[tuple[str, str, dict[str, Any]]],
        fact_specs: list[tuple[str, str, dict[str, Any]]],
        *,
        force: bool,
    ) -> dict[str, Any]:
        expected_points = len(entity_specs) + len(fact_specs)
        if not force and self._is_source_current(source_id, build_id, expected_points):
            return dict(
                source_id=source_id,
                build_id=build_id,
                entities_indexed=len(entity_specs),
                facts_indexed=len(fact_specs),
                skipped=True,
            )

        all_specs = entity_specs + fact_specs
        vectors = self._embed_many([text for _, text, _ in all_specs])
        if len(vectors) != len(all_specs):
            raise RuntimeError(
                f"Embedding count mismatch: expected {len(all_specs)}, got {len(vectors)}"
            )
        rows = [
            (pid, vec, payload)
            for (pid, _, payload), vec in zip(all_specs, vectors, strict=True)
        ]
        self.delete_source(source_id)
        self._upsert_points(rows)
        return dict(
            source_id=source_id,
            build_id=build_id,
            entities_indexed=len(entity_specs),
            facts_indexed=len(fact_specs),
            skipped=False,
        )

    def sync_source(
        self, store: Any, source_id: str, *, force: bool = False
    ) -> dict[str, Any]:
        """Verify active build in Neo4j and sync its entities & facts into Qdrant."""
        active = active_build(store, source_id)
        if not active:
            raise LookupError(f"文档来源无有效构建: {source_id}")
        check = verify(store, source_id)
        if not check["verified"]:
            raise ValueError(f"文档图谱校验未通过，拒绝写入语义索引: {source_id}")

        build, bundle, output = active
        build_id = build["id"]
        manual = next(m for m in bundle["manuals"] if m["id"] == source_id)
        cases_by_id = {c["id"]: c for c in bundle["cases"] if c["source_id"] == source_id}

        entity_records: dict[str, dict] = {}
        entity_surfaces: dict[str, list[str]] = {}
        fact_specs: list[tuple[str, str, dict[str, Any]]] = []

        for cid, result in output["cases"].items():
            case_meta = cases_by_id.get(cid, {})
            by_key = {e["key"]: e for e in result["entities"]}
            for e in result["entities"]:
                entity_records[e["id"]] = e
                entity_surfaces.setdefault(e["id"], []).append(e.get("surface_text") or "")
            for fact in result["facts"]:
                fid = fact_id(build_id, cid, fact)
                text = _fact_text(manual, case_meta, fact, by_key)
                pages = sorted({int(ev["page"]) for ev in fact.get("source", [])})
                p = fact["proposal"]
                payload = {
                    "point_type": "fact",
                    "source_id": source_id,
                    "build_id": build_id,
                    "fact_id": fid,
                    "case_id": cid,
                    "predicate": p["predicate"],
                    "subject_id": by_key[p["subject"]]["id"],
                    "object_id": by_key[p["object"]]["id"] if p.get("object") else None,
                    "model": manual["model"],
                    "pages": pages,
                    "section_path": case_meta.get("section_path") or "",
                }
                fact_specs.append((_point_uuid("fact", source_id, build_id, fid), text, payload))

        entity_specs: list[tuple[str, str, dict[str, Any]]] = []
        for eid, ent in entity_records.items():
            text = _entity_text(manual, ent, entity_surfaces.get(eid, []))
            payload = {
                "point_type": "entity",
                "source_id": source_id,
                "build_id": build_id,
                "entity_id": eid,
                "canonical_name": ent["canonical_name"],
                "entity_type": ent["entity_type"],
                "scope_key": ent["scope_key"],
                "model": manual["model"],
            }
            entity_specs.append((_point_uuid("entity", source_id, build_id, eid), text, payload))

        return self._sync_specs(source_id, build_id, entity_specs, fact_specs, force=force)

    def sync_unified_source(
        self, store: Any, source_id: str, *, force: bool = False
    ) -> dict[str, Any]:
        """Verify unified KG publication and sync KGEntity / KGFact points into Qdrant."""
        from app.services.knowledge_graph.queries import verify as verify_shared
        from app.services.knowledge_graph.schema import Publication

        check = verify_shared(store, source_id)
        if not check["verified"]:
            raise ValueError(f"统一图谱校验未通过，拒绝写入语义索引: {source_id}")
        rows = store.read(
            "MATCH (s:KGSource {id:$sid})-[:KG_HAS_BUILD]->(b:KGBuild {id:s.active_build_id}) "
            "RETURN b.payload_json AS payload",
            sid=source_id,
        )
        pub = Publication.model_validate_json(rows[0]["payload"])
        build_id = pub.build_id

        entity_specs: list[tuple[str, str, dict[str, Any]]] = []
        for ent in pub.entities:
            text = f"{pub.metadata.get('model', '')} | {ent.name} | {ent.entity_type}".strip(" |")
            entity_specs.append(
                (
                    _point_uuid("entity", source_id, build_id, ent.id),
                    text,
                    {
                        "point_type": "entity",
                        "source_id": source_id,
                        "source_type": pub.source_type,
                        "build_id": build_id,
                        "entity_id": ent.id,
                        "canonical_name": ent.name,
                        "entity_type": ent.entity_type,
                        "scope_key": ent.scope,
                    },
                )
            )

        ent_names = {e.id: e.name for e in pub.entities}
        fact_specs: list[tuple[str, str, dict[str, Any]]] = []
        for fact in pub.facts:
            subj = ent_names.get(fact.subject, fact.subject)
            obj = ent_names.get(fact.object, fact.object) if fact.object else ""
            quotes = " ".join(ev.quote for ev in fact.evidence)
            text = " | ".join(
                part
                for part in [
                    pub.metadata.get("model", ""),
                    subj,
                    fact.predicate,
                    obj,
                    fact.attribute or "",
                    fact.value or "",
                    quotes,
                ]
                if part
            )
            fact_specs.append(
                (
                    _point_uuid("fact", source_id, build_id, fact.id),
                    text,
                    {
                        "point_type": "fact",
                        "source_id": source_id,
                        "source_type": pub.source_type,
                        "build_id": build_id,
                        "fact_id": fact.id,
                        "predicate": fact.predicate,
                        "subject_id": fact.subject,
                        "object_id": fact.object,
                    },
                )
            )

        return self._sync_specs(source_id, build_id, entity_specs, fact_specs, force=force)

    def search(
        self,
        query: str,
        *,
        source_id: str | None = None,
        active_builds: dict[str, str] | None = None,
        point_type: str | None = None,
        limit: int = 10,
        score_threshold: float = 0.20,
        query_vector: list[float] | None = None,
    ) -> list[dict[str, Any]]:
        if not query.strip():
            return []
        qvec = query_vector if query_vector is not None else self.embedding.embed(query)

        if self.backend_name == "memory":
            col = _MEMORY_COLLECTIONS.get((self.url, self.collection))
            if col is None:
                return []
            scored = []
            for pt in col.points.values():
                pl = pt.payload
                sid = pl.get("source_id")
                if source_id and sid != source_id:
                    continue
                if point_type and pl.get("point_type") != point_type:
                    continue
                if active_builds is not None and active_builds.get(sid) != pl.get("build_id"):
                    continue
                score = _cosine(qvec, pt.vector)
                if score >= score_threshold:
                    scored.append({"score": float(score), "payload": dict(pl)})
            scored.sort(key=lambda row: row["score"], reverse=True)
            return scored[:limit]

        client = self._require_client()
        if not client.collection_exists(collection_name=self.collection):
            return []
        must = []
        if source_id:
            must.append(
                qdrant_models.FieldCondition(
                    key="source_id", match=qdrant_models.MatchValue(value=source_id)
                )
            )
        if point_type:
            must.append(
                qdrant_models.FieldCondition(
                    key="point_type", match=qdrant_models.MatchValue(value=point_type)
                )
            )
        qfilter = qdrant_models.Filter(must=must) if must else None
        raw_limit = max(limit * 3, limit)
        if hasattr(client, "query_points"):
            resp = client.query_points(
                collection_name=self.collection,
                query=qvec,
                query_filter=qfilter,
                limit=raw_limit,
                with_payload=True,
                score_threshold=score_threshold,
            )
            points = resp.points
        else:
            points = client.search(
                collection_name=self.collection,
                query_vector=qvec,
                query_filter=qfilter,
                limit=raw_limit,
                with_payload=True,
                score_threshold=score_threshold,
            )
        hits = []
        for point in points:
            pl = dict(point.payload or {})
            sid = pl.get("source_id")
            if active_builds is not None and active_builds.get(sid) != pl.get("build_id"):
                continue
            hits.append({"score": float(point.score), "payload": pl})
            if len(hits) >= limit:
                break
        return hits


def _hydrate_parent_context(
    manual: dict,
    case_meta: dict,
    fact: dict,
    *,
    document_database_url: str | None = None,
    upstream_bundle_dir: str | None = None,
    pg_chunks_cache: dict[str, list[dict]] | None = None,
) -> list[dict]:
    pages = sorted({int(ev["page"]) for ev in fact.get("source", [])})
    section_path = (
        case_meta.get("section_path")
        or next(
            (
                manual["pages"][str(p)].get("section_path")
                for p in pages
                if str(p) in manual.get("pages", {})
            ),
            "",
        )
        or manual.get("title", "")
    )
    chunk_ids = list(case_meta.get("parent_chunk_ids") or [])
    for p in pages:
        for cid in manual.get("pages", {}).get(str(p), {}).get("parent_chunk_ids") or []:
            if cid not in chunk_ids:
                chunk_ids.append(cid)

    if document_database_url:
        rows = fetch_parent_chunks_from_postgres(
            document_database_url,
            document_sha256=manual["sha256"],
            pages=pages,
            section_path=section_path,
            chunk_ids=chunk_ids,
            chunks_cache=pg_chunks_cache,
        )
        if rows:
            return [{**r, "source": "postgres"} for r in rows]

    bundle_dir = upstream_bundle_dir or (manual.get("upstream") or {}).get("bundle_dir")
    if bundle_dir:
        rows = fetch_parent_chunks_from_bundle(
            bundle_dir,
            document_sha256=manual["sha256"],
            pages=pages,
            section_path=section_path,
            chunk_ids=chunk_ids,
        )
        if rows:
            return [{**r, "source": "upstream_bundle"} for r in rows]

    # Safe deterministic fallback from verified native page lines in source.json
    contexts = []
    for p in pages:
        page_obj = manual.get("pages", {}).get(str(p))
        if not page_obj:
            continue
        page_sec = page_obj.get("section_path") or section_path
        text = "\n".join(line["text"] for line in page_obj.get("lines") or [])
        contexts.append(
            dict(
                chunk_id=None,
                chunk_index=None,
                chunk_type="native_page",
                section_path=page_sec,
                pages=[p],
                display_text=text,
                source="native_page_fallback",
            )
        )
    return contexts


def _format_evidence(source_id: str, fact: dict) -> list[dict]:
    evidence = []
    for row in fact["source"]:
        evidence.append(
            dict(
                page=row["page"],
                quote=row["quote"],
                text_rows=row["text_rows"],
                visual_label=row["visual_label"],
                images=[
                    dict(
                        region_id=r["id"],
                        bbox=r["bbox"],
                        asset_id=r["asset_id"],
                        sha256=r["asset_sha256"],
                        url=f"/document-graph/assets/{source_id}/{r['asset_id']}",
                    )
                    for r in row["regions"]
                ],
            )
        )
    return evidence


def hybrid_retrieve(
    store: Any,
    query: str,
    *,
    vector_index: DocumentGraphVectorIndex | None = None,
    source_id: str | None = None,
    limit: int = 10,
    expand_entities: bool = True,
    max_expand_per_entity: int = 5,
    hydrate_parent: bool = True,
    document_database_url: str | None = None,
    upstream_bundle_dir: str | None = None,
    score_threshold: float = 0.20,
    verify_readback: bool = False,
) -> dict[str, Any]:
    """Hybrid Vector (Qdrant) + Graph (Neo4j) + Parent Chunk (PG/bundle) + Crop retrieval."""
    if not 1 <= limit <= 100:
        raise ValueError("limit须为1到100")

    sources = (
        [source_id]
        if source_id
        else [
            r["id"]
            for r in store.read(
                "MATCH (s:DGManual) WHERE s.active_build_id IS NOT NULL AND NOT s.withdrawn "
                "RETURN s.id AS id ORDER BY id"
            )
        ]
    )

    active_builds: dict[str, str] = {}
    fact_lookup: dict[tuple[str, str], dict[str, Any]] = {}
    entity_to_facts: dict[tuple[str, str], list[str]] = {}
    for sid in sources:
        active = active_build(store, sid, strict=verify_readback)
        if not active:
            continue
        build, bundle, output = active
        if verify_readback:
            verified = verify(store, sid)
            if not verified["verified"]:
                raise ValueError("图谱文本/图片证据回读不一致，拒绝返回")
            if verified.get("build_id") != build["id"]:
                raise ValueError("查询期间有效构建已变化")
        active_builds[sid] = build["id"]
        manual = next(m for m in bundle["manuals"] if m["id"] == sid)
        cases_by_id = {c["id"]: c for c in bundle["cases"] if c["source_id"] == sid}
        for cid, result in output["cases"].items():
            entities = {e["key"]: e for e in result["entities"]}
            case_meta = cases_by_id.get(cid, {})
            for fact in result["facts"]:
                fid = fact_id(build["id"], cid, fact)
                fact_lookup[(sid, fid)] = dict(
                    source_id=sid,
                    build_id=build["id"],
                    case_id=cid,
                    case_meta=case_meta,
                    manual=manual,
                    entities=entities,
                    fact=fact,
                )
                proposal = fact["proposal"]
                subj = entities.get(proposal["subject"])
                if subj:
                    entity_to_facts.setdefault((sid, subj["id"]), []).append(fid)
                obj_key = proposal.get("object")
                obj = entities.get(obj_key) if obj_key else None
                if obj and (not subj or obj["id"] != subj["id"]):
                    entity_to_facts.setdefault((sid, obj["id"]), []).append(fid)

    candidates: dict[tuple[str, str], dict[str, Any]] = {}

    def _record_hit(sid: str, fid: str, score: float, channel: str, anchor: str | None = None):
        if (sid, fid) not in fact_lookup:
            return
        entry = candidates.setdefault(
            (sid, fid),
            dict(score=0.0, channels=set(), matched_entities=set()),
        )
        entry["score"] = max(entry["score"], score)
        entry["channels"].add(channel)
        if anchor:
            entry["matched_entities"].add(anchor)

    semantic_fact_hits = 0
    semantic_entity_hits = 0
    neo4j_expanded_hits = 0
    semantic_enabled = vector_index is not None
    fallback_reason: str | None = None

    if vector_index is not None and query.strip() and active_builds:
        try:
            qvec = vector_index.embedding.embed(query)
            fact_hits = vector_index.search(
                query,
                source_id=source_id,
                active_builds=active_builds,
                point_type="fact",
                limit=max(limit * 2, 12),
                score_threshold=score_threshold,
                query_vector=qvec,
            )
            semantic_fact_hits = len(fact_hits)
            for hit in fact_hits:
                pl = hit["payload"]
                _record_hit(pl["source_id"], pl["fact_id"], hit["score"], "semantic_fact")

            if expand_entities:
                ent_hits = vector_index.search(
                    query,
                    source_id=source_id,
                    active_builds=active_builds,
                    point_type="entity",
                    limit=max(limit, 8),
                    score_threshold=score_threshold,
                    query_vector=qvec,
                )
                semantic_entity_hits = len(ent_hits)
                for hit in ent_hits:
                    pl = hit["payload"]
                    sid = pl["source_id"]
                    eid = pl["entity_id"]
                    if not active_builds.get(sid) or not eid:
                        continue
                    for fid in entity_to_facts.get((sid, eid), [])[:max_expand_per_entity]:
                        neo4j_expanded_hits += 1
                        _record_hit(
                            sid,
                            fid,
                            hit["score"] * 0.85,
                            "semantic_entity_expand",
                            anchor=pl.get("canonical_name") or eid,
                        )
        except Exception as exc:
            semantic_enabled = False
            fallback_reason = f"vector_backend_error:{type(exc).__name__}"

    # Lexical / substring fallback ensures exact model/code/parameter queries always work
    q_norm = normalized_name(query)
    lexical_hits = 0
    for (sid, fid), info in fact_lookup.items():
        p = info["fact"]["proposal"]
        entities = info["entities"]
        s = entities[p["subject"]]
        o = entities[p["object"]] if p.get("object") else None
        text = " ".join(
            [
                s["canonical_name"],
                o["canonical_name"] if o else "",
                p.get("value", "") or "",
                p.get("attribute", "") or "",
                p["predicate"],
            ]
        )
        if not q_norm or q_norm in normalized_name(text):
            lexical_hits += 1
            _record_hit(sid, fid, 0.50 if q_norm else 0.10, "lexical")

    ranked = sorted(
        candidates.items(),
        key=lambda kv: (kv[1]["score"], len(kv[1]["channels"]), kv[0][1]),
        reverse=True,
    )[:limit]

    items = []
    touched_sources = set()
    pg_chunks_cache: dict[str, list[dict]] = {}
    for (sid, fid), score_info in ranked:
        info = fact_lookup[(sid, fid)]
        touched_sources.add(sid)
        manual = info["manual"]
        fact = info["fact"]
        entities = info["entities"]
        p = fact["proposal"]
        s = entities[p["subject"]]
        o = entities[p["object"]] if p.get("object") else None
        item = dict(
            id=fid,
            source_id=sid,
            case_id=info["case_id"],
            section_path=info["case_meta"].get("section_path") or "",
            title=manual["title"],
            manual_version=manual["manual_version"],
            document_sha256=manual["sha256"],
            source_url=manual["source_url"],
            subject=s["canonical_name"],
            entity_evidence={
                "subject": s.get("source", []),
                "object": o.get("source", []) if o else [],
            },
            object=o["canonical_name"] if o else None,
            score=round(score_info["score"], 4),
            match_sources=sorted(score_info["channels"]),
            matched_entities=sorted(score_info["matched_entities"]),
            **{k: v for k, v in p.items() if k not in {"subject", "object", "evidence"}},
            evidence=_format_evidence(sid, fact),
        )
        if hydrate_parent:
            item["parent_context"] = _hydrate_parent_context(
                manual,
                info["case_meta"],
                fact,
                document_database_url=document_database_url,
                upstream_bundle_dir=upstream_bundle_dir,
                pg_chunks_cache=pg_chunks_cache,
            )
        items.append(item)

    if verify_readback:
        for sid in touched_sources:
            _unchanged(store, sid, active_builds[sid])

    trace = dict(
        semantic_enabled=semantic_enabled,
        semantic_fact_hits=semantic_fact_hits,
        semantic_entity_hits=semantic_entity_hits,
        neo4j_expanded_hits=neo4j_expanded_hits,
        lexical_hits=lexical_hits,
        active_sources=len(active_builds),
    )
    if fallback_reason:
        trace["fallback_reason"] = fallback_reason

    return dict(
        items=items,
        limit=limit,
        trace=trace,
    )
