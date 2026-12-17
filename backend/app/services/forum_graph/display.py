"""Forum canvas adapter over verified shared facts, retaining per-floor evidence."""

import json
from collections import Counter, defaultdict

from app.schemas.video_graph import GraphData, GraphEdge, GraphNode
from app.services.graph_display import connected_display_graph
from app.services.graph_storage import Neo4jStore
from app.services.knowledge_graph.schema import Publication, digest, normalized

from .queries import verify

_ACTIVE_FORUM_BUILD = (
    "MATCH (src:KGSource {source_type:'forum'})-[:KG_HAS_BUILD]->(b:KGBuild) "
    "WHERE src.active_build_id = b.id AND NOT coalesce(src.withdrawn, false) "
    "MATCH (t:FGTopic {id: src.id}) "
    "WHERE t.active_build_id = b.native_build_id "
    "AND NOT coalesce(t.withdrawn, false) AND NOT coalesce(t.stale, false) "
)

_FACT_RETURN = (
    "RETURN f.id AS fid, f.kind AS kind, f.predicate AS predicate, f.assertion AS assertion, "
    "f.data_json AS data_json, s.id AS sid, s.name AS sname, s.entity_type AS stype, "
    "o.id AS oid, o.name AS oname, o.entity_type AS otype, count(DISTINCT ev) AS ev_cnt "
)


def _budget_graph(
    nodes: dict[str, GraphNode],
    edges: list[GraphEdge],
    *,
    max_nodes: int | None,
    max_edges: int | None,
    truncated: bool = False,
) -> GraphData:
    total_nodes, total_edges = len(nodes), len(edges)
    if max_nodes is not None or max_edges is not None:
        selected: dict[str, GraphNode] = {}
        bounded: list[GraphEdge] = []
        for edge in edges:
            ids = {edge.source, edge.target}
            next_nodes = len(selected.keys() | ids)
            if (max_nodes is None or next_nodes <= max_nodes) and (
                max_edges is None or len(bounded) < max_edges
            ):
                selected.update({k: nodes[k] for k in ids if k in nodes})
                bounded.append(edge)
        for key in sorted(nodes):
            if max_nodes is not None and len(selected) >= max_nodes:
                break
            selected.setdefault(key, nodes[key])
        nodes, edges = selected, bounded
    return GraphData(
        nodes=list(nodes.values()),
        edges=edges,
        truncated=truncated or len(nodes) < total_nodes or len(edges) < total_edges,
    )


def _build_graph_from_rows(
    rows: list[dict], extra_nodes: dict[str, GraphNode] | None = None
) -> tuple[dict[str, GraphNode], list[GraphEdge]]:
    nodes: dict[str, GraphNode] = dict(extra_nodes or {})
    edges: list[GraphEdge] = []
    seen_edges: set[str] = set()
    for row in rows:
        fid = row["fid"]
        if fid in seen_edges:
            continue
        seen_edges.add(fid)
        props = json.loads(row.get("data_json") or "{}")
        sid = row["sid"]
        nodes.setdefault(
            sid,
            GraphNode(id=sid, label=row["sname"], kind="entity", entity_type=row["stype"]),
        )
        oid = row.get("oid")
        if oid is None:
            target = "fact:" + fid
            nodes.setdefault(
                target,
                GraphNode(
                    id=target,
                    label=props.get("value") or "",
                    kind="fact",
                    entity_type=row["kind"],
                ),
            )
        else:
            target = oid
            nodes.setdefault(
                oid,
                GraphNode(id=oid, label=row["oname"], kind="entity", entity_type=row["otype"]),
            )
        ev_cnt = int(row.get("ev_cnt") or 0)
        assertion = row["assertion"]
        edges.append(
            GraphEdge(
                id=fid,
                source=sid,
                target=target,
                predicate=row["predicate"],
                kind="relation",
                evidence_count=ev_cnt,
                assertions={assertion: ev_cnt},
                qualifiers={k: str(v) for k, v in (props.get("qualifiers") or {}).items()},
            )
        )
    return nodes, edges


class ForumDisplay:
    def __init__(self, store, session):
        self.store, self.session = store, session
        self._cypher = isinstance(store, Neo4jStore)
        if self._cypher:
            return
        self.known = store.known()
        self.entities, self.facts = {}, {}
        self.active_topics = self.unavailable_topics = 0
        rows = store.read(
            "MATCH(s:KGSource {source_type:'forum'}),(b:KGBuild {id:s.active_build_id}) "
            "WHERE NOT s.withdrawn RETURN s.id AS sid,b.payload_json AS payload"
        )
        for row in rows:
            try:
                p = Publication.model_validate_json(row["payload"])
                check = verify(store, session, row["sid"])
                if not check["verified"] or check.get("build_id") != p.native_build_id:
                    raise ValueError("source changed")
            except ValueError:
                self.unavailable_topics += 1
                continue
            self.active_topics += 1
            for entity in p.entities:
                self.entities[entity.id] = entity
            for fact in p.facts:
                item = self.facts.setdefault(fact.id, dict(fact=fact, evidence=[]))
                for index, proof in enumerate(fact.evidence):
                    loc = proof.locator
                    item["evidence"].append(
                        dict(
                            id=digest([p.build_id, fact.id, index]),
                            fact_id=fact.id,
                            content_item_id=p.metadata["content_item_id"],
                            title=p.title,
                            quote=proof.quote,
                            post_url=loc.get("url", p.url),
                            post_id=loc.get("post_id", 0),
                            post_number=loc.get("post_number", 1),
                            author=loc.get("author", ""),
                            role=loc.get("source_role", "claim"),
                            act=loc.get("act"),
                            assertion=fact.assertion,
                            qualifiers=fact.qualifiers,
                            evaluations=loc.get("evaluations", []),
                            accepted_answer=loc.get("accepted_answer", False),
                        )
                    )

    def overview(self):
        if self._cypher:
            return self._overview_cypher()
        return dict(
            topics=len(self.known),
            active_topics=self.active_topics,
            unavailable_topics=self.unavailable_topics,
            entities=len(self.entities),
            facts=len(self.facts),
            evidence=sum(len(f["evidence"]) for f in self.facts.values()),
            builds=dict(Counter(r["status"] for r in self.known)),
        )

    def _overview_cypher(self):
        build_rows = self.store.read(
            "MATCH (t:FGTopic) OPTIONAL MATCH (b:FGBuild {id: t.desired_build_id}) "
            "RETURN b.status AS status, count(t) AS cnt"
        )
        builds = {r["status"]: r["cnt"] for r in build_rows if r.get("status") is not None}
        topics = sum(r["cnt"] for r in build_rows)
        stats_rows = self.store.read(
            "MATCH (src:KGSource {source_type:'forum'})-[:KG_HAS_BUILD]->(b:KGBuild) "
            "WHERE src.active_build_id = b.id AND NOT coalesce(src.withdrawn, false) "
            "OPTIONAL MATCH (t:FGTopic {id: src.id}) "
            "WITH b, ("
            "  t IS NOT NULL"
            "  AND t.active_build_id = b.native_build_id"
            "  AND NOT coalesce(t.withdrawn, false)"
            "  AND NOT coalesce(t.stale, false)"
            ") AS valid "
            "WITH"
            "  sum(CASE WHEN valid THEN 1 ELSE 0 END) AS active_topics,"
            "  sum(CASE WHEN NOT valid THEN 1 ELSE 0 END) AS unavailable_topics,"
            "  [row IN collect({b: b, valid: valid}) WHERE row.valid | row.b] AS builds "
            "CALL (builds) {"
            "  UNWIND builds AS b"
            "  MATCH (b)-[:KG_HAS_ENTITY]->(e:KGEntity)"
            "  RETURN count(DISTINCT e) AS entities"
            "} "
            "CALL (builds) {"
            "  UNWIND builds AS b"
            "  MATCH (b)-[:KG_HAS_FACT]->(f:KGFact)"
            "  RETURN count(DISTINCT f) AS facts"
            "} "
            "CALL (builds) {"
            "  UNWIND builds AS b"
            "  MATCH (b)-[:KG_HAS_EVIDENCE]->(ev:KGEvidence)"
            "  RETURN count(DISTINCT ev) AS evidence"
            "} "
            "RETURN active_topics, unavailable_topics, entities, facts, evidence"
        )
        stats = stats_rows[0] if stats_rows else {}
        return dict(
            topics=topics,
            active_topics=int(stats.get("active_topics") or 0),
            unavailable_topics=int(stats.get("unavailable_topics") or 0),
            entities=int(stats.get("entities") or 0),
            facts=int(stats.get("facts") or 0),
            evidence=int(stats.get("evidence") or 0),
            builds=builds,
        )

    def list_entities(self, q="", entity_type=None, limit=50, offset=0):
        if self._cypher:
            return self._list_entities_cypher(q=q, entity_type=entity_type, limit=limit, offset=offset)
        selected = sorted(
            (
                e
                for e in self.entities.values()
                if (not q or normalized(q) in normalized(e.name))
                and (not entity_type or e.entity_type == entity_type)
            ),
            key=lambda e: (normalized(e.name), e.id),
        )
        return dict(
            items=[
                dict(id=e.id, name=e.name, entity_type=e.entity_type)
                for e in selected[offset : offset + limit]
            ],
            total=len(selected),
            limit=limit,
            offset=offset,
        )

    def _list_entities_cypher(self, *, q="", entity_type=None, limit=50, offset=0):
        params = dict(q=normalized(q), etype=entity_type)
        base = (
            _ACTIVE_FORUM_BUILD
            + "MATCH (b)-[:KG_HAS_ENTITY]->(e:KGEntity) "
            + "WHERE ($q = '' OR e.normalized_name CONTAINS $q) "
            + "AND ($etype IS NULL OR e.entity_type = $etype) "
        )
        total = int(self.store.read(base + "RETURN count(DISTINCT e) AS total", **params)[0]["total"])
        rows = self.store.read(
            base
            + "RETURN DISTINCT e.id AS id, e.name AS name, e.entity_type AS entity_type, "
            + "e.normalized_name AS norm ORDER BY norm, id SKIP $offset LIMIT $limit",
            **params,
            offset=offset,
            limit=limit,
        )
        return dict(
            items=[
                dict(id=r["id"], name=r["name"], entity_type=r["entity_type"])
                for r in rows
            ],
            total=total,
            limit=limit,
            offset=offset,
        )

    def _fetch_edges_for_entities(
        self, eids: list[str], *, limit: int | None = None, hub_ids: list[str] | None = None
    ) -> list[dict]:
        if not eids:
            return []
        order = (
            "ORDER BY CASE WHEN sid IN $hubs AND oid IS NOT NULL AND oid IN $hubs THEN 1 ELSE 0 END DESC, "
            "ev_cnt DESC, fid ASC "
            if hub_ids is not None
            else "ORDER BY ev_cnt DESC, fid ASC "
        )
        query = (
            "UNWIND $eids AS eid "
            "MATCH (e:KGEntity {id: eid})<-[:KG_SUBJECT|KG_OBJECT]-(f:KGFact) "
            "MATCH (f)<-[:KG_SUPPORTS]-(ev:KGEvidence)<-[:KG_HAS_EVIDENCE]-(b:KGBuild)"
            "<-[:KG_HAS_BUILD]-(src:KGSource {source_type:'forum'}) "
            "WHERE src.active_build_id = b.id AND NOT coalesce(src.withdrawn, false) "
            "MATCH (t:FGTopic {id: src.id}) "
            "WHERE t.active_build_id = b.native_build_id "
            "AND NOT coalesce(t.withdrawn, false) AND NOT coalesce(t.stale, false) "
            "MATCH (f)-[:KG_SUBJECT]->(s:KGEntity) "
            "OPTIONAL MATCH (f)-[:KG_OBJECT]->(o:KGEntity) "
            + _FACT_RETURN
            + order
            + ("LIMIT $limit" if limit is not None else "")
        )
        params: dict = {"eids": eids}
        if hub_ids is not None:
            params["hubs"] = hub_ids
        if limit is not None:
            params["limit"] = limit
        return self.store.read(query, **params)

    def _expand_hops(
        self, seed_eids: list[str], *, hops: int, full: bool, per_hop_limit: int
    ) -> tuple[list[dict], bool]:
        collected: dict[str, dict] = {}
        frontier = list(dict.fromkeys(seed_eids))
        visited = set(frontier)
        truncated = False
        for _ in range(hops):
            if not frontier:
                break
            rows = self._fetch_edges_for_entities(
                frontier, limit=None if full else per_hop_limit
            )
            if not full and len(rows) >= per_hop_limit:
                truncated = True
            next_frontier: list[str] = []
            for row in rows:
                collected.setdefault(row["fid"], row)
                for nid in (row["sid"], row.get("oid")):
                    if nid and nid not in visited:
                        visited.add(nid)
                        next_frontier.append(nid)
            frontier = next_frontier if full else next_frontier[:200]
        return list(collected.values()), truncated

    def graph(
        self,
        *,
        q="",
        entity_id=None,
        entity_type=None,
        hops=1,
        max_nodes=300,
        max_edges=500,
        full=False,
        min_component_size=0,
    ):
        if self._cypher:
            return self._graph_cypher(
                q=q,
                entity_id=entity_id,
                entity_type=entity_type,
                hops=hops,
                max_nodes=max_nodes,
                max_edges=max_edges,
                full=full,
                min_component_size=min_component_size,
            )
        nodes = {
            e.id: GraphNode(id=e.id, label=e.name, kind="entity", entity_type=e.entity_type)
            for e in self.entities.values()
        }
        edges = []
        for fid, item in sorted(self.facts.items()):
            fact = item["fact"]
            target = fact.object
            if target is None:
                target = "fact:" + fid
                nodes[target] = GraphNode(
                    id=target, label=fact.value or "", kind="fact", entity_type=fact.kind
                )
            edges.append(
                GraphEdge(
                    id=fid,
                    source=fact.subject,
                    target=target,
                    predicate=fact.predicate,
                    kind="relation",
                    evidence_count=len(item["evidence"]),
                    assertions={fact.assertion: len(item["evidence"])},
                    qualifiers={k: str(v) for k, v in fact.qualifiers.items()},
                )
            )
        if q or entity_type:
            selected = {
                n.id
                for n in nodes.values()
                if (not q or normalized(q) in normalized(n.label))
                and (not entity_type or n.entity_type == entity_type)
            }
            edges = [e for e in edges if e.source in selected or e.target in selected]
            retained = selected | {n for e in edges for n in (e.source, e.target)}
            nodes = {k: v for k, v in nodes.items() if k in retained}
        if entity_id:
            selected, frontier = {entity_id}, {entity_id}
            for _ in range(hops):
                frontier = {
                    n
                    for e in edges
                    if e.source in frontier or e.target in frontier
                    for n in (e.source, e.target)
                } - selected
                selected |= frontier
            nodes = {k: v for k, v in nodes.items() if k in selected}
            edges = [e for e in edges if e.source in nodes and e.target in nodes]
        if min_component_size:
            neighbors = defaultdict(set)
            for e in edges:
                neighbors[e.source].add(e.target)
                neighbors[e.target].add(e.source)
            remaining, retained = set(nodes), set()
            while remaining:
                component, frontier = set(), {remaining.pop()}
                while frontier:
                    component |= frontier
                    frontier = {n for k in frontier for n in neighbors[k]} - component
                remaining -= component
                if len(component) >= min_component_size:
                    retained |= component
            nodes = {k: v for k, v in nodes.items() if k in retained}
            edges = [e for e in edges if e.source in nodes and e.target in nodes]
        total_nodes, total_edges = len(nodes), len(edges)
        if not full:
            selected, bounded = {}, []
            for edge in edges:
                ids = {edge.source, edge.target}
                if len(selected.keys() | ids) <= max_nodes and len(bounded) < max_edges:
                    selected.update({k: nodes[k] for k in ids})
                    bounded.append(edge)
            for key in sorted(nodes):
                if len(selected) >= max_nodes:
                    break
                selected.setdefault(key, nodes[key])
            nodes, edges = selected, bounded
        return GraphData(
            nodes=list(nodes.values()),
            edges=edges,
            truncated=len(nodes) < total_nodes or len(edges) < total_edges,
        )

    def _graph_cypher(
        self,
        *,
        q="",
        entity_id=None,
        entity_type=None,
        hops=1,
        max_nodes=300,
        max_edges=500,
        full=False,
        min_component_size=0,
    ):
        per_hop_limit = max(max_edges * 4, 2000)
        extra_nodes: dict[str, GraphNode] = {}
        fact_rows: list[dict] = []
        truncated = False
        unfiltered = not entity_id and not q.strip() and not entity_type

        if entity_id:
            ent_rows = self.store.read(
                "MATCH (e:KGEntity {id: $eid})<-[:KG_HAS_ENTITY]-(b:KGBuild)"
                "<-[:KG_HAS_BUILD]-(src:KGSource {source_type:'forum'}) "
                "WHERE src.active_build_id = b.id AND NOT coalesce(src.withdrawn, false) "
                "MATCH (t:FGTopic {id: src.id}) "
                "WHERE t.active_build_id = b.native_build_id "
                "AND NOT coalesce(t.withdrawn, false) AND NOT coalesce(t.stale, false) "
                "RETURN e.id AS id, e.name AS name, e.entity_type AS entity_type LIMIT 1",
                eid=entity_id,
            )
            if not ent_rows:
                return GraphData(nodes=[], edges=[], truncated=False)
            ent = ent_rows[0]
            extra_nodes[ent["id"]] = GraphNode(
                id=ent["id"], label=ent["name"], kind="entity", entity_type=ent["entity_type"]
            )
            fact_rows, truncated = self._expand_hops(
                [entity_id], hops=hops, full=full, per_hop_limit=per_hop_limit
            )
        elif not unfiltered:
            q_norm = normalized(q)
            match_limit = None if full else 200
            ent_query = (
                _ACTIVE_FORUM_BUILD
                + "MATCH (b)-[:KG_HAS_ENTITY]->(e:KGEntity) "
                + "WHERE ($q = '' OR e.normalized_name CONTAINS $q) "
                + "AND ($etype IS NULL OR e.entity_type = $etype) "
                + "RETURN DISTINCT e.id AS id, e.name AS name, e.entity_type AS entity_type, "
                + "e.normalized_name AS norm ORDER BY norm, id "
                + ("LIMIT $limit" if match_limit is not None else "")
            )
            ent_params: dict = {"q": q_norm, "etype": entity_type}
            if match_limit is not None:
                ent_params["limit"] = match_limit
            matched_ents = self.store.read(ent_query, **ent_params)
            for ent in matched_ents:
                extra_nodes[ent["id"]] = GraphNode(
                    id=ent["id"], label=ent["name"], kind="entity", entity_type=ent["entity_type"]
                )

            val_query = (
                _ACTIVE_FORUM_BUILD
                + "MATCH (b)-[:KG_HAS_EVIDENCE]->(ev:KGEvidence)-[:KG_SUPPORTS]->(f:KGFact) "
                + "WHERE NOT EXISTS { (f)-[:KG_OBJECT]->(:KGEntity) } "
                + "AND ($q = '' OR f.search_text CONTAINS $q) "
                + "AND ($etype IS NULL OR f.kind = $etype) "
                + "MATCH (f)-[:KG_SUBJECT]->(s:KGEntity) "
                + "WITH f, s, null AS o, ev "
                + _FACT_RETURN
                + "ORDER BY ev_cnt DESC, fid ASC "
                + ("LIMIT $limit" if match_limit is not None else "")
            )
            val_rows = self.store.read(val_query, **ent_params)
            if not full and (
                len(matched_ents) >= (match_limit or 0) or len(val_rows) >= (match_limit or 0)
            ):
                truncated = True
            seed_eids = list(extra_nodes.keys())
            for r in val_rows:
                if r["sid"] not in extra_nodes:
                    seed_eids.append(r["sid"])
            expanded_rows, hop_truncated = self._expand_hops(
                seed_eids, hops=hops, full=full, per_hop_limit=per_hop_limit
            )
            truncated = truncated or hop_truncated
            seen_fids = {r["fid"] for r in val_rows}
            fact_rows = list(val_rows) + [r for r in expanded_rows if r["fid"] not in seen_fids]
        elif full:
            fact_rows = self.store.read(
                _ACTIVE_FORUM_BUILD
                + "MATCH (b)-[:KG_HAS_EVIDENCE]->(ev:KGEvidence)-[:KG_SUPPORTS]->(f:KGFact) "
                + "MATCH (f)-[:KG_SUBJECT]->(s:KGEntity) "
                + "OPTIONAL MATCH (f)-[:KG_OBJECT]->(o:KGEntity) "
                + _FACT_RETURN
                + "ORDER BY ev_cnt DESC, fid ASC"
            )
        else:
            hub_rows = self.store.read(
                _ACTIVE_FORUM_BUILD
                + "MATCH (b)-[:KG_HAS_FACT]->(f:KGFact)-[:KG_SUBJECT|KG_OBJECT]->(e:KGEntity) "
                + "WITH e, count(DISTINCT f) AS deg ORDER BY deg DESC, e.id ASC LIMIT 30 "
                + "RETURN e.id AS id"
            )
            hub_ids = [r["id"] for r in hub_rows]
            fact_rows = self._fetch_edges_for_entities(
                hub_ids, limit=per_hop_limit, hub_ids=hub_ids
            )
            if len(fact_rows) >= per_hop_limit:
                truncated = True

        nodes, edges = _build_graph_from_rows(fact_rows, extra_nodes=extra_nodes)
        graph = GraphData(nodes=list(nodes.values()), edges=edges, truncated=truncated)
        budget_nodes = None if full else max_nodes
        budget_edges = None if full else max_edges
        if min_component_size > 0:
            return connected_display_graph(
                graph,
                min_component_size=min_component_size,
                max_nodes=budget_nodes,
                max_edges=budget_edges,
            )
        if not full and unfiltered:
            return connected_display_graph(
                graph, min_component_size=1, max_nodes=budget_nodes, max_edges=budget_edges
            )
        return _budget_graph(
            nodes, edges, max_nodes=budget_nodes, max_edges=budget_edges, truncated=truncated
        )

    def evidence(self, fact_id, *, limit=20, offset=0):
        if self._cypher:
            return self._evidence_cypher(fact_id, limit=limit, offset=offset)
        rows = self.facts.get(fact_id, {}).get("evidence", [])
        return dict(
            items=rows[offset : offset + limit], total=len(rows), limit=limit, offset=offset
        )

    def _evidence_cypher(self, fact_id: str, *, limit: int = 20, offset: int = 0):
        rows = self.store.read(
            "MATCH (f:KGFact {id: $fid})<-[:KG_SUPPORTS]-(ev:KGEvidence)"
            "<-[:KG_HAS_EVIDENCE]-(b:KGBuild)<-[:KG_HAS_BUILD]-(src:KGSource {source_type:'forum'}) "
            "WHERE src.active_build_id = b.id AND NOT coalesce(src.withdrawn, false) "
            "MATCH (t:FGTopic {id: src.id}) "
            "WHERE t.active_build_id = b.native_build_id "
            "AND NOT coalesce(t.withdrawn, false) AND NOT coalesce(t.stale, false) "
            "RETURN ev.id AS eid, ev.data_json AS ev_json, f.assertion AS assertion, "
            "f.data_json AS fact_json, src.title AS title, src.url AS url, "
            "src.metadata_json AS meta_json "
            "ORDER BY eid",
            fid=fact_id,
        )
        items = []
        for row in rows[offset : offset + limit]:
            ev = json.loads(row.get("ev_json") or "{}")
            fact_props = json.loads(row.get("fact_json") or "{}")
            meta = json.loads(row.get("meta_json") or "{}")
            loc = ev.get("locator") or {}
            items.append(
                dict(
                    id=row["eid"],
                    fact_id=fact_id,
                    content_item_id=meta.get("content_item_id", ""),
                    title=row.get("title") or "",
                    quote=ev.get("quote") or "",
                    post_url=loc.get("url") or row.get("url") or "",
                    post_id=loc.get("post_id", 0),
                    post_number=loc.get("post_number", 1),
                    author=loc.get("author", ""),
                    role=loc.get("source_role", "claim"),
                    act=loc.get("act"),
                    assertion=row.get("assertion") or fact_props.get("assertion", "asserted"),
                    qualifiers=fact_props.get("qualifiers") or {},
                    evaluations=loc.get("evaluations", []),
                    accepted_answer=loc.get("accepted_answer", False),
                )
            )
        return dict(items=items, total=len(rows), limit=limit, offset=offset)
