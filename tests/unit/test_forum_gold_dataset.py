"""Offline annotation integrity and safe review rendering."""

import copy
import html
import json
import re

import pytest

from scripts.forum_gold_dataset import DEFAULT_DATASET, esc, render, validate
from scripts.forum_gold_v2_dataset import esc as esc_v2


@pytest.fixture
def dataset():
    return json.loads(DEFAULT_DATASET.read_text())


@pytest.mark.parametrize("escape", [esc, esc_v2])
def test_review_source_whitespace_survives_html_encoding(escape):
    source = '原文 <tag> & "quote" \t\nnext \r\nlast\t'
    encoded = escape(source)
    assert html.unescape(encoded) == source
    assert re.search(r"[ \t]+$", encoded, flags=re.MULTILINE) is None


def test_frozen_dataset_has_ten_eligible_complete_items(dataset):
    result = validate(dataset)
    assert result["status"] == "assistant_draft"
    assert result["counts"]["items"] == 10
    assert result["forums"] == {"ardupilot": 5, "px4": 5}
    assert result["counts"]["evidence_references"] > result["counts"]["relations"]


def test_wrong_quote_offset_is_rejected_without_silent_relocation(dataset):
    span = dataset["items"][0]["relations"][0]["evidence"][0]
    span["start"] += 1
    with pytest.raises(ValueError, match="字符区间"):
        validate(dataset)


def test_wrong_relation_endpoint_is_rejected(dataset):
    dataset["items"][0]["relations"][0]["object"] = "entity-from-another-topic"
    with pytest.raises(ValueError, match="不存在的实体"):
        validate(dataset)


def test_feedback_cannot_target_a_non_recommendation(dataset):
    item = next(i for i in dataset["items"] if i["evaluations"])
    state = next(r for r in item["relations"] if r["kind"] == "state")
    item["evaluations"][0]["targets"] = [state["key"]]
    with pytest.raises(ValueError, match="同案例中的明确建议"):
        validate(dataset)


def test_source_text_cannot_change_behind_its_frozen_hash(dataset):
    dataset["items"][0]["source"]["material"]["posts"][0]["text"] += " edited"
    with pytest.raises(ValueError, match="冻结来源集合指纹"):
        validate(dataset)


def test_question_cannot_be_promoted_to_asserted_fact(dataset):
    question = next(r for i in dataset["items"] for r in i["relations"] if r["act"] == "question")
    question["assertion"] = "asserted"
    with pytest.raises(ValueError, match="提问不能标为肯定事实"):
        validate(dataset)


def test_case_scoped_entity_cannot_leak_into_another_case(dataset):
    item = next(
        i
        for i in dataset["items"]
        if len(i["cases"]) > 1 and any(e["scope"] == "case" for e in i["entities"])
    )
    entity = next(e for e in item["entities"] if e["scope"] == "case")
    claim = next(r for r in item["relations"] if r["subject"] == entity["key"])
    claim["case_anchor_post_id"] = next(
        c["anchor_post_id"]
        for c in item["cases"]
        if c["anchor_post_id"] != entity["case_anchor_post_id"]
    )
    with pytest.raises(ValueError, match="案例归属"):
        validate(dataset)


def test_human_review_cannot_be_claimed_by_flipping_only_the_top_level_status(dataset):
    dataset["status"] = "human_reviewed"
    with pytest.raises(ValueError, match="人工确认"):
        validate(dataset)


def test_review_quotes_are_escaped_and_all_annotation_units_have_controls(dataset):
    summary = validate(dataset)
    draft = copy.deepcopy(dataset)
    draft["items"][0]["exclusions"][0]["description"] = '<img src=x onerror="alert(1)">'
    page = render(draft, "a" * 64, summary)
    assert "<img src=x onerror=" not in page
    assert "&lt;img src=x onerror=&quot;alert(1)&quot;&gt;" in page
    expected = summary["counts"]["items"] + sum(
        summary["counts"][field]
        for field in ("cases", "entities", "relations", "evaluations", "exclusions")
    )
    assert page.count('data-review="') == expected
    assert page.count('<article class="post"') == summary["counts"]["posts"]
