"""Offline pairwise evaluation of frozen Publication inputs against entity gold labels."""

import argparse
import asyncio
import json
from collections import Counter
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path

from app.services.knowledge_graph.alignment import align_v1
from app.services.knowledge_graph.candidates import (
    DEFAULT_LEXICAL_TOP_K,
    DEFAULT_MIN_COSINE,
    DEFAULT_TOP_K,
)
from app.services.knowledge_graph.schema import Publication
from app.services.knowledge_graph.storage import projection


def _load_offline_context_sources(base, publications):
    video_chunks = {}
    manual_sections = {}
    raw_dir = base / "raw"
    if not raw_dir.is_dir():
        return video_chunks, manual_sections
    for pub in publications:
        if pub.source_type == "video":
            mat_path = raw_dir / f"{pub.external_id}-material.json"
            if mat_path.is_file():
                mat = json.loads(mat_path.read_text())
                for chunk in mat.get("chunks", []):
                    cid, text = chunk.get("id"), chunk.get("text")
                    if isinstance(cid, str) and isinstance(text, str):
                        video_chunks[cid] = text
    manual_source = raw_dir / "manual-source" / "source.json"
    if manual_source.is_file():
        bundle = json.loads(manual_source.read_text())
        for manual in bundle.get("manuals", []):
            mid = manual.get("id")
            if not mid:
                continue
            for page in (manual.get("pages") or {}).values():
                num = page.get("number")
                sec = (page.get("section_path") or "").strip()
                if isinstance(num, int) and sec:
                    manual_sections[(mid, num)] = sec
    return video_chunks, manual_sections


def semantic_pass(
    base,
    publications,
    refs,
    pairs,
    canonical,
    cache_only,
    *,
    v1_changes=None,
    pair_scores=None,
    cluster_guard=True,
):
    from app.core.config import get_settings
    from app.services.forum_graph.client import ForumClient
    from app.services.knowledge_graph.clustering import (
        MatchEdge,
        build_entity_profiles,
        cluster_and_verify,
    )
    from app.services.knowledge_graph.semantic import (
        Candidate,
        build_entity_contexts,
        scope_kind,
        semantic_matches,
    )

    client = ForumClient(get_settings(), base / "llm-cache", cache_only=cache_only)
    models = {p.source_id: p.metadata["model"] for p in publications if p.metadata.get("model")}
    video_chunks, manual_sections = _load_offline_context_sources(base, publications)
    contexts = build_entity_contexts(
        publications, video_chunks=video_chunks, manual_sections=manual_sections
    )
    scores = pair_scores or {}
    todo = []
    for left, right in pairs:
        a, b = refs[left], refs[right]
        if canonical(a) == canonical(b) or (
            "organization" in (a["entity_type"], b["entity_type"])
            and a["entity_type"] != b["entity_type"]
        ):
            continue
        left_source = left.split("/")[0]
        right_source = right.split("/")[0]
        model = models.get(right_source) or models.get(left_source, "")
        ctx_a = contexts.get((left_source, a["id"]))
        ctx_b = contexts.get((right_source, b["id"]))
        ca_id, cb_id = canonical(a), canonical(b)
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
                score=scores.get(frozenset((ca_id, cb_id)), 0.0),
            )
        )

    async def _run():
        matches, stats = await semantic_matches(client, todo, return_stats=True)
        mapping = None
        canonical_clusters = []
        cluster_stats = None
        if cluster_guard:
            profiles, known_models = build_entity_profiles(
                publications, v1_changes=v1_changes, contexts=contexts
            )
            s1_direct = stats.get("stage1_direct_matches", [])
            s2_confirmed = stats.get("stage2_confirmed_matches", [])
            edges = [
                MatchEdge(
                    left_id=u,
                    right_id=v,
                    stage="stage2_verified",
                    score=scores.get(frozenset((u, v)), 0.0),
                )
                for u, v in s2_confirmed
            ] + [
                MatchEdge(
                    left_id=u,
                    right_id=v,
                    stage="stage1_direct",
                    score=scores.get(frozenset((u, v)), 0.0),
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
            mapping, canonical_clusters, cluster_stats = await cluster_and_verify(
                edges,
                profiles,
                known_models,
                soft_cannot_links=soft_cannot_links,
                client=client,
            )
        return matches, stats, mapping, canonical_clusters, cluster_stats

    matches, stats, mapping, canonical_clusters, cluster_stats = asyncio.run(_run())
    stats_out = {
        k: v
        for k, v in stats.items()
        if k not in ("stage1_direct_matches", "stage2_confirmed_matches")
    }
    return (
        matches,
        mapping,
        canonical_clusters,
        cluster_stats,
        dict(
            model=client.settings.llm_model,
            thinking="provider_default",
            mode=(
                "two_stage_minimal_context_cluster_guard"
                if cluster_guard
                else "two_stage_minimal_context"
            ),
            candidates=len(todo),
            **stats_out,
            usage=client.usage.snapshot(),
            matches=matches,
        ),
    )


def build_embedder(base, cache_only):
    from app.core.config import get_settings
    from app.services.embeddings import build_embedding_service
    from app.services.knowledge_graph.candidates import CachedEmbedder

    settings = get_settings()
    service = None if cache_only else build_embedding_service(settings)
    return CachedEmbedder(
        service,
        base / "embed-cache",
        model_name=settings.embedding_model,
        cache_only=cache_only,
    )


def run_candidate_generation(
    base,
    publications,
    changes,
    *,
    cache_only=False,
    top_k=DEFAULT_TOP_K,
    min_cosine=DEFAULT_MIN_COSINE,
    lexical_top_k=DEFAULT_LEXICAL_TOP_K,
):
    from app.services.knowledge_graph.candidates import generate_candidates

    embedder = build_embedder(base, cache_only)
    generated, stats = generate_candidates(
        publications,
        v1_changes=changes,
        embedder=embedder,
        top_k=top_k,
        min_cosine=min_cosine,
        lexical_top_k=lexical_top_k,
    )
    return generated, stats


def evaluate(
    base,
    v1=False,
    llm=False,
    cache_only=False,
    *,
    auto_candidates=False,
    candidates_only=False,
    top_k=DEFAULT_TOP_K,
    min_cosine=DEFAULT_MIN_COSINE,
    lexical_top_k=DEFAULT_LEXICAL_TOP_K,
    cluster_guard=True,
):
    publications = []
    manifest = json.loads((base / "manifest.json").read_text())
    refs, identities = {}, {}
    for source in manifest["sources"]:
        p = Publication.model_validate_json((base / source["path"]).read_bytes())
        if p.payload_hash != source["payload_hash"] or p.build_id != source["build_id"]:
            raise ValueError(source["path"])
        publications.append(p)
        entities = projection(p)["entities"]
        for i, e in enumerate(p.entities):
            row = entities[e.id]
            # Mirror the KGEntity MERGE compatibility guard in storage.publish.
            signature = tuple(row[k] for k in ("normalized_name", "entity_type", "scope"))
            if identities.setdefault(e.id, signature) != signature:
                raise ValueError(f"统一实体 ID 冲突 {e.id}")
            ref = f"{p.source_id}/{p.native_build_id}/entity/{i}"
            if ref in refs:
                raise ValueError(ref)
            refs[ref] = row
    use_v1 = v1 or llm or auto_candidates or candidates_only
    changes = align_v1(publications) if use_v1 else {}

    def canonical(row):
        key = row["id"]
        return changes[key].target_id if key in changes else key

    gold = (base / "gold/entities.jsonl").read_bytes()
    gold_rows = [json.loads(line) for line in gold.splitlines()]
    extra = {}
    parent = {}

    def root(key):
        while key in parent:
            key = parent[key]
        return key

    generated = None
    if auto_candidates or candidates_only:
        generated, cand_stats = run_candidate_generation(
            base,
            publications,
            changes,
            cache_only=cache_only,
            top_k=top_k,
            min_cosine=min_cosine,
            lexical_top_k=lexical_top_k,
        )
        gen_ref_set = {frozenset([g.left_ref, g.right_ref]) for g in generated}
        gen_id_set = {frozenset([g.left_id, g.right_id]) for g in generated}
        post_v1_same = []
        hit_same_ref = 0
        hit_same_id = 0
        v1_already_same = 0
        gold_diff_in_pool = 0
        missed_same = []
        for pair in gold_rows:
            a, b = refs[pair["left"]], refs[pair["right"]]
            ca, cb = canonical(a), canonical(b)
            rk = frozenset([pair["left"], pair["right"]])
            ik = frozenset([ca, cb])
            if pair["expected"] == "same":
                if ca == cb:
                    v1_already_same += 1
                else:
                    post_v1_same.append(pair)
                    in_ref = rk in gen_ref_set
                    in_id = ik in gen_id_set
                    if in_ref:
                        hit_same_ref += 1
                    if in_id:
                        hit_same_id += 1
                    if not in_id:
                        missed_same.append(
                            dict(
                                pair_id=pair["pair_id"],
                                left_name=pair["left_name"],
                                right_name=pair["right_name"],
                                left_type=a["entity_type"],
                                right_type=b["entity_type"],
                                left_scope=a["scope"],
                                right_scope=b["scope"],
                            )
                        )
            elif pair["expected"] == "different" and ik in gen_id_set:
                gold_diff_in_pool += 1
        total_same = v1_already_same + len(post_v1_same)
        extra["candidate_generation"] = dict(
            **asdict(cand_stats),
            top_k=top_k,
            min_cosine=min_cosine,
            v1_already_same=v1_already_same,
            post_v1_gold_same=len(post_v1_same),
            post_v1_hit_ref=hit_same_ref,
            post_v1_hit_id=hit_same_id,
            candidate_recall_post_v1=(
                hit_same_id / len(post_v1_same) if post_v1_same else 1.0
            ),
            candidate_recall_total=(
                (v1_already_same + hit_same_id) / total_same if total_same else 1.0
            ),
            gold_different_in_pool=gold_diff_in_pool,
            missed_same=missed_same,
        )

    if llm:
        pair_scores = {}
        if auto_candidates and generated is not None:
            candidates = [(g.left_ref, g.right_ref) for g in generated]
            pair_scores = {
                frozenset((g.left_id, g.right_id)): (
                    (g.cosine or 0.0)
                    + (0.08 if ("lexical" in g.channels and "vector" in g.channels) else 0.0)
                    + (0.04 if ("lexical" in g.channels and "vector" not in g.channels) else 0.0)
                )
                for g in generated
            }
        else:
            candidates = [(p["left"], p["right"]) for p in gold_rows]
        matches, guarded_mapping, canonical_clusters, cluster_stats, extra["llm"] = semantic_pass(
            base,
            publications,
            refs,
            candidates,
            canonical,
            cache_only,
            v1_changes=changes,
            pair_scores=pair_scores,
            cluster_guard=cluster_guard,
        )
        if cluster_guard and guarded_mapping is not None:
            parent.update(guarded_mapping)
            extra["clustering"] = asdict(cluster_stats)
            extra["canonical_clusters"] = [asdict(c) for c in canonical_clusters]
        else:
            for left, right in matches:
                a, b = root(left), root(right)
                if a != b:
                    parent[a] = b
        extra["semantic_mapping"] = {k: root(k) for k in parent}
        if auto_candidates and generated is not None:
            gold_id_keys = {
                frozenset([canonical(refs[p["left"]]), canonical(refs[p["right"]])])
                for p in gold_rows
            }
            seen_unlabeled = set()
            unlabeled = []
            for g in generated:
                if root(g.left_id) == root(g.right_id):
                    ik = frozenset([g.left_id, g.right_id])
                    if ik not in gold_id_keys and ik not in seen_unlabeled:
                        seen_unlabeled.add(ik)
                        unlabeled.append(
                            dict(
                                left_name=refs[g.left_ref]["name"],
                                right_name=refs[g.right_ref]["name"],
                                left_type=refs[g.left_ref]["entity_type"],
                                right_type=refs[g.right_ref]["entity_type"],
                                cosine=g.cosine,
                                channels=list(g.channels),
                            )
                        )
            extra["unlabeled_merges_count"] = len(unlabeled)
            extra["unlabeled_merges_sample"] = unlabeled[:40]
    results = []
    seen = set()
    ids = set()
    for pair in gold_rows:
        key = frozenset([pair["left"], pair["right"]])
        if len(key) != 2 or key in seen or pair["pair_id"] in ids:
            raise ValueError(pair["pair_id"])
        seen.add(key)
        ids.add(pair["pair_id"])
        a, b = (refs[pair[k]] for k in ("left", "right"))
        if (a["name"], b["name"]) != (pair["left_name"], pair["right_name"]):
            raise ValueError(pair["pair_id"])
        match = root(canonical(a)) == root(canonical(b))
        outcome = {
            "uncertain": "excluded",
            "same": "TP" if match else "FN",
            "different": "FP" if match else "TN",
        }[pair["expected"]]
        results.append(
            dict(
                **pair,
                predicted="same" if match else "different",
                outcome=outcome,
                left_entity=a,
                right_entity=b,
            )
        )
    c = Counter(x["outcome"] for x in results)
    tp, fp, fn, tn = (c[k] for k in ("TP", "FP", "FN", "TN"))

    def ratio(n, d):
        return n / d if d else None

    metrics = dict(
        precision=ratio(tp, tp + fp),
        recall=ratio(tp, tp + fn),
        f1=ratio(2 * tp, 2 * tp + fp + fn),
        accuracy=ratio(tp + tn, tp + tn + fp + fn),
    )
    scopes = Counter(
        " → ".join(x[k + "_entity"]["scope"].split(":")[1] for k in ("left", "right"))
        for x in results
        if x["outcome"] == "FN"
    )
    if use_v1:
        extra["mapping"] = {
            r: asdict(changes[v["id"]]) | {"original_id": v["id"], "name": v["name"]}
            for r, v in refs.items()
            if v["id"] in changes
        }
        extra["aligned_unique_ids"] = len({root(canonical(v)) for v in refs.values()})
    dataset_label = (
        manifest.get("model")
        or (f"验证集 {manifest['dataset']}" if manifest.get("dataset") else base.name)
    )
    return dict(
        **extra,
        dataset=dataset_label,
        gold_sha256=sha256(gold).hexdigest(),
        sources=manifest["sources"],
        records=len(refs),
        unique_ids=len(identities),
        counts={k: c[k] for k in ("TP", "FP", "FN", "TN", "excluded")},
        metrics=metrics,
        fn_scopes=scopes,
        pairs=results,
    )


def _pair_columns(data):
    source_labels = {"video": "视频", "document": "手册", "forum": "论坛"}
    left_types = {p["left"].split(":", 1)[0] for p in data.get("pairs", [])}
    right_types = {p["right"].split(":", 1)[0] for p in data.get("pairs", [])}
    left = source_labels.get(next(iter(left_types)), "实体 A") if len(left_types) == 1 else "实体 A"
    right = (
        source_labels.get(next(iter(right_types)), "实体 B") if len(right_types) == 1 else "实体 B"
    )
    return left, right


def report(data):
    label = data.get("dataset") or "知识图谱"
    left_col, right_col = _pair_columns(data)
    lines = [
        f"# {label} 实体融合基线",
        "",
        "对冻结的 Publication 执行当前 projection，按共享实体 ID 判断是否合并，"
        "同时检查同 ID 的规范名、类型和作用域兼容性。"
        f"未重跑抽取或写入数据库。仅代表人工筛选的{left_col}与{right_col}候选对。",
        "",
    ]
    if "mapping" in data:
        lines[0] = f"# {label} 实体融合 V1"
        lines[2] = "在冻结投影上应用 V1 身份映射后比较 ID。未写入数据库，仅覆盖已标注候选对。"
        for ref, m in data["mapping"].items():
            lines.append(f"- {m['name']} · {m['rule']} · {ref}")
        lines.append("")
    if "candidate_generation" in data and "llm" not in data:
        cg = data["candidate_generation"]
        lines[0] = f"# {label} 自动候选召回评测"
        lines[2] = (
            f"在冻结 Publication 上经 V1 后执行 Blocking + 向量（top_k={cg['top_k']}, "
            f"min_cosine={cg['min_cosine']}）+ 词面/缩写多路召回。"
        )
        lines.extend(
            [
                f"- 跨源笛卡尔积总对数  {cg['cartesian_pairs']}",
                f"- 分桶+类型兼容后对数  {cg['blocked_pairs']}",
                f"- 自动生成候选对数  {cg['total_candidates']}（向量 {cg['vector_pairs']}，词面 {cg['lexical_pairs']}）",
                f"- 剪枝率 (Reduction Ratio)  {cg['reduction_ratio']:.2%}",
                f"- 候选召回率 (Post-V1 Gold Same)  {cg['post_v1_hit_id']}/{cg['post_v1_gold_same']} ({cg['candidate_recall_post_v1']:.2%})",
                f"- 总体正例覆盖率 (含 V1)  {cg['candidate_recall_total']:.2%}",
                f"- 进入候选池的困难负例  {cg['gold_different_in_pool']} 对",
                f"- 向量缓存命中 / 新请求  {cg['embed_cache_hits']} / {cg['embed_api_calls']} 次（共 {cg['embed_unique_texts']} 唯一文本）",
                "",
            ]
        )
        if cg["missed_same"]:
            lines += [
                "## 未进入候选池的正例 (Missed Same)",
                "",
                "|编号|实体 A|实体 B|类型|作用域|",
                "|---|---|---|---|---|",
            ]
            for m in cg["missed_same"]:
                lines.append(
                    f"|{m['pair_id']}|{m['left_name']}|{m['right_name']}|"
                    f"{m['left_type']} → {m['right_type']}|{m['left_scope']} → {m['right_scope']}|"
                )
        return "\n".join(lines) + "\n"
    if "llm" in data:
        info = data["llm"]
        lines[0] = (
            f"# {label} 端到端实体融合（自动召回 + V1 + LLM）"
            if "candidate_generation" in data
            else f"# {label} 实体融合 V2（V1 + LLM）"
        )
        if info.get("thinking") == "provider_default":
            lines[0] += " · 服务默认模式"
        s1_batch_info = (
            f"（{info['stage1_batches']} 批"
            + (f"，二分降批 {info['stage1_halvings']} 次" if info.get("stage1_halvings") else "")
            + "）"
            if "stage1_batches" in info
            else ""
        )
        s2_batch_info = (
            f"，{info['stage2_batches']} 批"
            + (f"/二分 {info['stage2_halvings']} 次" if info.get("stage2_halvings") else "")
            if "stage2_batches" in info
            else ""
        )
        lines[2] = (
            f"V1 后对 {info['candidates']} 对候选进行语义判定，一阶段去重后 {info['unique_inputs']} 条{s1_batch_info}。"
            + (
                f"二阶段补最小语境复核 {info['stage2_candidates']} 对"
                f"（去重 {info['stage2_unique']} 条{s2_batch_info}，确认 {info['stage2_confirmed']}，拒绝 {info['stage2_rejected']}）。"
                if "stage2_candidates" in info
                else ""
            )
            + "按最终连通簇计分。"
        )
        if "candidate_generation" in data:
            cg = data["candidate_generation"]
            lines.append(
                f"- 自动候选召回  {cg['total_candidates']} / {cg['cartesian_pairs']} "
                f"（剪枝 {cg['reduction_ratio']:.2%}，Post-V1 召回 {cg['candidate_recall_post_v1']:.2%}）"
            )
        if "clustering" in data:
            cl = data["clustering"]
            lines.append(
                f"- 簇一致性防雪崩  硬约束拦截 {cl['hard_blocked_edges']} 边，"
                f"复核 {cl['flagged_clusters']} 簇（冲突 {cl['conflict_flagged']} / 稀疏桥接 {cl['sparse_flagged']}），"
                f"拆分 {cl['clusters_split']} 簇，最终 {cl['final_clusters']} 规范簇"
            )
        if "unlabeled_merges_count" in data:
            lines.append(f"- 金标准外新增跨源合并对  {data['unlabeled_merges_count']} 对")
        lines.append(f"- {info['model']} · {info['usage']}")
    lines.extend(f"- {k}  {v}" for k, v in data["counts"].items())
    for k, v in data["metrics"].items():
        lines.append(f"- {k}  {v:.2%}" if v is not None else f"- {k}  无法计算")
    lines += ["", "## 漏合并的作用域组合", ""]
    lines.extend(f"- {k}  {v} 对" for k, v in data["fn_scopes"].items())
    lines += [
        "",
        "## 逐对结果",
        "",
        "TP 为正确合并，FP 为误合并，FN 为漏合并，TN 为正确分离。excluded 不计分。",
        "",
        f"|编号|{left_col}|{right_col}|金标准|预测|结果|",
        "|---|---|---|---|---|---|",
    ]
    for p in data["pairs"]:
        lines.append(
            "|"
            + "|".join(
                p[k].replace("|", "\\|")
                for k in ("pair_id", "left_name", "right_name", "expected", "predicted", "outcome")
            )
            + "|"
        )
    if data.get("clustering", {}).get("split_samples"):
        lines += [
            "",
            "## 簇一致性复核拆分记录",
            "",
        ]
        for s in data["clustering"]["split_samples"]:
            after_str = " ‖ ".join(" / ".join(g) for g in s["after"])
            tag = "冲突触发" if s.get("had_conflict") else "稀疏桥接触发"
            lines.append(f"- [{tag}] `{' / '.join(s['before'])}` → `{after_str}`")
    if data.get("canonical_clusters"):
        lines += [
            "",
            f"## 规范实体簇选举结果（前 25 个，共 {len(data['canonical_clusters'])} 簇）",
            "",
            "|规范名称|类型|作用域|成员数|来源|别名|",
            "|---|---|---|---:|---|---|",
        ]
        for c in data["canonical_clusters"][:25]:
            aliases = ", ".join(c["aliases"][:6]) + (" …" if len(c["aliases"]) > 6 else "")
            lines.append(
                f"|{c['canonical_name'].replace('|', '\\|')}|{c['canonical_type']}|"
                f"{c['canonical_scope']}|{len(c['member_ids'])}|"
                f"{','.join(c['source_types'])}|{aliases.replace('|', '\\|')}|"
            )
    if data.get("unlabeled_merges_sample"):
        lines += [
            "",
            f"## 金标准外新增跨源合并抽样（共 {data['unlabeled_merges_count']} 对）",
            "",
            "|实体 A|实体 B|类型|余弦|召回通道|",
            "|---|---|---|---:|---|",
        ]
        for u in data["unlabeled_merges_sample"]:
            cos = f"{u['cosine']:.3f}" if u["cosine"] is not None else "-"
            lines.append(
                f"|{u['left_name'].replace('|', '\\|')}|{u['right_name'].replace('|', '\\|')}|"
                f"{u['left_type']} → {u['right_type']}|{cos}|{','.join(u['channels'])}|"
            )
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    parser.add_argument("--v1", action="store_true")
    parser.add_argument("--llm", action="store_true", help="V1 + semantic matching")
    parser.add_argument("--auto-candidates", action="store_true", help="End-to-end auto candidate generation")
    parser.add_argument("--candidates-only", action="store_true", help="Evaluate candidate recall only (no LLM)")
    parser.add_argument("--top-k", type=int, default=DEFAULT_TOP_K)
    parser.add_argument("--min-cosine", type=float, default=DEFAULT_MIN_COSINE)
    parser.add_argument("--lexical-top-k", type=int, default=DEFAULT_LEXICAL_TOP_K)
    parser.add_argument("--no-cluster-guard", action="store_true", help="Disable Step-2 constrained clustering & Stage-3 verification")
    parser.add_argument("--cache-only", action="store_true", help="Replay without network")
    args = parser.parse_args()
    base = args.base
    data = evaluate(
        base,
        args.v1,
        args.llm,
        args.cache_only,
        auto_candidates=args.auto_candidates,
        candidates_only=args.candidates_only,
        top_k=args.top_k,
        min_cosine=args.min_cosine,
        lexical_top_k=args.lexical_top_k,
        cluster_guard=not args.no_cluster_guard,
    )
    if args.candidates_only:
        prefix = "candidates"
    elif args.auto_candidates and args.llm:
        prefix = "entity-e2e"
    elif args.llm:
        prefix = "entity-v2-default"
    elif args.v1:
        prefix = "entity-v1"
    else:
        prefix = "entity-baseline"
    if args.cache_only and (args.llm or args.candidates_only):
        prefix += "-replay"
    dest = base / "reports"
    dest.mkdir(exist_ok=True)
    (dest / f"{prefix}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    (dest / f"{prefix}.md").write_text(report(data))
    print(report(data).split("## 逐对")[0])
