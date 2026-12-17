"""Forum v2 topic-level gates, source grounding, and optional isolated Neo4j lifecycle tests."""
# ruff: noqa: F811

import copy
import json
import os
import uuid

import pytest
from app.core.config import Settings
from app.services.forum_graph import extraction, projection, queries
from app.services.forum_graph.pipeline import plan, run_pipeline
from app.services.forum_graph.schema import (
    Review,
    Span,
    TopicEntity,
    TopicExtraction,
    TopicRelation,
)
from app.services.forum_graph.source import SourceNotReady, load_material, map_span, validate_span
from app.services.forum_graph.storage import ForumGraphStore
from app.services.forum_graph.windows import prefilter_topic, topic_total_chars
from app.services.video_graph.identity import ENTITY_NAMESPACE
from app.services.video_graph.usage import TokenUsage
from pydantic import ValidationError

from tests.unit.test_discourse_pipeline import (  # noqa: F401
    engine,
    environment,
    filters,
    processor,
    session,
    snapshot,
    storage,
    topic,
)

pytestmark = pytest.mark.no_db


@pytest.fixture
def settings(tmp_path):
    return Settings(
        _env_file=None,
        LLM_MODEL="fixture-model",
        LLM_API_KEY="not-real",
        FORUM_GRAPH_NEO4J_URI="bolt://localhost:45970",
        FORUM_GRAPH_NEO4J_PASSWORD="forum-graph-test-password",
        FORUM_GRAPH_ARTIFACTS_DIR=tmp_path,
        FORUM_GRAPH_DEBOUNCE_SECONDS=0,
    )


def forum_data():
    data = topic(3)
    for p, text, author in zip(
        data["post_stream"]["posts"],
        [
            "My Pixhawk 4 with PX4 1.14 reports GPS drift.",
            "Try compass calibration to fix GPS drift.",
            "I performed compass calibration and the GPS drift stopped.",
        ],
        [1, 2, 1],
        strict=True,
    ):
        p.update(raw=text, user_id=author, username=f"user{author}")
    data["post_stream"]["posts"][1]["accepted_answer"] = True
    return data


def persist(session, source, run, data):
    raw = snapshot(session, source, run, data)
    processor.normalize_topic(session, source, raw, filters.load_policy(), run)
    task = session.get(storage.ForumTopicTask, (source.id, data["id"]))
    if task is None:
        task = storage.ForumTopicTask(source_site_id=source.id, topic_id=data["id"])
        session.add(task)
    task.snapshot_id, task.process_status, task.capture_status = raw.id, "done", "captured"
    session.commit()
    from app.models.content import ContentItem
    from sqlalchemy import select

    item = session.scalar(
        select(ContentItem).where(ContentItem.metadata_json["topic_id"].as_integer() == data["id"])
    )
    return item


@pytest.fixture
def source(session):
    site, _, run = environment(session)
    data = forum_data()
    item = persist(session, site, run, data)
    return site, run, data, item


class FakeClient:
    """Synthetic responses verify v2 mechanics, never stand in for model quality."""

    calls = []
    gate = "extract"
    fail_stage = None

    def __init__(self, settings, cache, *, cache_only=False, output=None, checkpoint=None):
        self.usage = TokenUsage()
        self.output, self.checkpoint = output, checkpoint

    def heartbeat(self):
        if self.checkpoint:
            self.checkpoint(self.output)

    async def request(self, stage, system, payload):
        self.calls.append((stage, payload.get("source")))
        if stage == self.fail_stage:
            raise RuntimeError("injected provider failure")
        if stage == "topic_extract":
            if self.gate != "extract":
                return dict(
                    uav_technical_related=self.gate != "skip",
                    has_graph_value=False,
                    decision=self.gate,
                    reason_code="no_usable_information"
                    if self.gate == "skip"
                    else "unparsed_attachment",
                    reason="fixture gate",
                    entities=[],
                    relations=[],
                )
            return dict(
                uav_technical_related=True,
                has_graph_value=True,
                decision="extract",
                reason_code="technical_information",
                reason="Pixhawk 4 GPS drift and compass calibration",
                entities=[
                    dict(
                        key="board",
                        canonical_name="Pixhawk 4",
                        entity_type="product",
                        scope="global",
                    ),
                    dict(
                        key="fault",
                        canonical_name="GPS drift",
                        entity_type="fault",
                        scope="global",
                    ),
                    dict(
                        key="method",
                        canonical_name="compass calibration",
                        entity_type="method",
                        scope="global",
                    ),
                ],
                relations=[
                    dict(
                        key="r1",
                        subject="board",
                        predicate="reports_fault",
                        object="fault",
                        summary="Pixhawk 4 在 PX4 1.14 下出现 GPS drift 故障。",
                        qualifiers={"firmware": "1.14"},
                    ),
                    dict(
                        key="r2",
                        subject="method",
                        predicate="mitigates",
                        object="fault",
                        summary="主题中采用 compass calibration 缓解了 GPS drift。",
                        qualifiers={"firmware": "1.14"},
                    ),
                ],
            )
        if stage.startswith("topic_review"):
            return dict(
                decisions=[
                    dict(key=k, accept=True, reason="fixture reviewed")
                    for k in payload["expected_keys"]
                ]
            )
        raise AssertionError((stage, payload.keys()))


@pytest.fixture(autouse=True)
def reset_client():
    FakeClient.calls = []
    FakeClient.gate = "extract"
    FakeClient.fail_stage = None


async def extract_v2(material, settings, tmp_path):
    policy = extraction.policy_id(settings)
    client = FakeClient(settings, tmp_path)
    result = await extraction.extract_topic(
        material, client, policy, max_topic_chars=settings.forum_graph_max_topic_chars
    )
    return policy, dict(policy=policy, extraction=result)


def test_topic_extraction_gate_bounds_and_qualifier_coercion():
    ent = TopicEntity(key="a", canonical_name="Pixhawk 4", entity_type="product")
    ent2 = TopicEntity(key="b", canonical_name="GPS drift", entity_type="fault")
    rel = TopicRelation(
        key="r1",
        subject="a",
        predicate="reports_fault",
        object="b",
        summary="Pixhawk 4 出现 GPS drift。",
        qualifiers={"has_baro": True, "option": 94, "fw": 4.5},
    )
    assert rel.qualifiers == {"has_baro": "true", "option": "94", "fw": "4.5"}

    with pytest.raises(ValidationError):
        TopicRelation(
            key="self",
            subject="a",
            predicate="connected_to",
            object="a",
            summary="self loop not allowed",
        )
    with pytest.raises(ValidationError):
        TopicRelation(
            key="bad_pred",
            subject="a",
            predicate="controls",
            object="b",
            summary="unsupported predicate",
        )
    with pytest.raises(ValidationError):
        TopicRelation(
            key="nested",
            subject="a",
            predicate="reports_fault",
            object="b",
            summary="nested qualifier dict rejected",
            qualifiers={"nested": {"x": 1}},
        )
    with pytest.raises(ValidationError):
        TopicExtraction(
            uav_technical_related=True,
            has_graph_value=False,
            decision="extract",
            reason_code="technical_information",
            reason="missing graph value",
            entities=[ent, ent2],
            relations=[rel],
        )
    with pytest.raises(ValidationError):
        TopicExtraction(
            uav_technical_related=False,
            has_graph_value=False,
            decision="skip",
            reason_code="unrelated",
            reason="skip cannot carry relations",
            entities=[ent, ent2],
            relations=[rel],
        )
    with pytest.raises(ValidationError):
        TopicExtraction(
            uav_technical_related=True,
            has_graph_value=True,
            decision="extract",
            reason_code="technical_information",
            reason="too many relations",
            entities=[ent, ent2],
            relations=[
                rel,
                rel.model_copy(update={"key": "r2"}),
                rel.model_copy(update={"key": "r3"}),
                rel.model_copy(update={"key": "r4"}),
            ],
        )


def test_prefilter_defers_oversized_and_attachment_only_and_skips_empty(session, source):
    material = load_material(session, source[3].id)
    assert prefilter_topic(material, max_topic_chars=12000) is None

    oversized = prefilter_topic(material, max_topic_chars=20)
    assert oversized is not None
    assert oversized.decision == "defer" and oversized.reason_code == "topic_too_long"

    empty = material.model_copy(
        update={
            "posts": [p.model_copy(update={"available": False}) for p in material.posts],
        }
    )
    skipped = prefilter_topic(empty)
    assert skipped is not None and skipped.decision == "skip"

    attach_only = material.model_copy(
        update={
            "posts": [
                material.posts[0].model_copy(
                    update={"text": "![img](upload://x.png)\nhttps://example.com/a.bin"}
                )
            ]
        }
    )
    deferred = prefilter_topic(attach_only)
    assert deferred is not None
    assert deferred.decision == "defer" and deferred.reason_code == "unparsed_attachment"


async def test_oversized_topic_defers_with_zero_llm_calls(session, source, settings, tmp_path):
    material = load_material(session, source[3].id)
    tight = settings.model_copy(update={"forum_graph_max_topic_chars": 500})
    # Force total chars above 500
    long_material = material.model_copy(
        update={"posts": [material.posts[0].model_copy(update={"text": "PX4 " * 200})]}
    )
    assert topic_total_chars(long_material) > 500
    _, output = await extract_v2(long_material, tight, tmp_path)
    assert output["extraction"]["decision"] == "defer"
    assert output["extraction"]["reason_code"] == "topic_too_long"
    assert output["extraction"]["prefiltered"] is True
    assert not FakeClient.calls


def test_source_reads_complete_posts_without_embedding_context(session, source):
    _, _, _, item = source
    material = load_material(session, item.id)
    assert len(material.posts) == 3
    assert material.post(103).author_id == "1"
    assert material.post(103).reply_to == 2
    assert "Question:" not in material.post(103).text
    for post in material.posts:
        span = validate_span(material, Span(post_id=post.id, quote=post.text))
        assert map_span(material, span)


def test_pending_latest_capture_is_not_a_current_source(session, source):
    site, _, _, item = source
    task = session.get(storage.ForumTopicTask, (site.id, 7))
    task.process_status = "pending"
    session.commit()
    with pytest.raises(SourceNotReady):
        load_material(session, item.id)


def test_entity_identity_and_screen_extraction_rules(session, source):
    material = load_material(session, source[3].id)

    qgc = TopicEntity(key="qgc", canonical_name="QGC", entity_type="software", scope="global")
    assert extraction.entity_identity(material, qgc)["id"] == str(
        uuid.uuid5(ENTITY_NAMESPACE, "v2:global:software:qgroundcontrol")
    )
    nsh = TopicEntity(key="nsh", canonical_name="nsh", entity_type="software", scope="global")
    assert extraction.entity_identity(material, nsh)["id"] == str(
        uuid.uuid5(ENTITY_NAMESPACE, "v2:global:software:nuttshell")
    )
    vbox = TopicEntity(
        key="vb", canonical_name="Virtual box", entity_type="software", scope="global"
    )
    assert extraction.entity_identity(material, vbox)["name"] == "VirtualBox"

    for bad_name, etype in [
        ("4.5.7", "software"),
        ("v1.14.0", "software"),
        ("SERIAL1_OPTIONS", "software"),
        ("500g", "component"),
        ("PX", "software"),
        ("FC", "component"),
    ]:
        bad = TopicEntity(key="bad", canonical_name=bad_name, entity_type=etype, scope="global")
        with pytest.raises(ValueError):
            extraction.entity_identity(material, bad)

    # 2-char CJK and 3-char ASCII are valid global entities.
    for ok_name, etype in [("PX4", "software"), ("SPI", "protocol"), ("极飞", "organization")]:
        ok = TopicEntity(key="ok", canonical_name=ok_name, entity_type=etype, scope="global")
        assert extraction.entity_identity(material, ok)["name"] == ok_name

    # screen_extraction downgrades model-less global component to topic scope idempotently,
    # rejects invalid endpoint types / self-loops / duplicates, and keeps valid triples.
    proposal = TopicExtraction(
        uav_technical_related=True,
        has_graph_value=True,
        decision="extract",
        reason_code="technical_information",
        reason="screen test",
        entities=[
            TopicEntity(key="board", canonical_name="Pixhawk 4", entity_type="product"),
            TopicEntity(key="board_dup", canonical_name="Pixhawk 4", entity_type="product"),
            TopicEntity(key="motor", canonical_name="motor", entity_type="component"),
            TopicEntity(key="fault", canonical_name="GPS drift", entity_type="fault"),
            TopicEntity(key="ver", canonical_name="4.5.7", entity_type="software"),
        ],
        relations=[
            TopicRelation(
                key="r1",
                subject="board",
                predicate="reports_fault",
                object="fault",
                summary="Pixhawk 4 出现 GPS drift。",
            ),
            TopicRelation(
                key="r2",
                subject="board",
                predicate="connected_to",
                object="board_dup",
                summary="同一实体自环应被过滤。",
            ),
            TopicRelation(
                key="r3",
                subject="fault",
                predicate="reports_fault",
                object="motor",
                summary="端点类型反向应被过滤。",
            ),
        ],
    )
    norm, valid_ents, valid_rels, rejected = extraction.screen_extraction(material, proposal)
    assert valid_ents["motor"].scope == "topic"
    assert "entity:ver" in rejected
    assert "relation:r2" in rejected and "relation:r3" in rejected
    assert [r.key for r in valid_rels] == ["r1"]
    norm2, valid_ents2, valid_rels2, rejected2 = extraction.screen_extraction(material, norm)
    assert norm2.model_dump() == norm.model_dump()
    assert valid_ents2 == valid_ents and valid_rels2 == valid_rels and rejected2 == rejected


def test_entity_identity_and_screen_extraction_block_ports_and_filenames(session, source):
    material = load_material(session, source[3].id)

    for bad_name, etype in [
        ("UART6", "protocol"),
        ("SPI5 EXTERNAL1", "protocol"),
        ("TELEM1", "component"),
        ("TX6/RX6", "component"),
        ("Pin 4", "component"),
        ("Pixhawk 4 DSM/SBUS RC 端口", "component"),
        ("DSM/SBUS RC port", "component"),
        ("Qt5Sql.dll", "component"),
        ("rc.board_sensors", "software"),
        ("board_config.h", "software"),
        ("/dev/ttyS0", "component"),
        ("set_vision_position_estimate", "software"),
        ("Offboard模式", "technology"),
        ("OFFBOARD mode", "technology"),
    ]:
        for scope in ("global", "topic"):
            bad = TopicEntity(key="bad", canonical_name=bad_name, entity_type=etype, scope=scope)
            with pytest.raises(ValueError, match="端口、总线编号或文件名不能作为实体"):
                extraction.entity_identity(material, bad)

    for ok_name, etype, scope in [
        ("SPI", "protocol", "global"),
        ("I2C", "protocol", "global"),
        ("UART", "protocol", "global"),
        ("SBUS", "protocol", "global"),
        ("FrSky F-Port", "protocol", "global"),
        ("FrSky S-Port", "protocol", "global"),
        ("F Port", "protocol", "global"),
        ("TX16S", "product", "global"),
        ("Pixhawk 4", "product", "global"),
        ("MPU9250", "component", "global"),
        ("UART6 顶部焊盘不可用", "fault", "topic"),
        ("在 rc.board_sensors 中添加启动命令", "method", "topic"),
        ("动捕环境下切换 OFFBOARD 模式被拒绝", "fault", "topic"),
        ("R-XSR 切换 SBUS 模式", "method", "topic"),
    ]:
        ok = TopicEntity(key="ok", canonical_name=ok_name, entity_type=etype, scope=scope)
        assert extraction.entity_identity(material, ok)["name"] == ok_name

    proposal = TopicExtraction(
        uav_technical_related=True,
        has_graph_value=True,
        decision="extract",
        reason_code="technical_information",
        reason="port and connected_to guardrails",
        entities=[
            TopicEntity(key="imu", canonical_name="MPU9250", entity_type="component"),
            TopicEntity(key="fc", canonical_name="Pixhawk 4", entity_type="product"),
            TopicEntity(key="spi", canonical_name="SPI", entity_type="protocol"),
            TopicEntity(key="port", canonical_name="SPI5 EXTERNAL1", entity_type="protocol"),
        ],
        relations=[
            TopicRelation(
                key="r_ok_hw",
                subject="imu",
                predicate="connected_to",
                object="fc",
                summary="MPU9250 连接至 Pixhawk 4。",
                qualifiers={"bus": "SPI5 EXTERNAL1"},
            ),
            TopicRelation(
                key="r_bad_proto_conn",
                subject="imu",
                predicate="connected_to",
                object="spi",
                summary="MPU9250 不应与协议实体建立 connected_to。",
            ),
            TopicRelation(
                key="r_bad_port_conn",
                subject="imu",
                predicate="connected_to",
                object="port",
                summary="不应以端口/总线编号实体作为 connected_to 端点。",
            ),
        ],
    )
    _, valid_ents, valid_rels, rejected = extraction.screen_extraction(material, proposal)
    assert "entity:port" in rejected
    assert "port" not in valid_ents
    assert "relation:r_bad_proto_conn" in rejected
    assert "relation:r_bad_port_conn" in rejected
    assert [r.key for r in valid_rels] == ["r_ok_hw"]

    compat_proposal = proposal.model_copy(
        update={
            "entities": proposal.entities[:3],
            "relations": [
                TopicRelation(
                    key="r_ok_compat",
                    subject="imu",
                    predicate="compatible_with",
                    object="spi",
                    summary="MPU9250 支持 SPI 总线协议。",
                )
            ],
        }
    )
    _, _, compat_rels, compat_rejected = extraction.screen_extraction(material, compat_proposal)
    assert compat_rejected == {}
    assert [r.key for r in compat_rels] == ["r_ok_compat"]


async def test_reviewed_projection_and_two_step_call_budget(session, source, settings, tmp_path):
    material = load_material(session, source[3].id)
    policy, output = await extract_v2(material, settings, tmp_path)
    assert [c[0] for c in FakeClient.calls] == ["topic_extract", "topic_review"]
    publication = projection.compile_output(material, output, policy, "build")
    assert publication.adapter_version == "forum-v2"
    assert len(publication.entities) == 3
    assert len(publication.facts) == 2
    assert all(f.kind == "relation" and f.assertion == "asserted" for f in publication.facts)
    loc = publication.facts[0].evidence[0].locator
    assert loc["schema"] == "forum-v2"
    assert loc["build_id"] == "build"
    assert loc["review_version"] == policy
    assert loc["accepted_answer"] is True
    assert loc["act"] == "topic_summary"


async def test_skip_and_defer_make_single_call_and_never_review(
    session, source, settings, tmp_path
):
    material = load_material(session, source[3].id)
    for gate in ("skip", "defer"):
        FakeClient.calls = []
        FakeClient.gate = gate
        _, output = await extract_v2(material, settings, tmp_path)
        assert output["extraction"]["decision"] == gate
        assert [c[0] for c in FakeClient.calls] == ["topic_extract"]


async def test_all_relations_rejected_by_review_compiles_empty_publication(
    session, source, settings, tmp_path
):
    material = load_material(session, source[3].id)

    class RejectAllClient(FakeClient):
        async def request(self, stage, system, payload):
            res = await super().request(stage, system, payload)
            if stage == "topic_review":
                for d in res["decisions"]:
                    d["accept"] = False
            return res

    policy = extraction.policy_id(settings)
    result = await extraction.extract_topic(material, RejectAllClient(settings, tmp_path), policy)
    assert result["entities"] == [] and result["relations"] == []
    pub = projection.compile_output(material, dict(extraction=result), policy, "b0")
    assert pub.entities == [] and pub.facts == []


async def test_source_edit_and_tampered_review_are_detected(session, source, settings, tmp_path):
    material = load_material(session, source[3].id)
    policy, output = await extract_v2(material, settings, tmp_path)

    changed = material.model_copy(update={"title": "Other context"})
    with pytest.raises(ValueError):
        projection.compile_output(changed, output, policy, "build")

    modified = copy.deepcopy(output)
    modified["extraction"]["proposal"]["relations"][0]["summary"] = "Tampered summary"
    with pytest.raises(ValueError):
        projection.compile_output(material, modified, policy, "build")


async def test_structured_sanitizes_json_wrapper_and_salvages_excess_relations():
    valid_e = [
        {"key": "b", "canonical_name": "Pixhawk 4", "entity_type": "product", "scope": "global"},
        {"key": "f", "canonical_name": "GPS drift", "entity_type": "fault", "scope": "global"},
    ]
    valid_r = {
        "key": "r1",
        "subject": "b",
        "predicate": "reports_fault",
        "object": "f",
        "summary": "Pixhawk 4 出现 GPS drift。",
    }
    bad_r = {
        "key": "r_bad",
        "subject": "b",
        "predicate": "reports_fault",
        "object": "b",
        "summary": "self loop invalid",
    }

    class WrapperClient:
        def __init__(self, resp):
            self.resp = resp
            self.calls = 0

        async def request(self, stage, system, payload):
            self.calls += 1
            return self.resp

    wrapped = WrapperClient(
        {
            "type": "json_object",
            "uav_technical_related": True,
            "has_graph_value": True,
            "decision": "extract",
            "reason_code": "technical_information",
            "reason": "ok",
            "entities": valid_e,
            "relations": [valid_r],
        }
    )
    parsed = await extraction.structured(wrapped, "topic_extract", "p", {}, TopicExtraction)
    assert wrapped.calls == 1 and len(parsed.relations) == 1

    salvage_client = WrapperClient(
        {
            "uav_technical_related": True,
            "has_graph_value": True,
            "decision": "extract",
            "reason_code": "technical_information",
            "reason": "ok",
            "entities": valid_e,
            "relations": [valid_r, bad_r],
        }
    )
    with pytest.raises(ValidationError):
        await extraction.structured(salvage_client, "topic_extract", "p", {}, TopicExtraction)

    salvage_client_ok = WrapperClient(salvage_client.resp)
    salvaged = await extraction.structured(
        salvage_client_ok, "topic_extract", "p", {}, TopicExtraction, salvage=True
    )
    assert salvage_client_ok.calls == 2 and [r.key for r in salvaged.relations] == ["r1"]

    for bad_top in (
        {"type": "json_object"},
        {"unexpected": 1, "uav_technical_related": True, "decision": "extract"},
    ):
        with pytest.raises(ValidationError):
            await extraction.structured(
                WrapperClient(bad_top), "topic_extract", "p", {}, TopicExtraction, salvage=True
            )


async def test_review_candidates_normalizes_unambiguous_bare_keys():
    class BareKeyClient:
        def __init__(self):
            self.calls = []

        async def request(self, stage, system, payload):
            self.calls.append((stage, payload))
            return {
                "decisions": [
                    {"key": "r1", "accept": True, "reason": "bare key ok"},
                ]
            }

    client = BareKeyClient()
    review = await extraction.review_candidates(
        client, "topic_review", {}, [], ["relation:r1"], {}
    )
    assert len(client.calls) == 1
    assert [d["key"] for d in review["decisions"]] == ["relation:r1"]

    class AmbiguousClient:
        def __init__(self):
            self.calls = []

        async def request(self, stage, system, payload):
            self.calls.append((stage, payload))
            if stage == "topic_review":
                return {
                    "decisions": [
                        {"key": "claim:r1", "accept": True, "reason": "ok"},
                        {"key": "r1", "accept": True, "reason": "ambiguous bare"},
                    ]
                }
            return {
                "decisions": [
                    {"key": "claim:r1", "accept": True, "reason": "ok"},
                    {"key": "relation:r1", "accept": True, "reason": "fixed"},
                ]
            }

    ambig = AmbiguousClient()
    fixed = await extraction.review_candidates(
        ambig, "topic_review", {}, [], ["claim:r1", "relation:r1"], {}
    )
    assert [c[0] for c in ambig.calls] == ["topic_review", "topic_review_coverage_repair"]
    assert ambig.calls[1][1]["missing_keys"] == ["relation:r1"]
    assert ambig.calls[1][1]["unexpected_keys"] == ["r1"]
    assert {d["key"] for d in fixed["decisions"]} == {"claim:r1", "relation:r1"}


def test_review_schema_rejects_empty_expected_coverage():
    with pytest.raises(ValueError):
        extraction.reviewed_keys(
            Review(
                decisions=[{"key": "relation:r1", "accept": True, "reason": "extra"}]
            ).model_dump(),
            [],
        )


def test_cooked_quotes_keep_original_author_boundaries():
    from app.services.forum_graph.source import raw_post_view

    text, quotes = raw_post_view(
        {
            "cooked": (
                '<p>My report</p><aside class="quote" data-post="2" data-topic="7">'
                "<blockquote><p>Try value 1</p></blockquote></aside><p>It failed</p>"
            )
        },
        7,
    )
    assert "Try value 1" in text and "It failed" in text
    assert any(
        q["target_number"] == 2 and "Try value 1" in text[q["start"] : q["end"]] for q in quotes
    )
    assert all("It failed" not in text[q["start"] : q["end"]] for q in quotes)


def test_code_is_not_mistaken_for_a_quoted_reply():
    from app.services.forum_graph.source import quote_ranges

    raw = (
        '```python\n> output\n[quote="user, post:2, topic:7"]example[/quote]\n'
        "```\n\n> real citation"
    )
    quotes = quote_ranges(raw, 7)
    assert len(quotes) == 1
    assert raw[quotes[0]["start"] : quotes[0]["end"]] == "> real citation"


def test_hidden_post_is_not_a_valid_evidence_source(session, source):
    material = load_material(session, source[3].id)
    hidden = material.model_copy(
        update={
            "posts": [
                p.model_copy(update={"available": False}) if p.id == 101 else p
                for p in material.posts
            ]
        }
    )
    with pytest.raises(ValueError, match="隐藏或删除"):
        validate_span(hidden, Span(post_id=101, quote=hidden.post(101).text))


def test_forum_target_is_explicit_and_never_falls_back(settings, monkeypatch):
    from unittest.mock import Mock

    from app.services.graph_storage import GraphDatabase

    driver = Mock()
    monkeypatch.setattr(GraphDatabase, "driver", driver)
    missing = settings.model_copy(update={"forum_graph_neo4j_uri": None})
    with pytest.raises(ValueError, match="FORUM_GRAPH_NEO4J_URI"):
        ForumGraphStore(missing)
    driver.assert_not_called()
    shared = settings.model_copy(
        update={"unified_graph_enabled": True, "unified_graph_neo4j_uri": None}
    )
    with pytest.raises(ValueError, match="UNIFIED_GRAPH_NEO4J_URI"):
        ForumGraphStore(shared)
    driver.assert_not_called()


@pytest.fixture
def store(settings):
    uri = os.getenv("FORUM_GRAPH_TEST_NEO4J_URI")
    if not uri:
        pytest.skip("set FORUM_GRAPH_TEST_NEO4J_URI to isolated localhost:45970")
    if uri != "bolt://localhost:45970":
        raise RuntimeError("Refusing non-isolated forum test graph")
    with ForumGraphStore(settings) as graph:
        # Never erase unrelated data even if a test URL has been misconfigured.
        foreign = graph.read(
            "MATCH(n) WHERE NOT any(label IN labels(n) WHERE "
            "label STARTS WITH 'FG' OR label STARTS WITH 'KG') RETURN count(n) AS n"
        )
        if foreign[0]["n"]:
            raise RuntimeError("Refusing to clear a graph containing foreign nodes")
        with graph.transaction() as tx:
            tx.run("MATCH(n) DETACH DELETE n").consume()
        graph.initialize()
        yield graph
        with graph.transaction() as tx:
            tx.run("MATCH(n) DETACH DELETE n").consume()


async def run(settings, store, engine, tmp_path, *, name="run", **kwargs):
    return await run_pipeline(
        settings,
        store,
        engine,
        manifest=tmp_path / f"{name}.plan.json",
        report=tmp_path / f"{name}.report.json",
        cache=tmp_path / "cache",
        client_factory=FakeClient,
        **kwargs,
    )


async def test_real_graph_pipeline_readback_and_idempotence(
    session, source, settings, engine, store, tmp_path
):
    result = await run(settings, store, engine, tmp_path)
    assert result["status"] == "success", result
    sid = load_material(session, source[3].id).source_id
    assert queries.verify(store, session, sid)["verified"]
    items = queries.retrieve(store, session, "GPS")["items"]
    assert items
    assert not store.read(
        "MATCH(n) WHERE any(l IN labels(n) WHERE l IN ['FGPost','FGClaim']) RETURN n"
    )
    first_calls = list(FakeClient.calls)
    again = await run(settings, store, engine, tmp_path)
    assert again["status"] == "success"
    assert FakeClient.calls == first_calls


async def test_skip_clears_old_active_but_preserves_source(
    session, source, settings, engine, store, tmp_path
):
    assert (await run(settings, store, engine, tmp_path))["status"] == "success"
    site, event, data, item = source
    data["post_stream"]["posts"][0]["raw"] += " No useful information remains."
    persist(session, site, event, data)
    FakeClient.gate = "skip"
    FakeClient.calls = []
    result = await run(settings, store, engine, tmp_path, name="skip")
    assert result["status"] == "success", result
    assert result["results"][0]["status"] == "skipped"
    assert [c[0] for c in FakeClient.calls] == ["topic_extract"]
    assert load_material(session, item.id) is not None
    assert not queries.retrieve(store, session)["items"]


async def test_provider_failure_resumes_only_missing_stage(
    session, source, settings, engine, store, tmp_path
):
    FakeClient.fail_stage = "topic_review"
    result = await run(settings, store, engine, tmp_path)
    assert result["status"] == "incomplete"
    FakeClient.fail_stage = None
    FakeClient.calls = []
    resumed = await run(settings, store, engine, tmp_path, retry_failed=True)
    assert resumed["status"] == "success", resumed
    assert [c[0] for c in FakeClient.calls] == ["topic_extract", "topic_review"]


async def test_withdraw_restore_requires_reactivation(
    session, source, settings, engine, store, tmp_path
):
    assert (await run(settings, store, engine, tmp_path))["status"] == "success"
    sid = load_material(session, source[3].id).source_id
    store.withdraw(sid)
    assert not queries.retrieve(store, session)["items"]
    store.withdraw(sid, restore=True)
    assert not queries.retrieve(store, session)["items"]
    assert (await run(settings, store, engine, tmp_path))["status"] == "success"


async def test_dry_run_leaves_no_plan_or_model_calls(
    session, source, settings, engine, store, tmp_path
):
    result = await run(settings, store, engine, tmp_path, dry_run=True)
    assert result["status"] == "read_only"
    assert not FakeClient.calls
    assert not (tmp_path / "run.plan.json").exists()
    assert not store.known()


async def test_recapture_identical_body_keeps_immutable_original_evidence(
    session, source, settings, engine, store, tmp_path
):
    assert (await run(settings, store, engine, tmp_path))["status"] == "success"
    site, event, data, item = source
    before = load_material(session, item.id)
    data["views"] = 99
    persist(session, site, event, data)
    current = load_material(session, item.id)
    assert before.fingerprint == current.fingerprint
    assert queries.verify(store, session, current.source_id)["verified"]
    FakeClient.calls = []
    assert (await run(settings, store, engine, tmp_path))["status"] == "success"
    assert not FakeClient.calls


async def test_source_change_fail_closed(session, source, settings, engine, store, tmp_path):
    assert (await run(settings, store, engine, tmp_path))["status"] == "success"
    site, event, data, item = source
    data["post_stream"]["posts"][0]["raw"] += " Edited afterwards."
    persist(session, site, event, data)
    m = load_material(session, item.id)
    assert not queries.verify(store, session, m.source_id)["verified"]
    with pytest.raises(ValueError):
        queries.retrieve(store, session, "GPS", verify_readback=True)


async def test_expired_worker_cannot_checkpoint_or_publish(
    session, source, settings, engine, store, tmp_path
):
    from app.services.video_graph.material import LeaseLostError

    m = load_material(session, source[3].id)
    policy = extraction.policy_id(settings)
    bid = store.enqueue(m, policy)
    _, token = store.claim(m.source_id, bid)
    store.checkpoint(m.source_id, bid, token, {"saved": True})
    with store.transaction() as tx:
        tx.run("MATCH(b:FGBuild {id:$id}) SET b.lease_until=0", id=bid).consume()
    build, new_token = store.claim(m.source_id, bid)
    assert json.loads(build["output_json"]) == {"saved": True}
    with pytest.raises(LeaseLostError):
        store.checkpoint(m.source_id, bid, token, {})
    store.checkpoint(m.source_id, bid, new_token, {"saved": True, "resumed": True})


async def test_shared_write_failure_rolls_back_control_state(
    session, source, settings, engine, store, tmp_path, monkeypatch
):
    from app.services.knowledge_graph import storage as shared

    def fail(*args, **kwargs):
        raise RuntimeError("injected shared transaction failure")

    monkeypatch.setattr(shared, "publish", fail)
    result = await run(settings, store, engine, tmp_path)
    assert result["status"] == "incomplete"
    assert not store.read("MATCH(n:KGFact) RETURN n")
    assert not store.read("MATCH(s:FGTopic) WHERE s.active_build_id IS NOT NULL RETURN s")


async def test_fixed_plan_target_and_content_are_bound(
    session, source, settings, engine, store, tmp_path
):
    from app.services.forum_graph.source import save_json

    selection = plan(settings, store, engine)
    save_json(tmp_path / "run.plan.json", selection)
    wrong = settings.model_copy(update={"forum_graph_neo4j_uri": "bolt://localhost:45971"})
    with pytest.raises(ValueError):
        await run(wrong, store, engine, tmp_path)
    selection["entries"][0]["fingerprint"] = "changed"
    save_json(tmp_path / "run.plan.json", selection)
    with pytest.raises(ValueError):
        await run(settings, store, engine, tmp_path)


class AsyncSourceAdapter:
    def __init__(self, session):
        self.session = session

    async def execute(self, statement):
        return self.session.execute(statement)

    async def scalars(self, statement):
        return self.session.scalars(statement)

    async def run_sync(self, fn):
        return fn(self.session)


def source_url(engine):
    schema = engine.get_execution_options().get("schema_translate_map", {}).get(None)
    url = engine.url
    if schema:
        url = url.update_query_dict({"options": f"-csearch_path={schema}"})
    return url.render_as_string(hide_password=False)


async def test_rag_retains_topic_summary_and_refuses_stale_material(
    session, source, settings, engine, store, tmp_path
):
    from app.schemas.search import SearchFilters
    from app.services.answer_context import prepare_answer_context
    from app.services.forum_graph.answer import recall

    assert (await run(settings, store, engine, tmp_path))["status"] == "success"
    configured = settings.model_copy(
        update={
            "forum_graph_enabled": True,
            "sync_database_url": source_url(engine),
            "answer_graph_timeout_seconds": 15,
        }
    )
    adapter = AsyncSourceAdapter(session)
    evidence, trace = await recall(adapter, "GPS", SearchFilters(), configured)
    assert trace["status"] == "retrieved", trace
    assert evidence[0].forum_graph_evidence[0].act == "topic_summary"
    context = await prepare_answer_context(adapter, evidence, max_chars=18000)
    assert "论坛图谱证据" in context.text

    site, event, data, _ = source
    data["post_stream"]["posts"][2]["raw"] = "The GPS drift returned."
    persist(session, site, event, data)
    stale_ev, stale_trace = await recall(adapter, "GPS", SearchFilters(), configured)
    assert not stale_ev and stale_trace["status"] == "fallback"


async def test_api_returns_current_forum_evidence_and_disabled_is_503(
    session, source, settings, engine, store, tmp_path, monkeypatch
):
    from app.api import forum_graph
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    assert (await run(settings, store, engine, tmp_path))["status"] == "success"
    configured = settings.model_copy(
        update={
            "forum_graph_enabled": True,
            "sync_database_url": source_url(engine),
        }
    )
    monkeypatch.setattr(forum_graph, "get_settings", lambda: configured)
    app = FastAPI()
    app.include_router(forum_graph.router)
    client = TestClient(app)
    result = client.get("/forum-graph/retrieve", params={"q": "GPS"})
    assert result.status_code == 200 and result.json()["items"]
    sid = load_material(session, source[3].id).source_id
    assert client.get("/forum-graph/verify", params={"source_id": sid}).json()["verified"]
    monkeypatch.setattr(
        forum_graph,
        "get_settings",
        lambda: configured.model_copy(update={"forum_graph_enabled": False}),
    )
    assert client.get("/forum-graph/retrieve").status_code == 503


async def test_policy_upgrade_failure_keeps_current_source_active_build(
    session, source, settings, engine, store, tmp_path
):
    assert (await run(settings, store, engine, tmp_path))["status"] == "success"
    m = load_material(session, source[3].id)
    old = store.status(m.source_id)["s"]["active_build_id"]
    upgraded = settings.model_copy(update={"llm_model": "new-policy-model"})
    FakeClient.fail_stage = "topic_extract"
    result = await run(upgraded, store, engine, tmp_path, name="upgrade")
    assert result["status"] == "incomplete"
    failed = result["results"][0]["build_id"]
    check = queries.verify(store, session, m.source_id)
    assert check["verified"] and check["build_id"] == old
    assert not queries.verify(store, session, m.source_id, build_id=failed)["verified"]
    assert queries.retrieve(store, session, "GPS")["items"]
    assert queries.review_bundle(store, session, m.source_id)["verification"]["build_id"] == old
    summary = queries.status_summary(store, m.source_id)
    assert summary["status"] == "failed" and summary["active_build_id"] == old


async def test_planner_reclaims_expired_lease_and_retries_deferred_explicitly(
    session, source, settings, engine, store, tmp_path
):
    m = load_material(session, source[3].id)
    bid = store.enqueue(m, extraction.policy_id(settings))
    _, token = store.claim(m.source_id, bid)
    assert not plan(settings, store, engine)["entries"]
    with store.transaction() as tx:
        tx.run("MATCH(b:FGBuild {id:$id}) SET b.lease_until=0", id=bid).consume()
    assert plan(settings, store, engine)["entries"][0]["build_id"] == bid
    _, token = store.claim(m.source_id, bid)
    store.finish(m.source_id, bid, token, {}, "deferred")
    assert not plan(settings, store, engine)["entries"]
    assert plan(settings, store, engine, retry_failed=True)["entries"][0]["build_id"] == bid
    resumed = await run(settings, store, engine, tmp_path, retry_failed=True)
    assert resumed["status"] == "success", resumed


async def test_updates_coalesce_but_max_wait_and_explicit_scope_do_not_starve(
    session, source, settings, engine, store, tmp_path
):
    assert (await run(settings, store, engine, tmp_path))["status"] == "success"
    site, event, data, item = source
    data["post_stream"]["posts"][0]["raw"] += " First updated observation."
    persist(session, site, event, data)
    quiet = settings.model_copy(update={"forum_graph_debounce_seconds": 60})
    result = await run(quiet, store, engine, tmp_path, name="quiet")
    assert result["status"] == "success" and not result["results"]
    selection = json.loads((tmp_path / "quiet.plan.json").read_text())
    assert selection["waiting"][0]["reason"] == "coalescing_updates"
    m = load_material(session, item.id)
    first = store.status(m.source_id)["s"]["update_first_seen"]
    assert plan(quiet, store, engine, content_ids=[item.id])["entries"]
    assert not queries.verify(store, session, m.source_id)["verified"]
    data["post_stream"]["posts"][0]["raw"] += " Another update."
    persist(session, site, event, data)
    await run(quiet, store, engine, tmp_path, name="quiet-again")
    assert store.status(m.source_id)["s"]["update_first_seen"] == first
    with store.transaction() as tx:
        tx.run("MATCH(s:FGTopic {id:$id}) SET s.update_first_seen=0", id=m.source_id).consume()
    result = await run(quiet, store, engine, tmp_path, name="deadline")
    assert result["status"] == "success" and result["results"], result
    assert queries.verify(store, session, m.source_id)["verified"]


async def test_reconcile_is_scoped_and_never_runs_in_dry_run(
    session, source, settings, engine, store, tmp_path
):
    from app.models.content import ContentItem
    from app.services.forum_graph.pipeline import reconcile

    assert (await run(settings, store, engine, tmp_path))["status"] == "success"
    sid = load_material(session, source[3].id).source_id
    session.delete(session.get(ContentItem, source[3].id))
    session.commit()
    assert not reconcile(store, engine, forums=["ardupilot"])
    assert not store.status(sid)["s"]["withdrawn"]
    assert (await run(settings, store, engine, tmp_path, name="preview", dry_run=True))[
        "status"
    ] == "read_only"
    assert not store.status(sid)["s"]["withdrawn"]
    assert reconcile(store, engine, forums=["px4"]) == [sid]
    assert store.status(sid)["s"]["withdrawn"]


async def test_unrelated_changed_topic_does_not_disable_valid_query_candidates(
    session, source, settings, engine, store, tmp_path
):
    from app.services.knowledge_graph import queries as shared_queries

    assert (await run(settings, store, engine, tmp_path))["status"] == "success"
    site, event, first, first_item = source
    second = copy.deepcopy(first)
    second["id"] = 8
    second["post_stream"]["stream"] = [p + 1000 for p in second["post_stream"]["stream"]]
    for p in second["post_stream"]["posts"]:
        p["id"] += 1000
        p["topic_id"] = 8
    second["post_stream"]["posts"][0]["raw"] += " Distinct secondary signal."
    second_item = persist(session, site, event, second)

    report = await run_pipeline(
        settings,
        store,
        engine,
        manifest=tmp_path / "second.plan.json",
        report=tmp_path / "second.report.json",
        cache=tmp_path / "cache",
        content_ids=[second_item.id],
        client_factory=FakeClient,
    )
    assert report["status"] == "success", report
    first["post_stream"]["posts"][0]["raw"] += " Newly changed source."
    persist(session, site, event, first)
    assert not queries.verify(store, session, load_material(session, first_item.id).source_id)[
        "verified"
    ]
    expected = load_material(session, second_item.id).source_id
    response = queries.retrieve(store, session, "compass calibration")
    assert response["items"]
    assert {s["id"] for f in response["items"] for s in f["sources"]} == {expected}
    store.settings = settings.model_copy(update={"sync_database_url": source_url(engine)})
    assert shared_queries.retrieve(store, "compass calibration")["items"]
    with pytest.raises(ValueError):
        queries.retrieve(store, session)


async def test_forum_withdraw_preserves_another_sources_shared_facts(
    session, source, settings, engine, store, tmp_path
):
    from app.services.knowledge_graph import queries as shared_queries
    from app.services.knowledge_graph.schema import Publication
    from app.services.knowledge_graph.storage import publish

    assert (await run(settings, store, engine, tmp_path))["status"] == "success"
    sid = load_material(session, source[3].id).source_id
    original = Publication.model_validate(queries.review_bundle(store, session, sid)["publication"])
    other = original.model_copy(
        update={
            "source_type": "test_extension",
            "external_id": "independent-source",
            "native_build_id": "other-build",
            "title": "Independent fixture contribution",
        }
    )
    with store.transaction() as tx:
        publish(tx, other)
    store.withdraw(sid)
    assert not queries.retrieve(store, session)["items"]
    assert shared_queries.verify(store, other.source_id)["verified"]
    remaining = shared_queries.retrieve(store, source_id=other.source_id)["items"]
    assert {r["id"] for r in remaining} == {f.id for f in original.facts}
    assert all(len(r["sources"]) == 1 for r in remaining)


def test_cli_plan_pipeline_watch_query_review_and_lifecycle(
    session, source, settings, engine, store, tmp_path, monkeypatch, capsys
):
    import importlib.util
    from pathlib import Path

    path = Path(__file__).parents[2] / "tools/forum-knowledge-graph/build_graph.py"
    spec = importlib.util.spec_from_file_location("forum_cli", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    configured = settings.model_copy(update={"sync_database_url": source_url(engine)})
    monkeypatch.setattr(module, "Settings", lambda **kwargs: configured)
    real_run = module.run_pipeline

    async def fixture_run(*args, **kwargs):
        return await real_run(*args, **kwargs, client_factory=FakeClient)

    monkeypatch.setattr(module, "run_pipeline", fixture_run)

    def command(*args, expected=0):
        assert module.main(list(map(str, args))) == expected
        return json.loads(capsys.readouterr().out)

    assert command("inventory")["items"][0]["status"] == "ready"
    assert not FakeClient.calls
    manifest, report = tmp_path / "cli.plan.json", tmp_path / "cli.report.json"
    base = ["--manifest", manifest, "--report", report, "--response-cache", tmp_path / "cache"]
    command("plan", "--manifest", manifest)
    assert command("pipeline", *base)["status"] == "success"
    sid = load_material(session, source[3].id).source_id
    status = command("status", "--source-id", sid)
    assert status["status"] == "success" and "requests" not in status
    assert command("query", "--q", "GPS")["items"]
    output = tmp_path / "review.json"
    assert command("verify", "--source-id", sid, "--output", output)["verified"]
    review = json.loads(output.read_text())
    assert review["publication"]["facts"]
    assert "&quot;" in output.with_suffix(".html").read_text()
    before = list(FakeClient.calls), set(tmp_path.rglob("*"))
    assert (
        command("watch", "--once", "--dry-run", "--response-cache", tmp_path / "cache")["status"]
        == "read_only"
    )
    assert (list(FakeClient.calls), set(tmp_path.rglob("*"))) == before
    command("withdraw", "--source-id", sid)
    assert not command("query")["items"]
    command("restore", "--source-id", sid)
    assert not command("query")["items"]
    command(
        "pipeline",
        "--content-id",
        source[3].id,
        "--manifest",
        tmp_path / "restore.plan.json",
        "--report",
        tmp_path / "restore.report.json",
        "--response-cache",
        tmp_path / "cache",
    )
    assert command("query", "--q", "GPS")["items"]
    assert (
        command("--env-file", tmp_path / "missing.env", "inventory", expected=1)["status"]
        == "error"
    )


async def test_real_async_chat_preserves_forum_context_and_saved_history(
    session, source, settings, engine, store, tmp_path, monkeypatch
):
    if engine.dialect.name != "postgresql":
        pytest.skip("real async PostgreSQL integration requires FORUM_TEST_DATABASE_URL")
    from app.db.base import Base
    from app.repositories.chat import ChatRepository
    from app.schemas.search import AnswerRequest
    from app.services.answer_generation import LLMAnswerClient
    from app.services.retrieval import RetrievalResult
    from app.services.search import SearchService
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    Base.metadata.create_all(engine)
    assert (await run(settings, store, engine, tmp_path))["status"] == "success"
    config = settings.model_copy(
        update={
            "sync_database_url": source_url(engine),
            "database_url": source_url(engine),
            "forum_graph_enabled": True,
            "answer_graph_enabled": True,
            "answer_graph_timeout_seconds": 15,
            "qdrant_url": "memory://forum-chat",
        }
    )
    captured = []

    async def empty(*args, **kwargs):
        return RetrievalResult([], {})

    async def local_stream(self, query, evidence, **kwargs):
        captured.append(kwargs["context"])
        yield "这是论坛主题概括事实的回答 [1]。"

    monkeypatch.setattr("app.services.search.retrieve_evidence", empty)
    monkeypatch.setattr(LLMAnswerClient, "stream", local_stream)
    async_engine = create_async_engine(source_url(engine))
    try:
        async with AsyncSession(async_engine, expire_on_commit=False) as actual:
            chat = await ChatRepository(actual).create_session()
            result = await SearchService(actual, settings=config, embedding=object()).answer(
                AnswerRequest(query="GPS drift", top_k=3, session_id=chat.id)
            )
            assert result.generation.graph_retrieval["forum"]["status"] == "retrieved"
            assert result.supporting_evidence[0].forum_graph_evidence[0].act == "topic_summary"
            assert set(result.generation.graph_retrieval["selected_chunk_ids"]) == {
                str(e.chunk_id) for e in result.supporting_evidence
            }
            assert "论坛图谱证据" in captured[0]
            saved = await ChatRepository(actual).detail(chat.id)
            ev = saved.turns[0].supporting_evidence[0].forum_graph_evidence[0]
            assert ev.act == "topic_summary"
    finally:
        await async_engine.dispose()


def _clone_topic(base_data, topic_id, post_offset):
    cloned = copy.deepcopy(base_data)
    cloned["id"] = topic_id
    stream = cloned["post_stream"]["stream"]
    cloned["post_stream"]["stream"] = [p + post_offset for p in stream]
    for post in cloned["post_stream"]["posts"]:
        post["id"] += post_offset
        post["topic_id"] = topic_id
    return cloned


def test_observe_updates_empty_known_and_plan_early_termination(
    session, source, settings, engine, monkeypatch
):
    from app.services.forum_graph import pipeline as pipeline_mod

    site, run_row, base_data, _ = source

    class _EmptyStore:
        def known(self):
            return []

    called = []
    real_load = pipeline_mod.load_material

    def _spy_load(sess, cid, **kwargs):
        called.append(str(cid))
        return real_load(sess, cid, **kwargs)

    monkeypatch.setattr(pipeline_mod, "load_material", _spy_load)
    pipeline_mod.observe_updates(_EmptyStore(), engine)
    assert called == []

    # Persist 5 additional topics (6 total > limit * 2 when limit=2).
    for offset in range(1, 6):
        persist(session, site, run_row, _clone_topic(base_data, 100 + offset, offset * 1000))

    called.clear()
    selection = pipeline_mod.plan(settings, _EmptyStore(), engine, limit=2)
    assert len(selection["entries"]) == 2
    assert len(called) == 2


async def test_run_backfill_resume_filtering_and_retry_failed(
    session, source, settings, engine, tmp_path, monkeypatch
):
    from app.services.forum_graph import pipeline as pipeline_mod

    site, run_row, base_data, first_item = source
    extra_items = [first_item]
    for offset in range(1, 5):
        cloned = _clone_topic(base_data, 200 + offset, offset * 2000)
        extra_items.append(persist(session, site, run_row, cloned))

    policy = extraction.policy_id(settings)
    statuses = ["success", "skipped", "deferred", "failed", None]
    known_rows = []
    for item, st in zip(extra_items, statuses, strict=True):
        if st is None:
            continue
        m = load_material(session, item.id)
        known_rows.append(
            {
                "id": m.source_id,
                "content_item_id": str(item.id),
                "withdrawn": False,
                "fingerprint": m.fingerprint,
                "desired_build_id": "b-" + str(item.id),
                "active_build_id": "b-" + str(item.id) if st == "success" else None,
                "forum": m.forum,
                "status": st,
                "lease_until": 0,
                "policy": policy,
            }
        )

    class _FakeStore:
        def __init__(self, rows):
            self._rows = list(rows)

        def known(self):
            return list(self._rows)

        def withdraw(self, sid):
            raise AssertionError(sid)

    executed = []

    async def _fake_run_topic(
        _settings, _store, _engine, entry, *, retry_failed=False, **kwargs
    ):
        executed.append((entry["content_item_id"], retry_failed))
        return {
            "source_id": entry["source_id"],
            "status": "success",
            "assessment": {"decision": "extract", "reason_code": "technical_information"},
            "verification": {"verified": True, "counts": {"entities": 2}, "facts": 1},
            "usage": {"total": {"total_tokens": 10}},
        }

    monkeypatch.setattr(pipeline_mod, "run_topic", _fake_run_topic)
    store = _FakeStore(known_rows)
    dry = await pipeline_mod.run_backfill(
        settings,
        store,
        engine,
        report=tmp_path / "bf.report.json",
        cache=tmp_path / "cache",
        dry_run=True,
    )
    assert dry["status"] == "read_only"
    assert dry["already_done"] == 2
    assert dry["skipped_by_state"] == {"success": 1, "skipped": 1, "deferred": 1, "failed": 1}
    assert dry["selected_total"] == 1
    assert executed == []

    res = await pipeline_mod.run_backfill(
        settings,
        store,
        engine,
        report=tmp_path / "bf.report.json",
        cache=tmp_path / "cache",
        concurrency=2,
        batch_size=2,
    )
    assert res["status"] == "success"
    assert executed == [(str(extra_items[4].id), False)]

    # Simulate topic 5 completed; --retry-failed picks only the failed item (index 3).
    m5 = load_material(session, extra_items[4].id)
    store._rows.append(
        {
            "id": m5.source_id,
            "content_item_id": str(extra_items[4].id),
            "withdrawn": False,
            "fingerprint": m5.fingerprint,
            "desired_build_id": "b-5",
            "active_build_id": "b-5",
            "forum": m5.forum,
            "status": "success",
            "lease_until": 0,
            "policy": policy,
        }
    )
    executed.clear()
    res_retry = await pipeline_mod.run_backfill(
        settings,
        store,
        engine,
        report=tmp_path / "bf.report.json",
        cache=tmp_path / "cache",
        retry_failed=True,
    )
    assert res_retry["status"] == "success"
    assert executed == [(str(extra_items[3].id), True)]


async def test_run_topic_releases_lease_on_cancellation(
    session, source, settings, engine, tmp_path
):
    import asyncio

    from app.services.forum_graph.pipeline import run_topic
    from app.services.knowledge_graph.schema import digest

    material = load_material(session, source[3].id)
    policy = extraction.policy_id(settings)
    bid = digest([material.source_id, material.fingerprint, policy])
    entry = {
        "content_item_id": material.content_item_id,
        "source_id": material.source_id,
        "fingerprint": material.fingerprint,
        "build_id": bid,
        "expected_desired_id": None,
    }
    released = []

    class _LeaseStore:
        def enqueue(self, *_args, **_kwargs):
            return bid

        def claim(self, _sid, _bid):
            return ({"output_json": "{}"}, "lease-tok-1")

        def checkpoint(self, *_args, **_kwargs):
            pass

        def release_lease(self, sid, _bid, token):
            released.append((sid, _bid, token))

    class _CancelClient(FakeClient):
        async def request(self, stage, system, payload):
            raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await run_topic(
            settings,
            _LeaseStore(),
            engine,
            entry,
            policy=policy,
            cache=tmp_path / "cache",
            client_factory=_CancelClient,
        )
    assert released == [(material.source_id, bid, "lease-tok-1")]


def test_cli_backfill_dry_run_argument_parsing(
    session, source, settings, engine, tmp_path, monkeypatch, capsys
):
    import importlib.util
    from pathlib import Path

    path = Path(__file__).parents[2] / "tools/forum-knowledge-graph/build_graph.py"
    spec = importlib.util.spec_from_file_location("forum_cli_backfill", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    configured = settings.model_copy(update={"sync_database_url": source_url(engine)})
    monkeypatch.setattr(module, "Settings", lambda **kwargs: configured)

    class _CtxEmptyStore:
        def __init__(self, _settings):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def known(self):
            return []

    monkeypatch.setattr(module, "ForumGraphStore", _CtxEmptyStore)
    code = module.main(
        [
            "backfill",
            "--forums",
            "px4",
            "--limit",
            "5",
            "--concurrency",
            "4",
            "--batch-size",
            "20",
            "--report",
            str(tmp_path / "bf.report.json"),
            "--response-cache",
            str(tmp_path / "cache"),
            "--dry-run",
        ]
    )
    assert code == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "read_only"
    assert out["concurrency"] == 4
    assert out["batch_size"] == 20
    assert out["inventory_total"] == 1
    assert out["selected_total"] == 1
