from typing import Any, cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.contracts import QueryOptimizationResponse
from app.models.search import AgentCall, SearchQuery


class SearchRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create_search_query(
        self,
        *,
        raw_query: str,
        filter_json: dict[str, Any],
        mode: str,
        top_k: int,
        commit: bool = True,
    ) -> SearchQuery:
        search_query = SearchQuery(
            raw_query=raw_query,
            filter_json=filter_json,
            mode=mode,
            top_k=top_k,
            used_agent=False,
            optimized_query_text=None,
            keyword_terms_json=[],
            entity_hints_json=[],
            time_hints_json={},
            result_summary_json={},
            query_trace_json={},
            result_count=None,
        )
        self.session.add(search_query)
        if commit:
            await self.session.commit()
        else:
            await self.session.flush()
        return search_query

    async def update_search_query_optimization(
        self,
        *,
        search_query_id: UUID,
        optimized: QueryOptimizationResponse,
        used_agent: bool,
        trace: dict[str, Any],
        search_query: SearchQuery | None = None,
        commit: bool = True,
    ) -> SearchQuery:
        target = search_query or await self.get_search_query(search_query_id)
        if target is None:
            raise ValueError(f"Search query not found: {search_query_id}")

        target.optimized_query_text = optimized.optimized_query_text
        target.keyword_terms_json = list(optimized.keyword_terms)
        target.entity_hints_json = list(optimized.entity_hints)
        target.time_hints_json = dict(optimized.time_hints_json)
        target.used_agent = used_agent
        target.query_trace_json = dict(trace)
        target.result_summary_json = {
            "query_intent": optimized.query_intent,
            "confidence": optimized.confidence,
        }
        if commit:
            await self.session.commit()
        return target

    async def update_search_query_retrieval(
        self,
        *,
        search_query_id: UUID,
        result_count: int,
        retrieval_trace: dict[str, Any],
        search_query: SearchQuery | None = None,
        commit: bool = True,
    ) -> SearchQuery:
        target = search_query or await self.get_search_query(search_query_id)
        if target is None:
            raise ValueError(f"Search query not found: {search_query_id}")

        target.query_trace_json = {
            **dict(target.query_trace_json),
            "retrieval": dict(retrieval_trace),
        }
        target.result_summary_json = {
            **dict(target.result_summary_json),
            "result_count": result_count,
            "retrieval": dict(retrieval_trace),
        }
        target.result_count = result_count
        if commit:
            await self.session.commit()
        return target

    async def get_search_query(self, search_query_id: UUID) -> SearchQuery | None:
        return cast(
            SearchQuery | None,
            await self.session.scalar(select(SearchQuery).where(SearchQuery.id == search_query_id)),
        )

    async def record_generation(
        self,
        search_query_id: UUID,
        *,
        answer: str,
        generation: dict[str, Any],
        supporting_evidence: list[dict[str, Any]],
        search_query: SearchQuery | None = None,
        commit: bool = True,
    ) -> SearchQuery:
        query = search_query or await self.get_search_query(search_query_id)
        if query is None:
            raise ValueError("Search query not found")
        query.query_trace_json = {**query.query_trace_json, "generation": generation}
        query.result_summary_json = {
            **query.result_summary_json,
            "answer": answer,
            "generation": generation,
            "supporting_evidence": supporting_evidence,
        }
        if commit:
            await self.session.commit()
        return query


async def create_agent_call(
    session: AsyncSession,
    *,
    agent_role: str,
    caller: str,
    status: str,
    input_summary_json: dict[str, Any],
    output_summary_json: dict[str, Any],
    related_crawl_run_id: UUID | None = None,
    related_raw_page_id: UUID | None = None,
    related_content_item_id: UUID | None = None,
    related_search_query_id: UUID | None = None,
    latency_ms: int | None = None,
    error_message: str | None = None,
    request_schema_version: str = "agent_call.v1",
    response_schema_version: str = "agent_call.v1",
) -> AgentCall:
    agent_call = AgentCall(
        agent_role=agent_role,
        caller=caller,
        related_crawl_run_id=related_crawl_run_id,
        related_raw_page_id=related_raw_page_id,
        related_content_item_id=related_content_item_id,
        related_search_query_id=related_search_query_id,
        request_schema_version=request_schema_version,
        response_schema_version=response_schema_version,
        status=status,
        input_summary_json=input_summary_json,
        output_summary_json=output_summary_json,
        latency_ms=latency_ms,
        error_message=error_message,
        trace_json={},
    )
    session.add(agent_call)
    await session.commit()
    return agent_call
