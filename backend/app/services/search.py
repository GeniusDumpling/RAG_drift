import asyncio
import logging
import re
from collections.abc import AsyncGenerator
from contextlib import aclosing
from time import perf_counter
from typing import Any

import anyio
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.client import AgentClient
from app.agents.contracts import QueryOptimizationResponse
from app.core.config import Settings, get_settings
from app.models.chat import ChatTurn
from app.repositories.chat import ChatRepository
from app.repositories.search import SearchRepository
from app.schemas.search import (
    AnswerRequest,
    AnswerResponse,
    EvidenceObject,
    GenerationInfo,
    SearchQueryRead,
    SearchRequest,
    SearchResponse,
)
from app.services.answer_context import AnswerContext, prepare_answer_context
from app.services.answer_generation import AnswerGenerationError, LLMAnswerClient
from app.services.answer_graph import merge_graph_evidence, recall_graph_evidence
from app.services.citation_check import validate_citations
from app.services.conversation_policy import (
    contextual_followup,
    conversation_fallback,
    conversation_intent,
    explicit_topic_switch,
)
from app.services.embeddings import EmbeddingService, build_embedding_service
from app.services.reranking import rerank_evidence
from app.services.retrieval import retrieve_evidence

_REAL_BUILD_EMBEDDING_SERVICE = build_embedding_service
logger = logging.getLogger(__name__)


class UnsupportedSearchModeError(ValueError):
    """Raised when a search-only route is asked to run an unsupported mode."""


class SearchService:
    def __init__(
        self,
        session: AsyncSession,
        *,
        settings: Settings | None = None,
        agent_client: AgentClient | None = None,
        embedding: EmbeddingService | None = None,
    ) -> None:
        self.session = session
        self.settings = settings or get_settings()
        self.agent_client = agent_client or AgentClient(
            provider=self.settings.llm_provider,
            timeout_seconds=self.settings.agent_timeout_seconds,
            settings=self.settings,
        )
        self._embedding = embedding

    @property
    def embedding(self) -> EmbeddingService:
        # Social messages must also work when retrieval credentials are unavailable.
        if self._embedding is None:
            if build_embedding_service is _REAL_BUILD_EMBEDDING_SERVICE:
                self._embedding = build_embedding_service(self.settings, online=True)
            else:
                self._embedding = build_embedding_service(self.settings)
        return self._embedding

    async def search(self, request: SearchRequest) -> SearchResponse:
        if request.mode != "search":
            raise UnsupportedSearchModeError("Use /answer for answer mode when it is available")

        query_orm, evidence, _ = await self._retrieve(request)
        return SearchResponse(query=SearchQueryRead.model_validate(query_orm), evidence=evidence)

    async def answer(self, request: AnswerRequest) -> AnswerResponse:
        completed: list[AnswerResponse] = []
        async with aclosing(self._stream_answer_internal(request, completed)) as events:
            async for _event in events:
                pass
        if completed:
            return completed[0]
        raise RuntimeError("Answer pipeline did not complete")

    async def stream_answer(self, request: AnswerRequest) -> AsyncGenerator[dict[str, Any], None]:
        async for event in self._stream_answer_internal(request, None):
            yield event

    async def _stream_answer_internal(
        self,
        request: AnswerRequest,
        completed_out: list[AnswerResponse] | None,
    ) -> AsyncGenerator[dict[str, Any], None]:
        started = perf_counter()
        repo = SearchRepository(self.session)
        chat = ChatRepository(self.session)
        turn: ChatTurn | None = None
        turn_id = None
        query_orm = None
        query: SearchQueryRead | None = None
        evidence: list[EvidenceObject] = []
        serialized_evidence: list[dict[str, Any]] = []
        text = ""
        generation_started: float | None = None
        generation = GenerationInfo(model=self.settings.llm_model)
        intent = conversation_intent(request.query)
        generation.response_mode = "conversation" if intent else "knowledge"
        generation.conversation_intent = intent
        finished = False
        try:
            history: list[dict[str, str]] = []
            if request.session_id is not None:
                turn = await chat.begin_turn(request.session_id, request.query)
                turn_id = turn.id
                if (
                    not intent
                    and not explicit_topic_switch(request.query)
                    and contextual_followup(request.query)
                ):
                    history = await chat.history(request.session_id)
            client = LLMAnswerClient(
                base_url=self.settings.base_url,
                api_key=self.settings.llm_api_key or "",
                model=self.settings.llm_model,
                timeout_seconds=self.settings.agent_timeout_seconds,
            )
            if intent:
                query_orm = await self._conversation_query(request, intent)
                query = SearchQueryRead.model_validate(query_orm)
                generation.reranking = {"status": "skipped", "reason": "conversation"}
                context = AnswerContext([], "", [])
            else:
                yield {"event": "status", "data": {"stage": "retrieving"}}
                retrieval_query = request.query
                rewrite_started = perf_counter()
                if history:
                    if self.settings.llm_api_key:
                        try:
                            retrieval_query = await client.rewrite_question(request.query, history)
                            generation.rewrite_status = (
                                "rewritten" if retrieval_query != request.query else "unchanged"
                            )
                        except Exception:
                            logger.warning("Follow-up rewriting failed", exc_info=True)
                            generation.rewrite_status = "fallback"
                    else:
                        generation.rewrite_status = "fallback"
                    if generation.rewrite_status == "fallback" and contextual_followup(
                        request.query
                    ):
                        previous = [m["content"] for m in history if m["role"] == "user"][-2:]
                        retrieval_query = "\n".join([*previous, request.query])
                    if retrieval_query == request.query:
                        history = []
                generation.timings["rewrite_ms"] = round((perf_counter() - rewrite_started) * 1000)
                generation.history_used = bool(history)
                generation.retrieval_query = retrieval_query
                retrieval_started = perf_counter()
                query_orm, hits, chunk_texts = await self._retrieve(
                    request, retrieval_query=retrieval_query
                )
                query = SearchQueryRead.model_validate(query_orm)
                generation.timings["retrieval_ms"] = round(
                    (perf_counter() - retrieval_started) * 1000
                )
                if self.settings.answer_graph_enabled:
                    yield {"event": "status", "data": {"stage": "graph_retrieving"}}
                    graph = await recall_graph_evidence(
                        self.session, retrieval_query, request.filters, self.settings
                    )
                    generation.graph_retrieval = graph.trace
                    hits = merge_graph_evidence(hits, graph.evidence)
                else:
                    generation.graph_retrieval = {"status": "disabled"}
                if self.settings.reranker_provider != "none":
                    yield {"event": "status", "data": {"stage": "reranking"}}
                rerank_started = perf_counter()
                reranked = await rerank_evidence(
                    self.session,
                    retrieval_query,
                    hits,
                    self.settings,
                    chunk_texts=chunk_texts,
                )
                generation.timings["rerank_ms"] = round((perf_counter() - rerank_started) * 1000)
                generation.reranking = reranked.trace
                context_started = perf_counter()
                context = await prepare_answer_context(
                    self.session,
                    reranked.evidence,
                    max_evidence=min(request.top_k, self.settings.answer_max_evidence),
                    preserve_order=reranked.trace["status"] == "reranked",
                )
                generation.timings["context_ms"] = round((perf_counter() - context_started) * 1000)
            evidence = context.evidence
            generation.evidence_count = len(evidence)
            generation.context_chars = len(context.text)
            generation.context_chunk_ids = context.chunk_ids
            if generation.graph_retrieval:
                generation.graph_retrieval["selected_chunk_ids"] = [
                    str(item.chunk_id)
                    for item in evidence
                    if item.graph_evidence or item.forum_graph_evidence
                ]
            serialized_evidence = [e.model_dump(mode="json") for e in evidence]
            yield {
                "event": "evidence",
                "data": {
                    "query_id": str(query.id),
                    "turn_id": str(turn.id) if turn else None,
                    "supporting_evidence": serialized_evidence,
                },
            }
            yield {"event": "status", "data": {"stage": "generating"}}
            generation_started = perf_counter()
            if not evidence and not intent:
                generation.status = "no_evidence"
                generation.reason = "no_matching_evidence"
            elif not self.settings.llm_api_key:
                generation.status = "fallback"
                generation.reason = "missing_api_key"
            else:
                try:
                    async with aclosing(
                        client.stream(
                            request.query,
                            evidence,
                            context=context.text,
                            history=history,
                        )
                    ) as deltas:
                        async for delta in deltas:
                            if generation.first_token_ms is None:
                                generation.first_token_ms = round((perf_counter() - started) * 1000)
                                generation.timings["model_first_token_ms"] = round(
                                    (perf_counter() - generation_started) * 1000
                                )
                            text += delta
                            yield {"event": "delta", "data": {"text": delta}}
                    if not text.strip():
                        raise AnswerGenerationError("模型返回了空答案")
                except AnswerGenerationError as exc:
                    logger.warning("Answer generation failed", exc_info=True)
                    generation.status = "fallback"
                    cause = exc.__cause__ or exc
                    generation.reason = f"model_error:{type(cause).__name__}"
            if generation.status != "generated":
                text = conversation_fallback(intent) if intent else _synthesize_answer(evidence)
                # Discard any partially emitted model answer before showing fallback excerpts.
                yield {
                    "event": "reset",
                    "data": {
                        "text": text,
                        "generation": generation.model_dump(mode="json"),
                    },
                }
            if not intent and evidence:
                generation.citation_check = validate_citations(text, len(evidence)).to_trace()
            generation.latency_ms = round((perf_counter() - generation_started) * 1000)
            generation.total_latency_ms = round((perf_counter() - started) * 1000)
            serialized_generation = generation.model_dump(mode="json")
            updated = await repo.record_generation(
                query.id,
                answer=text,
                generation=serialized_generation,
                supporting_evidence=serialized_evidence,
                search_query=query_orm,
                commit=turn is None,
            )
            response = AnswerResponse(
                query=SearchQueryRead.model_validate(updated),
                answer=text,
                supporting_evidence=evidence,
                generation=generation,
                session_id=request.session_id,
                turn_id=turn.id if turn else None,
            )
            if turn is not None:
                await chat.finish_turn(
                    turn,
                    response,
                    serialized_evidence=serialized_evidence,
                    serialized_generation=serialized_generation,
                    commit=True,
                )
            finished = True
            if completed_out is not None:
                completed_out.append(response)
                yield {"event": "done", "data": None}
            else:
                yield {"event": "done", "data": response.model_dump(mode="json")}
        except (asyncio.CancelledError, GeneratorExit):
            generation.status = "cancelled"
            generation.reason = "client_disconnected"
            raise
        except Exception:
            generation.status = "error"
            generation.reason = "pipeline_error"
            raise
        finally:
            if not finished and (turn is not None or query is not None):
                # Starlette cancels the stream on disconnect; shield the final audit write.
                with anyio.CancelScope(shield=True):
                    try:
                        await self.session.rollback()
                        generation.total_latency_ms = round((perf_counter() - started) * 1000)
                        if generation_started is not None:
                            generation.latency_ms = round(
                                (perf_counter() - generation_started) * 1000
                            )
                        final_generation = generation.model_dump(mode="json")
                        if query is not None:
                            await repo.record_generation(
                                query.id,
                                answer=text,
                                generation=final_generation,
                                supporting_evidence=serialized_evidence,
                                commit=turn_id is None,
                            )
                        if turn_id is not None:
                            turn = await self.session.get(ChatTurn, turn_id)
                        if turn is not None:
                            partial = (
                                AnswerResponse(
                                    query=query,
                                    answer=text,
                                    supporting_evidence=evidence,
                                    generation=generation,
                                    session_id=request.session_id,
                                    turn_id=turn_id,
                                )
                                if query is not None
                                else None
                            )
                            await chat.finish_turn(
                                turn,
                                partial,
                                status=generation.status,
                                partial_answer=text,
                                reason=generation.reason,
                                serialized_evidence=serialized_evidence,
                                serialized_generation=final_generation,
                                commit=True,
                            )
                    except Exception:
                        logger.exception("Could not persist interrupted answer")

    async def _conversation_query(self, request: AnswerRequest, intent: str):
        """Keep the existing response/audit contract without executing retrieval."""
        repo = SearchRepository(self.session)
        item = await repo.create_search_query(
            raw_query=request.query,
            filter_json=_filter_json(request),
            mode=request.mode,
            top_k=request.top_k,
            commit=False,
        )
        await repo.update_search_query_optimization(
            search_query_id=item.id,
            search_query=item,
            used_agent=False,
            optimized=QueryOptimizationResponse(
                optimized_query_text=request.query,
                keyword_terms=[],
                entity_hints=[],
                time_hints_json={},
                query_intent=intent,
                confidence=1,
                trace_summary_json={},
            ),
            trace={"routing": {"mode": "conversation", "intent": intent}},
            commit=False,
        )
        return await repo.update_search_query_retrieval(
            search_query_id=item.id,
            search_query=item,
            result_count=0,
            retrieval_trace={"status": "skipped", "reason": "conversation"},
            commit=True,
        )

    async def _retrieve(
        self,
        request: SearchRequest | AnswerRequest,
        *,
        retrieval_query: str | None = None,
    ) -> tuple[Any, list[EvidenceObject], dict[str, str]]:
        repo = SearchRepository(self.session)
        filter_json = _filter_json(request)
        search_query = await repo.create_search_query(
            raw_query=request.query,
            filter_json=filter_json,
            mode=request.mode,
            top_k=request.top_k,
            commit=False,
        )

        optimized = (
            _direct_optimization(retrieval_query or request.query)
            if should_skip_optimization(retrieval_query or request.query)
            else await asyncio.to_thread(
                self._optimize_query,
                raw_query=retrieval_query or request.query,
                filters=filter_json,
                mode=request.mode,
            )
        )
        trace = dict(optimized.trace_summary_json)
        used_agent = not bool(trace.get("fallback"))
        await repo.update_search_query_optimization(
            search_query_id=search_query.id,
            search_query=search_query,
            optimized=optimized,
            used_agent=used_agent,
            trace=trace,
            commit=False,
        )

        # Overfetch for answers so source diversity is decided before the final evidence cap.
        candidate_limit = request.top_k
        if request.mode == "answer":
            candidate_limit = (
                self.settings.reranker_candidate_limit
                if self.settings.reranker_provider != "none"
                else min(request.top_k * 3, 150)
            )
        retrieval_result = await retrieve_evidence(
            self.session,
            raw_query=retrieval_query or request.query,
            optimized_query_text=optimized.optimized_query_text,
            keyword_terms=optimized.keyword_terms,
            entity_hints=optimized.entity_hints,
            filters=request.filters,
            top_k=candidate_limit,
            qdrant_url=self.settings.qdrant_url,
            qdrant_collection=self.settings.qdrant_collection,
            embedding=self.embedding,
            max_per_content=2 if request.mode == "answer" else 1,
        )
        updated_query = await repo.update_search_query_retrieval(
            search_query_id=search_query.id,
            search_query=search_query,
            result_count=len(retrieval_result.evidence),
            retrieval_trace=retrieval_result.trace,
            commit=True,
        )
        return updated_query, retrieval_result.evidence, retrieval_result.chunk_texts

    def _optimize_query(
        self,
        *,
        raw_query: str,
        filters: dict[str, Any],
        mode: str,
    ) -> QueryOptimizationResponse:
        try:
            agent_response = self.agent_client.optimize_query(
                raw_query=raw_query,
                filters=filters,
                mode=mode,
            )
            if isinstance(agent_response, QueryOptimizationResponse):
                return agent_response
            return QueryOptimizationResponse.model_validate(agent_response)
        except (RuntimeError, ValidationError, ValueError) as exc:
            return _fallback_optimization(raw_query=raw_query, error_message=str(exc))


def _filter_json(request: SearchRequest | AnswerRequest) -> dict[str, Any]:
    return request.filters.model_dump(mode="json", exclude_none=True)


def _synthesize_answer(evidence: list[EvidenceObject]) -> str:
    if not evidence:
        return "No supported answer found in the indexed sources."
    return " ".join(
        f"[{index}] {evidence_object.snippet}"
        for index, evidence_object in enumerate(evidence, start=1)
    )


def _fallback_optimization(*, raw_query: str, error_message: str) -> QueryOptimizationResponse:
    stripped_query = raw_query.strip()
    optimized_query_text = stripped_query or "[empty query]"
    return QueryOptimizationResponse(
        optimized_query_text=optimized_query_text,
        keyword_terms=[term for term in stripped_query.split() if term],
        entity_hints=[],
        time_hints_json={},
        query_intent="fallback_raw_query",
        confidence=0.0,
        trace_summary_json={"fallback": True, "error": error_message},
    )


# 简单查询直接透传，跳过 LLM 查询优化（省 ~4s 串行延迟）。
_SIMPLE_QUERY_MAX_CHARS = 40
# 指代/省略词：出现说明查询依赖上下文，需要改写。
_COREFERENCE_PATTERN = re.compile(
    r"它|他们|她们|它们|这个|那个|这台|那种|这架|上述|前面|刚才|之前提到的"
    r"|\b(it|they|them|this one|that one|the above)\b",
    re.IGNORECASE,
)


def should_skip_optimization(query: str) -> bool:
    """Return True when a query is short, self-contained, and fact-lookup style.

    Deterministic gate: only skip when the query needs no disambiguation,
    no coreference resolution, and no decomposition — plain keyword retrieval
    on the raw query is then as good as an LLM rewrite.
    """
    stripped = query.strip()
    if not stripped or len(stripped) > _SIMPLE_QUERY_MAX_CHARS:
        return False
    if _COREFERENCE_PATTERN.search(stripped):
        return False
    # 分析/对比/多子问题类查询需要优化拆解。
    if re.search(r"对比|比较|区别|优劣|还是|以及|哪个更|为什么|怎么办|怎么选", stripped):
        return False
    return True


def _direct_optimization(raw_query: str) -> QueryOptimizationResponse:
    """No-LLM optimization: pass the raw query through with naive term split."""
    stripped_query = raw_query.strip() or "[empty query]"
    return QueryOptimizationResponse(
        optimized_query_text=stripped_query,
        keyword_terms=[term for term in stripped_query.split() if term],
        entity_hints=[],
        time_hints_json={},
        query_intent="fact",
        confidence=0.5,
        trace_summary_json={"skipped": True, "reason": "simple_query"},
    )
