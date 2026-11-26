#!/usr/bin/env python3
"""Evaluate forum-graph-v2 against frozen human_reviewed forum-gold-v2 dataset."""

import argparse
import asyncio
import json
import re
import shutil
import sys
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]

from app.core.config import Settings  # noqa: E402
from app.services.forum_graph.client import ForumClient  # noqa: E402
from app.services.forum_graph.extraction import (  # noqa: E402
    SOFTWARE_ALIASES,
    extract_topic,
    policy_id,
)
from app.services.forum_graph.source import Material, save_json  # noqa: E402

from scripts.forum_gold_v2_dataset import SYMMETRIC, validate  # noqa: E402

DEFAULT_DATASET = ROOT / "scripts/evaluation_data/forum_gold_v2.json"
DEFAULT_CACHE_DIR = ROOT / "data/forum_graph_runs/eval-v2-cache"
DEFAULT_OUTPUT = ROOT / "data/forum_graph_runs/forum-gold-v2-eval-20261124.json"
DECISIONS = ("extract", "skip", "defer")
FREE_PHRASE_TYPES = frozenset({"fault", "method"})
ASCII_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "not",
        "can",
        "from",
        "into",
        "error",
        "issue",
        "problem",
        "fail",
        "failed",
        "fails",
        "failure",
        "via",
        "mode",
        "using",
        "when",
        "after",
    }
)
SHORT_TECH_TOKENS = frozenset({"s3", "s9", "5v", "0v"})
HARDWARE_COMPATIBLE = frozenset({"product", "component"})
DISTINGUISHING_MODIFIERS = frozenset({"mini", "pro", "plus", "ultra", "lite", "max"})


def compact_text(value: str) -> str:
    lowered = value.strip().lower()
    resolved = SOFTWARE_ALIASES.get(lowered, value)
    return re.sub(r"[\s_\-./()（）:：,，、`'\"“”]+", "", resolved.lower())


def ascii_tokens(value: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", value.lower()))


def tech_tokens(value: str) -> set[str]:
    return {
        tok
        for tok in ascii_tokens(value)
        if tok not in ASCII_STOPWORDS and (len(tok) >= 3 or tok in SHORT_TECH_TOKENS)
    }


def cjk_bigrams(value: str) -> set[str]:
    chars = re.findall(r"[\u4e00-\u9fff]", value)
    if len(chars) < 2:
        return set(chars)
    return {chars[i] + chars[i + 1] for i in range(len(chars) - 1)}


def cjk_chars(value: str) -> set[str]:
    return set(re.findall(r"[\u4e00-\u9fff]", value))


def jaccard(first: set[str], second: set[str]) -> float:
    if not first or not second:
        return 0.0
    return len(first & second) / len(first | second)


def dice(first: set[str], second: set[str]) -> float:
    if not first or not second:
        return 0.0
    return (2 * len(first & second)) / (len(first) + len(second))


def _unambiguous_hardware_contains(first: str, second: str) -> bool:
    """Allow safe brand+model containment without conflating modifiers like 'mini' or numbers."""
    f_comp, s_comp = compact_text(first), compact_text(second)
    if min(len(f_comp), len(s_comp)) < 4:
        return False
    if f_comp not in s_comp and s_comp not in f_comp:
        return False
    f_toks, s_toks = ascii_tokens(first), ascii_tokens(second)
    if (f_toks ^ s_toks) & DISTINGUISHING_MODIFIERS:
        return False
    f_nums = {t for t in f_toks if t.isdigit()}
    s_nums = {t for t in s_toks if t.isdigit()}
    if f_nums and s_nums and f_nums != s_nums:
        return False
    return True


def _phrase_similarity(pred_name: str, candidate: str) -> tuple[float, int, int]:
    """Return (max_lexical_similarity, shared_tech_tokens, shared_cjk_chars)."""
    t_sim = jaccard(tech_tokens(pred_name), tech_tokens(candidate))
    b_sim = dice(cjk_bigrams(pred_name), cjk_bigrams(candidate))
    shared_tech = len(tech_tokens(pred_name) & tech_tokens(candidate))
    shared_cjk = len(cjk_chars(pred_name) & cjk_chars(candidate))
    c_sim = jaccard(cjk_chars(pred_name), cjk_chars(candidate))
    return max(t_sim, b_sim, c_sim), shared_tech, shared_cjk


def entity_match_score(
    gold: dict,
    pred: dict,
    *,
    mode: str,
    same_type_gold_count: int,
) -> tuple[int, float, str] | None:
    """Return (tier, similarity, reason) or None. Lower tier is better (0=exact)."""
    g_type = gold["entity_type"]
    p_type = pred["entity_type"]
    names = [gold["canonical_name"], *gold.get("aliases", [])]
    p_name = pred["name"]
    p_comp = compact_text(p_name)

    if g_type in FREE_PHRASE_TYPES or p_type in FREE_PHRASE_TYPES:
        if g_type != p_type:
            return None
        if any(p_comp == compact_text(c) for c in names if compact_text(c)):
            return (0, 1.0, "exact")
        best_sim, best_tech, best_cjk = 0.0, 0, 0
        for cand in names:
            sim, s_tech, s_cjk = _phrase_similarity(p_name, cand)
            if (sim, s_tech, s_cjk) > (best_sim, best_tech, best_cjk):
                best_sim, best_tech, best_cjk = sim, s_tech, s_cjk
        rank_score = round(best_sim + 0.5 * min(best_tech, 2), 4)
        if best_sim >= 0.25 or best_tech >= 1:
            return (1, rank_score, "phrase_strict")
        if (
            mode == "relaxed"
            and same_type_gold_count == 1
            and best_sim >= 0.12
            and (best_tech >= 1 or best_cjk >= 2)
        ):
            return (2, rank_score, "phrase_relaxed_single")
        return None

    # Named entities (product, component, software, protocol, technology, etc.)
    if mode == "strict":
        if g_type != p_type:
            return None
        if any(p_comp == compact_text(c) for c in names if compact_text(c)):
            return (0, 1.0, "exact")
    else:
        types_ok = g_type == p_type or ({g_type, p_type} <= HARDWARE_COMPATIBLE)
        if not types_ok:
            return None
        if any(p_comp == compact_text(c) for c in names if compact_text(c)):
            return (0 if g_type == p_type else 1, 1.0, "exact_or_compat_alias")

    if gold.get("scope") == "topic":
        best_sim, best_tech, best_cjk = 0.0, 0, 0
        for cand in names:
            sim, s_tech, s_cjk = _phrase_similarity(p_name, cand)
            if (sim, s_tech, s_cjk) > (best_sim, best_tech, best_cjk):
                best_sim, best_tech, best_cjk = sim, s_tech, s_cjk
        if best_sim >= 0.25 or best_tech >= 1:
            rank_score = round(best_sim + 0.5 * min(best_tech, 2), 4)
            return (1, rank_score, "topic_phrase")

    if mode == "relaxed" and any(_unambiguous_hardware_contains(p_name, c) for c in names):
        return (2, 0.8, "substring_relaxed")
    return None


def _max_bipartite(adjacency: list[list[int]]) -> dict[int, int]:
    """Return {gold_index: pred_index} maximum matching."""
    assignments: dict[int, int] = {}

    def augment(pi: int, seen: set[int]) -> bool:
        for gi in adjacency[pi]:
            if gi in seen:
                continue
            seen.add(gi)
            if gi not in assignments or augment(assignments[gi], seen):
                assignments[gi] = pi
                return True
        return False

    for pi in sorted(range(len(adjacency)), key=lambda i: (len(adjacency[i]), i)):
        augment(pi, set())
    return assignments


def _max_weight_bipartite(
    n_pred: int,
    n_gold: int,
    edges: list[tuple[int, int, float]],
) -> dict[int, int]:
    """Exact maximum-weight one-to-one matching {gold_index: pred_index} via min-cost flow."""
    if not edges or n_pred == 0 or n_gold == 0:
        return {}
    src = 0
    snk = 1 + n_pred + n_gold
    total_nodes = snk + 1
    graph: list[list[list]] = [[] for _ in range(total_nodes)]

    def add_edge(u: int, v: int, cap: int, cost: int):
        fwd = [v, cap, cost, len(graph[v])]
        rev = [u, 0, -cost, len(graph[u])]
        graph[u].append(fwd)
        graph[v].append(rev)

    for pi in range(n_pred):
        add_edge(src, 1 + pi, 1, 0)
    for gj in range(n_gold):
        add_edge(1 + n_pred + gj, snk, 1, 0)
    for pi, gi, weight in edges:
        cost = -int(round(weight * 10000))
        if cost < 0:
            add_edge(1 + pi, 1 + n_pred + gi, 1, cost)

    inf = 10**18
    while True:
        dist = [inf] * total_nodes
        parent: list[tuple[int, int] | None] = [None] * total_nodes
        dist[src] = 0
        for _ in range(total_nodes - 1):
            updated = False
            for u in range(total_nodes):
                if dist[u] == inf:
                    continue
                for idx, (v, cap, cost, _) in enumerate(graph[u]):
                    if cap > 0 and dist[u] + cost < dist[v]:
                        dist[v] = dist[u] + cost
                        parent[v] = (u, idx)
                        updated = True
            if not updated:
                break
        if dist[snk] >= 0 or parent[snk] is None:
            break
        cur = snk
        while cur != src:
            u, idx = parent[cur]
            edge = graph[u][idx]
            rev = graph[cur][edge[3]]
            edge[1] -= 1
            rev[1] += 1
            cur = u

    matched: dict[int, int] = {}
    for pi in range(n_pred):
        u = 1 + pi
        for v, cap, _, _ in graph[u]:
            if 1 + n_pred <= v < snk and cap == 0:
                matched[v - (1 + n_pred)] = pi
    return matched


def align_entities(gold_entities: list[dict], pred_entities: list[dict], *, mode: str) -> dict:
    """One-to-one entity alignment maximizing tier priority and similarity weight."""
    type_counts = Counter(e["entity_type"] for e in gold_entities)
    tier_base = {0: 1000.0, 1: 100.0, 2: 10.0}
    edges: list[tuple[int, int, float]] = []
    edge_meta: dict[tuple[int, int], tuple[int, float, str]] = {}

    for pi, pred in enumerate(pred_entities):
        for gi, gold in enumerate(gold_entities):
            scored = entity_match_score(
                gold,
                pred,
                mode=mode,
                same_type_gold_count=type_counts[gold["entity_type"]],
            )
            if scored is not None:
                tier, sim, reason = scored
                weight = tier_base.get(tier, 1.0) + sim
                edges.append((pi, gi, weight))
                edge_meta[(pi, gi)] = (tier, sim, reason)

    matched = _max_weight_bipartite(len(pred_entities), len(gold_entities), edges)
    used_p: set[int] = set(matched.values())
    used_g: set[int] = set(matched.keys())
    pred_to_gold: dict[int, int] = {pi: gi for gi, pi in matched.items()}
    match_details = []
    for gi, pi in matched.items():
        tier, sim, reason = edge_meta[(pi, gi)]
        match_details.append(
            {
                "pred_index": pi,
                "pred_id": pred_entities[pi]["id"],
                "pred_name": pred_entities[pi]["name"],
                "pred_type": pred_entities[pi]["entity_type"],
                "gold_index": gi,
                "gold_key": gold_entities[gi]["key"],
                "gold_name": gold_entities[gi]["canonical_name"],
                "gold_type": gold_entities[gi]["entity_type"],
                "tier": tier,
                "similarity": sim,
                "reason": reason,
            }
        )

    return {
        "pred_id_to_gold_key": {
            pred_entities[pi]["id"]: gold_entities[gi]["key"] for pi, gi in pred_to_gold.items()
        },
        "matches": sorted(match_details, key=lambda r: r["pred_index"]),
        "unmatched_pred": [
            pred_entities[pi] for pi in range(len(pred_entities)) if pi not in used_p
        ],
        "unmatched_gold": [
            gold_entities[gi] for gi in range(len(gold_entities)) if gi not in used_g
        ],
    }


def _endpoints(subj: str, obj: str, predicate: str) -> tuple[str, str]:
    return tuple(sorted((subj, obj))) if predicate in SYMMETRIC else (subj, obj)


def _match_relations(
    gold_item: dict,
    pred_item: dict,
    *,
    mode: str,
) -> dict:
    gold_entities = gold_item.get("entities", [])
    pred_entities = pred_item.get("entities", [])
    pred_relations = pred_item.get("relations", [])
    core_gold = gold_item.get("core_relations", [])
    acc_gold = gold_item.get("acceptable_relations", [])

    alignment = align_entities(gold_entities, pred_entities, mode=mode)
    id_to_key = alignment["pred_id_to_gold_key"]

    core_specs = [
        (r, _endpoints(r["subject"], r["object"], r["predicate"]), r["predicate"])
        for r in core_gold
    ]
    acc_specs = [
        (r, _endpoints(r["subject"], r["object"], r["predicate"]), r["predicate"]) for r in acc_gold
    ]

    pred_mapped = []
    for pi, rel in enumerate(pred_relations):
        sk = id_to_key.get(rel["subject_id"])
        ok = id_to_key.get(rel["object_id"])
        pred_mapped.append((pi, rel, sk, ok))

    # Pass 1: match predictions against core_relations
    core_adj = [[] for _ in pred_mapped]
    for pi, rel, sk, ok in pred_mapped:
        if sk is None or ok is None:
            continue
        p_pair = _endpoints(sk, ok, rel["predicate"])
        for gi, (_, g_pair, g_pred) in enumerate(core_specs):
            if rel["predicate"] == g_pred and p_pair == g_pair:
                core_adj[pi].append(gi)
    core_assign = _max_bipartite(core_adj)
    matched_p = set(core_assign.values())

    # Pass 2: match remaining predictions against acceptable_relations
    rem_preds = [pi for pi in range(len(pred_mapped)) if pi not in matched_p]
    acc_adj = [[] for _ in rem_preds]
    for local_pi, pi in enumerate(rem_preds):
        _, rel, sk, ok = pred_mapped[pi]
        if sk is None or ok is None:
            continue
        p_pair = _endpoints(sk, ok, rel["predicate"])
        for gi, (_, g_pair, g_pred) in enumerate(acc_specs):
            if rel["predicate"] == g_pred and p_pair == g_pair:
                acc_adj[local_pi].append(gi)
    acc_assign_local = _max_bipartite(acc_adj)
    acc_assign = {gi: rem_preds[local_pi] for gi, local_pi in acc_assign_local.items()}
    matched_p.update(acc_assign.values())

    # Detect entity-pair matches where predicate differed
    all_gold_undirected = {
        tuple(sorted((r["subject"], r["object"]))): r["predicate"]
        for r in [*core_gold, *acc_gold]
    }
    predicate_mismatches = []
    extra_predictions = []
    ent_by_id = {e["id"]: e for e in pred_entities}
    for pi, rel, sk, ok in pred_mapped:
        if pi in matched_p:
            continue
        sname = ent_by_id.get(rel["subject_id"], {}).get("name", rel["subject_id"])
        oname = ent_by_id.get(rel["object_id"], {}).get("name", rel["object_id"])
        row = {
            "subject": sname,
            "predicate": rel["predicate"],
            "object": oname,
            "summary": rel.get("summary", ""),
            "mapped_subject": sk,
            "mapped_object": ok,
        }
        if sk and ok and tuple(sorted((sk, ok))) in all_gold_undirected:
            row["expected_predicate"] = all_gold_undirected[tuple(sorted((sk, ok)))]
            predicate_mismatches.append(row)
        else:
            extra_predictions.append(row)

    matched_core = [
        {
            "gold_key": core_gold[gi]["key"],
            "pred_index": pi,
            "predicate": core_gold[gi]["predicate"],
        }
        for gi, pi in sorted(core_assign.items())
    ]
    matched_acc = [
        {"gold_key": acc_gold[gi]["key"], "pred_index": pi, "predicate": acc_gold[gi]["predicate"]}
        for gi, pi in sorted(acc_assign.items())
    ]
    missed_core = [core_gold[gi] for gi in range(len(core_gold)) if gi not in core_assign]

    return {
        "entity_alignment": alignment,
        "tp_core": len(matched_core),
        "tp_acceptable": len(matched_acc),
        "tp_valid": len(matched_core) + len(matched_acc),
        "pred_count": len(pred_relations),
        "gold_core_count": len(core_gold),
        "matched_core": matched_core,
        "matched_acceptable": matched_acc,
        "missed_core": missed_core,
        "predicate_mismatches": predicate_mismatches,
        "extra_predictions": extra_predictions,
    }


def score_gate(gold_items: list[dict], pred_by_id: dict[str, dict]) -> dict:
    """Compute gate classification accuracy, 3x3 confusion matrix, and per-class F1."""
    confusion = {g: {p: 0 for p in [*DECISIONS, "failed"]} for g in DECISIONS}
    correct = 0
    prefilter_ok = True
    for g in gold_items:
        pred = pred_by_id[g["id"]]
        p_dec = pred["decision"] if pred["decision"] in DECISIONS else "failed"
        confusion[g["decision"]][p_dec] += 1
        if p_dec == g["decision"]:
            correct += 1
        if g["decision"] == "defer" and g.get("reason_code") == "topic_too_long":
            if not (pred.get("prefiltered") and pred.get("http_calls", 0) == 0):
                prefilter_ok = False

    per_class = {}
    for dec in DECISIONS:
        tp = confusion[dec][dec]
        fp = sum(confusion[g][dec] for g in DECISIONS if g != dec)
        fn = sum(confusion[dec][p] for p in [*DECISIONS, "failed"] if p != dec)
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0
        per_class[dec] = {
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "precision": round(prec, 4),
            "recall": round(rec, 4),
            "f1": round(f1, 4),
        }

    return {
        "total_items": len(gold_items),
        "correct": correct,
        "accuracy": round(correct / len(gold_items), 4) if gold_items else 0.0,
        "confusion": confusion,
        "per_class": per_class,
        "topic_too_long_prefiltered_zero_http": prefilter_ok,
    }


def score_compliance(gold_items: list[dict], pred_by_id: dict[str, dict]) -> dict:
    failed, over_limit, empty_extract, non_empty_non_extract = [], [], [], []
    for g in gold_items:
        p = pred_by_id[g["id"]]
        if p.get("status") == "failed" or p.get("decision") not in DECISIONS:
            failed.append(g["id"])
            continue
        rels = p.get("relations", [])
        ents = p.get("entities", [])
        if len(rels) > 3:
            over_limit.append(g["id"])
        if p["decision"] == "extract" and len(rels) == 0:
            empty_extract.append(g["id"])
        if p["decision"] != "extract" and (rels or ents):
            non_empty_non_extract.append(g["id"])
    return {
        "failed_items": failed,
        "over_limit_items": over_limit,
        "empty_extract_items": empty_extract,
        "non_empty_non_extract_items": non_empty_non_extract,
    }


def score_relations(gold_items: list[dict], pred_by_id: dict[str, dict]) -> dict:
    modes = {}
    per_item = {g["id"]: {} for g in gold_items}
    extract_total = sum(1 for g in gold_items if g["decision"] == "extract")

    for mode in ("strict", "relaxed"):
        tp_core = tp_acc = tp_valid = total_pred = total_core = pred_mismatch = 0
        topic_hits = 0
        for g in gold_items:
            res = _match_relations(g, pred_by_id[g["id"]], mode=mode)
            per_item[g["id"]][mode] = res
            tp_core += res["tp_core"]
            tp_acc += res["tp_acceptable"]
            tp_valid += res["tp_valid"]
            total_pred += res["pred_count"]
            total_core += res["gold_core_count"]
            pred_mismatch += len(res["predicate_mismatches"])
            if g["decision"] == "extract" and res["tp_core"] >= 1:
                topic_hits += 1

        prec = tp_valid / total_pred if total_pred else 0.0
        rec = tp_core / total_core if total_core else 0.0
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0
        modes[mode] = {
            "tp_core": tp_core,
            "tp_acceptable": tp_acc,
            "tp_valid": tp_valid,
            "total_pred_relations": total_pred,
            "total_gold_core_relations": total_core,
            "valid_precision": round(prec, 4),
            "core_recall": round(rec, 4),
            "f1": round(f1, 4),
            "topic_core_hits": topic_hits,
            "extract_topics": extract_total,
            "topic_core_hit_rate": round(topic_hits / extract_total, 4) if extract_total else 0.0,
            "entity_pair_predicate_mismatch": pred_mismatch,
        }
    return {"modes": modes, "per_item": per_item}


def evaluate_predictions(gold_data: dict, predictions: list[dict]) -> dict:
    """Compute complete deterministic scores from dataset and predictions list."""
    gold_items = gold_data["items"]
    pred_by_id = {p["id"]: p for p in predictions}
    if set(pred_by_id) != {g["id"] for g in gold_items}:
        raise ValueError("预测条目 ID 与数据集不一致")
    gate = score_gate(gold_items, pred_by_id)
    compliance = score_compliance(gold_items, pred_by_id)
    relations = score_relations(gold_items, pred_by_id)

    total_wall_s = round(sum(float(p.get("wall_s") or 0.0) for p in predictions), 4)
    total_calls = sum(int(p.get("http_calls") or 0) for p in predictions)
    total_replays = sum(int(p.get("cache_replays") or 0) for p in predictions)
    prompt_tok = sum(int(p.get("prompt_tokens") or 0) for p in predictions)
    comp_tok = sum(int(p.get("completion_tokens") or 0) for p in predictions)
    total_tok = sum(int(p.get("total_tokens") or 0) for p in predictions)
    cached_tok = sum(int(p.get("cached_tokens") or 0) for p in predictions)

    return {
        "gate": gate,
        "compliance": compliance,
        "relations": relations["modes"],
        "per_item_scoring": relations["per_item"],
        "runtime": {
            "sum_item_wall_s": total_wall_s,
            "http_calls": total_calls,
            "cache_replays": total_replays,
            "prompt_tokens": prompt_tok,
            "completion_tokens": comp_tok,
            "total_tokens": total_tok,
            "cached_tokens": cached_tok,
        },
    }


def _extract_usage_totals(usage: dict) -> dict[str, int]:
    totals = Counter()
    for row in usage.values():
        if not isinstance(row, dict):
            continue
        for k in (
            "http_responses",
            "checkpoint_replays",
            "prompt_tokens",
            "completion_tokens",
            "total_tokens",
            "cached_tokens",
        ):
            totals[k] += int(row.get(k) or 0)
    return {
        "http_calls": totals["http_responses"],
        "cache_replays": totals["checkpoint_replays"],
        "prompt_tokens": totals["prompt_tokens"],
        "completion_tokens": totals["completion_tokens"],
        "total_tokens": totals["total_tokens"],
        "cached_tokens": totals["cached_tokens"],
    }


async def run_live(gold_data: dict, settings: Settings, cache_dir: Path, concurrency: int) -> dict:
    policy = policy_id(settings)
    max_topic_chars = int(gold_data.get("max_topic_chars") or settings.forum_graph_max_topic_chars)
    cache_dir.mkdir(parents=True, exist_ok=True)
    sem = asyncio.Semaphore(max(1, concurrency))
    t0_batch = time.perf_counter()

    async def run_one(item: dict) -> dict:
        material = Material.model_validate(item["source"]["material"])
        client = ForumClient(settings, cache_dir)
        async with sem:
            t0 = time.perf_counter()
            try:
                res = await extract_topic(
                    material, client, policy, max_topic_chars=max_topic_chars
                )
                wall_s = round(time.perf_counter() - t0, 4)
                usage = client.usage.snapshot()
                utot = _extract_usage_totals(usage)
                print(
                    f"[done] {item['id']} ({material.source_id}) "
                    f"gold={item['decision']} pred={res['decision']} "
                    f"wall={wall_s}s calls={utot['http_calls']} "
                    f"replays={utot['cache_replays']} E={len(res['entities'])} "
                    f"R={len(res['relations'])}",
                    flush=True,
                )
                return {
                    "id": item["id"],
                    "source_id": material.source_id,
                    "title": material.title,
                    "status": "ok",
                    "decision": res["decision"],
                    "reason_code": res["reason_code"],
                    "reason": res["reason"],
                    "prefiltered": bool(res.get("prefiltered")),
                    "entities": res["entities"],
                    "relations": res["relations"],
                    "entity_rejections": res.get("entity_rejections", {}),
                    "review": res.get("review", {}),
                    "proposal": res.get("proposal", {}),
                    "wall_s": wall_s,
                    "usage": usage,
                    "trace": client.trace,
                    **utot,
                    "error": None,
                }
            except Exception as exc:  # noqa: BLE001
                wall_s = round(time.perf_counter() - t0, 4)
                usage = client.usage.snapshot()
                utot = _extract_usage_totals(usage)
                print(
                    f"[fail] {item['id']} ({material.source_id}) error={type(exc).__name__}: {exc}",
                    flush=True,
                )
                return {
                    "id": item["id"],
                    "source_id": material.source_id,
                    "title": material.title,
                    "status": "failed",
                    "decision": "failed",
                    "reason_code": "error",
                    "reason": str(exc),
                    "prefiltered": False,
                    "entities": [],
                    "relations": [],
                    "entity_rejections": {},
                    "review": {},
                    "proposal": {},
                    "wall_s": wall_s,
                    "usage": usage,
                    "trace": client.trace,
                    **utot,
                    "error": f"{type(exc).__name__}: {exc}",
                }

    predictions = await asyncio.gather(*(run_one(item) for item in gold_data["items"]))
    batch_wall_s = round(time.perf_counter() - t0_batch, 4)
    return {
        "policy_id": policy,
        "llm_model": settings.llm_model,
        "max_topic_chars": max_topic_chars,
        "batch_wall_s": batch_wall_s,
        "predictions": predictions,
    }


def render_markdown(gold_data: dict, report: dict) -> str:
    meta = report["meta"]
    scores = report["scores"]
    gate = scores["gate"]
    comp = scores["compliance"]
    rt = scores["runtime"]
    preds = {p["id"]: p for p in report["predictions"]}

    lines = [
        "# forum-graph-v2 评测报告（forum-gold-v2）",
        "",
        "## 一、运行概览",
        "",
        f"- **评测集版本**：`{meta['dataset_version']}` (`status={meta['dataset_status']}`, "
        f"`20` 主题)",
        f"- **评测时间**：`{meta['evaluated_at']}`",
        f"- **模型与策略**：`{meta['llm_model']}` / `{meta['policy_id']}`",
        f"- **并发与缓存模式**：`concurrency={meta['concurrency']}`, "
        f"`cold_start={meta['cold_start']}`, `batch_wall_s={meta['batch_wall_s']}s`",
        f"- **调用与 Token 消耗**：HTTP 调用 `{rt['http_calls']}` 次（缓存复用 "
        f"`{rt['cache_replays']}` 次），总 Token `{rt['total_tokens']}` "
        f"（prompt `{rt['prompt_tokens']}` + completion `{rt['completion_tokens']}`）",
        "",
        "## 二、核心指标汇总",
        "",
        "### 1. 门控分类（extract / skip / defer）",
        "",
        f"- **整体准确率**：**{gate['correct']} / {gate['total_items']} ({gate['accuracy']:.1%})**",
        f"- **超长预筛检查（`FGV2-019 topic_too_long` 零调用拦截）**："
        f"`{gate['topic_too_long_prefiltered_zero_http']}`",
        "",
        "| Gold / Pred | extract | skip | defer | failed |",
        "|---|---:|---:|---:|---:|",
    ]
    for g_dec in DECISIONS:
        row = gate["confusion"][g_dec]
        lines.append(
            f"| **{g_dec}** | {row['extract']} | {row['skip']} | "
            f"{row['defer']} | {row['failed']} |"
        )
    lines.extend(
        [
            "",
            "| 类别 | Precision | Recall | F1 |",
            "|---|---:|---:|---:|",
        ]
    )
    for dec in DECISIONS:
        c = gate["per_class"][dec]
        lines.append(
            f"| `{dec}` | {c['precision']:.1%} | {c['recall']:.1%} | {c['f1']:.1%} |"
        )

    lines.extend(
        [
            "",
            "### 2. 三元组抽取质量（Strict vs Relaxed 对齐）",
            "",
            "| 评估模式 | Valid Precision | Core Recall | F1 | Topic Core Hit Rate | "
            "TP(core) | TP(acc) | Pred Total | Gold Core | 实体对命中但谓词不同 |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for mode in ("strict", "relaxed"):
        m = scores["relations"][mode]
        lines.append(
            f"| `{mode}` | {m['valid_precision']:.1%} | {m['core_recall']:.1%} | "
            f"{m['f1']:.1%} | {m['topic_core_hits']}/{m['extract_topics']} "
            f"({m['topic_core_hit_rate']:.1%}) | {m['tp_core']} | {m['tp_acceptable']} | "
            f"{m['total_pred_relations']} | {m['total_gold_core_relations']} | "
            f"{m['entity_pair_predicate_mismatch']} |"
        )

    lines.extend(
        [
            "",
            "### 3. 结构合规性",
            "",
            f"- 失败条目（`failed_items`）：`{comp['failed_items']}`",
            f"- 超过 3 条上限（`over_limit_items`）：`{comp['over_limit_items']}`",
            "- 判 `extract` 但产出 0 条关系（`empty_extract_items`）："
            f"`{comp['empty_extract_items']}`",
            f"- 非 `extract` 仍残余实体/关系（`non_empty_non_extract_items`）："
            f"`{comp['non_empty_non_extract_items']}`",
            "",
            "## 三、逐主题评测明细（按 Relaxed / Strict 展示）",
            "",
            "| ID | 主题 | Gold -> Pred | Wall | Calls/Tok | Strict (Core/Valid/Pred) | "
            "Relaxed (Core/Valid/Pred) |",
            "|---|---|---|---:|---:|---|---|",
        ]
    )
    for item in gold_data["items"]:
        iid = item["id"]
        p = preds[iid]
        sr = scores["per_item_scoring"][iid]["strict"]
        rr = scores["per_item_scoring"][iid]["relaxed"]
        mark = "OK" if item["decision"] == p["decision"] else "MISMATCH"
        lines.append(
            f"| `{iid}` | {p['source_id']} | `{item['decision']}` -> `{p['decision']}` "
            f"({mark}) | {p['wall_s']}s | {p['http_calls']} / {p['total_tokens']} | "
            f"{sr['tp_core']}/{sr['tp_valid']}/{sr['pred_count']} "
            f"(gold {sr['gold_core_count']}) | "
            f"{rr['tp_core']}/{rr['tp_valid']}/{rr['pred_count']} |"
        )

    lines.append("")
    for item in gold_data["items"]:
        iid = item["id"]
        p = preds[iid]
        rr = scores["per_item_scoring"][iid]["relaxed"]
        ent_by_id = {e["id"]: e for e in p.get("entities", [])}
        g_ents = {e["key"]: e for e in item.get("entities", [])}
        lines.append(f"### {iid} · {item['source']['material']['title']} (`{p['source_id']}`)")
        lines.append(
            f"- 决策：`{item['decision']}` vs 预测 `{p['decision']}` (`{p['reason_code']}`) | "
            f"耗时 `{p['wall_s']}s` | HTTP `{p['http_calls']}` | Tokens `{p['total_tokens']}`"
        )
        if p.get("entity_rejections"):
            rej_json = json.dumps(p["entity_rejections"], ensure_ascii=False)
            lines.append(f"- 程序实体拦截：`{rej_json}`")
        if rr["entity_alignment"]["matches"]:
            aligned = ", ".join(
                f"{m['pred_name']}[{m['pred_type']}] ≈ "
                f"{m['gold_name']}[{m['gold_type']}] ({m['reason']})"
                for m in rr["entity_alignment"]["matches"]
            )
            lines.append(f"- 实体对齐（relaxed）：{aligned}")
        if p.get("relations"):
            lines.append("- **模型输出三元组**：")
            for idx, rel in enumerate(p["relations"]):
                sn = ent_by_id.get(rel["subject_id"], {}).get("name", rel["subject_id"])
                on = ent_by_id.get(rel["object_id"], {}).get("name", rel["object_id"])
                tag = "未匹配"
                for mc in rr["matched_core"]:
                    if mc["pred_index"] == idx:
                        tag = f"命中 core `{mc['gold_key']}`"
                for ma in rr["matched_acceptable"]:
                    if ma["pred_index"] == idx:
                        tag = f"命中 acceptable `{ma['gold_key']}`"
                lines.append(
                    f"  - [{tag}] `({sn}) -[{rel['predicate']}]-> ({on})`：{rel.get('summary', '')}"
                )
        if rr["missed_core"]:
            lines.append("- **未命中 Gold 核心三元组**：")
            for g_rel in rr["missed_core"]:
                sn = g_ents[g_rel["subject"]]["canonical_name"]
                on = g_ents[g_rel["object"]]["canonical_name"]
                lines.append(
                    f"  - `{g_rel['key']}`: `({sn}) -[{g_rel['predicate']}]-> ({on})` — "
                    f"{g_rel['summary']}"
                )
        lines.append("")

    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--env-file", nargs="*", default=[".env", ".env.forum-graph"])
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE_DIR)
    parser.add_argument("--cold-start", action="store_true")
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--predictions", type=Path, default=None)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--markdown-output", type=Path, default=None)
    parser.add_argument("--allow-draft", action="store_true")
    args = parser.parse_args()

    raw_bytes = args.dataset.read_bytes()
    gold_data = json.loads(raw_bytes.decode("utf-8"))
    summary = validate(gold_data)
    if gold_data["status"] != "human_reviewed" and not args.allow_draft:
        raise ValueError("评测集尚未标为 human_reviewed，若确需评测草稿请传入 --allow-draft")

    if args.predictions is not None:
        prev = json.loads(args.predictions.read_text(encoding="utf-8"))
        predictions = prev["predictions"]
        meta = {
            **prev["meta"],
            "re_scored_at": datetime.now(UTC).isoformat(),
            "dataset_version": gold_data["version"],
            "dataset_status": summary["status"],
        }
    else:
        env_paths = [str(ROOT / f if not Path(f).is_absolute() else Path(f)) for f in args.env_file]
        settings = Settings(_env_file=tuple(env_paths))
        if args.cold_start and args.cache_dir.exists():
            shutil.rmtree(args.cache_dir)
        run_out = asyncio.run(run_live(gold_data, settings, args.cache_dir, args.concurrency))
        predictions = run_out["predictions"]
        meta = {
            "evaluated_at": datetime.now(UTC).isoformat(),
            "dataset_version": gold_data["version"],
            "dataset_status": summary["status"],
            "dataset_path": str(args.dataset),
            "llm_model": run_out["llm_model"],
            "policy_id": run_out["policy_id"],
            "max_topic_chars": run_out["max_topic_chars"],
            "concurrency": args.concurrency,
            "cold_start": args.cold_start,
            "batch_wall_s": run_out["batch_wall_s"],
        }

    scores = evaluate_predictions(gold_data, predictions)
    report = {"meta": meta, "scores": scores, "predictions": predictions}
    save_json(args.output, report)

    if args.markdown_output is not None:
        args.markdown_output.parent.mkdir(parents=True, exist_ok=True)
        args.markdown_output.write_text(render_markdown(gold_data, report), encoding="utf-8")

    print(
        json.dumps(
            {
                "output": str(args.output),
                "markdown_output": str(args.markdown_output) if args.markdown_output else None,
                "gate": {
                    "accuracy": scores["gate"]["accuracy"],
                    "correct": scores["gate"]["correct"],
                    "total_items": scores["gate"]["total_items"],
                    "topic_too_long_prefiltered_zero_http": scores["gate"][
                        "topic_too_long_prefiltered_zero_http"
                    ],
                },
                "relations": scores["relations"],
                "compliance": scores["compliance"],
                "runtime": scores["runtime"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
