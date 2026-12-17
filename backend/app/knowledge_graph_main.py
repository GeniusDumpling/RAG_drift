"""Standalone unified read API, including native document image retrieval."""

from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.document_graph import router as documents
from app.api.forum_graph import router as forums
from app.api.knowledge_graph import router
from app.services.embeddings import close_shared_embedding_clients
from app.services.graph_storage import close_shared_graph_resources
from app.services.retrieval import close_shared_qdrant_clients


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    try:
        yield
    finally:
        close_shared_graph_resources()
        close_shared_qdrant_clients()
        close_shared_embedding_clients()


app = FastAPI(title="Unified Knowledge Graph API", version="1.0", lifespan=_lifespan)
app.include_router(router)
app.include_router(documents)
app.include_router(forums)
