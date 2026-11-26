"""Offline validation and safe HTML review rendering tests for forum-gold-v2."""

import copy
import json

import pytest

from scripts.forum_gold_v2_dataset import DEFAULT_DATASET, DEFAULT_OUTPUT, render, validate


@pytest.fixture
def dataset():
    return json.loads(DEFAULT_DATASET.read_text(encoding="utf-8"))


def test_frozen_v2_dataset_matches_expected_stratification(dataset):
    summary = validate(dataset)
    assert summary["status"] == "human_reviewed"
    assert summary["counts"]["items"] == 20
    assert summary["forums"] == {"ardupilot": 10, "px4": 10}
    assert summary["decisions"] == {"extract": 14, "skip": 4, "defer": 2}
    assert summary["counts"]["entities"] == 43
    assert summary["counts"]["core_relations"] == 23
    assert summary["counts"]["acceptable_relations"] == 10
    assert summary["counts"]["exclusions"] == 31
    by_id = {i["id"]: i for i in dataset["items"]}
    for item in dataset["items"]:
        used = {
            r[side]
            for r in [*item["core_relations"], *item["acceptable_relations"]]
            for side in ("subject", "object")
        }
        assert {e["key"] for e in item["entities"]} <= used
    fg2 = by_id["FGV2-002"]
    fg7 = by_id["FGV2-007"]
    fg8 = by_id["FGV2-008"]
    fg9 = by_id["FGV2-009"]
    fg12 = by_id["FGV2-012"]
    fg14 = by_id["FGV2-014"]
    assert any(e["key"] == "nmea" and e["canonical_name"] == "NMEA GPS" for e in fg2["entities"])
    assert next(r for r in fg2["core_relations"] if r["key"] == "r1")["subject"] == "nmea"
    assert all(ex["id"] != "ex2" for ex in fg7["exclusions"])
    assert fg7["acceptable_relations"] == []
    assert [r["key"] for r in fg8["core_relations"]] == ["r2"]
    assert next(r for r in fg9["core_relations"] if r["key"] == "r1")["subject"] == "mavsdk_python"
    assert all(rel["key"] != "r2" for rel in fg12["core_relations"])
    assert [r["key"] for r in fg14["acceptable_relations"]] == ["a2"]
    assert DEFAULT_OUTPUT.exists()


def test_source_text_cannot_change_behind_frozen_hash(dataset):
    dataset["items"][0]["source"]["material"]["posts"][0]["text"] += " edited"
    with pytest.raises(ValueError, match="冻结来源集合指纹"):
        validate(dataset)


def test_skip_item_cannot_carry_entities_or_relations(dataset):
    skip_item = next(i for i in dataset["items"] if i["decision"] == "skip")
    skip_item["entities"].append(
        {
            "key": "dummy",
            "canonical_name": "ArduPilot",
            "entity_type": "software",
            "scope": "global",
        }
    )
    with pytest.raises(ValueError, match="不能标注实体或关系三元组"):
        validate(dataset)


def test_extract_item_cannot_exceed_three_core_relations(dataset):
    ext = next(i for i in dataset["items"] if i["decision"] == "extract")
    while len(ext["core_relations"]) < 4:
        ext["core_relations"].append(
            {
                "key": f"extra_{len(ext['core_relations'])}",
                "subject": ext["core_relations"][0]["subject"],
                "predicate": "compatible_with",
                "object": ext["core_relations"][0]["object"],
                "summary": "多余测试条目",
                "qualifiers": {},
            }
        )
    with pytest.raises(ValueError, match="1 至 3 条"):
        validate(dataset)


def test_relation_endpoint_types_must_match_predicate_semantics(dataset):
    ext = next(i for i in dataset["items"] if i["decision"] == "extract")
    ent0 = ext["entities"][0]["key"]
    ent1 = ext["entities"][1]["key"]
    ext["acceptable_relations"].append(
        {
            "key": "bad_applied_to",
            "subject": ent0,
            "predicate": "applied_to",
            "object": ent1,
            "summary": "非法硬件主语应用关系",
            "qualifiers": {},
        }
    )
    # Force subject to be product so applied_to fails endpoint rule
    ext["entities"][0]["entity_type"] = "product"
    with pytest.raises(ValueError, match="端点类型|不符合"):
        validate(dataset)


def test_human_review_requires_item_level_confirmation(dataset):
    dataset["status"] = "human_reviewed"
    dataset["items"][0]["review"]["status"] = "pending"
    with pytest.raises(ValueError, match="人工确认"):
        validate(dataset)


def test_review_html_escapes_html_and_emits_expected_controls(dataset):
    summary = validate(dataset)
    draft = copy.deepcopy(dataset)
    draft["items"][0]["exclusions"][0]["description"] = '<img src=x onerror="alert(1)">'
    page = render(draft, "a" * 64, summary)
    assert "<img src=x onerror=" not in page
    assert "&lt;img src=x onerror=&quot;alert(1)&quot;&gt;" in page
    expected_controls = (
        summary["counts"]["items"]
        + summary["counts"]["entities"]
        + summary["counts"]["core_relations"]
        + summary["counts"]["acceptable_relations"]
        + summary["counts"]["exclusions"]
    )
    assert page.count('data-review="') == expected_controls
    assert page.count('<article class="post"') == summary["counts"]["posts"]
