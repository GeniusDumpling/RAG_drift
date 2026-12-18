"""Unified video/document graph retrieval with per-source evidence."""

import logging

from fastapi import APIRouter, HTTPException, Query
from starlette.concurrency import run_in_threadpool

from app.core.config import get_settings
from app.services.knowledge_graph import queries
from app.services.knowledge_graph.storage import UnifiedGraphStore

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/knowledge-graph", tags=["knowledge-graph"])


async def _query(callback):
    def run():
        try:
            with UnifiedGraphStore(get_settings()) as store:
                return callback(store)
        except HTTPException:
            raise
        except Exception as exc:
            logger.exception("Unified knowledge graph query failed")
            raise HTTPException(status_code=503, detail="统一图谱或来源证据暂不可用") from exc

    return await run_in_threadpool(run)


@router.get("/sources")
async def sources(source_type: str | None = None):
    return await _query(lambda store: dict(items=queries.sources(store, source_type)))


@router.get("/verify")
async def verify(source_id: str = Query(min_length=1, max_length=300)):
    return await _query(lambda store: queries.verify(store, source_id))


@router.get("/alignment")
async def alignment_status():
    return await _query(queries.alignment_status)


@router.get("/entities")
async def canonical_entities(
    q: str = Query(default="", max_length=1000),
    entity_type: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
):
    return await _query(
        lambda store: queries.canonical_entities(
            store,
            q,
            entity_type=entity_type,
            limit=limit,
            offset=offset,
        )
    )


@router.get("/retrieve")
async def retrieve(
    q: str = Query(default="", max_length=1000),
    source_type: str | None = None,
    source_id: str | None = None,
    entity_id: str | None = None,
    predicate: str | None = None,
    use_alignment: bool = True,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):
    return await _query(
        lambda store: queries.retrieve(
            store,
            q,
            source_type=source_type,
            source_id=source_id,
            entity_id=entity_id,
            predicate=predicate,
            use_alignment=use_alignment,
            limit=limit,
            offset=offset,
        )
    )
