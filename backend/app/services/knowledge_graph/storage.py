"""Shared graph projection. Native publishers call publish inside their own transaction."""

from app.services.graph_storage import Neo4jStore

from .schema import Publication, digest, encode, normalized, source_key

LABELS = (
    "KGSource",
    "KGBuild",
    "KGEntity",
    "KGFact",
    "KGEvidence",
    "KGMention",
    "KGAlignmentRun",
    "KGCanonicalEntity",
)


def initialize(driver, database):
    with driver.session(database=database) as session:
        for label in LABELS:
            session.run(
                f"CREATE CONSTRAINT {label.lower()}_id IF NOT EXISTS "
                f"FOR (n:{label}) REQUIRE n.id IS UNIQUE"
            ).consume()
        for name, label, props in (
            ("kgsource_active", "KGSource", "n.active_build_id, n.withdrawn"),
            ("kgsource_type", "KGSource", "n.source_type"),
            ("kgentity_normalized", "KGEntity", "n.normalized_name"),
            ("kgfact_predicate", "KGFact", "n.predicate"),
            ("kgcanonical_normalized", "KGCanonicalEntity", "n.normalized_name"),
            ("kgcanonical_type", "KGCanonicalEntity", "n.entity_type"),
            ("kgalignmentrun_active", "KGAlignmentRun", "n.active"),
        ):
            session.run(
                f"CREATE INDEX {name} IF NOT EXISTS FOR (n:{label}) ON ({props})"
            ).consume()


def projection(publication):
    """Deterministic immutable rows used for writing and independent graph readback."""
    p = publication
    build_id = p.build_id
    entities, facts, mentions, evidence = {}, {}, {}, {}
    for entity in p.entities:
        entities[entity.id] = dict(
            id=entity.id,
            name=entity.name,
            normalized_name=normalized(entity.name),
            entity_type=entity.entity_type,
            scope=entity.scope,
        )
        for index, item in enumerate(entity.mentions):
            item_dump = item.model_dump()
            mid = digest([build_id, entity.id, index, item_dump])
            mentions[mid] = dict(id=mid, entity=entity.id, data_json=encode(item_dump))
    for index, fact in enumerate(p.facts):
        props = fact.model_dump(exclude={"evidence"})
        fid = fact.id
        encoded_props = encode(props)
        facts[fid] = dict(
            id=fid,
            subject=fact.subject,
            object=fact.object,
            predicate=fact.predicate,
            kind=fact.kind,
            assertion=fact.assertion,
            data_json=encoded_props,
            search_text=normalized(encoded_props),
        )
        for number, item in enumerate(fact.evidence):
            item_dump = item.model_dump()
            eid = digest([build_id, index, fid, number, item_dump])
            evidence[eid] = dict(
                id=eid,
                fact=fid,
                data_json=encode(item_dump),
                search_text=normalized(item.quote),
            )
    return dict(entities=entities, facts=facts, mentions=mentions, evidence=evidence)


def publish(tx, publication):
    # Revalidate nested model instances too: a caller may have mutated a list
    # or used model_copy, which deliberately bypasses Pydantic field validation.
    raw = publication.model_dump() if isinstance(publication, Publication) else publication
    p = Publication.model_validate(raw)
    rows = projection(p)
    tx.run(
        "MERGE (s:KGSource {id:$id}) ON CREATE SET s.withdrawn=false "
        "SET s.lock_version=coalesce(s.lock_version,0)+1, s.source_type=$type,"
        "s.external_id=$external,s.title=$title,s.url=$url,s.metadata_json=$metadata",
        id=p.source_id,
        type=p.source_type,
        external=p.external_id,
        title=p.title,
        url=p.url,
        metadata=encode(p.metadata),
    ).consume()
    tx.run(
        "MATCH (s:KGSource {id:$sid}) MERGE (b:KGBuild {id:$id}) "
        "ON CREATE SET b.source_id=$sid,b.native_build_id=$native,b.payload_hash=$hash,"
        "b.payload_json=$payload,b.schema_version=$schema,b.adapter_version=$adapter "
        "MERGE (s)-[:KG_HAS_BUILD]->(b)",
        sid=p.source_id,
        id=p.build_id,
        native=p.native_build_id,
        hash=p.payload_hash,
        payload=encode(p.model_dump()),
        schema=p.schema_version,
        adapter=p.adapter_version,
    ).consume()
    count = tx.run(
        "UNWIND $rows AS row MERGE (e:KGEntity {id:row.id}) ON CREATE SET e.name=row.name,"
        "e.normalized_name=row.normalized_name,e.entity_type=row.entity_type,e.scope=row.scope "
        "WITH e,row WHERE e.normalized_name=row.normalized_name AND "
        "e.entity_type=row.entity_type AND e.scope=row.scope "
        "MATCH (b:KGBuild {id:$bid}) MERGE (b)-[:KG_HAS_ENTITY]->(e) RETURN count(*) AS n",
        rows=list(rows["entities"].values()),
        bid=p.build_id,
    ).single()["n"]
    if count != len(rows["entities"]):
        raise ValueError("统一实体 ID 冲突，拒绝发布")
    tx.run(
        "UNWIND $rows AS row MERGE (f:KGFact {id:row.id}) ON CREATE SET f.data_json=row.data_json,"
        "f.predicate=row.predicate,f.kind=row.kind,f.assertion=row.assertion,"
        "f.search_text=row.search_text "
        "WITH f,row MATCH (b:KGBuild {id:$bid}),(s:KGEntity {id:row.subject}) "
        "MERGE (b)-[:KG_HAS_FACT]->(f) MERGE (f)-[:KG_SUBJECT]->(s) "
        "WITH f,row OPTIONAL MATCH (o:KGEntity {id:row.object}) "
        "FOREACH (_ IN CASE WHEN o IS NULL THEN [] ELSE [1] END | MERGE (f)-[:KG_OBJECT]->(o))",
        rows=list(rows["facts"].values()),
        bid=p.build_id,
    ).consume()
    tx.run(
        "UNWIND $rows AS row MATCH (b:KGBuild {id:$bid}),(e:KGEntity {id:row.entity}) "
        "MERGE (m:KGMention {id:row.id}) ON CREATE SET m.data_json=row.data_json "
        "MERGE (b)-[:KG_HAS_MENTION]->(m) MERGE (m)-[:KG_REFERS_TO]->(e)",
        rows=list(rows["mentions"].values()),
        bid=p.build_id,
    ).consume()
    tx.run(
        "UNWIND $rows AS row MATCH (b:KGBuild {id:$bid}),(f:KGFact {id:row.fact}) "
        "MERGE (e:KGEvidence {id:row.id}) ON CREATE SET e.data_json=row.data_json,"
        "e.search_text=row.search_text MERGE (b)-[:KG_HAS_EVIDENCE]->(e) "
        "MERGE (e)-[:KG_SUPPORTS]->(f)",
        rows=list(rows["evidence"].values()),
        bid=p.build_id,
    ).consume()
    tx.run(
        "MATCH (s:KGSource {id:$sid}) SET s.active_build_id=$bid,s.withdrawn=false",
        sid=p.source_id,
        bid=p.build_id,
    ).consume()
    return p.build_id


def set_visibility(tx, source_type, external_id, *, withdrawn, clear_active=False):
    tx.run(
        "MATCH (s:KGSource {id:$id}) SET s.withdrawn=$withdrawn, "
        "s.active_build_id=CASE WHEN $clear THEN null ELSE s.active_build_id END",
        id=source_key(source_type, str(external_id)),
        withdrawn=withdrawn,
        clear=clear_active,
    ).consume()


def load_active_publications(store, source_type=None) -> list[Publication]:
    """Load all active, non-withdrawn Publication snapshots from the unified store."""
    rows = store.read(
        "MATCH (s:KGSource)-[:KG_HAS_BUILD]->(b:KGBuild) "
        "WHERE s.active_build_id = b.id AND NOT coalesce(s.withdrawn, false) "
        "AND ($type IS NULL OR s.source_type = $type) "
        "RETURN b.payload_json AS payload_json ORDER BY s.id",
        type=source_type,
    )
    return [Publication.model_validate_json(row["payload_json"]) for row in rows]


def clear_alignment(tx) -> None:
    """Atomically remove the canonical alignment overlay without touching raw projections."""
    tx.run("MATCH ()-[r:KG_ALIGNED_TO]->() DELETE r").consume()
    tx.run("MATCH (c:KGCanonicalEntity) DETACH DELETE c").consume()
    tx.run("MATCH (r:KGAlignmentRun) WHERE r.active = true SET r.active = false").consume()


def publish_alignment(tx, run_record: dict, canonical_rows: list[dict], link_rows: list[dict]) -> dict:
    """Atomically replace the active KGCanonicalEntity overlay inside one Neo4j transaction.

    Raw KGSource/KGBuild/KGEntity/KGFact/KGMention/KGEvidence nodes are never mutated,
    preserving strict readback verification and per-source withdrawal/republication.
    """
    clear_alignment(tx)
    tx.run(
        "MERGE (r:KGAlignmentRun {id:$id}) "
        "SET r.active=true, r.created_at=$created_at, r.pipeline_version=$pipeline_version, "
        "r.source_builds_hash=$source_builds_hash, r.source_count=$source_count, "
        "r.entity_count=$entity_count, r.cluster_count=$cluster_count, "
        "r.aligned_entity_count=$aligned_entity_count, r.stats_json=$stats_json",
        id=run_record["id"],
        created_at=run_record["created_at"],
        pipeline_version=run_record["pipeline_version"],
        source_builds_hash=run_record["source_builds_hash"],
        source_count=run_record["source_count"],
        entity_count=run_record["entity_count"],
        cluster_count=run_record["cluster_count"],
        aligned_entity_count=run_record["aligned_entity_count"],
        stats_json=encode(run_record.get("stats") or {}),
    ).consume()

    if canonical_rows:
        tx.run(
            "UNWIND $rows AS row "
            "CREATE (c:KGCanonicalEntity {"
            "id:row.id, name:row.name, normalized_name:row.normalized_name, "
            "entity_type:row.entity_type, scope:row.scope, "
            "aliases_json:row.aliases_json, aliases_search:row.aliases_search, "
            "member_count:row.member_count, source_types_json:row.source_types_json, "
            "run_id:$run_id"
            "})",
            rows=canonical_rows,
            run_id=run_record["id"],
        ).consume()

    linked_count = 0
    if link_rows:
        linked_count = tx.run(
            "UNWIND $rows AS row "
            "MATCH (e:KGEntity {id:row.entity_id}), (c:KGCanonicalEntity {id:row.canonical_id}) "
            "MERGE (e)-[rel:KG_ALIGNED_TO]->(c) "
            "SET rel.run_id=$run_id, rel.method=row.method "
            "RETURN count(rel) AS n",
            rows=link_rows,
            run_id=run_record["id"],
        ).single()["n"]
        if linked_count != len(link_rows):
            raise ValueError(
                f"对齐写入实体缺失：期望链接 {len(link_rows)} 个实体，实际命中 {linked_count} 个"
            )

    return dict(
        run_id=run_record["id"],
        canonical_entities=len(canonical_rows),
        aligned_links=linked_count,
    )


class UnifiedGraphStore(Neo4jStore):
    def __init__(self, settings):
        super().__init__(settings, config_prefix="unified_graph_neo4j")

    def initialize(self):
        initialize(self.driver, self.database)
