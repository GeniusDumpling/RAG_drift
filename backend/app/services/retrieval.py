import asyncio
import inspect
import logging
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from time import perf_counter
from typing import Any, Literal
from typing import cast as typing_cast
from uuid import UUID

from qdrant_client import QdrantClient
from qdrant_client.http import models as qdrant_models
from sqlalchemy import String, case, func, literal, or_, select
from sqlalchemy import cast as sql_cast
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, defer, load_only

from app.models.content import Author, ContentChunk, ContentItem
from app.models.control import SourceSite
from app.schemas.search import EvidenceObject, SearchFilters
from app.services.embeddings import EmbeddingService
from app.services.ifixit_media import device_identity, images_for_chunk, query_devices
from app.services.query_matching import (
    lexical_terms,
    matches_term,
    model_phrases,
    term_pattern,
    term_weights,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class VectorSearchHit:
    chunk_id: UUID
    content_item_id: UUID | None
    score: float


@dataclass(frozen=True)
class RetrievalResult:
    evidence: list[EvidenceObject]
    trace: dict[str, Any]
    chunk_texts: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class _SearchHit:
    chunk_id: UUID
    content_item_id: UUID | None
    score: float
    matched_by: Literal["vector", "keyword", "hybrid", "graph"]
    vector_score: float | None = None
    keyword_score: float | None = None


@dataclass
class _MemoryPoint:
    vector: list[float]
    payload: dict[str, Any]


@dataclass
class _MemoryCollection:
    dimension: int
    points: dict[str, _MemoryPoint] = field(default_factory=dict)


_MEMORY_COLLECTIONS: dict[tuple[str, str], _MemoryCollection] = {}
_OBSOLETE_EMBED_STATUS = "obsolete"
DEFAULT_VECTOR_SCORE_THRESHOLD = 0.20
_KEYWORD_MINIMUM_MATCH_SCORE = 0.20


_REAL_QDRANT_CLIENT = QdrantClient
_QDRANT_POOL: dict[tuple[str, int | None], QdrantClient] = {}


def get_shared_qdrant_client(url: str, *, timeout: int | None = None) -> QdrantClient:
    if QdrantClient is not _REAL_QDRANT_CLIENT:
        return QdrantClient(url=url) if timeout is None else QdrantClient(url=url, timeout=timeout)
    key = (url, timeout)
    client = _QDRANT_POOL.get(key)
    if client is None:
        client = (
            QdrantClient(url=url) if timeout is None else QdrantClient(url=url, timeout=timeout)
        )
        _QDRANT_POOL[key] = client
    return client


def close_shared_qdrant_clients() -> None:
    clients = list(_QDRANT_POOL.values())
    _QDRANT_POOL.clear()
    for client in clients:
        try:
            client.close()
        except Exception:
            pass


class QdrantIndexer:
    """Index content chunks into Qdrant or an explicit in-memory dev/test backend.

    The ``memory://``/``:memory:`` backend is opt-in for local development and tests only.
    Real Qdrant connection or HTTP failures intentionally propagate to callers; they are
    not automatically downgraded to memory mode so ingestion can mark affected chunks
    failed and finish the crawl run as partial instead of silently losing vector writes.
    """

    def __init__(
        self,
        url: str,
        collection: str,
        embedding: EmbeddingService,
        *,
        timeout: int | None = None,
    ) -> None:
        self.url = url
        self.collection = collection
        self.embedding = embedding
        self.backend_name: Literal["memory", "qdrant"] = (
            "memory" if _is_memory_url(url) else "qdrant"
        )
        self._client: QdrantClient | None = None
        if self.backend_name == "qdrant":
            self._client = get_shared_qdrant_client(url, timeout=timeout)

    def ensure_collection(self) -> None:
        if self.backend_name == "memory":
            key = (self.url, self.collection)
            existing = _MEMORY_COLLECTIONS.get(key)
            if existing is not None and existing.dimension != self.embedding.dimension:
                raise ValueError(
                    "Memory collection dimension mismatch: "
                    f"expected {existing.dimension}, got {self.embedding.dimension}"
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

    def recreate_collection(self) -> None:
        if self.backend_name == "memory":
            _MEMORY_COLLECTIONS[(self.url, self.collection)] = _MemoryCollection(
                dimension=self.embedding.dimension
            )
            return

        client = self._require_client()
        if client.collection_exists(collection_name=self.collection):
            client.delete_collection(collection_name=self.collection)
        client.create_collection(
            collection_name=self.collection,
            vectors_config=qdrant_models.VectorParams(
                size=self.embedding.dimension,
                distance=qdrant_models.Distance.COSINE,
            ),
        )

    def upsert_chunk(self, *, chunk_id: UUID, embed_text: str, payload: dict[str, Any]) -> str:
        point_id = str(chunk_id)
        vector = self.embedding.embed(embed_text)
        point_payload = {**payload, "chunk_id": point_id}

        if self.backend_name == "memory":
            collection = _MEMORY_COLLECTIONS.setdefault(
                (self.url, self.collection),
                _MemoryCollection(dimension=self.embedding.dimension),
            )
            if collection.dimension != len(vector):
                raise ValueError(
                    "Memory collection dimension mismatch: "
                    f"expected {collection.dimension}, got {len(vector)}"
                )
            collection.points[point_id] = _MemoryPoint(vector=vector, payload=point_payload)
            return point_id

        self._require_client().upsert(
            collection_name=self.collection,
            points=[
                qdrant_models.PointStruct(
                    id=point_id,
                    vector=vector,
                    payload=point_payload,
                )
            ],
            wait=True,
        )
        return point_id

    def upsert_chunks(
        self,
        items: Sequence[tuple[UUID, str, dict[str, Any]]],
    ) -> list[str]:
        if not items:
            return []
        embed_batch = getattr(self.embedding, "embed_batch", None)
        if callable(embed_batch):
            vectors = embed_batch([embed_text for _, embed_text, _ in items])
        else:
            vectors = [self.embedding.embed(embed_text) for _, embed_text, _ in items]
        if len(vectors) != len(items):
            raise ValueError(
                f"Embedding batch size mismatch: expected {len(items)}, got {len(vectors)}"
            )
        point_ids: list[str] = []
        if self.backend_name == "memory":
            collection = _MEMORY_COLLECTIONS.setdefault(
                (self.url, self.collection),
                _MemoryCollection(dimension=self.embedding.dimension),
            )
            for (chunk_id, _embed_text, payload), vector in zip(items, vectors, strict=True):
                if collection.dimension != len(vector):
                    raise ValueError(
                        "Memory collection dimension mismatch: "
                        f"expected {collection.dimension}, got {len(vector)}"
                    )
                point_id = str(chunk_id)
                collection.points[point_id] = _MemoryPoint(
                    vector=vector, payload={**payload, "chunk_id": point_id}
                )
                point_ids.append(point_id)
            return point_ids

        points: list[qdrant_models.PointStruct] = []
        for (chunk_id, _embed_text, payload), vector in zip(items, vectors, strict=True):
            point_id = str(chunk_id)
            point_ids.append(point_id)
            points.append(
                qdrant_models.PointStruct(
                    id=point_id,
                    vector=vector,
                    payload={**payload, "chunk_id": point_id},
                )
            )
        self._require_client().upsert(
            collection_name=self.collection,
            points=points,
            wait=True,
        )
        return point_ids

    def search_chunks(
        self,
        *,
        query_text: str,
        filters: dict[str, Any],
        top_k: int,
        score_threshold: float = DEFAULT_VECTOR_SCORE_THRESHOLD,
    ) -> list[VectorSearchHit]:
        if top_k < 1 or not query_text.strip():
            return []

        query_vector = self.embedding.embed(query_text)
        if self.backend_name == "memory":
            return self._search_memory(
                query_vector=query_vector,
                filters=filters,
                top_k=top_k,
                score_threshold=score_threshold,
            )

        client = self._require_client()
        search_kwargs: dict[str, Any] = {
            "collection_name": self.collection,
            "query_vector": query_vector,
            "query_filter": _qdrant_filter(filters),
            "limit": top_k,
            "with_payload": True,
            "with_vectors": False,
            "timeout": 1,
        }
        if _qdrant_search_supports_score_threshold(client.search):
            search_kwargs["score_threshold"] = score_threshold
        scored_points = client.search(**search_kwargs)
        hits: list[VectorSearchHit] = []
        for point in scored_points:
            payload = point.payload or {}
            chunk_id = _uuid_from_payload(payload, "chunk_id")
            if chunk_id is None:
                continue
            hits.append(
                VectorSearchHit(
                    chunk_id=chunk_id,
                    content_item_id=_uuid_from_payload(payload, "content_item_id"),
                    score=float(point.score),
                )
            )
        return hits

    def delete_chunk(self, *, point_id: str) -> None:
        if self.backend_name == "memory":
            collection = _MEMORY_COLLECTIONS.get((self.url, self.collection))
            if collection is not None:
                collection.points.pop(point_id, None)
            return

        self._require_client().delete(
            collection_name=self.collection,
            points_selector=qdrant_models.PointIdsList(points=[point_id]),
            wait=True,
        )

    def _search_memory(
        self,
        *,
        query_vector: Sequence[float],
        filters: dict[str, Any],
        top_k: int,
        score_threshold: float,
    ) -> list[VectorSearchHit]:
        collection = _MEMORY_COLLECTIONS.get((self.url, self.collection))
        if collection is None:
            return []

        hits: list[VectorSearchHit] = []
        for point_id, point in collection.points.items():
            if not _memory_payload_matches(point.payload, filters):
                continue
            chunk_id = _uuid_from_payload(point.payload, "chunk_id") or _uuid_from_str(point_id)
            if chunk_id is None:
                continue
            score = _cosine_similarity(query_vector, point.vector)
            if not _vector_score_meets_threshold(score, score_threshold):
                continue
            hits.append(
                VectorSearchHit(
                    chunk_id=chunk_id,
                    content_item_id=_uuid_from_payload(point.payload, "content_item_id"),
                    score=score,
                )
            )

        return sorted(hits, key=lambda hit: hit.score, reverse=True)[:top_k]

    def _require_client(self) -> QdrantClient:
        if self._client is None:
            raise RuntimeError("Qdrant client is not available for the memory backend")
        return self._client


class _TimedEmbedding:
    def __init__(self, delegate: EmbeddingService, trace: dict[str, Any]) -> None:
        self.delegate = delegate
        self.trace = trace

    @property
    def model_name(self) -> str:
        return self.delegate.model_name

    @property
    def dimension(self) -> int:
        return self.delegate.dimension

    def embed(self, text: str) -> list[float]:
        started = perf_counter()
        try:
            return self.delegate.embed(text)
        finally:
            self.trace["embedding_ms"] = round((perf_counter() - started) * 1000)


async def retrieve_evidence(
    session: AsyncSession,
    *,
    raw_query: str,
    optimized_query_text: str,
    keyword_terms: list[str],
    filters: SearchFilters,
    top_k: int,
    qdrant_url: str,
    qdrant_collection: str,
    embedding: EmbeddingService,
    entity_hints: Sequence[str] = (),
    max_per_content: int = 1,
) -> RetrievalResult:
    started = perf_counter()
    vector_trace: dict[str, Any] = {
        "attempted": True, "failed": False, "error": None, "hit_count": 0,
    }
    keyword_trace: dict[str, Any] = {}

    def vector_search() -> list[VectorSearchHit]:
        vector_started = perf_counter()
        try:
            indexer = QdrantIndexer(
                url=qdrant_url, collection=qdrant_collection,
                embedding=_TimedEmbedding(embedding, vector_trace),
            )
            return indexer.search_chunks(
                query_text=optimized_query_text, filters=_vector_filter_payload(filters),
                top_k=min(max(top_k * 4, 50), 600),
            )
        finally:
            vector_trace["latency_ms"] = round((perf_counter() - vector_started) * 1000)

    async def vector_branch() -> list[VectorSearchHit]:
        try:
            hits = await asyncio.to_thread(vector_search)
            vector_trace["hit_count"] = len(hits)
            return hits
        except Exception as exc:
            vector_trace.update(failed=True, error=str(exc))
            logger.info("Vector search unavailable; continuing with SQL keyword retrieval")
            return []

    async def keyword_branch() -> list[_SearchHit]:
        keyword_started = perf_counter()
        try:
            return await _keyword_search(
                session, raw_query=raw_query, keyword_terms=keyword_terms,
                entity_hints=entity_hints, filters=filters, limit=max(top_k * 10, 50),
            )
        finally:
            keyword_trace["latency_ms"] = round((perf_counter() - keyword_started) * 1000)

    # Only the SQL branch uses this AsyncSession. No concurrent session access.
    vector_task = asyncio.create_task(vector_branch())
    keyword_task = asyncio.create_task(keyword_branch())
    try:
        vector_hits, keyword_hits = await asyncio.gather(vector_task, keyword_task)
    except BaseException:
        vector_task.cancel()
        keyword_task.cancel()
        await asyncio.gather(vector_task, keyword_task, return_exceptions=True)
        raise
    keyword_trace["hit_count"] = len(keyword_hits)
    snippet_terms = _normalized_terms(keyword_terms=keyword_terms, raw_query=raw_query)
    merged_hits = _sort_hits_by_score(
        _merge_hits(vector_hits=vector_hits, keyword_hits=keyword_hits)
    )
    hydration_started = perf_counter()
    chunk_texts: dict[str, str] = {}
    evidence = await _hydrate_and_rank_evidence(
        session,
        hits=merged_hits,
        filters=filters,
        top_k=top_k,
        snippet_terms=snippet_terms,
        query_text=raw_query,
        max_per_content=max_per_content,
        chunk_texts_out=chunk_texts,
    )
    return RetrievalResult(
        evidence=evidence,
        trace={
            "vector": vector_trace,
            "keyword": keyword_trace,
            "latency_ms": round((perf_counter() - started) * 1000),
            "hydration_ms": round((perf_counter() - hydration_started) * 1000),
            "execution_version": "indexed-parallel-v1",
            "entity_hints": list(entity_hints),
            "model_phrases": model_phrases(raw_query),
            "ranking_version": "phrase-coverage-v1",
            "merged_hit_count": len(merged_hits),
            "hydrated_evidence_count": len(evidence),
            "component_scores": [
                _hit_trace_summary(hit) for hit in merged_hits[: max(top_k * 2, top_k)]
            ],
        },
        chunk_texts=chunk_texts,
    )


async def _keyword_search(
    session: AsyncSession,
    *,
    raw_query: str,
    keyword_terms: list[str],
    entity_hints: Sequence[str],
    filters: SearchFilters,
    limit: int,
) -> list[_SearchHit]:
    terms = _normalized_terms(keyword_terms=keyword_terms, raw_query=raw_query)
    entity_terms = _normalized_terms(keyword_terms=entity_hints, raw_query="")
    if not terms:
        return []

    seed_terms = _keyword_seed_terms(terms, entity_terms=entity_terms)
    # Broad single-entity queries benefit from the original short-circuit plan.
    # Use index unions for selective model phrases after safe weak-term pruning.
    selective = len(seed_terms) < len(terms) and any(w >= 3.0 for w in term_weights(terms))
    if selective:
        item_matches = or_(*[
            _keyword_prefilter(field, term)
            for term in seed_terms
            for field in (
                ContentItem.title, ContentItem.summary_text, sql_cast(ContentItem.tags, String)
            )
        ])
        body_matches = or_(*[
            _keyword_prefilter(field, term)
            for term in seed_terms
            for field in (ContentChunk.display_text, ContentChunk.embed_text)
        ])
        # Separate branches allow PostgreSQL to use each field's trigram index;
        # the former cross-table OR forced a scan of the entire joined corpus.
        seed_ids = select(ContentChunk.id).where(
            _searchable_chunk_predicate(),
            ContentChunk.content_item_id.in_(select(ContentItem.id).where(
                *_content_filter_clauses(filters), item_matches,
            )),
        ).union(select(ContentChunk.id).where(_searchable_chunk_predicate(), body_matches))
        keyword_score_expr = _keyword_score_sql_expression(terms, entity_terms=entity_terms)
        scored = select(
            ContentChunk.id.label("chunk_id"), ContentChunk.content_item_id,
            ContentChunk.chunk_index, keyword_score_expr.label("keyword_score"),
        ).join(ContentItem, ContentChunk.content_item_id == ContentItem.id).where(
            ContentChunk.id.in_(seed_ids), *_content_filter_clauses(filters),
            or_(*[
                _keyword_match(field, term)
                for term in terms
                for field in (ContentItem.title, ContentItem.summary_text,
                              sql_cast(ContentItem.tags, String),
                              ContentChunk.display_text, ContentChunk.embed_text)
            ]),
        ).cte("keyword_scores").prefix_with("MATERIALIZED")
        candidate_limit = _keyword_candidate_limit(limit)
        candidates = select(
            scored.c.chunk_id, scored.c.keyword_score,
            func.row_number().over(
                partition_by=scored.c.content_item_id,
                order_by=(scored.c.keyword_score.desc(), scored.c.chunk_index, scored.c.chunk_id),
            ).label("content_rank"),
        ).subquery()
    else:
        term_clauses = []
        for term in terms:
            term_clauses.extend(
                [
                    _keyword_match(ContentItem.title, term),
                    _keyword_match(ContentItem.summary_text, term),
                    _keyword_match(ContentChunk.display_text, term),
                    _keyword_match(ContentChunk.embed_text, term),
                    _keyword_match(sql_cast(ContentItem.tags, String), term),
                ]
            )

        candidate_limit = _keyword_candidate_limit(limit)
        keyword_score_expr = _keyword_score_sql_expression(terms, entity_terms=entity_terms)
        candidates = (
            select(
                ContentChunk.id.label("chunk_id"),
                keyword_score_expr.label("keyword_score"),
                func.row_number().over(
                    partition_by=ContentItem.id,
                    order_by=(keyword_score_expr.desc(), ContentChunk.chunk_index, ContentChunk.id),
                ).label("content_rank"),
            )
            .join(ContentItem, ContentChunk.content_item_id == ContentItem.id)
            .where(
                _searchable_chunk_predicate(),
                *_content_filter_clauses(filters),
                or_(*term_clauses),
            )
            .subquery()
        )
    stmt = (
        select(ContentChunk, ContentItem, candidates.c.keyword_score)
        .options(load_only(
            ContentItem.id, ContentItem.title, ContentItem.summary_text,
            ContentItem.tags, ContentItem.created_at,
        ))
        .join(ContentItem, ContentChunk.content_item_id == ContentItem.id)
        .join(candidates, candidates.c.chunk_id == ContentChunk.id)
        .where(candidates.c.content_rank <= 2)
        .order_by(
            candidates.c.keyword_score.desc(),
            ContentItem.created_at.desc(),
            ContentChunk.chunk_index.asc(),
            ContentChunk.id.asc(),
        )
        .limit(candidate_limit)
    )
    rows = (await session.execute(stmt)).all()

    weights = term_weights(terms)
    scored_hits: list[tuple[_SearchHit, float, int, str]] = []
    for content_chunk, content_item, _sql_keyword_score in rows:
        score = _normalize_keyword_score(
            _keyword_score(
                content_item,
                content_chunk,
                terms,
                entity_terms=entity_terms,
                weights=weights,
            )
        )
        if score >= _KEYWORD_MINIMUM_MATCH_SCORE:
            scored_hits.append(
                (
                    _SearchHit(
                        chunk_id=content_chunk.id,
                        content_item_id=content_item.id,
                        score=score,
                        matched_by="keyword",
                        keyword_score=score,
                    ),
                    _datetime_sort_value(content_item.created_at),
                    content_chunk.chunk_index,
                    str(content_chunk.id),
                )
            )
    scored_hits.sort(key=lambda item: (-item[0].score, -item[1], item[2], item[3]))
    return [hit for hit, _, _, _ in scored_hits[:limit]]


def _merge_hits(
    *,
    vector_hits: list[VectorSearchHit],
    keyword_hits: list[_SearchHit],
) -> list[_SearchHit]:
    merged: dict[UUID, _SearchHit] = {}

    for vector_hit in vector_hits:
        if not _vector_score_meets_threshold(vector_hit.score):
            continue
        score = _normalize_vector_score(vector_hit.score)
        _merge_hit(
            merged,
            _SearchHit(
                chunk_id=vector_hit.chunk_id,
                content_item_id=vector_hit.content_item_id,
                score=score,
                matched_by="vector",
                vector_score=score,
            ),
        )
    for keyword_hit in keyword_hits:
        _merge_hit(merged, keyword_hit)

    return list(merged.values())


def _sort_hits_by_score(hits: list[_SearchHit]) -> list[_SearchHit]:
    return sorted(
        hits, key=lambda hit: (hit.score, hit.vector_score or 0.0), reverse=True
    )


def _merge_hit(merged: dict[UUID, _SearchHit], incoming: _SearchHit) -> None:
    incoming = _normalize_search_hit(incoming)
    key = incoming.chunk_id
    existing = merged.get(key)
    if existing is None:
        merged[key] = incoming
        return

    content_item_id = _preferred_content_item_id(existing, incoming)
    vector_score = _max_optional(existing.vector_score, incoming.vector_score)
    keyword_score = _max_optional(existing.keyword_score, incoming.keyword_score)
    if existing.matched_by == incoming.matched_by:
        merged[key] = _SearchHit(
            chunk_id=incoming.chunk_id,
            content_item_id=content_item_id,
            score=max(existing.score, incoming.score),
            matched_by=existing.matched_by,
            vector_score=vector_score,
            keyword_score=keyword_score,
        )
        return

    merged[key] = _SearchHit(
        chunk_id=incoming.chunk_id,
        content_item_id=content_item_id,
        score=_hybrid_score(vector_score=vector_score, keyword_score=keyword_score),
        matched_by="hybrid",
        vector_score=vector_score,
        keyword_score=keyword_score,
    )


def _preferred_content_item_id(existing: _SearchHit, incoming: _SearchHit) -> UUID | None:
    if existing.matched_by == "keyword" and existing.content_item_id is not None:
        return existing.content_item_id
    if incoming.matched_by == "keyword" and incoming.content_item_id is not None:
        return incoming.content_item_id
    return existing.content_item_id or incoming.content_item_id


def _normalize_search_hit(hit: _SearchHit) -> _SearchHit:
    if hit.matched_by == "vector":
        vector_score = _normalize_vector_score(
            hit.vector_score if hit.vector_score is not None else hit.score
        )
        return _SearchHit(
            chunk_id=hit.chunk_id,
            content_item_id=hit.content_item_id,
            score=vector_score,
            matched_by="vector",
            vector_score=vector_score,
            keyword_score=hit.keyword_score,
        )
    if hit.matched_by == "keyword":
        keyword_score = _normalize_keyword_score(
            hit.keyword_score if hit.keyword_score is not None else hit.score
        )
        return _SearchHit(
            chunk_id=hit.chunk_id,
            content_item_id=hit.content_item_id,
            score=0.85 * keyword_score,
            matched_by="keyword",
            vector_score=hit.vector_score,
            keyword_score=keyword_score,
        )

    hybrid_vector_score: float | None = (
        _normalize_vector_score(hit.vector_score) if hit.vector_score is not None else None
    )
    hybrid_keyword_score: float | None = (
        _normalize_keyword_score(hit.keyword_score) if hit.keyword_score is not None else None
    )
    score = (
        _hybrid_score(vector_score=hybrid_vector_score, keyword_score=hybrid_keyword_score)
        if hybrid_vector_score is not None or hybrid_keyword_score is not None
        else _clamp_unit_score(hit.score)
    )
    return _SearchHit(
        chunk_id=hit.chunk_id,
        content_item_id=hit.content_item_id,
        score=score,
        matched_by="hybrid",
        vector_score=hybrid_vector_score,
        keyword_score=hybrid_keyword_score,
    )


def _normalize_vector_score(score: float) -> float:
    return _clamp_unit_score(score)


def _vector_score_meets_threshold(
    score: float | None,
    threshold: float = DEFAULT_VECTOR_SCORE_THRESHOLD,
) -> bool:
    return score is not None and not math.isnan(score) and score >= threshold


def _normalize_keyword_score(score: float) -> float:
    return _clamp_unit_score(score)


def _clamp_unit_score(score: float) -> float:
    if math.isnan(score):
        return 0.0
    return min(max(score, 0.0), 1.0)


def _hybrid_score(*, vector_score: float | None, keyword_score: float | None) -> float:
    vector = vector_score or 0.0
    keyword = keyword_score or 0.0
    # Keep semantic similarity, discount lexical-only evidence, and reward agreement
    # proportionally rather than letting any weak keyword hit saturate the score.
    return min(max(vector, 0.85 * keyword) + 0.1 * min(vector, keyword), 1.0)


def _max_optional(left: float | None, right: float | None) -> float | None:
    if left is None:
        return right
    if right is None:
        return left
    return max(left, right)


def _keyword_match(field: Any, term: str) -> Any:
    # Contiguous CJK literals have no case/word-boundary variation. LIKE avoids
    # invoking the regex engine for each long transcript without changing matches.
    if all("\u3400" <= char <= "\u9fff" for char in term):
        return field.contains(term, autoescape=True)
    return field.op("~*")(term_pattern(term))


def _keyword_prefilter(field: Any, term: str) -> Any:
    if all("\u3400" <= char <= "\u9fff" for char in term):
        return field.contains(term, autoescape=True)
    # A necessary substring only: exact regex boundaries are checked afterwards.
    escaped = term.replace("/", "//").replace("%", "/%").replace("_", "/_")
    return field.ilike("%" + "%".join(escaped.split()) + "%", escape="/")


def _keyword_seed_terms(
    terms: Sequence[str], *, entity_terms: Sequence[str] = ()
) -> list[str]:
    """Keep a necessary condition for reaching the existing lexical threshold.

    A term contributes at most weight / max(sum(weights), 1). Excluded terms
    together must remain strictly below the acceptance threshold. They still
    participate in final scoring. Entity boosts require retaining every term.
    """
    if entity_terms:
        return list(terms)
    weights = term_weights(terms)
    budget = _KEYWORD_MINIMUM_MATCH_SCORE * max(sum(weights), 1.0)
    excluded: set[int] = set()
    total = 0.0
    for index in sorted(range(len(terms)), key=lambda i: (weights[i], i)):
        if total + weights[index] >= budget - 1e-12:
            break
        total += weights[index]
        excluded.add(index)
    return [term for index, term in enumerate(terms) if index not in excluded]


def _keyword_candidate_limit(limit: int) -> int:
    return min(max(limit * 20, 500), 1000)


def _keyword_score_sql_expression(
    terms: Sequence[str], *, entity_terms: Sequence[str] = ()
) -> Any:
    weights = term_weights(terms)
    score_expr: Any = literal(0.0)
    for term, weight in zip(terms, weights, strict=True):
        # Descending weights make CASE equivalent to GREATEST, while avoiding
        # long-body regexes once the higher-weight title/summary already matches.
        score_expr = score_expr + weight * case(
            (_keyword_match(ContentItem.title, term), 0.50),
            (_keyword_match(ContentItem.summary_text, term), 0.30),
            (or_(
                _keyword_match(ContentChunk.display_text, term),
                _keyword_match(ContentChunk.embed_text, term),
            ), 0.20),
            (_keyword_match(sql_cast(ContentItem.tags, String), term), 0.10),
            else_=0.0,
        )
    score_expr = score_expr / (0.5 * max(sum(weights), 1.0))
    for term in entity_terms:
        score_expr = score_expr + (
            case((_keyword_match(ContentItem.title, term), 0.45), else_=0.0)
            + case((_keyword_match(sql_cast(ContentItem.tags, String), term), 0.35), else_=0.0)
        )
    return func.least(score_expr, 1.0)


def _datetime_sort_value(value: datetime) -> float:
    return _as_utc(value).timestamp()


def _hit_trace_summary(hit: _SearchHit) -> dict[str, Any]:
    return {
        "chunk_id": str(hit.chunk_id),
        "matched_by": hit.matched_by,
        "score": hit.score,
        "vector_score": hit.vector_score,
        "keyword_score": hit.keyword_score,
    }


async def _hydrate_and_rank_evidence(
    session: AsyncSession,
    *,
    hits: list[_SearchHit],
    filters: SearchFilters,
    top_k: int,
    snippet_terms: Sequence[str],
    max_per_content: int = 1,
    query_text: str = "",
    chunk_texts_out: dict[str, str] | None = None,
) -> list[EvidenceObject]:
    if not hits:
        return []

    hits = [hit for hit in hits if _hit_has_acceptable_evidence_score(hit)]
    if not hits:
        return []

    chunk_ids = [hit.chunk_id for hit in hits]
    hit_rank_by_chunk_id = {hit.chunk_id: index for index, hit in enumerate(hits)}
    thread_root = aliased(ContentItem)
    stmt = (
        select(
            ContentChunk,
            ContentItem,
            SourceSite.name,
            Author.display_name,
            thread_root.summary_text,
        )
        .options(defer(ContentItem.metadata_json), defer(ContentItem.raw_text),
                 defer(ContentItem.cleaned_text))
        .join(ContentItem, ContentChunk.content_item_id == ContentItem.id)
        .join(SourceSite, ContentItem.source_site_id == SourceSite.id)
        .outerjoin(Author, ContentItem.author_id == Author.id)
        .outerjoin(thread_root, ContentItem.thread_root_id == thread_root.id)
        .where(
            ContentChunk.id.in_(chunk_ids),
            _searchable_chunk_predicate(),
            *_content_filter_clauses(filters),
        )
    )
    rows = (await session.execute(stmt)).all()
    row_by_chunk_id = {row[0].id: row for row in rows}
    repair_ids = {row[1].id for row in rows if row[1].item_type == "repair_guide"}
    repair_metadata: dict[UUID, dict[str, Any]] = dict((await session.execute(
        select(ContentItem.id, ContentItem.metadata_json).where(ContentItem.id.in_(repair_ids))
    )).tuples().all()) if repair_ids else {}
    wanted_devices = (
        query_devices(
            query_text,
            [m.get("ifixit", {}).get("category_raw", "") for m in repair_metadata.values()],
        )
        if query_text and repair_ids
        else set()
    )
    video_ids = {row[1].id for row in rows if row[1].item_type == "video_description"}
    descriptions: dict[UUID, str] = dict((await session.execute(
        select(ContentItem.id, ContentItem.cleaned_text).where(ContentItem.id.in_(video_ids))
    )).tuples().all()) if video_ids else {}

    evidence: list[EvidenceObject] = []
    for hit in hits:
        row = row_by_chunk_id.get(hit.chunk_id)
        if row is None:
            continue
        content_chunk = typing_cast(ContentChunk, row[0])
        content_item = typing_cast(ContentItem, row[1])
        if content_item.item_type == "repair_guide" and wanted_devices:
            category = (
                repair_metadata.get(content_item.id, {}).get("ifixit", {}).get("category_raw", "")
            )
            if device_identity(category) not in wanted_devices:
                continue
        source_site_name = typing_cast(str, row[2])
        author_name = typing_cast(str | None, row[3])
        thread_summary = typing_cast(str | None, row[4])
        if hit.content_item_id is not None and hit.content_item_id != content_item.id:
            continue
        is_video = content_item.item_type == "video_description"
        provenance = content_chunk.chunk_metadata_json or {}
        if provenance.get("forum_item_layout") != "topic-v1":
            provenance = {}
        post_published_at = provenance.get("published_at")
        if post_published_at:
            post_published_at = datetime.fromisoformat(post_published_at.replace("Z", "+00:00"))
        evidence.append(
            EvidenceObject(
                chunk_id=content_chunk.id,
                content_item_id=content_item.id,
                raw_page_id=(
                    _uuid_from_payload(provenance, "raw_page_id") or content_item.raw_page_id
                ),
                source_site_id=content_item.source_site_id,
                title=content_item.title,
                snippet=_snippet(content_chunk.display_text, terms=snippet_terms),
                canonical_url=provenance.get("canonical_url") or content_item.canonical_url,
                source_site_name=source_site_name,
                author_name=provenance.get("author_name") or author_name,
                published_at=post_published_at or content_item.published_at,
                item_type=content_item.item_type,
                score=hit.score,
                vector_score=hit.vector_score,
                keyword_score=hit.keyword_score,
                matched_by=hit.matched_by,
                thread_summary=thread_summary,
                video_url=content_item.canonical_url if is_video else None,
                description_text=descriptions.get(content_item.id) if is_video else None,
            )
        )

    evidence.sort(
        key=lambda item: (-item.score, hit_rank_by_chunk_id.get(item.chunk_id, len(hits)))
    )
    # Filter and diversify before top_k. Otherwise a long video's chunks occupy
    # the whole shortlist, and deduplication later cannot recover lost sources.
    if filters.item_type == "video_description":
        evidence = [
            item for item in evidence
            if not (item.description_text or "").startswith("视频内容与无人机无关")
        ]
        max_per_content = 1
    selected: list[EvidenceObject] = []
    counts: dict[UUID, int] = {}
    seen_chunks: set[UUID] = set()
    for allowance in range(1, max_per_content + 1):
        for item in evidence:
            if counts.get(item.content_item_id, 0) != allowance - 1:
                continue
            if item.chunk_id in seen_chunks:
                continue
            seen_chunks.add(item.chunk_id)
            row = row_by_chunk_id[item.chunk_id]
            content_chunk = typing_cast(ContentChunk, row[0])
            content_item = typing_cast(ContentItem, row[1])
            if chunk_texts_out is not None:
                chunk_texts_out[str(content_chunk.id)] = content_chunk.display_text
            if content_item.item_type == "repair_guide":
                images = images_for_chunk(
                    content_item,
                    content_chunk,
                    metadata=repair_metadata.get(content_item.id, {}),
                )
                if images:
                    item = item.model_copy(update={"images": images})
            selected.append(item)
            counts[item.content_item_id] = allowance
            if len(selected) >= top_k:
                return selected
    return selected


def _keyword_score(
    content_item: ContentItem,
    content_chunk: ContentChunk,
    terms: Sequence[str],
    *,
    entity_terms: Sequence[str] = (),
    weights: Sequence[float] | None = None,
) -> float:
    term_weight_values = term_weights(terms) if weights is None else weights
    chunk_text: str | None = None
    score = 0.0
    for term, weight in zip(terms, term_weight_values, strict=True):
        if matches_term(content_item.title, term):
            term_score = 0.50
        elif matches_term(content_item.summary_text, term):
            term_score = 0.30
        else:
            if chunk_text is None:
                chunk_text = f"{content_chunk.display_text}\n{content_chunk.embed_text}"
            if matches_term(chunk_text, term):
                term_score = 0.20
            elif any(matches_term(tag, term) for tag in content_item.tags):
                term_score = 0.10
            else:
                term_score = 0.0
        score += weight * term_score
    if score == 0.0:
        return 0.0
    score /= 0.5 * max(sum(term_weight_values), 1.0)
    for term in entity_terms:
        if matches_term(content_item.title, term):
            score += 0.45
        if any(matches_term(tag, term) for tag in content_item.tags):
            score += 0.35
    return min(score, 1.0)


def _hit_has_acceptable_evidence_score(hit: _SearchHit) -> bool:
    if hit.matched_by in ("keyword", "graph"):
        return True
    if hit.matched_by == "hybrid" and hit.keyword_score is not None:
        return True
    return _vector_score_meets_threshold(hit.vector_score)


def _searchable_chunk_predicate() -> Any:
    """Return the shared chunk-level predicate for retrieval candidates.

    Pending, successful, and failed chunks remain searchable for keyword fallback and stale
    vector hydration. Only chunks explicitly marked obsolete are hidden from evidence.
    """
    return ContentChunk.embed_status != _OBSOLETE_EMBED_STATUS


def _content_filter_clauses(filters: SearchFilters) -> list[Any]:
    clauses: list[Any] = []
    if filters.source_site_id is not None:
        clauses.append(ContentItem.source_site_id == filters.source_site_id)
    if filters.item_type is not None:
        clauses.append(ContentItem.item_type == filters.item_type)
    if filters.language is not None:
        clauses.append(ContentItem.language == filters.language)
    if filters.tags:
        clauses.append(ContentItem.tags.contains(filters.tags))
    if filters.published_after is not None:
        clauses.append(ContentItem.published_at >= filters.published_after)
    if filters.published_before is not None:
        clauses.append(ContentItem.published_at <= filters.published_before)
    return clauses


def _vector_filter_payload(filters: SearchFilters) -> dict[str, Any]:
    payload: dict[str, Any] = {}
    if filters.source_site_id is not None:
        payload["source_site_id"] = str(filters.source_site_id)
    if filters.item_type is not None:
        payload["item_type"] = filters.item_type
    if filters.language is not None:
        payload["language"] = filters.language
    if filters.tags:
        payload["tags"] = list(filters.tags)
    if filters.published_after is not None:
        payload["published_after"] = filters.published_after
    if filters.published_before is not None:
        payload["published_before"] = filters.published_before
    return payload


_QDRANT_SCORE_THRESHOLD_CACHE: dict[Any, bool] = {}


def _qdrant_search_supports_score_threshold(search_method: Any) -> bool:
    key = getattr(search_method, "__func__", search_method)
    cached = _QDRANT_SCORE_THRESHOLD_CACHE.get(key)
    if cached is not None:
        return cached
    try:
        supported = "score_threshold" in inspect.signature(search_method).parameters
    except (TypeError, ValueError):
        supported = False
    _QDRANT_SCORE_THRESHOLD_CACHE[key] = supported
    return supported


def _qdrant_filter(filters: dict[str, Any]) -> qdrant_models.Filter | None:
    conditions: list[qdrant_models.Condition] = []
    for key in ("source_site_id", "item_type", "language"):
        value = filters.get(key)
        if isinstance(value, str) and value:
            condition = qdrant_models.FieldCondition(
                key=key, match=qdrant_models.MatchValue(value=value)
            )
            if key == "item_type":
                # Older video vectors lack item_type. Let them reach hydration,
                # where PostgreSQL always enforces the authoritative type filter.
                conditions.append(qdrant_models.Filter(should=[
                    condition,
                    qdrant_models.IsEmptyCondition(
                        is_empty=qdrant_models.PayloadField(key=key)
                    ),
                ]))
            else:
                conditions.append(condition)
    tags = filters.get("tags")
    if isinstance(tags, list):
        for tag in tags:
            if isinstance(tag, str) and tag:
                conditions.append(
                    qdrant_models.FieldCondition(
                        key="tags",
                        match=qdrant_models.MatchValue(value=tag),
                    )
                )
    published_after = _coerce_datetime(filters.get("published_after"))
    published_before = _coerce_datetime(filters.get("published_before"))
    if published_after is not None or published_before is not None:
        conditions.append(
            qdrant_models.FieldCondition(
                key="published_at",
                range=qdrant_models.DatetimeRange(
                    gte=published_after,
                    lte=published_before,
                ),
            )
        )
    if not conditions:
        return None
    return qdrant_models.Filter(must=conditions)


def _memory_payload_matches(payload: Mapping[str, Any], filters: Mapping[str, Any]) -> bool:
    for key in ("source_site_id", "item_type", "language"):
        expected = filters.get(key)
        if key == "item_type" and payload.get(key) in (None, []):
            continue
        if expected is not None and payload.get(key) != expected:
            return False
    expected_tags = filters.get("tags")
    if isinstance(expected_tags, list) and expected_tags:
        payload_tags = payload.get("tags")
        if not isinstance(payload_tags, list):
            return False
        if not all(tag in payload_tags for tag in expected_tags):
            return False

    published_after = _coerce_datetime(filters.get("published_after"))
    published_before = _coerce_datetime(filters.get("published_before"))
    if published_after is not None or published_before is not None:
        published_at = _coerce_datetime(payload.get("published_at"))
        if published_at is None:
            return False
        if published_after is not None and published_at < published_after:
            return False
        if published_before is not None and published_at > published_before:
            return False
    return True


def _coerce_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return _as_utc(value)
    if isinstance(value, str) and value.strip():
        try:
            return _as_utc(datetime.fromisoformat(value.replace("Z", "+00:00")))
        except ValueError:
            return None
    return None


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _normalized_terms(*, keyword_terms: Sequence[str], raw_query: str) -> list[str]:
    return lexical_terms(keyword_terms, raw_query)


def _dedupe_terms(terms: Sequence[str]) -> list[str]:
    """Remove whitespace and duplicates while preserving order."""
    seen: set[str] = set()
    deduped: list[str] = []
    for term in terms:
        stripped = term.strip()
        if not stripped or stripped in seen:
            continue
        seen.add(stripped)
        deduped.append(stripped)
    return deduped


def _ilike_pattern(term: str) -> str:
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _snippet(text: str, *, terms: Sequence[str] = (), max_chars: int = 300) -> str:
    collapsed = " ".join(text.split())
    if len(collapsed) <= max_chars:
        return collapsed

    folded = collapsed.casefold()
    match_index = min(
        (
            index
            for term in terms
            if term and (index := folded.find(term.casefold())) >= 0
        ),
        default=-1,
    )
    if match_index >= 0:
        start = max(0, match_index - max_chars // 2)
        end = min(len(collapsed), start + max_chars)
        start = max(0, end - max_chars)
        snippet = collapsed[start:end].strip()
        if start > 0:
            snippet = f"…{snippet.lstrip()}"
        if end < len(collapsed):
            snippet = f"{snippet.rstrip()}…"
        return snippet

    return f"{collapsed[: max_chars - 1].rstrip()}…"


def _uuid_from_payload(payload: Mapping[str, Any], key: str) -> UUID | None:
    value = payload.get(key)
    if not isinstance(value, str):
        return None
    return _uuid_from_str(value)


def _uuid_from_str(value: str) -> UUID | None:
    try:
        return UUID(value)
    except ValueError:
        return None


def _cosine_similarity(left: Sequence[float], right: Sequence[float]) -> float:
    if len(left) != len(right):
        return 0.0
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if left_norm == 0.0 or right_norm == 0.0:
        return 0.0
    dot_product = sum(
        left_value * right_value for left_value, right_value in zip(left, right, strict=False)
    )
    return dot_product / (left_norm * right_norm)


def _is_memory_url(url: str) -> bool:
    return url == ":memory:" or url.startswith("memory://")
