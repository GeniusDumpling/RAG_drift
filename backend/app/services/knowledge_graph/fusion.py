"""Production end-to-end unified knowledge graph fusion orchestrator."""

from __future__ import annotations

import json
import logging
import uuid
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

from app.services.embeddings import build_embedding_service
from app.services.forum_graph.client import ForumClient

from .alignment import align_v1
from .candidates import (
    DEFAULT_LEXICAL_TOP_K,
    DEFAULT_MIN_COSINE,
    DEFAULT_TOP_K,
    CachedEmbedder,
    CandidateGenerationStats,
    generate_candidates,
)
from .clustering import (
    CanonicalCluster,
    ClusterStats,
    MatchEdge,
    build_entity_profiles,
    cluster_and_verify,
    elect_canonical_cluster,
)
from .schema import Publication, digest, encode, normalized
from .semantic import Candidate, build_entity_contexts, scope_kind, semantic_matches
from .storage import load_active_publications, projection, publish_alignment

FUSION_PIPELINE_VERSION = "v3.1:block-chunked+bge-m3+two-stage-score+cluster-guard"
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class FusionConfig:
    cache_dir: Path
    top_k: int = DEFAULT_TOP_K
    min_cosine: float = DEFAULT_MIN_COSINE
    lexical_top_k: int = DEFAULT_LEXICAL_TOP_K
    cache_only: bool = False
    cluster_guard: bool = True
    skip_local_fault_method: bool = True
    load_online_context: bool = True
    force: bool = False
    dry_run: bool = False


@dataclass(frozen=True)
class FactFusionSummary:
    raw_facts: int
    canonical_facts: int
    deduplicated_facts: int
    self_loop_suppressed: int
    cross_source_corroborated: int
    corroborated_samples: tuple[dict[str, object], ...]


@dataclass(frozen=True)
class FusionResult:
    status: str  # "published" | "dry_run" | "already_current" | "empty"
    run_id: str
    pipeline_version: str
    source_builds_hash: str
    source_count: int
    raw_entity_count: int
    aligned_entity_count: int
    cluster_count: int
    v1_mapped_count: int
    candidate_stats: CandidateGenerationStats | None
    semantic_stats: dict[str, object]
    cluster_stats: ClusterStats | None
    fact_summary: FactFusionSummary | None
    canonical_clusters: tuple[CanonicalCluster, ...]
    raw_to_canonical: dict[str, str]
    canonical_rows: tuple[dict[str, object], ...]
    link_rows: tuple[dict[str, object], ...]
    usage: dict[str, object]


def source_builds_hash(publications: list[Publication]) -> str:
    pairs = sorted((p.source_id, p.build_id) for p in publications)
    return digest(pairs)


def load_online_context_sources(
    publications: list[Publication],
    settings,
) -> tuple[dict[str, str], dict[tuple[str, int], str]]:
    """Load referenced video chunk texts from PostgreSQL and manual section paths from disk."""
    video_chunks: dict[str, str] = {}
    manual_sections: dict[tuple[str, int], str] = {}

    chunk_uuids: list[uuid.UUID] = []
    seen_chunks: set[uuid.UUID] = set()
    manual_ids: set[str] = set()
    for pub in publications:
        if pub.source_type == "video":
            for ent in pub.entities:
                for m in ent.mentions:
                    raw_cid = m.locator.get("chunk_id")
                    if isinstance(raw_cid, str):
                        try:
                            uid = uuid.UUID(raw_cid)
                        except ValueError:
                            continue
                        if uid not in seen_chunks:
                            seen_chunks.add(uid)
                            chunk_uuids.append(uid)
        elif pub.source_type == "document":
            manual_ids.add(pub.external_id)

    db_url = getattr(settings, "sync_database_url", None)
    if chunk_uuids and db_url:
        try:
            from sqlalchemy import select
            from sqlalchemy.orm import Session

            from app.models.content import ContentChunk
            from app.services.graph_storage import get_shared_sync_engine

            engine = get_shared_sync_engine(db_url)
            with Session(engine) as session:
                for start in range(0, len(chunk_uuids), 500):
                    batch = chunk_uuids[start : start + 500]
                    rows = session.execute(
                        select(ContentChunk.id, ContentChunk.display_text).where(
                            ContentChunk.id.in_(batch)
                        )
                    ).all()
                    for cid, text in rows:
                        if isinstance(text, str) and text.strip():
                            video_chunks[str(cid)] = text
        except Exception as exc:  # pragma: no cover - fallback when PG is offline
            logger.warning("线上视频切片语境回查失败，将降级使用 Publication 引文: %s", exc)

    artifacts_dir = getattr(settings, "document_graph_artifacts_dir", None)
    if manual_ids and artifacts_dir is not None:
        base_dir = Path(artifacts_dir)
        if base_dir.is_dir():
            remaining = set(manual_ids)
            source_files = sorted(
                base_dir.rglob("source.json"),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            for sf in source_files:
                if not remaining:
                    break
                try:
                    bundle = json.loads(sf.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                for manual in bundle.get("manuals") or []:
                    mid = manual.get("id")
                    if not isinstance(mid, str) or mid not in remaining:
                        continue
                    for page in (manual.get("pages") or {}).values():
                        num = page.get("number")
                        sec = (page.get("section_path") or "").strip()
                        if isinstance(num, int) and sec:
                            manual_sections[(mid, num)] = sec
                    remaining.discard(mid)

    return video_chunks, manual_sections


def canonicalize_facts(
    publications: list[Publication],
    raw_to_canonical: dict[str, str],
    name_by_id: dict[str, str] | None = None,
) -> FactFusionSummary:
    """Remap fact endpoints to canonical entity IDs and summarize cross-source fusion."""
    names = name_by_id or {}
    raw_facts = 0
    self_loops = 0
    buckets: dict[str, dict[str, object]] = {}

    def resolve(eid: str | None) -> str | None:
        if eid is None:
            return None
        return raw_to_canonical.get(eid, eid)

    for pub in publications:
        for ent in pub.entities:
            cid = resolve(ent.id)
            if cid and cid not in names:
                names[cid] = ent.name
        for fact in pub.facts:
            raw_facts += 1
            subj = resolve(fact.subject)
            obj = resolve(fact.object)
            if obj is not None and subj == obj:
                self_loops += 1
                continue
            key_payload = dict(
                subject=subj,
                predicate=fact.predicate,
                object=obj,
                value=fact.value,
                attribute=fact.attribute,
                kind=fact.kind,
                assertion=fact.assertion,
                qualifiers=fact.qualifiers,
                details=fact.details,
            )
            fid = digest(key_payload)
            entry = buckets.get(fid)
            if entry is None:
                buckets[fid] = dict(
                    subject=subj,
                    predicate=fact.predicate,
                    object=obj,
                    value=fact.value,
                    attribute=fact.attribute,
                    kind=fact.kind,
                    assertion=fact.assertion,
                    source_ids={pub.source_id},
                    source_types={pub.source_type},
                    evidence_count=len(fact.evidence),
                )
            else:
                entry["source_ids"].add(pub.source_id)
                entry["source_types"].add(pub.source_type)
                entry["evidence_count"] += len(fact.evidence)

    corroborated = [b for b in buckets.values() if len(b["source_types"]) >= 2]
    corroborated.sort(
        key=lambda b: (
            -len(b["source_types"]),
            -len(b["source_ids"]),
            -b["evidence_count"],
            str(b["subject"]),
            str(b["predicate"]),
        )
    )
    samples = tuple(
        dict(
            subject=names.get(str(b["subject"]), str(b["subject"])),
            predicate=b["predicate"],
            object=names.get(str(b["object"]), str(b["object"])) if b["object"] else None,
            value=b["value"],
            attribute=b["attribute"],
            kind=b["kind"],
            assertion=b["assertion"],
            source_types=sorted(b["source_types"]),
            source_count=len(b["source_ids"]),
            evidence_count=b["evidence_count"],
        )
        for b in corroborated[:20]
    )
    canonical_count = len(buckets)
    dedup = max(0, raw_facts - self_loops - canonical_count)
    return FactFusionSummary(
        raw_facts=raw_facts,
        canonical_facts=canonical_count,
        deduplicated_facts=dedup,
        self_loop_suppressed=self_loops,
        cross_source_corroborated=len(corroborated),
        corroborated_samples=samples,
    )


def _compose_final_clusters(
    publications: list[Publication],
    v1_changes: dict,
    semantic_mapping: dict[str, str],
    contexts: dict,
) -> tuple[list[CanonicalCluster], dict[str, str], list[dict[str, object]], list[dict[str, object]]]:
    """Compose V1 + semantic mappings into unified canonical clusters over raw KGEntity IDs."""
    raw_profiles, _ = build_entity_profiles(publications, v1_changes={}, contexts=contexts)
    all_raw_ids = sorted(raw_profiles.keys())

    # Resolve every raw entity ID through V1 then semantic clustering.
    groups: dict[str, set[str]] = defaultdict(set)
    for raw_id in all_raw_ids:
        after_v1 = v1_changes[raw_id].target_id if raw_id in v1_changes else raw_id
        final_root = semantic_mapping.get(after_v1, after_v1)
        groups[final_root].add(raw_id)

    canonical_clusters: list[CanonicalCluster] = []
    raw_to_canonical: dict[str, str] = {}
    canonical_rows: list[dict[str, object]] = []
    link_rows: list[dict[str, object]] = []

    for members in groups.values():
        if len(members) < 2:
            continue
        elected = elect_canonical_cluster(members, raw_profiles)
        canonical_clusters.append(elected)
        alias_terms = [elected.canonical_name, *elected.aliases]
        aliases_search = " ".join(
            dict.fromkeys(normalized(t) for t in alias_terms if t and t.strip())
        )
        canonical_rows.append(
            dict(
                id=elected.canonical_id,
                name=elected.canonical_name,
                normalized_name=normalized(elected.canonical_name),
                entity_type=elected.canonical_type,
                scope=elected.canonical_scope,
                aliases_json=encode(list(elected.aliases)),
                aliases_search=aliases_search,
                member_count=len(elected.member_ids),
                source_types_json=encode(list(elected.source_types)),
            )
        )
        for mid in elected.member_ids:
            raw_to_canonical[mid] = elected.canonical_id
            if mid == elected.canonical_id:
                method = "representative"
            elif mid in v1_changes:
                method = f"v1:{v1_changes[mid].rule}"
            else:
                method = "semantic"
            link_rows.append(
                dict(entity_id=mid, canonical_id=elected.canonical_id, method=method)
            )

    canonical_clusters.sort(key=lambda c: (-len(c.member_ids), c.canonical_name, c.canonical_id))
    canonical_rows.sort(key=lambda r: (-int(r["member_count"]), str(r["name"]), str(r["id"])))
    link_rows.sort(key=lambda r: (str(r["canonical_id"]), str(r["entity_id"])))
    return canonical_clusters, raw_to_canonical, canonical_rows, link_rows


async def run_fusion(
    publications: list[Publication],
    *,
    settings,
    config: FusionConfig,
    embedder: CachedEmbedder | None = None,
    client=None,
    video_chunks: dict[str, str] | None = None,
    manual_sections: dict[tuple[str, int], str] | None = None,
) -> FusionResult:
    """Execute full automatic entity alignment & constrained clustering over Publications."""
    builds_hash = source_builds_hash(publications)
    run_id = digest([FUSION_PIPELINE_VERSION, builds_hash])[:24]
    if not publications:
        return FusionResult(
            status="empty",
            run_id=run_id,
            pipeline_version=FUSION_PIPELINE_VERSION,
            source_builds_hash=builds_hash,
            source_count=0,
            raw_entity_count=0,
            aligned_entity_count=0,
            cluster_count=0,
            v1_mapped_count=0,
            candidate_stats=None,
            semantic_stats={},
            cluster_stats=None,
            fact_summary=None,
            canonical_clusters=(),
            raw_to_canonical={},
            canonical_rows=(),
            link_rows=(),
            usage={},
        )

    # Index refs identically to projection / candidates.
    refs: dict[str, dict] = {}
    unique_raw_entities: set[str] = set()
    models = {p.source_id: p.metadata["model"] for p in publications if p.metadata.get("model")}
    for p in publications:
        ents = projection(p)["entities"]
        for i, e in enumerate(p.entities):
            unique_raw_entities.add(e.id)
            refs[f"{p.source_id}/{p.native_build_id}/entity/{i}"] = ents[e.id]

    v1_changes = align_v1(publications)

    def canonical_v1(row: dict) -> str:
        eid = row["id"]
        return v1_changes[eid].target_id if eid in v1_changes else eid

    config.cache_dir.mkdir(parents=True, exist_ok=True)
    if embedder is None:
        emb_service = None if config.cache_only else build_embedding_service(settings)
        embedder = CachedEmbedder(
            emb_service,
            config.cache_dir / "embed-cache",
            model_name=settings.embedding_model,
            cache_only=config.cache_only,
        )
    if client is None:
        client = ForumClient(
            settings,
            config.cache_dir / "llm-cache",
            cache_only=config.cache_only,
        )

    generated, cand_stats = generate_candidates(
        publications,
        v1_changes=v1_changes,
        embedder=embedder,
        top_k=config.top_k,
        min_cosine=config.min_cosine,
        lexical_top_k=config.lexical_top_k,
        skip_local_fault_method=config.skip_local_fault_method,
    )

    contexts = build_entity_contexts(
        publications,
        video_chunks=video_chunks or {},
        manual_sections=manual_sections or {},
    )

    pair_scores: dict[frozenset[str], float] = {
        frozenset((g.left_id, g.right_id)): (
            (g.cosine or 0.0)
            + (0.08 if ("lexical" in g.channels and "vector" in g.channels) else 0.0)
            + (0.04 if ("lexical" in g.channels and "vector" not in g.channels) else 0.0)
        )
        for g in generated
    }
    todo: list[Candidate] = []
    for g in generated:
        a, b = refs[g.left_ref], refs[g.right_ref]
        ca_id, cb_id = canonical_v1(a), canonical_v1(b)
        if ca_id == cb_id or (
            "organization" in (a["entity_type"], b["entity_type"])
            and a["entity_type"] != b["entity_type"]
        ):
            continue
        score = pair_scores.get(frozenset((ca_id, cb_id)), 0.0)
        left_source = g.left_ref.split("/")[0]
        right_source = g.right_ref.split("/")[0]
        model = models.get(right_source) or models.get(left_source, "")
        ctx_a = contexts.get((left_source, a["id"]))
        ctx_b = contexts.get((right_source, b["id"]))
        todo.append(
            Candidate(
                left_id=ca_id,
                right_id=cb_id,
                model=model,
                left_name=a["name"],
                right_name=b["name"],
                left_type=a["entity_type"],
                right_type=b["entity_type"],
                left_scope=ctx_a.scope_kind if ctx_a else scope_kind(a["scope"]),
                right_scope=ctx_b.scope_kind if ctx_b else scope_kind(b["scope"]),
                left_context=ctx_a.text if ctx_a else "",
                right_context=ctx_b.text if ctx_b else "",
                left_unowned_local=ctx_a.unowned_local if ctx_a else False,
                right_unowned_local=ctx_b.unowned_local if ctx_b else False,
                score=score,
            )
        )

    matches, sem_stats = await semantic_matches(client, todo, return_stats=True)
    cluster_stats: ClusterStats | None = None

    if config.cluster_guard:
        profiles, known_models = build_entity_profiles(
            publications, v1_changes=v1_changes, contexts=contexts
        )
        s1_direct = sem_stats.get("stage1_direct_matches", [])
        s2_confirmed = sem_stats.get("stage2_confirmed_matches", [])
        edges = [
            MatchEdge(
                left_id=u,
                right_id=v,
                stage="stage2_verified",
                score=pair_scores.get(frozenset((u, v)), 0.0),
            )
            for u, v in s2_confirmed
        ] + [
            MatchEdge(
                left_id=u,
                right_id=v,
                stage="stage1_direct",
                score=pair_scores.get(frozenset((u, v)), 0.0),
            )
            for u, v in s1_direct
        ]
        matched_keys = {frozenset((u, v)) for u, v in matches}
        soft_cannot_links = {
            frozenset((c.left_id, c.right_id))
            for c in todo
            if c.left_id != c.right_id
            and frozenset((c.left_id, c.right_id)) not in matched_keys
        }
        semantic_mapping, _, cluster_stats = await cluster_and_verify(
            edges,
            profiles,
            known_models,
            soft_cannot_links=soft_cannot_links,
            client=client,
        )
    else:
        parent: dict[str, str] = {}

        def find(k: str) -> str:
            while k in parent:
                k = parent[k]
            return k

        for u, v in matches:
            ru, rv = find(u), find(v)
            if ru != rv:
                parent[ru] = rv
        semantic_mapping = {k: find(k) for k in parent}

    canonical_clusters, raw_to_canonical, canonical_rows, link_rows = _compose_final_clusters(
        publications, v1_changes, semantic_mapping, contexts
    )

    name_by_id = {c.canonical_id: c.canonical_name for c in canonical_clusters}
    fact_summary = canonicalize_facts(publications, raw_to_canonical, name_by_id=name_by_id)

    clean_sem_stats = {
        k: v
        for k, v in sem_stats.items()
        if k not in ("stage1_direct_matches", "stage2_confirmed_matches")
    }
    usage = client.usage.snapshot() if hasattr(client, "usage") else {}
    return FusionResult(
        status="dry_run" if config.dry_run else "ready",
        run_id=run_id,
        pipeline_version=FUSION_PIPELINE_VERSION,
        source_builds_hash=builds_hash,
        source_count=len(publications),
        raw_entity_count=len(unique_raw_entities),
        aligned_entity_count=len(raw_to_canonical),
        cluster_count=len(canonical_clusters),
        v1_mapped_count=len(v1_changes),
        candidate_stats=cand_stats,
        semantic_stats=clean_sem_stats,
        cluster_stats=cluster_stats,
        fact_summary=fact_summary,
        canonical_clusters=tuple(canonical_clusters),
        raw_to_canonical=raw_to_canonical,
        canonical_rows=tuple(canonical_rows),
        link_rows=tuple(link_rows),
        usage=usage,
    )


def _active_run_record(store) -> dict | None:
    rows = store.read(
        "MATCH (r:KGAlignmentRun) WHERE r.active = true "
        "RETURN r.id AS id, r.pipeline_version AS pipeline_version, "
        "r.source_builds_hash AS source_builds_hash, r.source_count AS source_count, "
        "r.entity_count AS entity_count, r.cluster_count AS cluster_count, "
        "r.aligned_entity_count AS aligned_entity_count "
        "LIMIT 1"
    )
    return rows[0] if rows else None


async def fuse_store(
    store,
    *,
    settings,
    config: FusionConfig,
    source_type: str | None = None,
    embedder: CachedEmbedder | None = None,
    client=None,
    video_chunks: dict[str, str] | None = None,
    manual_sections: dict[tuple[str, int], str] | None = None,
) -> FusionResult:
    """Load active publications from Neo4j, run alignment, and atomically publish overlay."""
    publications = load_active_publications(store, source_type=source_type)
    builds_hash = source_builds_hash(publications)
    if not config.force and publications:
        active = _active_run_record(store)
        if (
            active is not None
            and active.get("source_builds_hash") == builds_hash
            and active.get("pipeline_version") == FUSION_PIPELINE_VERSION
        ):
            return FusionResult(
                status="already_current",
                run_id=str(active["id"]),
                pipeline_version=FUSION_PIPELINE_VERSION,
                source_builds_hash=builds_hash,
                source_count=int(active.get("source_count") or len(publications)),
                raw_entity_count=int(active.get("entity_count") or 0),
                aligned_entity_count=int(active.get("aligned_entity_count") or 0),
                cluster_count=int(active.get("cluster_count") or 0),
                v1_mapped_count=0,
                candidate_stats=None,
                semantic_stats={},
                cluster_stats=None,
                fact_summary=None,
                canonical_clusters=(),
                raw_to_canonical={},
                canonical_rows=(),
                link_rows=(),
                usage={},
            )

    if (
        config.load_online_context
        and publications
        and (video_chunks is None or manual_sections is None)
    ):
        loaded_chunks, loaded_sections = load_online_context_sources(publications, settings)
        if video_chunks is None:
            video_chunks = loaded_chunks
        if manual_sections is None:
            manual_sections = loaded_sections

    result = await run_fusion(
        publications,
        settings=settings,
        config=config,
        embedder=embedder,
        client=client,
        video_chunks=video_chunks,
        manual_sections=manual_sections,
    )
    if result.status in ("empty", "dry_run") or config.dry_run:
        return result

    run_record = dict(
        id=result.run_id,
        created_at=datetime.now(timezone.utc).isoformat(),
        pipeline_version=result.pipeline_version,
        source_builds_hash=result.source_builds_hash,
        source_count=result.source_count,
        entity_count=result.raw_entity_count,
        cluster_count=result.cluster_count,
        aligned_entity_count=result.aligned_entity_count,
        stats=dict(
            v1_mapped_count=result.v1_mapped_count,
            candidates=asdict(result.candidate_stats) if result.candidate_stats else {},
            semantic=result.semantic_stats,
            clustering=asdict(result.cluster_stats) if result.cluster_stats else {},
            facts=asdict(result.fact_summary) if result.fact_summary else {},
            usage=result.usage,
        ),
    )
    with store.transaction() as tx:
        publish_alignment(
            tx,
            run_record,
            list(result.canonical_rows),
            list(result.link_rows),
        )
    return FusionResult(
        status="published",
        run_id=result.run_id,
        pipeline_version=result.pipeline_version,
        source_builds_hash=result.source_builds_hash,
        source_count=result.source_count,
        raw_entity_count=result.raw_entity_count,
        aligned_entity_count=result.aligned_entity_count,
        cluster_count=result.cluster_count,
        v1_mapped_count=result.v1_mapped_count,
        candidate_stats=result.candidate_stats,
        semantic_stats=result.semantic_stats,
        cluster_stats=result.cluster_stats,
        fact_summary=result.fact_summary,
        canonical_clusters=result.canonical_clusters,
        raw_to_canonical=result.raw_to_canonical,
        canonical_rows=result.canonical_rows,
        link_rows=result.link_rows,
        usage=result.usage,
    )


def format_fusion_report(result: FusionResult, *, label: str = "统一知识图谱") -> str:
    """Render a concise Markdown audit report for a FusionResult."""
    lines = [
        f"# {label} 全量实体融合报告",
        "",
        f"- 状态  `{result.status}`",
        f"- Run ID  `{result.run_id}`",
        f"- Pipeline  `{result.pipeline_version}`",
        f"- 活跃来源数  {result.source_count}",
        f"- 原始唯一实体数  {result.raw_entity_count}",
        f"- 参与跨源合并实体数  {result.aligned_entity_count}（V1 规则映射 {result.v1_mapped_count}）",
        f"- 产出规范实体簇  {result.cluster_count}",
    ]
    if result.candidate_stats is not None:
        cg = result.candidate_stats
        lines.append(
            f"- 自动候选召回  {cg.total_candidates} / {cg.cartesian_pairs} "
            f"（剪枝 {cg.reduction_ratio:.2%}，向量 {cg.vector_pairs} / 词面 {cg.lexical_pairs}）"
        )
    if result.cluster_stats is not None:
        cl = result.cluster_stats
        lines.append(
            f"- 抗雪崩约束聚类  硬拦截 {cl.hard_blocked_edges} 边，"
            f"三阶段复核 {cl.flagged_clusters} 簇（拆分 {cl.clusters_split} 簇）"
        )
    if result.fact_summary is not None:
        fs = result.fact_summary
        lines.append(
            f"- 事实重映射与融合  原始 {fs.raw_facts} 条 → 规范去重后 {fs.canonical_facts} 条"
            f"（去重合并 {fs.deduplicated_facts} 条，自环过滤 {fs.self_loop_suppressed} 条，"
            f"跨源互证事实 {fs.cross_source_corroborated} 条）"
        )
    if result.usage:
        lines.append(f"- 模型用量  {result.usage}")
    if result.canonical_clusters:
        lines += [
            "",
            f"## 规范实体簇（前 30 个，共 {len(result.canonical_clusters)} 簇）",
            "",
            "|规范名称|类型|作用域|成员数|来源|别名|",
            "|---|---|---|---:|---|---|",
        ]
        for c in result.canonical_clusters[:30]:
            aliases = ", ".join(c.aliases[:6]) + (" …" if len(c.aliases) > 6 else "")
            lines.append(
                f"|{c.canonical_name.replace('|', '\\|')}|{c.canonical_type}|"
                f"{c.canonical_scope}|{len(c.member_ids)}|"
                f"{','.join(c.source_types)}|{aliases.replace('|', '\\|')}|"
            )
    if result.fact_summary and result.fact_summary.corroborated_samples:
        lines += [
            "",
            f"## 跨源互证事实抽样（共 {result.fact_summary.cross_source_corroborated} 条）",
            "",
            "|主体|谓词|客体 / 值|来源类型|证据数|",
            "|---|---|---|---|---:|",
        ]
        for s in result.fact_summary.corroborated_samples:
            target = s["object"] or s["value"] or ""
            lines.append(
                f"|{str(s['subject']).replace('|', '\\|')}|{s['predicate']}|"
                f"{str(target).replace('|', '\\|')}|{','.join(s['source_types'])}|{s['evidence_count']}|"
            )
    return "\n".join(lines) + "\n"
