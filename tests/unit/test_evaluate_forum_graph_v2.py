"""Offline unit tests for deterministic forum-graph-v2 evaluation scoring and rendering."""

import copy
import json

import pytest

from scripts.evaluate_forum_graph_v2 import (
    align_entities,
    evaluate_predictions,
    render_markdown,
)
from scripts.forum_gold_v2_dataset import DEFAULT_DATASET


@pytest.fixture
def dataset():
    return json.loads(DEFAULT_DATASET.read_text(encoding="utf-8"))


def _perfect_predictions(gold_data, *, use_acceptable_for_first=False):
    preds = []
    for item in gold_data["items"]:
        decision = item["decision"]
        entities = [
            {
                "id": f"pred:{item['id']}:{e['key']}",
                "name": e["canonical_name"],
                "entity_type": e["entity_type"],
                "scope": e["scope"],
            }
            for e in item.get("entities", [])
        ]
        rels = []
        if decision == "extract":
            source_rels = (
                [item["acceptable_relations"][0]]
                if use_acceptable_for_first and item.get("acceptable_relations")
                else item["core_relations"]
            )
            for r in source_rels:
                rels.append(
                    {
                        "key": r["key"],
                        "subject_id": f"pred:{item['id']}:{r['subject']}",
                        "predicate": r["predicate"],
                        "object_id": f"pred:{item['id']}:{r['object']}",
                        "summary": r["summary"],
                        "qualifiers": r["qualifiers"],
                    }
                )
        preds.append(
            {
                "id": item["id"],
                "source_id": item["source"]["source_id"],
                "title": item["source"]["material"]["title"],
                "status": "ok",
                "decision": decision,
                "reason_code": item["reason_code"],
                "reason": item["reason"],
                "prefiltered": item["reason_code"] == "topic_too_long",
                "entities": entities,
                "relations": rels,
                "wall_s": 1.0,
                "http_calls": (
                    0
                    if item["reason_code"] == "topic_too_long"
                    else (2 if decision == "extract" else 1)
                ),
                "cache_replays": 0,
                "prompt_tokens": 100,
                "completion_tokens": 20,
                "total_tokens": 120,
                "cached_tokens": 0,
            }
        )
    return preds


def test_perfect_core_predictions_yield_unit_scores(dataset):
    preds = _perfect_predictions(dataset)
    scores = evaluate_predictions(dataset, preds)
    assert scores["gate"]["accuracy"] == 1.0
    assert scores["gate"]["topic_too_long_prefiltered_zero_http"] is True
    for mode in ("strict", "relaxed"):
        m = scores["relations"][mode]
        assert m["valid_precision"] == 1.0
        assert m["core_recall"] == 1.0
        assert m["f1"] == 1.0
        assert m["topic_core_hit_rate"] == 1.0
        assert m["tp_core"] == 23
    assert not scores["compliance"]["failed_items"]
    assert not scores["compliance"]["over_limit_items"]


def test_acceptable_relation_keeps_precision_without_inflating_core_recall(dataset):
    preds = _perfect_predictions(dataset, use_acceptable_for_first=True)
    scores = evaluate_predictions(dataset, preds)
    m = scores["relations"]["strict"]
    assert m["valid_precision"] == 1.0
    assert m["tp_acceptable"] >= 1
    assert m["core_recall"] < 1.0


def test_symmetric_and_directed_predicate_orientation(dataset):
    # FGV2-014 has connected_to (symmetric), FGV2-001 has reports_fault (directed)
    preds = _perfect_predictions(dataset)
    fg14 = next(p for p in preds if p["id"] == "FGV2-014")
    r_conn = next(r for r in fg14["relations"] if r["predicate"] == "connected_to")
    r_conn["subject_id"], r_conn["object_id"] = r_conn["object_id"], r_conn["subject_id"]

    fg1 = next(p for p in preds if p["id"] == "FGV2-001")
    r_fault = next(r for r in fg1["relations"] if r["predicate"] == "reports_fault")
    r_fault["subject_id"], r_fault["object_id"] = r_fault["object_id"], r_fault["subject_id"]

    scores = evaluate_predictions(dataset, preds)
    assert scores["per_item_scoring"]["FGV2-014"]["strict"]["tp_core"] == len(fg14["relations"])
    assert scores["per_item_scoring"]["FGV2-001"]["strict"]["tp_core"] == 1


def test_false_positive_on_skip_topic_penalizes_gate_and_precision(dataset):
    preds = _perfect_predictions(dataset)
    skip_pred = next(p for p in preds if p["id"] == "FGV2-018")
    skip_pred["decision"] = "extract"
    skip_pred["entities"] = [
        {"id": "e1", "name": "PX4", "entity_type": "software", "scope": "v2:global"},
        {"id": "e2", "name": "Kestrel", "entity_type": "product", "scope": "v2:global"},
    ]
    skip_pred["relations"] = [
        {
            "key": "fp1",
            "subject_id": "e2",
            "predicate": "compatible_with",
            "object_id": "e1",
            "summary": "错误抽取的招聘需求关系",
            "qualifiers": {},
        }
    ]
    scores = evaluate_predictions(dataset, preds)
    assert scores["gate"]["accuracy"] == 0.95
    assert scores["relations"]["strict"]["valid_precision"] < 1.0
    assert scores["relations"]["relaxed"]["valid_precision"] < 1.0


def test_fault_phrase_alignment_distinguishes_paraphrase_from_unrelated():
    gold_entities = [
        {
            "key": "uart6_fault",
            "canonical_name": "UART6 焊盘外接无输出/不工作",
            "entity_type": "fault",
            "scope": "topic",
            "aliases": ["UART6 no 5V / not working"],
        },
        {
            "key": "sbf405",
            "canonical_name": "SpeedyBee F405 Wing",
            "entity_type": "product",
            "scope": "global",
            "aliases": [],
        },
    ]
    paraphrase = [
        {"id": "p1", "name": "UART6 外接 GPS 异常无法输出", "entity_type": "fault"},
        {"id": "p2", "name": "SpeedyBee F405 Wing", "entity_type": "product"},
    ]
    res_good = align_entities(gold_entities, paraphrase, mode="strict")
    assert res_good["pred_id_to_gold_key"]["p1"] == "uart6_fault"

    unrelated = [
        {"id": "u1", "name": "磁罗盘校准超时偏移", "entity_type": "fault"},
    ]
    res_bad = align_entities(gold_entities, unrelated, mode="relaxed")
    assert "u1" not in res_bad["pred_id_to_gold_key"]


def test_render_markdown_includes_summary_and_all_item_ids(dataset):
    preds = _perfect_predictions(dataset)
    scores = evaluate_predictions(dataset, preds)
    report = {
        "meta": {
            "evaluated_at": "2026-11-24T06:00:00Z",
            "dataset_version": "forum-gold-v2",
            "dataset_status": "human_reviewed",
            "llm_model": "test-model",
            "policy_id": "forum-graph-v2:test",
            "concurrency": 4,
            "cold_start": True,
            "batch_wall_s": 12.34,
        },
        "scores": scores,
        "predictions": preds,
    }
    md = render_markdown(copy.deepcopy(dataset), report)
    assert "| Gold / Pred |" in md
    assert "| `strict` |" in md
    assert "| `relaxed` |" in md
    for item in dataset["items"]:
        assert item["id"] in md


def test_topic_scoped_component_aligns_by_shared_tech_token_without_false_positive():
    gold_entities = [
        {
            "key": "gps_receiver",
            "canonical_name": "外置 GPS 接收机",
            "entity_type": "component",
            "scope": "topic",
            "aliases": ["external GPS source"],
        },
        {
            "key": "cube_orange",
            "canonical_name": "Cube Orange",
            "entity_type": "product",
            "scope": "global",
            "aliases": [],
        },
    ]
    preds = [
        {"id": "p1", "name": "NMEA GPS", "entity_type": "component"},
        {"id": "p2", "name": "RS232转UART转换器", "entity_type": "component"},
    ]
    for mode in ("strict", "relaxed"):
        res = align_entities(gold_entities, preds, mode=mode)
        assert res["pred_id_to_gold_key"]["p1"] == "gps_receiver"
        assert "p2" not in res["pred_id_to_gold_key"]


def test_weighted_alignment_prefers_higher_similarity_regardless_of_order():
    gold_entities = [
        {
            "key": "velocity_zero_setpoint",
            "canonical_name": "切入前间隔发送两次零速度 VelocityNedYaw 设定点",
            "entity_type": "method",
            "scope": "topic",
            "aliases": [],
        },
    ]
    preds = [
        {"id": "p_pos", "name": "PositionNedYaw 设定点", "entity_type": "method"},
        {"id": "p_vel", "name": "VelocityNedYaw 设定点", "entity_type": "method"},
    ]
    for mode in ("strict", "relaxed"):
        res = align_entities(gold_entities, preds, mode=mode)
        assert res["pred_id_to_gold_key"] == {"p_vel": "velocity_zero_setpoint"}
