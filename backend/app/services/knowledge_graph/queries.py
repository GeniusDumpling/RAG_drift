"""Query only active source revisions, preserving independent assertions and provenance."""

import json

from .schema import Publication, normalized
from .storage import projection


def sources(store, source_type=None):
    return store.read(
        "MATCH (s:KGSource) WHERE $type IS NULL OR s.source_type=$type "
        "OPTIONAL MATCH (b:KGBuild {id:s.active_build_id}) "
        "RETURN s.id AS id,s.source_type AS source_type,s.external_id AS external_id,"
        "s.title AS title,s.url AS url,s.withdrawn AS withdrawn,"
        "s.active_build_id AS active_build_id,b.native_build_id AS native_build_id "
        "ORDER BY s.id",
        type=source_type,
    )


def verify(store, source_id, expected_publication=None):
    rows = store.read(
        "MATCH(s:KGSource {id:$sid}) OPTIONAL MATCH(b:KGBuild {id:s.active_build_id}) "
        "RETURN s,b",
        sid=source_id,
    )
    if not rows or rows[0]["s"].get("withdrawn") or not rows[0].get("b"):
        return dict(verified=False, source_id=source_id, checks={"active": False})
    source, build = rows[0]["s"], rows[0]["b"]
    publication = Publication.model_validate_json(build["payload_json"])
    expected = projection(publication)
    bid = build["id"]
    checks = dict(
        binding=(
            publication.build_id == bid
            and publication.payload_hash == build["payload_hash"]
            and publication.source_id == source_id == build["source_id"]
            and publication.native_build_id == build["native_build_id"]
            and publication.schema_version == build["schema_version"]
            and publication.adapter_version == build["adapter_version"]
            and source["source_type"] == publication.source_type
            and source["external_id"] == publication.external_id
            and source["title"] == publication.title
            and source["url"] == publication.url
            and json.loads(source["metadata_json"]) == publication.metadata
        )
    )
    if expected_publication is not None:
        checks["native_publication"] = expected_publication.payload_hash == publication.payload_hash
    linked = store.read(
        "MATCH(:KGSource {id:$sid})-[:KG_HAS_BUILD]->(b:KGBuild {id:$bid}) RETURN b.id AS id",
        sid=source_id,
        bid=bid,
    )
    checks["source_build_link"] = len(linked) == 1
    entities = store.read(
        "MATCH(:KGBuild {id:$bid})-[:KG_HAS_ENTITY]->(e:KGEntity) RETURN e",
        bid=bid,
    )
    actual_entities = {r["e"]["id"]: dict(r["e"]) for r in entities}
    expected_entities = {
        k: {p: v for p, v in value.items() if p != "name"}
        for k, value in expected["entities"].items()
    }
    checks["entity_names"] = all(
        normalized(v["name"]) == v["normalized_name"] for v in actual_entities.values()
    )
    checks["entities"] = {
        k: {p: v for p, v in value.items() if p != "name"} for k, value in actual_entities.items()
    } == expected_entities
    facts = store.read(
        "MATCH(:KGBuild {id:$bid})-[:KG_HAS_FACT]->(f:KGFact) "
        "OPTIONAL MATCH(f)-[:KG_SUBJECT]->(s:KGEntity) "
        "OPTIONAL MATCH(f)-[:KG_OBJECT]->(o:KGEntity) "
        "RETURN f,collect(DISTINCT s.id) AS subjects,collect(DISTINCT o.id) AS objects",
        bid=bid,
    )
    actual_facts = {}
    for row in facts:
        fact = dict(row["f"])
        fact["subject"] = row["subjects"][0] if len(row["subjects"]) == 1 else row["subjects"]
        fact["object"] = (
            row["objects"][0]
            if len(row["objects"]) == 1
            else (None if not row["objects"] else row["objects"])
        )
        actual_facts[fact["id"]] = fact
    checks["facts_and_endpoints"] = actual_facts == expected["facts"]
    mentions = store.read(
        "MATCH(:KGBuild {id:$bid})-[:KG_HAS_MENTION]->(m:KGMention) "
        "OPTIONAL MATCH(m)-[:KG_REFERS_TO]->(e:KGEntity) "
        "RETURN m,collect(DISTINCT e.id) AS targets",
        bid=bid,
    )
    actual_mentions = {
        r["m"]["id"]: {
            **dict(r["m"]),
            "entity": r["targets"][0] if len(r["targets"]) == 1 else r["targets"],
        }
        for r in mentions
    }
    checks["mentions"] = actual_mentions == expected["mentions"]
    evidence = store.read(
        "MATCH(:KGBuild {id:$bid})-[:KG_HAS_EVIDENCE]->(e:KGEvidence) "
        "OPTIONAL MATCH(e)-[:KG_SUPPORTS]->(f:KGFact) "
        "RETURN e,collect(DISTINCT f.id) AS targets",
        bid=bid,
    )
    actual_evidence = {
        r["e"]["id"]: {
            **dict(r["e"]),
            "fact": r["targets"][0] if len(r["targets"]) == 1 else r["targets"],
        }
        for r in evidence
    }
    checks["evidence"] = actual_evidence == expected["evidence"]
    unchanged = store.read("MATCH(s:KGSource {id:$id}) RETURN s", id=source_id)
    checks["unchanged"] = bool(
        unchanged
        and not unchanged[0]["s"].get("withdrawn")
        and unchanged[0]["s"].get("active_build_id") == bid
    )
    return dict(
        verified=all(checks.values()),
        source_id=source_id,
        build_id=bid,
        checks=checks,
        counts={k: len(v) for k, v in expected.items()},
    )


ACTIVE = (
    "MATCH (src:KGSource)-[:KG_HAS_BUILD]->(b:KGBuild)"
    "-[:KG_HAS_EVIDENCE]->(ev:KGEvidence)-[:KG_SUPPORTS]->(f:KGFact) "
    "WHERE src.active_build_id=b.id AND NOT src.withdrawn "
    "AND ($type IS NULL OR src.source_type=$type) "
    "AND ($sid IS NULL OR src.id=$sid) "
)


def alignment_status(store):
    rows = store.read(
        "MATCH (r:KGAlignmentRun) WHERE r.active = true "
        "RETURN r ORDER BY r.created_at DESC LIMIT 1"
    )
    if not rows:
        return dict(active=False)
    rec = dict(rows[0]["r"])
    stats_raw = rec.pop("stats_json", None)
    rec["stats"] = json.loads(stats_raw) if stats_raw else {}
    rec["active"] = True
    return rec


def canonical_entities(store, q="", *, entity_type=None, limit=50, offset=0):
    if not 1 <= limit <= 200 or offset < 0:
        raise ValueError("limit 须为 1 到 200，offset 不能为负")
    rows = store.read(
        "MATCH (c:KGCanonicalEntity) "
        "WHERE ($etype IS NULL OR c.entity_type = $etype) "
        "AND ($q = '' OR c.normalized_name CONTAINS $q OR coalesce(c.aliases_search, '') CONTAINS $q) "
        "OPTIONAL MATCH (e:KGEntity)-[:KG_ALIGNED_TO]->(c) "
        "WITH c, collect(DISTINCT e.id) AS member_ids "
        "ORDER BY c.member_count DESC, c.name ASC "
        "SKIP $offset LIMIT $limit "
        "RETURN c, member_ids",
        q=normalized(q),
        etype=entity_type,
        limit=limit,
        offset=offset,
    )
    items = []
    for row in rows:
        c = dict(row["c"])
        items.append(
            dict(
                id=c["id"],
                name=c["name"],
                normalized_name=c["normalized_name"],
                entity_type=c["entity_type"],
                scope=c["scope"],
                aliases=json.loads(c.get("aliases_json") or "[]"),
                source_types=json.loads(c.get("source_types_json") or "[]"),
                member_count=int(c.get("member_count") or len(row["member_ids"])),
                member_ids=sorted(row["member_ids"]),
                run_id=c.get("run_id"),
            )
        )
    return dict(items=items, limit=limit, offset=offset)


def _format_entity(raw, canonical):
    if raw is None:
        return None
    data = dict(raw)
    if canonical is not None:
        c = dict(canonical)
        data["canonical_id"] = c["id"]
        data["canonical_name"] = c["name"]
        data["canonical_type"] = c["entity_type"]
        data["canonical_scope"] = c["scope"]
        data["aliases"] = json.loads(c.get("aliases_json") or "[]")
    return data


def retrieve(
    store,
    query="",
    *,
    source_type=None,
    source_id=None,
    entity_id=None,
    predicate=None,
    limit=20,
    offset=0,
    validate_forum=True,
    verify_readback=False,
    use_alignment=True,
):
    if not 1 <= limit <= 100 or offset < 0:
        raise ValueError("limit 须为 1 到 100，offset 不能为负")
    selected = None
    if verify_readback:
        selected = [
            s
            for s in sources(store, source_type)
            if s["active_build_id"]
            and not s["withdrawn"]
            and (source_id is None or source_id == s["id"])
        ]
    params = dict(
        type=source_type,
        sid=source_id,
        q=normalized(query),
        eid=entity_id,
        predicate=predicate,
        limit=limit,
        offset=offset,
        use_alignment=bool(use_alignment),
    )
    rows = store.read(
        ACTIVE + "MATCH(f)-[:KG_SUBJECT]->(s:KGEntity) "
        "OPTIONAL MATCH(f)-[:KG_OBJECT]->(o:KGEntity) "
        "OPTIONAL MATCH(s)-[:KG_ALIGNED_TO]->(cs:KGCanonicalEntity) "
        "OPTIONAL MATCH(o)-[:KG_ALIGNED_TO]->(co:KGCanonicalEntity) "
        "WITH src,b,ev,f,s,o,cs,co WHERE ($eid IS NULL OR s.id=$eid OR o.id=$eid "
        "OR ($use_alignment AND ("
        "(cs IS NOT NULL AND cs.id=$eid) OR (co IS NOT NULL AND co.id=$eid) "
        "OR EXISTS { MATCH (req:KGEntity {id:$eid})-[:KG_ALIGNED_TO]->(rc:KGCanonicalEntity) "
        "WHERE (cs IS NOT NULL AND rc.id=cs.id) OR (co IS NOT NULL AND rc.id=co.id) }"
        "))) "
        "AND ($predicate IS NULL OR f.predicate=$predicate) AND ($q='' OR "
        "s.normalized_name CONTAINS $q OR o.normalized_name CONTAINS $q "
        "OR ($use_alignment AND ("
        "(cs IS NOT NULL AND (cs.normalized_name CONTAINS $q OR coalesce(cs.aliases_search,'') CONTAINS $q)) "
        "OR (co IS NOT NULL AND (co.normalized_name CONTAINS $q OR coalesce(co.aliases_search,'') CONTAINS $q))"
        ")) "
        "OR f.search_text CONTAINS $q OR ev.search_text CONTAINS $q OR EXISTS {"
        "MATCH(b)-[:KG_HAS_MENTION]->(m:KGMention)-[:KG_REFERS_TO]->(s) "
        "WHERE toLower(m.data_json) CONTAINS $q}) "
        "WITH DISTINCT f,s,o,cs,co ORDER BY f.id SKIP $offset LIMIT $limit "
        "MATCH(src:KGSource)-[:KG_HAS_BUILD]->(b:KGBuild)-[:KG_HAS_EVIDENCE]->(ev:KGEvidence)"
        "-[:KG_SUPPORTS]->(f) WHERE src.active_build_id=b.id AND NOT src.withdrawn "
        "AND ($type IS NULL OR src.source_type=$type) AND ($sid IS NULL OR src.id=$sid) "
        "RETURN f,s,o,cs,co,src,b.native_build_id AS native_build_id,collect(ev) AS evidence "
        "ORDER BY f.id,src.id",
        **params,
    )
    checked = None
    if verify_readback:
        candidate_ids = {row["src"]["id"] for row in rows}
        checked = (
            selected
            if source_id or not normalized(query)
            else [s for s in selected if s["id"] in candidate_ids]
        )
        if not candidate_ids <= {s["id"] for s in checked}:
            raise ValueError("查询期间来源集合已变化")
        if any(not verify(store, s["id"])["verified"] for s in checked):
            raise ValueError("统一图谱回读校验失败，拒绝返回失配证据")
        forum_sources = [s for s in checked if s["source_type"] == "forum"]
        if validate_forum and forum_sources:
            from sqlalchemy.orm import Session

            from app.services.forum_graph.queries import verify as verify_forum
            from app.services.graph_storage import get_shared_sync_engine

            engine = get_shared_sync_engine(store.settings.sync_database_url)
            with Session(engine) as source:
                for row in forum_sources:
                    if not verify_forum(store, source, row["id"])["verified"]:
                        raise ValueError("论坛来源已变化或证据损坏")
    items = {}
    for row in rows:
        f = row["f"]
        cs = row.get("cs") if use_alignment else None
        co = row.get("co") if use_alignment else None
        item = items.setdefault(
            f["id"],
            dict(
                id=f["id"],
                **json.loads(f["data_json"]),
                subject_entity=_format_entity(row["s"], cs),
                object_entity=_format_entity(row["o"], co) if row["o"] else None,
                sources=[],
            ),
        )
        src = row["src"]
        item["sources"].append(
            dict(
                id=src["id"],
                source_type=src["source_type"],
                external_id=src["external_id"],
                title=src["title"],
                url=src["url"],
                native_build_id=row["native_build_id"],
                metadata=json.loads(src["metadata_json"]),
                evidence=[dict(id=e["id"], **json.loads(e["data_json"])) for e in row["evidence"]],
            )
        )
    if verify_readback and checked is not None:
        # Detect a concurrent withdraw/republication of every checked source.
        current = {s["id"]: s for s in sources(store, source_type)}
        if any(
            s["id"] not in current
            or current[s["id"]]["withdrawn"]
            or current[s["id"]]["active_build_id"] != s["active_build_id"]
            for s in checked
        ):
            raise ValueError("查询期间有效构建已变化")
    return dict(items=list(items.values()), limit=limit, offset=offset)
