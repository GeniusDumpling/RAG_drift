"""Canvas contract tests; the existing forum verifier covers native/source integrity."""

from types import SimpleNamespace

import pytest
from app.services.forum_graph import display
from app.services.graph_storage import Neo4jStore
from app.services.knowledge_graph.schema import Entity, Evidence, Fact, Publication

pytestmark = pytest.mark.no_db


@pytest.fixture
def view(monkeypatch):
    proof = Evidence(
        quote="Try calibration.",
        review_id="reviewed",
        locator=dict(
            url="https://discuss.px4.io/t/7/2",
            post_id=102,
            post_number=2,
            author="helper",
            source_role="claim",
            act="recommendation",
        ),
    )
    p = Publication(
        source_type="forum",
        external_id="discuss.px4.io:7",
        native_build_id="build",
        source_fingerprint="fingerprint",
        extractor_version="fixture",
        title="GPS drift",
        url="https://discuss.px4.io/t/7",
        metadata={"content_item_id": "00000000-0000-0000-0000-000000000007"},
        entities=[Entity(id="device", name="Pixhawk", entity_type="product", scope="case:7")],
        facts=[
            Fact(
                subject="device",
                predicate="instruction",
                kind="instruction",
                value="Try calibration",
                qualifiers={"modality": "recommendation"},
                evidence=[proof],
            )
        ],
    )
    store = SimpleNamespace(
        known=lambda: [{"status": "success"}],
        read=lambda *a, **k: [{"sid": p.source_id, "payload": p.model_dump_json()}],
    )
    monkeypatch.setattr(display, "verify", lambda *a: {"verified": True, "build_id": "build"})
    return display.ForumDisplay(store, None), p, store


def test_value_facts_are_visible_without_inventing_entities(view):
    service, p, _ = view
    graph = service.graph()
    assert len(graph.nodes) == 2 and len(graph.edges) == 1
    value = next(n for n in graph.nodes if n.kind == "fact")
    assert value.label == "Try calibration" and value.entity_type == "instruction"
    assert service.overview()["entities"] == 1
    assert service.overview()["active_topics"] == 1
    assert service.evidence(p.facts[0].id)["items"][0]["post_number"] == 2
    assert service.list_entities("pixhawk")["total"] == 1
    assert len(service.graph(entity_id="device").edges) == 1
    assert len(service.graph(entity_type="instruction").edges) == 1
    assert not service.graph(q="unrelated").nodes


def test_stale_or_replaced_native_build_is_excluded(view, monkeypatch):
    _, _, store = view
    monkeypatch.setattr(display, "verify", lambda *a: {"verified": True, "build_id": "other"})
    service = display.ForumDisplay(store, None)
    assert not service.graph().nodes
    assert service.overview()["unavailable_topics"] == 1


def test_empty_graph_and_evidence_pagination(view):
    service, p, store = view
    assert service.evidence(p.facts[0].id, offset=1)["items"] == []
    assert service.evidence("unknown")["total"] == 0
    assert not service.graph(min_component_size=5).nodes
    store.read = lambda *a, **k: []
    assert not display.ForumDisplay(store, None).graph().edges


class _FakeNeo4jStore(Neo4jStore):
    def __init__(self, handler):
        self.calls = []
        self._handler = handler

    def read(self, query, **params):
        self.calls.append((query, params))
        return self._handler(query, params)


def test_cypher_overview_and_entities():
    def handler(query, params):
        if "RETURN b.status AS status" in query:
            return [{"status": "success", "cnt": 3}, {"status": "skipped", "cnt": 1}]
        if "CALL (builds)" in query:
            return [
                {
                    "active_topics": 3,
                    "unavailable_topics": 0,
                    "entities": 5,
                    "facts": 7,
                    "evidence": 9,
                }
            ]
        if "RETURN count(DISTINCT e) AS total" in query:
            assert params == {"q": "pixhawk", "etype": "product"}
            return [{"total": 1}]
        if "SKIP $offset LIMIT $limit" in query:
            assert params == {"q": "pixhawk", "etype": "product", "offset": 0, "limit": 10}
            return [{"id": "e1", "name": "Pixhawk 2.4.8", "entity_type": "product"}]
        raise AssertionError(f"Unexpected query: {query}")

    store = _FakeNeo4jStore(handler)
    service = display.ForumDisplay(store, None)
    assert store.calls == []
    ov = service.overview()
    assert ov == {
        "topics": 4,
        "active_topics": 3,
        "unavailable_topics": 0,
        "entities": 5,
        "facts": 7,
        "evidence": 9,
        "builds": {"success": 3, "skipped": 1},
    }
    ents = service.list_entities(q="Pixhawk", entity_type="product", limit=10, offset=0)
    assert ents == {
        "items": [{"id": "e1", "name": "Pixhawk 2.4.8", "entity_type": "product"}],
        "total": 1,
        "limit": 10,
        "offset": 0,
    }


def test_cypher_graph_value_facts_entity_focus_and_components():
    rows = [
        {
            "fid": "f-rel",
            "kind": "relation",
            "predicate": "uses",
            "assertion": "asserted",
            "data_json": '{"qualifiers": {"mode": "rtl"}}',
            "sid": "e1",
            "sname": "PX4",
            "stype": "software",
            "oid": "e2",
            "oname": "Pixhawk",
            "otype": "product",
            "ev_cnt": 2,
        },
        {
            "fid": "f-val",
            "kind": "instruction",
            "predicate": "instruction",
            "assertion": "asserted",
            "data_json": '{"value": "Calibrate compass", "qualifiers": {"modality": "must"}}',
            "sid": "e2",
            "sname": "Pixhawk",
            "stype": "product",
            "oid": None,
            "oname": None,
            "otype": None,
            "ev_cnt": 1,
        },
    ]

    def handler(query, params):
        if "RETURN e.id AS id, e.name AS name, e.entity_type AS entity_type LIMIT 1" in query:
            if params["eid"] == "missing":
                return []
            return [{"id": "e1", "name": "PX4", "entity_type": "software"}]
        if "UNWIND $eids AS eid" in query:
            return rows
        raise AssertionError(f"Unexpected query: {query}")

    service = display.ForumDisplay(_FakeNeo4jStore(handler), None)
    assert service.graph(entity_id="missing") == display.GraphData(nodes=[], edges=[], truncated=False)

    g = service.graph(entity_id="e1", hops=1)
    assert len(g.nodes) == 3
    assert len(g.edges) == 2
    fact_node = next(n for n in g.nodes if n.kind == "fact")
    assert fact_node.id == "fact:f-val"
    assert fact_node.label == "Calibrate compass"
    assert fact_node.entity_type == "instruction"
    assert not service.graph(entity_id="e1", min_component_size=5).nodes


def test_cypher_evidence_parsing_and_pagination():
    ev_rows = [
        {
            "eid": "ev-1",
            "ev_json": '{"quote": "Check GPS", "locator": {"url": "https://px4.io/1", "post_id": 11, "post_number": 2, "author": "alice", "source_role": "claim", "act": "advice", "evaluations": [{"label": "helpful"}], "accepted_answer": true}}',
            "assertion": "asserted",
            "fact_json": '{"assertion": "asserted", "qualifiers": {"fw": "1.14"}}',
            "title": "GPS issue",
            "url": "https://px4.io",
            "meta_json": '{"content_item_id": "cid-1"}',
        },
        {
            "eid": "ev-2",
            "ev_json": '{"quote": "Second reply", "locator": {"author": "bob"}}',
            "assertion": "uncertain",
            "fact_json": '{"assertion": "uncertain"}',
            "title": "GPS issue",
            "url": "https://px4.io",
            "meta_json": '{"content_item_id": "cid-1"}',
        },
    ]
    service = display.ForumDisplay(_FakeNeo4jStore(lambda q, p: ev_rows), None)
    page1 = service.evidence("f-1", limit=1, offset=0)
    assert page1["total"] == 2
    assert len(page1["items"]) == 1
    assert page1["items"][0]["id"] == "ev-1"
    assert page1["items"][0]["post_number"] == 2
    assert page1["items"][0]["accepted_answer"] is True
    assert page1["items"][0]["qualifiers"] == {"fw": "1.14"}
    page2 = service.evidence("f-1", limit=1, offset=2)
    assert page2["total"] == 2
    assert page2["items"] == []
