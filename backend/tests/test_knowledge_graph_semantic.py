import asyncio
from unittest.mock import AsyncMock

import pytest
from app.services.knowledge_graph.schema import Entity, Evidence, Fact, Publication
from app.services.knowledge_graph.semantic import (
    Candidate,
    build_entity_contexts,
    semantic_matches,
)


def test_deduplicate_per_model_and_restore_ids():
    client = AsyncMock()
    client.request.side_effect = [{"same": [1], "uncertain": []}, {"same": [], "uncertain": []}]
    pairs = [
        ("a", "b", "X", "X motor", "X 电机"),
        ("c", "d", "X", "motor", "电机"),
        ("e", "f", "Y", "motor", "电机"),
    ]
    assert asyncio.run(semantic_matches(client, pairs)) == ([("a", "b"), ("c", "d")], 2)
    assert client.request.call_args_list[0].args[0] == "alignment"
    assert client.request.call_args_list[0].args[-1] == {
        "model": "X",
        "pairs": [{"id": 1, "a": "motor", "b": "电机"}],
    }


def test_batch_numbers_restart():
    client = AsyncMock()
    client.request.return_value = {"same": [1]}
    pairs = [(str(i), "target", "X", str(i), "电机") for i in range(101)]
    assert asyncio.run(semantic_matches(client, pairs))[0] == [("0", "target"), ("100", "target")]


def test_invalid_index():
    client = AsyncMock()
    client.request.return_value = {"same": [0]}
    with pytest.raises(ValueError):
        asyncio.run(semantic_matches(client, [("a", "b", "X", "motor", "电机")]))

    client.request.return_value = {"same": [], "uncertain": [2]}
    with pytest.raises(ValueError):
        asyncio.run(semantic_matches(client, [("a", "b", "X", "motor", "电机")]))


def test_two_stage_routing_targeted_signals_and_src_tags():
    client = AsyncMock()
    client.request.side_effect = [
        # Stage 1:
        # 1: propellers (same type, local->product, non-ambiguous) -> direct pass
        # 2: battery indicator (ambiguous name) -> escalate with src="same"
        # 3: odometry vs ODOMETRY (cross-type data vs protocol) -> escalate with src="same"
        # 4: GPS local vs GPS local -> escalate with src="same"
        # 5: lightning cable -> uncertain -> escalate with src="uncertain"
        {"same": [1, 2, 3, 4], "uncertain": [5]},
        # Stage 2 confirms only pair 4 (lightning cable), rejects 1/2/3.
        {"same": [4]},
    ]
    candidates = [
        Candidate(
            left_id="v1",
            right_id="d1",
            model="X1",
            left_name="propellers",
            right_name="X1 螺旋桨",
            left_type="component",
            right_type="component",
            left_scope="local",
            right_scope="product",
            left_context="install [[propellers]]",
            right_context="[部件名称] 螺旋桨",
            left_unowned_local=True,
        ),
        Candidate(
            left_id="v2",
            right_id="d2",
            model="X1",
            left_name="X1 battery indicator",
            right_name="X1 电量指示灯",
            left_type="component",
            right_type="component",
            left_scope="local",
            right_scope="product",
            left_context="remote controller beeps and [[battery indicator]] blinks",
            right_context="所属:智能飞行电池 | [智能飞行电池] 电量指示灯",
            left_unowned_local=True,
        ),
        Candidate(
            left_id="v3",
            right_id="f3",
            model="X1",
            left_name="odometry",
            right_name="ODOMETRY",
            left_type="data",
            right_type="protocol",
            left_scope="global",
            right_scope="global",
            left_context="and then [[odometry]]",
            right_context="ODOMETRY 是 MAVLink 消息",
        ),
        Candidate(
            left_id="v4",
            right_id="f4",
            model="X1",
            left_name="GPS 模块",
            right_name="GPS",
            left_type="component",
            right_type="component",
            left_scope="local",
            right_scope="local",
            left_context="DIY build [[GPS 模块]]",
            right_context="user topic GPS heading",
            left_unowned_local=True,
            right_unowned_local=True,
        ),
        Candidate(
            left_id="v5",
            right_id="d5",
            model="X1",
            left_name="lightning cable",
            right_name="X1 遥控器连接线",
            left_type="component",
            right_type="component",
            left_scope="local",
            right_scope="product",
            left_context="comes attached is a [[lightning cable]]",
            right_context="[准备遥控器] 默认安装Lightning接口遥控器转接线",
            left_unowned_local=True,
        ),
    ]
    matches, stats = asyncio.run(semantic_matches(client, candidates, return_stats=True))
    assert matches == [("v1", "d1"), ("v5", "d5")]
    assert stats == dict(
        unique_inputs=5,
        stage1_unique=5,
        stage1_same=4,
        stage1_uncertain=1,
        stage2_candidates=4,
        stage2_unique=4,
        stage2_confirmed=1,
        stage2_rejected=3,
    )
    assert [c.args[0] for c in client.request.call_args_list] == ["alignment", "alignment_verify"]
    stage2_rows = client.request.call_args_list[1].args[-1]["pairs"]
    assert [(r["a"], r["src"]) for r in stage2_rows] == [
        ("battery indicator", "same"),
        ("odometry", "same"),
        ("GPS 模块", "same"),
        ("lightning cable", "uncertain"),
    ]


def test_stage2_does_not_merge_identical_names_with_different_contexts():
    client = AsyncMock()
    client.request.side_effect = [
        {"same": [1], "uncertain": []},
        {"same": [2]},
    ]
    candidates = [
        Candidate(
            left_id="v_rc",
            right_id="d_bat",
            model="X1",
            left_name="X1 battery indicator",
            right_name="X1 电量指示灯",
            left_scope="local",
            right_scope="product",
            left_context="remote controller [[battery indicator]]",
            right_context="所属:智能飞行电池",
            left_unowned_local=True,
        ),
        Candidate(
            left_id="v_air",
            right_id="d_bat",
            model="X1",
            left_name="X1 battery indicator",
            right_name="X1 电量指示灯",
            left_scope="local",
            right_scope="product",
            left_context="aircraft [[battery indicator]]",
            right_context="所属:智能飞行电池",
            left_unowned_local=True,
        ),
    ]
    matches, stats = asyncio.run(semantic_matches(client, candidates, return_stats=True))
    assert matches == [("v_air", "d_bat")]
    assert stats["stage1_unique"] == 1
    assert stats["stage2_unique"] == 2


def test_build_entity_contexts_collects_multiple_mentions_and_sections():
    c1 = "Likewise attach the propellers without markings to the motors."
    c2 = "Don't forget to check that propellers and battery have all been installed."
    video = Publication(
        source_type="video",
        external_id="v1",
        native_build_id="b1",
        source_fingerprint="fp1",
        extractor_version="v",
        title="X1 | Guide",
        url="",
        entities=[
            Entity(
                id="ev1",
                name="propellers",
                entity_type="component",
                scope="v2:video:v1",
                mentions=[
                    Evidence(
                        quote="propellers",
                        locator={
                            "type": "video",
                            "chunk_id": "c1",
                            "char_start": c1.index("propellers"),
                            "char_end": c1.index("propellers") + len("propellers"),
                        },
                        review_id="r1",
                    ),
                    Evidence(
                        quote="propellers",
                        locator={
                            "type": "video",
                            "chunk_id": "c2",
                            "char_start": c2.index("propellers"),
                            "char_end": c2.index("propellers") + len("propellers"),
                        },
                        review_id="r2",
                    ),
                ],
            )
        ],
        facts=[],
    )
    doc = Publication(
        source_type="document",
        external_id="d1",
        native_build_id="b2",
        source_fingerprint="fp2",
        extractor_version="v",
        title="X1 Manual",
        url="",
        metadata={"model": "X1"},
        entities=[
            Entity(id="eb", name="X1 智能飞行电池", entity_type="component", scope="v2:product:X1"),
            Entity(
                id="ed",
                name="X1 电量指示灯",
                entity_type="component",
                scope="v2:product:X1",
                mentions=[
                    Evidence(
                        quote="电量指示灯可用于显示智能飞行电池充放电过程中的电量",
                        locator={"type": "document", "page": 28},
                        review_id="r2",
                    ),
                    Evidence(
                        quote="4. 电量指示灯",
                        locator={"type": "document", "page": 10},
                        review_id="r3",
                    ),
                ],
            ),
        ],
        facts=[
            Fact(
                subject="eb",
                predicate="contains",
                object="ed",
                kind="relation",
                assertion="asserted",
                evidence=[
                    Evidence(quote="电池自带电量指示灯", locator={"type": "document"}, review_id="r2")
                ],
            )
        ],
    )
    ctx = build_entity_contexts(
        [video, doc],
        video_chunks={"c1": c1, "c2": c2},
        manual_sections={("d1", 28): "飞行器 / 智能飞行电池", ("d1", 10): "产品概述 / 激活"},
    )
    v_ctx = ctx[("video:v1", "ev1")]
    d_ctx = ctx[("document:d1", "ed")]
    assert v_ctx.scope_kind == "local"
    assert v_ctx.unowned_local is True
    assert "without markings" in v_ctx.text and "installed" in v_ctx.text
    assert " / " in v_ctx.text
    assert d_ctx.scope_kind == "product"
    assert "所属:智能飞行电池" in d_ctx.text
    assert "飞行器 / 智能飞行电池; 产品概述 / 激活" in d_ctx.text
