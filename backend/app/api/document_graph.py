"""Read-only multimodal document graph APIs; images are served from validated assets."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from app.core.config import get_settings
from app.schemas.video_graph import GraphData
from app.services.document_graph import queries, semantic
from app.services.document_graph.display import DocumentDisplay
from app.services.document_graph.storage import DocumentGraphStore
from app.services.embeddings import build_embedding_service

router = APIRouter(prefix="/document-graph", tags=["document-graph"])
Digest = Annotated[str, Query(min_length=64, max_length=64, pattern="^[a-f0-9]{64}$")]


async def _query(callback):
    def run():
        try:
            with DocumentGraphStore(get_settings()) as store:
                return callback(store)
        except HTTPException:
            raise
        except LookupError as exc:
            raise HTTPException(status_code=404, detail="资源不存在") from exc
        except ValueError as exc:
            raise HTTPException(status_code=503, detail="文档图谱或图文资源不可用") from exc
        except Exception as exc:
            raise HTTPException(status_code=503, detail="Neo4j 文档图谱暂不可用") from exc

    return await run_in_threadpool(run)


@router.get("/retrieve")
async def retrieve(
    q: str = Query(default="", max_length=1000),
    source_id: Digest | None = None,
    limit: int = Query(default=10, ge=1, le=100),
):
    return await _query(lambda store: queries.retrieve(store, q, source_id=source_id, limit=limit))


def _vector_index_or_reason(settings):
    qdrant_url = settings.document_graph_qdrant_url or settings.qdrant_url
    if not qdrant_url:
        return None, "missing_qdrant_url"
    try:
        embedding = build_embedding_service(settings)
    except ValueError as exc:
        return None, f"embedding_unavailable:{type(exc).__name__}"
    return (
        semantic.DocumentGraphVectorIndex(
            qdrant_url, settings.document_graph_qdrant_collection, embedding, timeout=3
        ),
        None,
    )


@router.get("/hybrid-retrieve")
async def hybrid_retrieve(
    q: str = Query(default="", max_length=1000),
    source_id: Digest | None = None,
    limit: int = Query(default=10, ge=1, le=100),
    expand_entities: bool = True,
    hydrate_parent: bool = True,
):
    settings = get_settings()

    def run(store):
        vector_index, reason = _vector_index_or_reason(settings)
        try:
            result = semantic.hybrid_retrieve(
                store,
                q,
                vector_index=vector_index,
                source_id=source_id,
                limit=limit,
                expand_entities=expand_entities,
                hydrate_parent=hydrate_parent,
                document_database_url=settings.document_database_url,
            )
            if reason:
                result["trace"]["fallback_reason"] = reason
            return result
        except ValueError:
            raise
        except Exception as exc:
            if vector_index is None:
                raise
            result = semantic.hybrid_retrieve(
                store,
                q,
                vector_index=None,
                source_id=source_id,
                limit=limit,
                expand_entities=expand_entities,
                hydrate_parent=hydrate_parent,
                document_database_url=settings.document_database_url,
            )
            result["trace"]["fallback_reason"] = f"vector_backend_error:{type(exc).__name__}"
            return result

    return await _query(run)


@router.get("/status")
async def status(source_id: Digest):
    def inspect(store):
        row = store.status(source_id)
        if not row:
            raise HTTPException(status_code=404, detail="找不到文档图谱")
        return dict(
            source_id=source_id,
            title=row["s"].get("title"),
            model=row["s"].get("model"),
            withdrawn=bool(row["s"].get("withdrawn")),
            active_build_id=row["s"].get("active_build_id"),
            desired_status=row["d"].get("status") if row.get("d") else None,
            verification=queries.verify(store, source_id),
        )

    return await _query(inspect)


@router.get("/assets/{source_id}/{asset_id}")
async def image_asset(source_id: str, asset_id: str):
    import re

    if not all(re.fullmatch("[a-f0-9]{64}", v) for v in [source_id, asset_id]):
        raise HTTPException(status_code=404, detail="资源不存在")
    path, record = await _query(lambda store: queries.asset(store, source_id, asset_id))
    return FileResponse(
        path, media_type=record["mime_type"], headers={"ETag": f'"{record["sha256"]}"'}
    )


def _display_source_id(source_id: str | None) -> str | None:
    return source_id or get_settings().document_graph_display_source_id or None


@router.get("/overview")
async def overview(source_id: Digest | None = None):
    sid = _display_source_id(source_id)
    return await _query(lambda store: DocumentDisplay(store, source_id=sid).overview())


@router.get("/entities")
async def entities(
    q: str = Query(default="", max_length=1000),
    entity_type: str | None = None,
    source_id: Digest | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):
    sid = _display_source_id(source_id)
    return await _query(
        lambda store: DocumentDisplay(store, source_id=sid).list_entities(
            q, entity_type, limit, offset
        )
    )


@router.get("/graph", response_model=GraphData)
async def graph(
    q: str = Query(default="", max_length=1000),
    entity_id: str | None = None,
    entity_type: str | None = None,
    source_id: Digest | None = None,
    hops: int = Query(default=1, ge=1, le=2),
    max_nodes: int = Query(default=300, ge=2, le=500),
    max_edges: int = Query(default=500, ge=1, le=1000),
    full: bool = False,
    min_component_size: int = Query(default=0, ge=0, le=50),
):
    sid = _display_source_id(source_id)
    return await _query(
        lambda store: DocumentDisplay(store, source_id=sid).graph(
            q=q,
            entity_id=entity_id,
            entity_type=entity_type,
            hops=hops,
            max_nodes=max_nodes,
            max_edges=max_edges,
            full=full,
            min_component_size=min_component_size,
        )
    )


@router.get("/facts/{fact_id}/evidence")
async def fact_evidence(
    fact_id: str,
    source_id: Digest | None = None,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):
    sid = _display_source_id(source_id)
    return await _query(
        lambda store: DocumentDisplay(store, source_id=sid).evidence(
            fact_id, limit=limit, offset=offset
        )
    )
