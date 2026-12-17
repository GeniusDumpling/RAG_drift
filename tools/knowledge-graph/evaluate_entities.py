"""Offline pairwise evaluation of frozen Publication inputs against entity gold labels."""

import argparse
import asyncio
import json
from collections import Counter
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path

from app.services.knowledge_graph.alignment import align_v1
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


def semantic_pass(base, publications, refs, pairs, canonical, cache_only):
    from app.core.config import get_settings
    from app.services.forum_graph.client import ForumClient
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
        model = models.get(right_source, "")
        ctx_a = contexts.get((left_source, a["id"]))
        ctx_b = contexts.get((right_source, b["id"]))
        todo.append(
            Candidate(
                left_id=canonical(a),
                right_id=canonical(b),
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
            )
        )
    matches, stats = asyncio.run(semantic_matches(client, todo, return_stats=True))
    return matches, dict(
        model=client.settings.llm_model,
        thinking="provider_default",
        mode="two_stage_minimal_context",
        candidates=len(todo),
        **stats,
        usage=client.usage.snapshot(),
        matches=matches,
    )


def evaluate(base, v1=False, llm=False, cache_only=False):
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
    changes = align_v1(publications) if v1 or llm else {}

    def canonical(row):
        key = row["id"]
        return changes[key].target_id if key in changes else key

    gold = (base / "gold/entities.jsonl").read_bytes()
    extra = {}
    parent = {}

    def root(key):
        while key in parent:
            key = parent[key]
        return key

    if llm:
        candidates = [(p["left"], p["right"]) for p in map(json.loads, gold.splitlines())]
        matches, extra["llm"] = semantic_pass(
            base, publications, refs, candidates, canonical, cache_only
        )
        for left, right in matches:
            a, b = root(left), root(right)
            if a != b:
                parent[a] = b
        extra["semantic_mapping"] = {k: root(k) for k in parent}
    results = []
    seen = set()
    ids = set()
    for line in gold.splitlines():
        pair = json.loads(line)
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
    if v1 or llm:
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
    if "llm" in data:
        info = data["llm"]
        lines[0] = f"# {label} 实体融合 V2（V1 + LLM）"
        if info.get("thinking") == "provider_default":
            lines[0] += " · 服务默认模式"
        lines[2] = (
            f"V1 后对 {info['candidates']} 对候选进行语义判定，一阶段去重后 {info['unique_inputs']} 条。"
            + (
                f"二阶段补最小语境复核 {info['stage2_candidates']} 对"
                f"（去重 {info['stage2_unique']} 条，确认 {info['stage2_confirmed']}，拒绝 {info['stage2_rejected']}）。"
                if "stage2_candidates" in info
                else ""
            )
            + "按最终连通簇计分。"
        )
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
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    parser.add_argument("--v1", action="store_true")
    parser.add_argument("--llm", action="store_true", help="V1 + semantic matching")
    parser.add_argument("--cache-only", action="store_true", help="Replay without network")
    args = parser.parse_args()
    base = args.base
    data = evaluate(base, args.v1, args.llm, args.cache_only)
    prefix = "entity-v2-default" if args.llm else "entity-v1" if args.v1 else "entity-baseline"
    if args.cache_only and args.llm:
        prefix += "-replay"
    dest = base / "reports"
    dest.mkdir(exist_ok=True)
    (dest / f"{prefix}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    (dest / f"{prefix}.md").write_text(report(data))
    print(report(data).split("## 逐对")[0])
