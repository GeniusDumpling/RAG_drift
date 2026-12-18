"""Anti-snowball constrained clustering, conflict verification, and canonical election."""

from __future__ import annotations

import asyncio
import re
from collections import Counter, defaultdict
from dataclasses import dataclass

from app.services.forum_graph.client import TruncatedResponseError

from .alignment import Alignment
from .candidates import compatible_types, norm_simplified
from .schema import Publication
from .semantic import EntityContext, MAX_CONCURRENCY, scope_kind

CLUSTER_MAX_LLM_SIZE = 24
SPARSE_CLUSTER_MIN_SIZE = 4
SPARSE_CLUSTER_MAX_CROSS_DENSITY = 0.60

_SOURCE_AUTHORITY = {"document": 3, "forum": 2, "video": 1}
_SCOPE_AUTHORITY = {"product": 3, "global": 2, "local": 1}
_TYPE_PRIORITY = {
    "product": 10,
    "product_family": 9,
    "component": 8,
    "software": 7,
    "protocol": 6,
    "technology": 5,
    "method": 4,
    "fault": 3,
    "data": 2,
    "organization": 1,
}
_FOOTNOTE_RE = re.compile(r"\[\d+\]")

CLUSTER_VERIFY_PROMPT = """复核无人机知识图谱中一个候选实体簇的内部一致性，防止跨源传递合并产生“雪球误并”。
输入为 JSON：
- model：可选机型上下文；非空时，来自视频/论坛的实体名可能省略了该机型前缀，与带该机型前缀的官方部件名属于同一机型语境，不要仅因未重复机型名或作用域为 local/global 就拆开。
- members：该连通簇内的全部实体列表（含 id、name、type、scope、source_type 及可选最小语境 ctx）。
- conflicts：曾被逐对判定为不同的编号对 [[i, j], ...]（可能为空）。

拆分与聚合原则：
1. 必须归入同一分组（真正等价）：
   - 明确指代同一现实硬件部件、产品、软件、协议或功能（含跨语言翻译、官方名与常用简称/缩写、语音转写/拼写变体、同一机型的正式名与省略机型前缀的口语简称）。
2. 必须拆分为不同分组（存在实质差异）：
   - 粒度或范围不同：通用抽象概念 vs 绑定特定平台/品牌的专用实现（如通用仿真框架 vs 某平台专用仿真）；整机/总成/系统 vs 附属子部件或独立模块；不同型号/代际/主版本/套装。
   - 宿主设备或范畴不同：分属不同宿主设备（如机身本体 vs 遥控端），或实体硬件 vs 抽象软件功能/界面元素/协议报文。
   - 泛指或无关提及：语境表明某成员只是泛指其他设备、竞品参数或无关概念。
3. 对 conflicts 中的冲突对重点复核：
   - 若冲突源于上述粒度、范围、宿主或型号差异，必须将冲突双方分到不同分组，同时把仅属于各自一侧的成员归入对应分组。
   - 仅当结合全部成员名称、model 上下文与语境确认两者确属同一现实对象（即先前逐对拒判过于保守）时，才允许保留在同一分组。
4. 输出要求：将 1..N 划分为互不相交且覆盖全部编号的分组列表（若整簇完全一致则输出单个包含全部编号的分组）。

仅返回合法 JSON：{"groups":[[编号整数,...],...]}，每个编号恰好出现一次，无需解释。"""


@dataclass(frozen=True)
class EntityProfile:
    canonical_id: str
    name: str
    normalized_name: str
    entity_type: str
    scope: str
    scope_kind: str
    model: str
    source_type: str
    source_types: frozenset[str]
    surface_names: tuple[str, ...]
    mention_count: int = 1
    context: str = ""


@dataclass(frozen=True)
class MatchEdge:
    left_id: str
    right_id: str
    stage: str = "stage1_direct"  # "v1" | "stage2_verified" | "stage1_direct"
    score: float = 0.0


@dataclass(frozen=True)
class CanonicalCluster:
    canonical_id: str
    canonical_name: str
    canonical_type: str
    canonical_scope: str
    aliases: tuple[str, ...]
    member_ids: tuple[str, ...]
    source_types: tuple[str, ...]


@dataclass(frozen=True)
class ClusterStats:
    input_edges: int
    hard_blocked_edges: int
    initial_clusters: int
    flagged_clusters: int
    conflict_flagged: int
    sparse_flagged: int
    stage3_calls: int
    stage3_fallbacks: int
    clusters_split: int
    final_clusters: int
    hard_blocked_samples: tuple[dict[str, str], ...]
    split_samples: tuple[dict[str, object], ...]


def _extract_scope_model(scope: str) -> str:
    if scope.startswith("v2:product:"):
        return scope.removeprefix("v2:product:").strip()
    return ""


def build_entity_profiles(
    publications: list[Publication],
    v1_changes: dict[str, Alignment] | None = None,
    contexts: dict[tuple[str, str], EntityContext] | None = None,
) -> tuple[dict[str, EntityProfile], set[str]]:
    """Aggregate canonical entity metadata across publications for clustering & election."""
    changes = v1_changes or {}
    ctx_map = contexts or {}
    known_models: set[str] = set()
    grouped: dict[str, list[tuple[str, str, str, str, str, str, str]]] = defaultdict(list)

    for pub in publications:
        doc_model = str(pub.metadata.get("model") or "")
        if doc_model:
            known_models.add(norm_simplified(doc_model))
        for ent in pub.entities:
            scope_m = _extract_scope_model(ent.scope)
            if scope_m:
                known_models.add(norm_simplified(scope_m))
            cid = changes[ent.id].target_id if ent.id in changes else ent.id
            ctx = ctx_map.get((pub.source_id, ent.id))
            ctx_text = ctx.text if ctx else ""
            ent_model = scope_m or (doc_model if pub.source_type == "document" else "")
            grouped[cid].append(
                (
                    pub.source_type,
                    ent.name,
                    ent.entity_type,
                    ent.scope,
                    ent_model,
                    ctx_text,
                    pub.source_id,
                )
            )

    profiles: dict[str, EntityProfile] = {}
    for cid, entries in grouped.items():
        # Choose best representative record for this canonical_id
        best = max(
            entries,
            key=lambda e: (
                _SOURCE_AUTHORITY.get(e[0], 0),
                _SCOPE_AUTHORITY.get(scope_kind(e[3]), 0),
                0 if _FOOTNOTE_RE.search(e[1]) else 1,
                1 if e[5] else 0,
                e[1],
            ),
        )
        source_types = frozenset(e[0] for e in entries)
        surface_names = tuple(dict.fromkeys(e[1] for e in entries))
        # Prefer richest context from authoritative source
        best_ctx = max(
            entries,
            key=lambda e: (1 if e[5] else 0, _SOURCE_AUTHORITY.get(e[0], 0), len(e[5])),
        )[5]
        profiles[cid] = EntityProfile(
            canonical_id=cid,
            name=best[1],
            normalized_name=norm_simplified(best[1]),
            entity_type=best[2],
            scope=best[3],
            scope_kind=scope_kind(best[3]),
            model=best[4],
            source_type=best[0],
            source_types=source_types,
            surface_names=surface_names,
            mention_count=len(entries),
            context=best_ctx,
        )
    return profiles, known_models


def _mentioned_models(profile: EntityProfile, known_models: set[str]) -> set[str]:
    hits = {
        m
        for m in known_models
        if m and len(m) >= 3 and (m in profile.normalized_name)
    }
    if profile.scope_kind == "product" and profile.model:
        hits.add(norm_simplified(profile.model))
    # Remove models that are strict substrings of another matched model
    return {m for m in hits if not any(m != other and m in other for other in hits)}


def hard_cannot_link_reason(
    a: EntityProfile,
    b: EntityProfile,
    known_models: set[str],
) -> str | None:
    """Return a deterministic structural Cannot-Link reason, or None if compatible."""
    if not compatible_types(a.entity_type, b.entity_type):
        return f"incompatible_type:{a.entity_type}!={b.entity_type}"

    if (
        a.scope_kind == "product"
        and b.scope_kind == "product"
        and a.model
        and b.model
        and norm_simplified(a.model) != norm_simplified(b.model)
    ):
        return f"competing_product_scope:{a.model}!={b.model}"

    models_a = _mentioned_models(a, known_models)
    models_b = _mentioned_models(b, known_models)
    if models_a and models_b:
        compatible = any(
            ma == mb or ma in mb or mb in ma for ma in models_a for mb in models_b
        )
        if not compatible:
            return f"competing_model:{sorted(models_a)[0]}!={sorted(models_b)[0]}"

    return None


def _edge_priority(edge: MatchEdge) -> tuple[int, float, str, str]:
    stage_rank = {"v1": 2, "stage2_verified": 1, "stage1_direct": 0}.get(edge.stage, 0)
    a, b = (edge.left_id, edge.right_id) if edge.left_id <= edge.right_id else (edge.right_id, edge.left_id)
    return (-stage_rank, -edge.score, a, b)


def _constrained_union_find(
    edges: list[MatchEdge],
    profiles: dict[str, EntityProfile],
    known_models: set[str],
) -> tuple[list[set[str]], list[dict[str, str]], set[frozenset[str]]]:
    """Greedy max-confidence Union-Find respecting deterministic Hard Cannot-Links."""
    parent: dict[str, str] = {}
    members: dict[str, set[str]] = {}
    accepted_edges: set[frozenset[str]] = set()
    blocked_samples: list[dict[str, str]] = []

    def ensure(node: str) -> str:
        if node not in parent:
            parent[node] = node
            members[node] = {node}
        return find(node)

    def find(node: str) -> str:
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    for edge in sorted(edges, key=_edge_priority):
        if edge.left_id == edge.right_id:
            continue
        ru, rv = ensure(edge.left_id), ensure(edge.right_id)
        if ru == rv:
            accepted_edges.add(frozenset((edge.left_id, edge.right_id)))
            continue

        # Check Hard Cannot-Link across every cross-cluster pair.
        reason: str | None = None
        for x in members[ru]:
            px = profiles.get(x)
            if px is None:
                continue
            for y in members[rv]:
                py = profiles.get(y)
                if py is None:
                    continue
                reason = hard_cannot_link_reason(px, py, known_models)
                if reason is not None:
                    break
            if reason is not None:
                break

        if reason is not None:
            pa = profiles.get(edge.left_id)
            pb = profiles.get(edge.right_id)
            blocked_samples.append(
                {
                    "left_id": edge.left_id,
                    "right_id": edge.right_id,
                    "left_name": pa.name if pa else edge.left_id,
                    "right_name": pb.name if pb else edge.right_id,
                    "reason": reason,
                }
            )
            continue

        # Union smaller into larger (deterministic tie-break)
        if len(members[ru]) < len(members[rv]) or (
            len(members[ru]) == len(members[rv]) and ru > rv
        ):
            ru, rv = rv, ru
        parent[rv] = ru
        members[ru] |= members[rv]
        del members[rv]
        accepted_edges.add(frozenset((edge.left_id, edge.right_id)))

    clusters = [m for m in members.values() if len(m) >= 2]
    return clusters, blocked_samples, accepted_edges


class _PartitionParseError(ValueError):
    """Raised when Stage-3 LLM returns an invalid cluster partition."""


def _parse_partition(result: dict, size: int) -> list[list[int]]:
    raw = result.get("groups")
    if not isinstance(raw, list) or not raw:
        raise _PartitionParseError("簇一致性复核返回 groups 格式无效")
    seen: set[int] = set()
    groups: list[list[int]] = []
    for grp in raw:
        if not isinstance(grp, list) or not grp:
            raise _PartitionParseError("簇一致性复核返回空分组")
        clean: list[int] = []
        for idx in grp:
            if type(idx) is not int or not 1 <= idx <= size or idx in seen:
                raise _PartitionParseError("簇一致性复核返回重复或越界编号")
            seen.add(idx)
            clean.append(idx)
        groups.append(sorted(clean))
    if len(seen) != size:
        raise _PartitionParseError("簇一致性复核分组未覆盖全部成员")
    return groups


def _split_cluster_by_conflict_fallback(
    cluster: set[str],
    edges_by_pair: dict[frozenset[str], MatchEdge],
    soft_conflicts: set[frozenset[str]],
) -> list[set[str]]:
    """Conservative fallback when LLM cluster review is unavailable or oversized:
    rebuild the cluster greedily while respecting soft_conflicts as hard constraints."""
    parent = {u: u for u in cluster}
    groups = {u: {u} for u in cluster}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    internal_edges = [
        e for pair, e in edges_by_pair.items() if pair.issubset(cluster)
    ]
    for edge in sorted(internal_edges, key=_edge_priority):
        ru, rv = find(edge.left_id), find(edge.right_id)
        if ru == rv:
            continue
        violates = any(
            frozenset((x, y)) in soft_conflicts
            for x in groups[ru]
            for y in groups[rv]
        )
        if violates:
            continue
        if len(groups[ru]) < len(groups[rv]) or (
            len(groups[ru]) == len(groups[rv]) and ru > rv
        ):
            ru, rv = rv, ru
        parent[rv] = ru
        groups[ru] |= groups[rv]
        del groups[rv]
    return list(groups.values())


def _trim_ctx(text: str, limit: int = 160) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


async def _verify_single_cluster(
    client,
    semaphore: asyncio.Semaphore,
    cluster_ids: list[str],
    profiles: dict[str, EntityProfile],
    conflict_pairs: list[list[int]],
) -> list[set[str]]:
    payload_members = []
    for idx, cid in enumerate(cluster_ids, start=1):
        prof = profiles.get(cid)
        row: dict[str, object] = {
            "id": idx,
            "name": prof.name if prof else cid,
            "type": prof.entity_type if prof else "",
            "scope": prof.scope_kind if prof else "",
            "source_type": prof.source_type if prof else "",
        }
        if prof and prof.model:
            row["model"] = prof.model
        if prof and prof.context:
            row["ctx"] = _trim_ctx(prof.context)
        payload_members.append(row)

    cluster_models = {
        profiles[cid].model
        for cid in cluster_ids
        if cid in profiles and profiles[cid].model
    }
    shared_model = next(iter(cluster_models)) if len(cluster_models) == 1 else ""

    payload: dict[str, object] = {"members": payload_members}
    if shared_model:
        payload["model"] = shared_model
    if conflict_pairs:
        payload["conflicts"] = conflict_pairs

    async with semaphore:
        result = await client.request("alignment_cluster", CLUSTER_VERIFY_PROMPT, payload)

    groups = _parse_partition(result, len(cluster_ids))
    return [{cluster_ids[i - 1] for i in grp} for grp in groups]


def elect_canonical_cluster(
    member_ids: set[str],
    profiles: dict[str, EntityProfile],
) -> CanonicalCluster:
    """Deterministically elect canonical id, name, type, scope, and aliases for a cluster."""
    ordered = sorted(member_ids)
    profs = [profiles[cid] for cid in ordered if cid in profiles]
    if not profs:
        root = ordered[0]
        return CanonicalCluster(
            canonical_id=root,
            canonical_name=root,
            canonical_type="",
            canonical_scope="",
            aliases=(),
            member_ids=tuple(ordered),
            source_types=(),
        )

    def rep_key(p: EntityProfile):
        clean_name = 0 if _FOOTNOTE_RE.search(p.name) else 1
        # Prefer full descriptive official names over 1-3 char abbreviations (e.g. RC)
        non_abbrev = 1 if len(p.name.strip()) >= 4 or any("\u4e00" <= ch <= "\u9fff" for ch in p.name) else 0
        return (
            _SOURCE_AUTHORITY.get(p.source_type, 0),
            _SCOPE_AUTHORITY.get(p.scope_kind, 0),
            clean_name,
            non_abbrev,
            p.mention_count,
            len(p.name),
            p.canonical_id,
        )

    rep = max(profs, key=rep_key)

    # Type election weighted by source authority
    type_weights: Counter[str] = Counter()
    for p in profs:
        if p.entity_type:
            type_weights[p.entity_type] += _SOURCE_AUTHORITY.get(p.source_type, 1) * max(1, p.mention_count)
    canonical_type = (
        max(
            type_weights.keys(),
            key=lambda t: (type_weights[t], _TYPE_PRIORITY.get(t, 0), t),
        )
        if type_weights
        else rep.entity_type
    )

    # Scope election: official product scope > global > local
    scope_rep = max(
        profs,
        key=lambda p: (
            _SCOPE_AUTHORITY.get(p.scope_kind, 0),
            _SOURCE_AUTHORITY.get(p.source_type, 0),
            p.scope,
        ),
    )

    all_surfaces: list[str] = []
    seen_norm = {rep.normalized_name}
    for p in sorted(profs, key=rep_key, reverse=True):
        for sname in p.surface_names:
            sn = norm_simplified(sname)
            if sn and sn not in seen_norm:
                seen_norm.add(sn)
                all_surfaces.append(sname)

    all_source_types = tuple(
        sorted(
            {st for p in profs for st in p.source_types},
            key=lambda s: (-_SOURCE_AUTHORITY.get(s, 0), s),
        )
    )
    return CanonicalCluster(
        canonical_id=rep.canonical_id,
        canonical_name=rep.name,
        canonical_type=canonical_type,
        canonical_scope=scope_rep.scope,
        aliases=tuple(all_surfaces),
        member_ids=tuple(ordered),
        source_types=all_source_types,
    )


async def cluster_and_verify(
    edges: list[MatchEdge],
    profiles: dict[str, EntityProfile],
    known_models: set[str],
    *,
    soft_cannot_links: set[frozenset[str]] | None = None,
    client=None,
    max_concurrency: int = MAX_CONCURRENCY,
) -> tuple[dict[str, str], list[CanonicalCluster], ClusterStats]:
    """Run Hard Cannot-Link UF -> Conflict/Sparse Stage-3 Verification -> Canonical Election."""
    conflicts = soft_cannot_links or set()
    edges_by_pair: dict[frozenset[str], MatchEdge] = {}
    for e in sorted(edges, key=_edge_priority):
        if e.left_id == e.right_id:
            continue
        k = frozenset((e.left_id, e.right_id))
        edges_by_pair.setdefault(k, e)

    initial_clusters, hard_blocked, accepted_edges = _constrained_union_find(
        edges, profiles, known_models
    )

    semaphore = asyncio.Semaphore(max(1, max_concurrency))
    flagged_indices: list[int] = []
    conflict_flagged = 0
    sparse_flagged = 0
    flagged_conflicts: dict[int, list[list[int]]] = {}
    ordered_members_by_idx: dict[int, list[str]] = {}

    for idx, cluster in enumerate(initial_clusters):
        if len(cluster) < 3:
            continue
        m_list = sorted(cluster)
        pos = {cid: i + 1 for i, cid in enumerate(m_list)}
        internal_conflicts = [
            [pos[a], pos[b]]
            for i, a in enumerate(m_list)
            for b in m_list[i + 1 :]
            if frozenset((a, b)) in conflicts
        ]
        n = len(m_list)
        # Measure cross-source bipartite density: a star (1 authoritative node + k aliases)
        # has 100% cross-source density and zero transitive multi-hop risk.
        st_counts = Counter(
            profiles[cid].source_type for cid in m_list if cid in profiles
        )
        multi_hop_possible = sum(1 for cnt in st_counts.values() if cnt >= 2) >= 2
        cross_pairs = 0
        cross_direct = 0
        for i, a in enumerate(m_list):
            sta = profiles[a].source_type if a in profiles else ""
            for b in m_list[i + 1 :]:
                stb = profiles[b].source_type if b in profiles else ""
                if sta != stb:
                    cross_pairs += 1
                    if frozenset((a, b)) in accepted_edges:
                        cross_direct += 1
        cross_density = cross_direct / cross_pairs if cross_pairs else 1.0
        is_conflict = bool(internal_conflicts)
        is_sparse = (
            multi_hop_possible
            and n >= SPARSE_CLUSTER_MIN_SIZE
            and cross_density < SPARSE_CLUSTER_MAX_CROSS_DENSITY
        )

        if is_conflict or is_sparse:
            flagged_indices.append(idx)
            ordered_members_by_idx[idx] = m_list
            flagged_conflicts[idx] = internal_conflicts
            if is_conflict:
                conflict_flagged += 1
            if is_sparse:
                sparse_flagged += 1

    stage3_calls = 0
    stage3_fallbacks = 0
    clusters_split = 0
    split_samples: list[dict[str, object]] = []
    final_raw_clusters: list[set[str]] = []

    verified_results: dict[int, list[set[str]]] = {}
    if flagged_indices:
        async def run_one(idx: int) -> tuple[int, list[set[str]], bool, bool]:
            m_list = ordered_members_by_idx[idx]
            c_pairs = flagged_conflicts[idx]
            if client is None or len(m_list) > CLUSTER_MAX_LLM_SIZE:
                if c_pairs:
                    return (
                        idx,
                        _split_cluster_by_conflict_fallback(set(m_list), edges_by_pair, conflicts),
                        False,
                        True,
                    )
                return idx, [set(m_list)], False, False
            try:
                sub = await _verify_single_cluster(
                    client, semaphore, m_list, profiles, c_pairs
                )
                return idx, sub, True, False
            except (TruncatedResponseError, _PartitionParseError):
                if c_pairs:
                    return (
                        idx,
                        _split_cluster_by_conflict_fallback(set(m_list), edges_by_pair, conflicts),
                        True,
                        True,
                    )
                return idx, [set(m_list)], True, True

        for idx, sub_clusters, did_call, did_fallback in await asyncio.gather(
            *(run_one(i) for i in flagged_indices)
        ):
            if did_call:
                stage3_calls += 1
            if did_fallback:
                stage3_fallbacks += 1
            verified_results[idx] = sub_clusters

    for idx, cluster in enumerate(initial_clusters):
        if idx not in verified_results:
            final_raw_clusters.append(cluster)
            continue
        subs = verified_results[idx]
        if len(subs) > 1:
            clusters_split += 1
            split_samples.append(
                {
                    "before": [
                        profiles[c].name if c in profiles else c for c in sorted(cluster)
                    ],
                    "after": [
                        [profiles[c].name if c in profiles else c for c in sorted(g)]
                        for g in subs
                    ],
                    "had_conflict": bool(flagged_conflicts[idx]),
                }
            )
        for sub in subs:
            if len(sub) >= 2:
                final_raw_clusters.append(sub)

    canonical_clusters: list[CanonicalCluster] = []
    mapping: dict[str, str] = {}
    for raw in final_raw_clusters:
        elected = elect_canonical_cluster(raw, profiles)
        canonical_clusters.append(elected)
        for mid in elected.member_ids:
            if mid != elected.canonical_id:
                mapping[mid] = elected.canonical_id

    canonical_clusters.sort(key=lambda c: (-len(c.member_ids), c.canonical_name, c.canonical_id))
    stats = ClusterStats(
        input_edges=len(edges),
        hard_blocked_edges=len(hard_blocked),
        initial_clusters=len(initial_clusters),
        flagged_clusters=len(flagged_indices),
        conflict_flagged=conflict_flagged,
        sparse_flagged=sparse_flagged,
        stage3_calls=stage3_calls,
        stage3_fallbacks=stage3_fallbacks,
        clusters_split=clusters_split,
        final_clusters=len(canonical_clusters),
        hard_blocked_samples=tuple(hard_blocked[:20]),
        split_samples=tuple(split_samples[:20]),
    )
    return mapping, canonical_clusters, stats
