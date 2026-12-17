import pytest
from app.services.knowledge_graph.alignment import align_v1
from app.services.knowledge_graph.schema import Entity, Evidence, Fact, Publication

MODEL = "Maker X1"
LOCAL = "v2:video:v"
PART = "v2:product:" + MODEL
EV = Evidence(quote="aircraft", locator={"chunk": 1}, review_id="r")


def entity(key, name, scope=LOCAL, kind="product"):
    return Entity(id=key, name=name, entity_type=kind, scope=scope, mentions=[EV])


def sources():
    product = entity("global", MODEL, "v2:global")
    common = dict(
        title=MODEL + " | Guide",
        native_build_id="build",
        source_fingerprint="hash",
        extractor_version="v",
        url="",
    )
    doc = Publication(
        **common,
        source_type="document",
        external_id="d",
        metadata={"model": MODEL},
        entities=[product, entity("part", MODEL + " left stick", PART, "component")],
        facts=[],
    )
    video = Publication(
        **common,
        source_type="video",
        external_id="v",
        entities=[
            product,
            entity("bundle", MODEL + " Fly More Combo", "v2:global"),
            entity("local", MODEL),
            entity("generic", "aircraft"),
            entity("stick", MODEL + " left stick", LOCAL, "component"),
        ],
        facts=[
            Fact(
                subject="generic",
                predicate="contains",
                object="stick",
                kind="relation",
                assertion="asserted",
                evidence=[EV],
            )
        ],
    )
    return video, doc


def test_mapping_is_separate_and_order_independent():
    video, doc = sources()
    before = [p.payload_hash for p in (video, doc)]
    changes = align_v1([video, doc])
    assert changes == align_v1([doc, video])
    assert {k: v.target_id for k, v in changes.items()} == {
        "local": "global",
        "generic": "global",
        "stick": "part",
    }
    assert [
        Publication.model_validate_json(p.model_dump_json()).payload_hash for p in (video, doc)
    ] == before


def test_no_inheritance_for_ambiguous_or_unconfirmed_model():
    video, doc = sources()
    assert not align_v1([video])
    for title in [MODEL + " Pro", MODEL + " | Maker X2", MODEL + " vs Maker X1 Pro"]:
        assert not align_v1([video.model_copy(update={"title": title}), doc])
    video.entities.append(entity("other", MODEL + " Pro", "v2:global"))
    assert not align_v1([video, doc])


@pytest.mark.parametrize(
    "name,kind",
    [
        ("right stick", "component"),
        ("left stick", "product"),
        ("controller left stick", "component"),
        ("marked left stick", "component"),
    ],
)
def test_no_partial_part_matching(name, kind):
    video, doc = sources()
    video.entities[-1] = entity("stick", MODEL + " " + name, LOCAL, kind)
    assert "stick" not in align_v1([video, doc])


def test_abstain_on_ambiguous_part_and_missing_relation():
    video, doc = sources()
    doc.entities.append(entity("another", MODEL + " left stick", PART, "component"))
    video.facts.clear()
    assert set(align_v1([video, doc])) == {"local"}
