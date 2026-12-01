"""Document graph canvas display adapter over verified builds with multimodal evidence."""

from __future__ import annotations

from collections import Counter, defaultdict

from app.schemas.video_graph import GraphData, GraphEdge, GraphNode
from app.services.video_graph.identity import stable_hash
from app.services.video_graph.semantics import normalized_name

from .queries import active_build, verify
from .storage import fact_id


def _fact_node_label(proposal: dict) -> str:
    pred = proposal.get("predicate")
    if pred == "has_parameter":
        attr = (proposal.get("attribute") or "").strip()
        val = (proposal.get("value") or "").strip()
        text = f"{attr}: {val}" if attr else val
    elif pred == "indicates":
        val = (proposal.get("value") or "").strip()
        op = (proposal.get("operating_state") or "").strip()
        text = f"{val} ({op})" if op else val
    else:
        text = (proposal.get("value") or "").strip()
    if len(text) > 60:
        return text[:57] + "..."
    return text or pred or "fact"


def _fact_node_type(predicate: str) -> str:
    return {
        "has_parameter": "attribute",
        "indicates": "state",
        "instruction": "instruction",
    }.get(predicate, "fact")


class DocumentDisplay:
    """Read-only canvas view over verified document graph manuals."""

    def __init__(self, store, *, source_id: str | None = None) -> None:
        self.store = store
        self.known = store.read(
            "MATCH (s:DGManual) OPTIONAL MATCH (d:DGBuild {id:s.desired_build_id}) "
            "RETURN s.id AS id, s.withdrawn AS withdrawn, d.status AS status ORDER BY s.id"
        )
        self.entities: dict[str, dict] = {}
        self.facts: dict[str, dict] = {}
        self.active_manuals = 0
        self.unavailable_manuals = 0

        targets = [
            row["id"]
            for row in self.known
            if not row.get("withdrawn") and (source_id is None or row["id"] == source_id)
        ]
        for sid in targets:
            try:
                active = active_build(store, sid)
                if not active:
                    self.unavailable_manuals += 1
                    continue
                check = verify(store, sid)
                build, bundle, output = active
                if not check["verified"] or check.get("build_id") != build["id"]:
                    raise ValueError("文档构建回读不一致")
            except ValueError:
                self.unavailable_manuals += 1
                continue

            self.active_manuals += 1
            manual = next(m for m in bundle["manuals"] if m["id"] == sid)
            cases_by_id = {c["id"]: c for c in bundle["cases"] if c["source_id"] == sid}
            build_id = build["id"]

            for cid, result in output["cases"].items():
                case_meta = cases_by_id.get(cid, {})
                sec_path = case_meta.get("section_path") or ""
                by_key = {e["key"]: e for e in result["entities"]}
                for ent in result["entities"]:
                    self.entities.setdefault(
                        ent["id"],
                        dict(
                            id=ent["id"],
                            name=ent["canonical_name"],
                            entity_type=ent["entity_type"],
                        ),
                    )
                for fact in result["facts"]:
                    p = fact["proposal"]
                    fid = fact_id(build_id, cid, fact)
                    subj_id = by_key[p["subject"]]["id"]
                    obj_id = by_key[p["object"]]["id"] if p.get("object") else None
                    entry = self.facts.setdefault(
                        fid,
                        dict(
                            id=fid,
                            subject=subj_id,
                            object=obj_id,
                            proposal=p,
                            evidence=[],
                        ),
                    )
                    for ev_idx, row in enumerate(fact["source"]):
                        images = [
                            dict(
                                region_id=r["id"],
                                bbox=r["bbox"],
                                asset_id=r["asset_id"],
                                sha256=r["asset_sha256"],
                                url=f"/document-graph/assets/{sid}/{r['asset_id']}",
                            )
                            for r in row["regions"]
                        ]
                        entry["evidence"].append(
                            dict(
                                id=stable_hash([build_id, fid, ev_idx]),
                                fact_id=fid,
                                source_id=sid,
                                case_id=cid,
                                section_path=sec_path
                                or manual["pages"]
                                .get(str(row["page"]), {})
                                .get("section_path", ""),
                                title=manual["title"],
                                model=manual["model"],
                                manual_version=manual["manual_version"],
                                source_url=manual["source_url"],
                                predicate=p["predicate"],
                                attribute=p.get("attribute"),
                                value=p.get("value"),
                                assertion=p.get("assertion", "asserted"),
                                qualifiers={
                                    k: str(v) for k, v in (p.get("qualifiers") or {}).items()
                                },
                                led_pattern=p.get("led_pattern"),
                                operating_state=p.get("operating_state"),
                                page=row["page"],
                                quote=row["quote"],
                                visual_label=row["visual_label"],
                                images=images,
                            )
                        )

    def overview(self) -> dict:
        return dict(
            manuals=len(self.known),
            active_manuals=self.active_manuals,
            unavailable_manuals=self.unavailable_manuals,
            entities=len(self.entities),
            facts=len(self.facts),
            evidence=sum(len(f["evidence"]) for f in self.facts.values()),
            builds=dict(Counter((r.get("status") or "unknown") for r in self.known)),
        )

    def list_entities(
        self, q: str = "", entity_type: str | None = None, limit: int = 50, offset: int = 0
    ) -> dict:
        q_norm = normalized_name(q)
        selected = sorted(
            (
                e
                for e in self.entities.values()
                if (not q_norm or q_norm in normalized_name(e["name"]))
                and (not entity_type or e["entity_type"] == entity_type)
            ),
            key=lambda e: (normalized_name(e["name"]), e["id"]),
        )
        return dict(
            items=selected[offset : offset + limit],
            total=len(selected),
            limit=limit,
            offset=offset,
        )

    def graph(
        self,
        *,
        q: str = "",
        entity_id: str | None = None,
        entity_type: str | None = None,
        hops: int = 1,
        max_nodes: int = 300,
        max_edges: int = 500,
        full: bool = False,
        min_component_size: int = 0,
    ) -> GraphData:
        nodes: dict[str, GraphNode] = {
            eid: GraphNode(
                id=eid,
                label=e["name"],
                kind="entity",
                entity_type=e["entity_type"],
            )
            for eid, e in self.entities.items()
        }
        edges: list[GraphEdge] = []
        for fid, item in sorted(self.facts.items()):
            p = item["proposal"]
            target = item["object"]
            if target is None:
                target = f"fact:{fid}"
                nodes[target] = GraphNode(
                    id=target,
                    label=_fact_node_label(p),
                    kind="fact",
                    entity_type=_fact_node_type(p["predicate"]),
                )
            assertion = p.get("assertion", "asserted")
            edges.append(
                GraphEdge(
                    id=fid,
                    source=item["subject"],
                    target=target,
                    predicate=p["predicate"],
                    kind="relation",
                    evidence_count=len(item["evidence"]),
                    assertions={assertion: len(item["evidence"])},
                    qualifiers={k: str(v) for k, v in (p.get("qualifiers") or {}).items()},
                )
            )

        if q or entity_type:
            q_norm = normalized_name(q)
            selected = {
                n.id
                for n in nodes.values()
                if (not q_norm or q_norm in normalized_name(n.label))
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
            neighbors: dict[str, set[str]] = defaultdict(set)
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
            degree: Counter[str] = Counter()
            for e in edges:
                degree[e.source] += 1
                degree[e.target] += 1
            # Prefer entity-entity relations and high-degree hub connections first
            prioritized = sorted(
                edges,
                key=lambda e: (
                    0 if nodes[e.target].kind == "entity" else 1,
                    -(degree[e.source] + degree[e.target]),
                    -e.evidence_count,
                    e.id,
                ),
            )
            chosen_nodes: dict[str, GraphNode] = {}
            bounded_edges: list[GraphEdge] = []
            for edge in prioritized:
                needed = [k for k in (edge.source, edge.target) if k not in chosen_nodes]
                if len(chosen_nodes) + len(needed) <= max_nodes and len(bounded_edges) < max_edges:
                    for k in needed:
                        chosen_nodes[k] = nodes[k]
                    bounded_edges.append(edge)
            for key in sorted(nodes, key=lambda k: (-degree[k], k)):
                if len(chosen_nodes) >= max_nodes:
                    break
                chosen_nodes.setdefault(key, nodes[key])
            nodes, edges = chosen_nodes, bounded_edges

        return GraphData(
            nodes=list(nodes.values()),
            edges=edges,
            truncated=len(nodes) < total_nodes or len(edges) < total_edges,
        )

    def evidence(self, fact_id_value: str, *, limit: int = 20, offset: int = 0) -> dict:
        rows = self.facts.get(fact_id_value, {}).get("evidence", [])
        return dict(
            items=rows[offset : offset + limit],
            total=len(rows),
            limit=limit,
            offset=offset,
        )
