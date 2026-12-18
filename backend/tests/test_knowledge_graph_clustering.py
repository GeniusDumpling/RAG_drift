import pytest
from app.services.forum_graph.client import TruncatedResponseError
from app.services.knowledge_graph.clustering import (
    EntityProfile,
    MatchEdge,
    build_entity_profiles,
    cluster_and_verify,
    elect_canonical_cluster,
    hard_cannot_link_reason,
)
from app.services.knowledge_graph.schema import Entity, Publication


class FakeClusterClient:
    def __init__(self, handler):
        self.handler = handler
        self.calls = []

    async def request(self, stage, prompt, payload):
        self.calls.append((stage, payload))
        return self.handler(payload)


def _profile(
    cid,
    name,
    *,
    entity_type="component",
    scope="v2:global",
    scope_kind="global",
    model="",
    source_type="video",
    mention_count=1,
    context="",
):
    return EntityProfile(
        canonical_id=cid,
        name=name,
        normalized_name=name.lower(),
        entity_type=entity_type,
        scope=scope,
        scope_kind=scope_kind,
        model=model,
        source_type=source_type,
        source_types=frozenset({source_type}),
        surface_names=(name,),
        mention_count=mention_count,
        context=context,
    )


def test_hard_cannot_link_blocks_competing_models_and_incompatible_types():
    p_air_bat = _profile(
        "d_air_bat",
        "DJI Air 2S 电池",
        scope="v2:product:DJI Air 2S",
        scope_kind="product",
        model="DJI Air 2S",
        source_type="document",
    )
    p_mini_bat = _profile(
        "d_mini_bat",
        "DJI Mini 3 电池",
        scope="v2:product:DJI Mini 3",
        scope_kind="product",
        model="DJI Mini 3",
        source_type="document",
    )
    p_vid_bat = _profile("v_bat", "battery", scope="v2:video:v1", scope_kind="local")
    p_org = _profile("org_dji", "DJI", entity_type="organization", source_type="forum")
    known = {"dji air 2s", "dji mini 3"}

    assert hard_cannot_link_reason(p_air_bat, p_mini_bat, known) is not None
    assert hard_cannot_link_reason(p_air_bat, p_org, known) is not None
    assert hard_cannot_link_reason(p_air_bat, p_vid_bat, known) is None


async def test_weighted_constrained_uf_prevents_cross_model_transitive_bridge():
    profiles = {
        "d_air_bat": _profile(
            "d_air_bat",
            "DJI Air 2S 电池",
            scope="v2:product:DJI Air 2S",
            scope_kind="product",
            model="DJI Air 2S",
            source_type="document",
        ),
        "d_mini_bat": _profile(
            "d_mini_bat",
            "DJI Mini 3 电池",
            scope="v2:product:DJI Mini 3",
            scope_kind="product",
            model="DJI Mini 3",
            source_type="document",
        ),
        "v_bat": _profile("v_bat", "battery", scope="v2:video:v1", scope_kind="local"),
    }
    edges = [
        MatchEdge("v_bat", "d_mini_bat", stage="stage1_direct", score=0.70),
        MatchEdge("v_bat", "d_air_bat", stage="stage2_verified", score=0.85),
    ]
    mapping, clusters, stats = await cluster_and_verify(
        edges, profiles, {"dji air 2s", "dji mini 3"}
    )
    # Stage-2 verified edge (v_bat <-> d_air_bat) wins first; weaker edge to d_mini_bat is hard-blocked!
    assert mapping.get("v_bat") == "d_air_bat"
    assert "d_mini_bat" not in mapping
    assert stats.hard_blocked_edges == 1
    assert len(clusters) == 1
    assert clusters[0].canonical_id == "d_air_bat"


async def test_stage3_conflict_verification_splits_granularity_and_preserves_synonyms():
    profiles = {
        # Cluster 1: conflict between SITL and PX4 SITL -> should split!
        "f_sitl": _profile("f_sitl", "SITL", entity_type="software", source_type="forum"),
        "v_sitl": _profile("v_sitl", "software in the loop", entity_type="technology", source_type="video"),
        "f_px4_sitl": _profile("f_px4_sitl", "PX4 SITL", entity_type="software", source_type="forum"),
        # Cluster 2: false-negative soft conflict inside true synonym cluster -> should stay merged!
        "v_bat": _profile("v_bat", "battery", scope="v2:video:v1", scope_kind="local", source_type="video"),
        "d_bat1": _profile("d_bat1", "DJI Air 2S 电池", scope="v2:product:DJI Air 2S", scope_kind="product", model="DJI Air 2S", source_type="document"),
        "d_bat2": _profile("d_bat2", "DJI Air 2S 智能飞行电池", scope="v2:product:DJI Air 2S", scope_kind="product", model="DJI Air 2S", source_type="document"),
    }
    edges = [
        MatchEdge("v_sitl", "f_sitl", stage="stage1_direct", score=0.80),
        MatchEdge("v_sitl", "f_px4_sitl", stage="stage1_direct", score=0.72),
        MatchEdge("v_bat", "d_bat1", stage="stage1_direct", score=0.82),
        MatchEdge("d_bat1", "d_bat2", stage="stage1_direct", score=0.88),
    ]
    soft_conflicts = {
        frozenset(("f_sitl", "f_px4_sitl")),
        frozenset(("v_bat", "d_bat2")),
    }

    def fake_llm(payload):
        names = [m["name"] for m in payload["members"]]
        if "PX4 SITL" in names:
            idx_px4 = names.index("PX4 SITL") + 1
            others = [i for i in range(1, len(names) + 1) if i != idx_px4]
            return {"groups": [others, [idx_px4]]}
        return {"groups": [list(range(1, len(names) + 1))]}

    client = FakeClusterClient(fake_llm)
    mapping, clusters, stats = await cluster_and_verify(
        edges,
        profiles,
        {"dji air 2s"},
        soft_cannot_links=soft_conflicts,
        client=client,
    )
    assert stats.conflict_flagged == 2
    assert stats.stage3_calls == 2
    assert stats.clusters_split == 1
    # SITL & software in the loop stay together, PX4 SITL separated
    assert mapping.get("v_sitl") == "f_sitl"
    assert mapping.get("f_px4_sitl") != "f_sitl"
    # Battery synonyms preserved in one cluster
    bat_root = mapping.get("v_bat")
    assert bat_root in ("d_bat1", "d_bat2")
    other_bat = "d_bat2" if bat_root == "d_bat1" else "d_bat1"
    assert mapping.get(other_bat) == bat_root


async def test_stage3_fallback_on_truncation_breaks_conflict_conservatively():
    profiles = {
        "a": _profile("a", "SITL", entity_type="software", source_type="forum"),
        "b": _profile("b", "SITL bridge", entity_type="software", source_type="video"),
        "c": _profile("c", "PX4 SITL", entity_type="software", source_type="forum"),
    }
    edges = [
        MatchEdge("b", "a", stage="stage2_verified", score=0.90),
        MatchEdge("b", "c", stage="stage1_direct", score=0.65),
    ]

    def boom(_payload):
        raise TruncatedResponseError("truncated")

    client = FakeClusterClient(boom)
    mapping, _, stats = await cluster_and_verify(
        edges,
        profiles,
        set(),
        soft_cannot_links={frozenset(("a", "c"))},
        client=client,
    )
    assert stats.stage3_fallbacks == 1
    assert mapping.get("b") == "a"
    assert mapping.get("c") is None


def test_canonical_election_prefers_document_and_forum_over_asr_video():
    profiles = {
        "v_asr": _profile("v_asr", "micro uh xrc dds agent", entity_type="component", source_type="video"),
        "v_short": _profile("v_short", "xrc agent", entity_type="software", source_type="video"),
        "f_official": _profile("f_official", "Micro XRCE-DDS Agent", entity_type="software", source_type="forum"),
    }
    elected = elect_canonical_cluster({"v_asr", "v_short", "f_official"}, profiles)
    assert elected.canonical_id == "f_official"
    assert elected.canonical_name == "Micro XRCE-DDS Agent"
    assert elected.canonical_type == "software"
    assert set(elected.aliases) == {"micro uh xrc dds agent", "xrc agent"}


def test_build_entity_profiles_extracts_known_models_and_source_authority():
    doc = Publication(
        source_type="document",
        external_id="d1",
        native_build_id="b1",
        source_fingerprint="fp",
        extractor_version="v",
        title="Manual",
        url="",
        metadata={"model": "DJI Air 2S"},
        entities=[
            Entity(id="e1", name="DJI Air 2S 电池", entity_type="component", scope="v2:product:DJI Air 2S")
        ],
        facts=[],
    )
    profiles, models = build_entity_profiles([doc])
    assert "dji air 2s" in models
    assert profiles["e1"].source_type == "document"
    assert profiles["e1"].scope_kind == "product"


async def test_bipartite_star_not_flagged_but_multihop_sparse_bridge_is_flagged_with_model():
    # Star: 1 forum hub + 5 video aliases -> 5/5 = 100% cross-source density -> NOT flagged!
    profiles = {
        "f_hub": _profile("f_hub", "Pixhawk", entity_type="product", source_type="forum"),
        **{
            f"v_{i}": _profile(f"v_{i}", f"Pix alias {i}", entity_type="product", source_type="video")
            for i in range(5)
        },
        # Multi-hop bridge: 2 doc + 2 video with only 3/4? No, 2/4 = 0.50 < 0.60 -> FLAGGED with model!
        "d_a": _profile("d_a", "Air 2S A", scope="v2:product:Air 2S", scope_kind="product", model="Air 2S", source_type="document"),
        "d_b": _profile("d_b", "Air 2S B", scope="v2:product:Air 2S", scope_kind="product", model="Air 2S", source_type="document"),
        "v_a": _profile("v_a", "part A", scope="v2:video:v1", scope_kind="local", source_type="video"),
        "v_b": _profile("v_b", "part B", scope="v2:video:v2", scope_kind="local", source_type="video"),
    }
    edges = [
        *[MatchEdge(f"v_{i}", "f_hub", stage="stage1_direct", score=0.8) for i in range(5)],
        # Chain: v_a - d_a - v_b - d_b? Wait: 3 edges out of 4 cross pairs is 0.75;
        # make 3 doc + 2 video with 4/6? No: 2 doc + 3 video with 4/6? Still 0.67.
        # Add 3rd doc node -> 3 doc + 2 video, 4 edges out of 6 = 0.67; 3 doc + 3 video, 5/9 = 0.56 < 0.60!
    ]
    profiles["d_c"] = _profile("d_c", "Air 2S C", scope="v2:product:Air 2S", scope_kind="product", model="Air 2S", source_type="document")
    profiles["v_c"] = _profile("v_c", "part C", scope="v2:video:v3", scope_kind="local", source_type="video")
    edges.extend(
        [
            MatchEdge("v_a", "d_a", stage="stage1_direct", score=0.8),
            MatchEdge("v_a", "d_b", stage="stage1_direct", score=0.7),
            MatchEdge("v_b", "d_b", stage="stage1_direct", score=0.8),
            MatchEdge("v_b", "d_c", stage="stage1_direct", score=0.7),
            MatchEdge("v_c", "d_c", stage="stage1_direct", score=0.8),
        ]
    )
    client = FakeClusterClient(lambda payload: {"groups": [list(range(1, len(payload["members"]) + 1))]})
    _, _, stats = await cluster_and_verify(edges, profiles, {"air 2s"}, client=client)
    assert stats.sparse_flagged == 1
    assert stats.stage3_calls == 1
    assert client.calls[0][1]["model"] == "Air 2S"
