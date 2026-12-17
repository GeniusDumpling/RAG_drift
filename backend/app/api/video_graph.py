import logging
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.deps import get_session
from app.core.config import get_settings
from app.schemas.video_graph import (
    Assertion,
    EntityType,
    GraphData,
    GraphRetrieveRequest,
    GraphRetrieveResponse,
)
from app.services.graph_display import DEFAULT_MIN_COMPONENT_SIZE
from app.services.graph_storage import get_shared_sync_engine

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/video-graph", tags=["video-graph"])
SessionDep = Annotated[AsyncSession, Depends(get_session)]


async def _query(session: Any, callback: Any, *, need_source_db: bool = False) -> Any:
    settings = get_settings()

    def query_neo4j():
        from neo4j.exceptions import Neo4jError, ServiceUnavailable

        from app.services.video_graph.queries import GraphQueries
        from app.services.video_graph.storage import GraphStore

        try:
            with GraphStore(settings) as store:
                store.ensure_ready()
                service = GraphQueries(store)
                if need_source_db:
                    engine = get_shared_sync_engine(settings.sync_database_url)
                    with Session(engine) as source:
                        return callback(source, service)
                return callback(None, service)
        except (Neo4jError, ServiceUnavailable, ValueError) as exc:
            logger.warning("Video graph query failed: %s", exc)
            raise HTTPException(
                status_code=503, detail="Neo4j 图谱不可用，请检查连接及迁移状态"
            ) from exc

    return await run_in_threadpool(query_neo4j)


@router.get("/overview")
async def overview() -> Any:
    return await _query(None, lambda sync, service: service.overview(sync), need_source_db=True)


@router.get("/entities")
async def entities(
    q: str = "",
    entity_type: EntityType | None = None,
    content_item_id: uuid.UUID | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> Any:
    return await _query(
        None,
        lambda sync, service: service.list_entities(
            sync,
            q=q,
            entity_type=entity_type,
            content_id=content_item_id,
            limit=limit,
            offset=offset,
        ),
    )


@router.get("/graph", response_model=GraphData)
async def graph(
    entity_id: uuid.UUID | None = None,
    content_item_id: uuid.UUID | None = None,
    q: str = "",
    entity_type: EntityType | None = None,
    assertion: Assertion | None = None,
    hops: int = Query(default=1, ge=1, le=2),
    max_nodes: int = Query(default=300, ge=2, le=500),
    max_edges: int = Query(default=500, ge=1, le=1000),
    min_component_size: int | None = Query(
        default=None,
        ge=0,
        le=50,
        description="隐藏少于指定节点数的独立子图；默认 5，full 模式未指定时为 0；0 关闭筛选",
    ),
    full: bool = Query(default=False, description="返回当前筛选范围内的完整有效图谱，不截断数量"),
) -> Any:
    if min_component_size is None:
        min_component_size = 0 if full else DEFAULT_MIN_COMPONENT_SIZE
    return await _query(
        None,
        lambda sync, service: service.get_graph(
            sync,
            entity_id=entity_id,
            content_id=content_item_id,
            q=q,
            entity_type=entity_type,
            assertion=assertion,
            hops=hops,
            max_nodes=None if full else max_nodes,
            max_edges=None if full else max_edges,
            min_component_size=min_component_size,
        ),
    )


@router.get("/relations/{relation_id}/evidence")
async def evidence(
    relation_id: uuid.UUID,
    content_item_id: uuid.UUID | None = None,
    assertion: Assertion | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> Any:
    return await _query(
        None,
        lambda sync, service: service.relation_evidence(
            sync,
            relation_id,
            content_id=content_item_id,
            assertion=assertion,
            limit=limit,
            offset=offset,
        ),
    )


@router.get("/videos/{content_id}/status")
async def video_status(content_id: uuid.UUID) -> Any:
    result = await _query(
        None, lambda sync, service: service.video_status(sync, content_id), need_source_db=True
    )
    if result is None:
        raise HTTPException(status_code=404, detail="找不到视频")
    return result


@router.post("/retrieve", response_model=GraphRetrieveResponse)
async def retrieve(payload: GraphRetrieveRequest, session: SessionDep) -> Any:
    from app.services.graph_retrieval import retrieve_graph_context

    try:
        return await retrieve_graph_context(session, payload, get_settings())
    except Exception as exc:
        logger.exception("Video graph retrieve failed")
        raise HTTPException(status_code=503, detail="图谱检索暂不可用") from exc
