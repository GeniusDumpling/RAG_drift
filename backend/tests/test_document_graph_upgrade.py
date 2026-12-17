"""Tests for upstream drone_documents consumption, auto-routing, and Qdrant+Neo4j hybrid recall."""

from __future__ import annotations

import json
import math
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from app.services.document_graph.extraction import extract
from app.services.document_graph.grounding import validate_result
from app.services.document_graph.router import build_cases, classify_page
from app.services.document_graph.semantic import DocumentGraphVectorIndex, hybrid_retrieve
from app.services.document_graph.source import load_bundle, sha256
from app.services.document_graph.storage import fact_id
from app.services.document_graph.upstream import (
    fetch_parent_chunks_from_bundle,
    fetch_parent_chunks_from_postgres,
    prepare_from_bundle,
    prepare_from_postgres,
)
from fastapi.testclient import TestClient

pytestmark = pytest.mark.no_db


def _make_sample_pdf(path: Path) -> bytes:
    import pymupdf

    doc = pymupdf.open()
    # Page 1: Cover
    p1 = doc.new_page(width=400, height=560)
    p1.insert_text((80, 200), "TestDrone X1 User Manual", fontsize=18)
    # Page 2: TOC
    p2 = doc.new_page(width=400, height=560)
    p2.insert_text((40, 50), "Contents", fontsize=14)
    p2.insert_text((40, 80), "1. Overview .......... 3", fontsize=10)
    p2.insert_text((40, 100), "2. Flight Modes ...... 4", fontsize=10)
    p2.insert_text((40, 120), "3. Flight Modes cont . 5", fontsize=10)
    p2.insert_text((40, 140), "4. Specifications .... 6", fontsize=10)
    # Page 3: Parts diagram
    p3 = doc.new_page(width=400, height=560)
    p3.draw_rect(pymupdf.Rect(40, 80, 360, 260), color=(0, 0, 0), fill=(0.9, 0.9, 0.9))
    p3.insert_text((40, 45), "Product Profile", fontsize=13)
    p3.insert_text((40, 300), "1. Gimbal Camera", fontsize=10)
    p3.insert_text((40, 320), "2. Vision Sensor", fontsize=10)
    p3.insert_text((40, 340), "3. Propeller", fontsize=10)
    p3.insert_text((40, 360), "4. Intelligent Battery", fontsize=10)
    # Page 4 & 5: General section sharing section_path
    p4 = doc.new_page(width=400, height=560)
    p4.insert_text((40, 60), "Flight Modes and O3 Transmission", fontsize=13)
    p4.insert_text(
        (40, 90),
        "TestDrone X1 uses O3 video transmission and supports Sport Mode for agile flight.",
        fontsize=10,
    )
    p5 = doc.new_page(width=400, height=560)
    p5.insert_text((40, 60), "Flight Modes and O3 Transmission", fontsize=13)
    p5.insert_text(
        (40, 90),
        "Return to Home automatically activates when the remote controller signal is lost.",
        fontsize=10,
    )
    # Page 6: Specifications
    p6 = doc.new_page(width=400, height=560)
    p6.insert_text((40, 50), "Technical Specifications", fontsize=14)
    p6.insert_text((40, 85), "Takeoff Weight: 610 g", fontsize=10)
    p6.insert_text((40, 105), "Max Flight Time: 31 min", fontsize=10)
    p6.insert_text((40, 125), "Max Speed: 19 m/s", fontsize=10)
    p6.insert_text((40, 145), "Battery Capacity: 3500 mAh", fontsize=10)
    p6.insert_text((40, 165), "Operating Frequency: 2.4 GHz", fontsize=10)

    raw = doc.tobytes()
    doc.close()
    path.write_bytes(raw)
    return raw


def _write_synthetic_drone_bundle(bundle_dir: Path) -> dict:
    import pymupdf

    bundle_dir.mkdir(parents=True, exist_ok=True)
    (bundle_dir / "assets").mkdir(exist_ok=True)
    pdf_path = bundle_dir / "assets/manual.pdf"
    pdf_raw = _make_sample_pdf(pdf_path)
    pdf_sha = sha256(pdf_raw)
    pdf_asset = {
        "id": "asset-pdf",
        "sha256": pdf_sha,
        "storage_key": "assets/manual.pdf",
        "mime_type": "application/pdf",
        "bytes": len(pdf_raw),
    }

    fig_crop_id = "asset-fig-p3"
    with pymupdf.open(stream=pdf_raw, filetype="pdf") as pdf:
        crop_bytes = (
            pdf[2].get_pixmap(clip=pymupdf.Rect(40, 80, 360, 260), alpha=False).tobytes("png")
        )
    (bundle_dir / "assets/fig_p3.png").write_bytes(crop_bytes)
    fig_asset = {
        "id": fig_crop_id,
        "sha256": sha256(crop_bytes),
        "storage_key": "assets/fig_p3.png",
        "mime_type": "image/png",
        "bytes": len(crop_bytes),
    }

    doc_id = "doc-1"
    proc_id = "proc-1"
    pages = []
    for pno in range(1, 7):
        pages.append(
            {
                "id": f"page-{pno}",
                "processing_id": proc_id,
                "source_page_no": pno,
                "printed_page_label": str(pno),
                "width": 400.0,
                "height": 560.0,
                "rotation": 0,
                "language_state": "en",
                "included": True,
                "inclusion_reason": "test",
                "render_asset_id": None,
            }
        )

    elements = [
        {
            "id": "el-p3-fig",
            "processing_id": proc_id,
            "element_type": "figure",
            "reading_order": 1,
            "section_path": "Overview / Product Profile",
            "language": "und",
            "text": "",
            "asset_id": fig_crop_id,
            "metadata_json": {"description": {"description_zh": "POISONED_HISTORICAL_VLM_CAPTION"}},
            "regions": [{"page_id": "page-3", "source_page_no": 3, "bbox": [40, 80, 360, 260]}],
        },
        {
            "id": "el-p3-cap",
            "processing_id": proc_id,
            "element_type": "figure_description",
            "reading_order": 2,
            "section_path": "Overview / Product Profile",
            "language": "zh-Hans",
            "text": "POISONED_FIGURE_DESCRIPTION_ELEMENT",
            "asset_id": None,
            "regions": [{"page_id": "page-3", "source_page_no": 3, "bbox": [40, 80, 360, 260]}],
        },
        {
            "id": "el-p4-para",
            "processing_id": proc_id,
            "element_type": "paragraph",
            "reading_order": 3,
            "section_path": "Flight / Flight Modes",
            "language": "en",
            "text": "TestDrone X1 uses O3 video transmission.",
            "asset_id": None,
            "regions": [{"page_id": "page-4", "source_page_no": 4, "bbox": [40, 80, 360, 120]}],
        },
        {
            "id": "el-p5-para",
            "processing_id": proc_id,
            "element_type": "paragraph",
            "reading_order": 4,
            "section_path": "Flight / Flight Modes",
            "language": "en",
            "text": "Return to Home automatically activates when signal is lost.",
            "asset_id": None,
            "regions": [{"page_id": "page-5", "source_page_no": 5, "bbox": [40, 80, 360, 120]}],
        },
        {
            "id": "el-p6-para",
            "processing_id": proc_id,
            "element_type": "paragraph",
            "reading_order": 5,
            "section_path": "Appendix / Technical Specifications",
            "language": "en",
            "text": "Takeoff Weight: 610 g",
            "asset_id": None,
            "regions": [{"page_id": "page-6", "source_page_no": 6, "bbox": [40, 80, 360, 180]}],
        },
    ]

    chunks = [
        {
            "id": "chunk-p3-cap",
            "processing_id": proc_id,
            "chunk_index": 0,
            "chunk_type": "figure_description",
            "section_path": "Overview / Product Profile",
            "display_text": "POISONED_CAPTION_CHUNK",
            "content_hash": "h0",
            "index_language": "zh",
            "element_ids": ["el-p3-cap"],
            "metadata_json": {"source_pages": [3]},
        },
        {
            "id": "chunk-p4-p5",
            "processing_id": proc_id,
            "chunk_index": 1,
            "chunk_type": "text",
            "section_path": "Flight / Flight Modes",
            "display_text": "Full parent section: TestDrone X1 uses O3 video transmission and RTH.",
            "content_hash": "h1",
            "index_language": "en",
            "element_ids": ["el-p4-para", "el-p5-para"],
            "metadata_json": {"source_pages": [4, 5]},
        },
    ]

    def write_jsonl(name, rows):
        (bundle_dir / name).write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8"
        )

    write_jsonl(
        "models.jsonl",
        [{"id": "m1", "slug": "testdrone-x1", "name": "TestDrone X1", "manufacturer": "TestCo"}],
    )
    write_jsonl("assets.jsonl", [pdf_asset, fig_asset])
    write_jsonl(
        "documents.jsonl",
        [
            {
                "id": doc_id,
                "processing_id": proc_id,
                "document_key": "testdrone-x1:user_manual",
                "title": "TestDrone X1 User Manual",
                "document_type": "user_manual",
                "official_version": "1.0",
                "published_at": "2026-01-01",
                "source_url": "https://example.invalid/x1.pdf",
                "source_asset_id": "asset-pdf",
                "model_slugs": ["testdrone-x1"],
                "parser_version": "test-v1",
            }
        ],
    )
    write_jsonl("pages.jsonl", pages)
    write_jsonl("elements.jsonl", elements)
    write_jsonl("chunks.jsonl", chunks)
    return {"pdf_sha": pdf_sha, "fig_sha": fig_asset["sha256"]}


def test_prepare_from_bundle_excludes_captions_and_routes_hybrid_cases(tmp_path):
    bdir = tmp_path / "upstream"
    info = _write_synthetic_drone_bundle(bdir)
    out = tmp_path / "source"
    bundle = prepare_from_bundle(bdir, out, model_slug="testdrone-x1")
    loaded = load_bundle(out)
    assert loaded == bundle

    manual = bundle["manuals"][0]
    assert manual["id"] == info["pdf_sha"]
    assert manual["upstream"]["excluded_caption_elements"] == 1
    serialized = json.dumps(bundle, ensure_ascii=False)
    assert "POISONED_HISTORICAL_VLM_CAPTION" not in serialized
    assert "POISONED_FIGURE_DESCRIPTION_ELEMENT" not in serialized
    assert "POISONED_CAPTION_CHUNK" not in serialized

    # Verify auto-routing: p1(cover) & p2(TOC) skipped; p3=parts, p4+p5 merged=section, p6=specs
    skipped_pages = {s["page"] for s in bundle["skipped_pages"]}
    assert skipped_pages == {1, 2}
    cases_by_kind = {c["kind"]: c for c in bundle["cases"]}
    assert cases_by_kind["parts"]["pages"] == [3]
    assert cases_by_kind["section"]["pages"] == [4, 5]
    assert cases_by_kind["section"]["section_path"] == "Flight / Flight Modes"
    assert cases_by_kind["section"]["parent_chunk_ids"] == ["chunk-p4-p5"]
    assert cases_by_kind["specifications"]["pages"] == [6]

    # Verify parent chunk hydration skips figure_description chunks
    parents = fetch_parent_chunks_from_bundle(
        bdir, document_sha256=info["pdf_sha"], pages=[4], section_path="Flight / Flight Modes"
    )
    assert len(parents) == 1
    assert parents[0]["chunk_id"] == "chunk-p4-p5"
    assert "Full parent section" in parents[0]["display_text"]


def test_prepare_from_postgres_queries_active_processing_and_excludes_captions(
    tmp_path, monkeypatch
):
    bdir = tmp_path / "upstream"
    info = _write_synthetic_drone_bundle(bdir)

    sql_log = []

    class FakeResult:
        def __init__(self, rows):
            self._rows = rows

        def fetchall(self):
            return self._rows

    class FakeConn:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def execute(self, query, params=None):
            sql_log.append((query, params))
            if "FROM drone_models" in query:
                return FakeResult(
                    [
                        {
                            "id": "m1",
                            "slug": "testdrone-x1",
                            "name": "TestDrone X1",
                            "manufacturer": "TestCo",
                        }
                    ]
                )
            if "FROM document_versions d" in query:
                return FakeResult(
                    [
                        {
                            "id": "doc-1",
                            "document_key": "testdrone-x1:user_manual",
                            "title": "TestDrone X1 User Manual",
                            "document_type": "user_manual",
                            "official_version": "1.0",
                            "published_at": "2026-01-01",
                            "source_url": "https://example.invalid/x1.pdf",
                            "source_asset_id": "asset-pdf",
                            "active_processing_id": "proc-1",
                            "parser_version": "pg-v1",
                            "artifact_root": str(bdir),
                        }
                    ]
                )
            if "FROM document_model_links" in query:
                return FakeResult([{"slug": "testdrone-x1"}])
            if "FROM document_pages" in query:
                return FakeResult(
                    [
                        {
                            "id": f"page-{p}",
                            "processing_id": "proc-1",
                            "source_page_no": p,
                            "printed_page_label": str(p),
                            "width": 400.0,
                            "height": 560.0,
                            "rotation": 0,
                            "language_state": "en",
                            "included": True,
                            "inclusion_reason": "test",
                            "render_asset_id": None,
                        }
                        for p in range(1, 7)
                    ]
                )
            if "FROM document_elements" in query:
                return FakeResult(
                    [
                        {
                            "id": "el-p4-para",
                            "processing_id": "proc-1",
                            "element_type": "paragraph",
                            "reading_order": 3,
                            "section_path": "Flight / Flight Modes",
                            "language": "en",
                            "text": "TestDrone X1 uses O3 video transmission.",
                            "asset_id": None,
                            "regions": [
                                {
                                    "page_id": "page-4",
                                    "source_page_no": 4,
                                    "bbox": [40, 80, 360, 120],
                                }
                            ],
                        }
                    ]
                )
            if "FROM content_chunks c" in query and "JOIN document_versions" not in query:
                return FakeResult(
                    [
                        {
                            "id": "chunk-p4-p5",
                            "processing_id": "proc-1",
                            "chunk_index": 1,
                            "chunk_type": "text",
                            "section_path": "Flight / Flight Modes",
                            "display_text": "PG Full Section Content",
                            "content_hash": "h1",
                            "index_language": "en",
                            "element_ids": ["el-p4-para"],
                        }
                    ]
                )
            if "FROM file_assets" in query:
                return FakeResult(
                    [
                        {
                            "id": "asset-pdf",
                            "sha256": info["pdf_sha"],
                            "storage_key": "assets/manual.pdf",
                            "mime_type": "application/pdf",
                            "bytes": 100,
                        }
                    ]
                )
            if "JOIN document_versions d ON d.active_processing_id" in query:
                return FakeResult(
                    [
                        {
                            "id": "chunk-p4-p5",
                            "chunk_index": 1,
                            "chunk_type": "text",
                            "section_path": "Flight / Flight Modes",
                            "display_text": "PG Full Section Content",
                            "metadata_json": {"source_pages": [4, 5]},
                        }
                    ]
                )
            return FakeResult([])

    import psycopg

    connect_dsns: list[str] = []

    def _fake_connect(dsn, *args, **kwargs):
        connect_dsns.append(dsn)
        return FakeConn()

    monkeypatch.setattr(psycopg, "connect", _fake_connect)
    out = tmp_path / "pg_source"
    bundle = prepare_from_postgres("postgresql+psycopg://user:pass@localhost/drone_documents", out)
    assert bundle["manuals"][0]["upstream"]["source_mode"] == "drone_postgres"
    assert any("e.element_type <> %s" in q for q, _ in sql_log)
    parents = fetch_parent_chunks_from_postgres(
        "postgresql+psycopg://user:pass@localhost/drone_documents",
        document_sha256=info["pdf_sha"],
        pages=[4],
    )
    assert parents[0]["display_text"] == "PG Full Section Content"
    assert connect_dsns == [
        "postgresql://user:pass@localhost/drone_documents",
        "postgresql://user:pass@localhost/drone_documents",
    ]


def test_router_classifies_all_document_page_types_and_merges_sections():
    assert classify_page({"number": 1, "lines": [{"text": "User Manual v1.0"}], "regions": []}).skip
    assert classify_page(
        {
            "number": 2,
            "lines": [
                {"text": "Contents"},
                {"text": "1. Intro ...... 3"},
                {"text": "2. Flight ..... 5"},
                {"text": "3. Camera ..... 8"},
            ],
            "regions": [],
        }
    ).skip
    assert (
        classify_page(
            {
                "number": 5,
                "lines": [
                    {"text": "1. Camera"},
                    {"text": "2. Gimbal"},
                    {"text": "3. Antenna"},
                    {"text": "4. Battery"},
                ],
                "regions": [{"id": "r0", "bbox": [0, 0, 500, 500]}],
            }
        ).kind
        == "parts"
    )
    assert (
        classify_page(
            {
                "number": 10,
                "lines": [
                    {"text": "LED1"},
                    {"text": "LED2"},
                    {"text": "LED3"},
                    {"text": "LED4"},
                    {"text": "75% - 100%"},
                ],
                "regions": [{"id": "r0", "bbox": [0, 0, 500, 500]}],
            }
        ).kind
        == "led_states"
    )
    assert (
        classify_page(
            {
                "number": 20,
                "lines": [
                    {"text": "Installing microSD Card"},
                    {"text": "Insert the microSD card into the slot until it clicks."},
                ],
                "regions": [{"id": "r0", "bbox": [0, 0, 500, 500]}],
            }
        ).kind
        == "procedure"
    )

    manual = {
        "id": "m1",
        "brand": "DJI",
        "model": "DJI Test",
        "pdf_pages": 10,
        "pages": {
            "3": {
                "number": 3,
                "section_path": "Flight / Safety",
                "lines": [
                    {"text": "Always fly in open areas away from crowds and tall buildings."}
                ],
                "regions": [],
            },
            "4": {
                "number": 4,
                "section_path": "Flight / Safety",
                "lines": [
                    {"text": "Maintain visual line of sight with the aircraft at all times."}
                ],
                "regions": [],
            },
            "5": {
                "number": 5,
                "section_path": "Flight / Safety",
                "lines": [
                    {"text": "Check battery temperature before takeoff in cold environments."}
                ],
                "regions": [],
            },
        },
    }
    cases, _ = build_cases(manual, max_section_pages=2)
    assert [c["pages"] for c in cases] == [[3, 4], [5]]
    assert all(c["kind"] == "section" for c in cases)


async def test_section_multipage_extract_skips_vlm_and_passes_grounding(tmp_path):
    bdir = tmp_path / "upstream"
    _write_synthetic_drone_bundle(bdir)
    out = tmp_path / "source"
    bundle = prepare_from_bundle(bdir, out, model_slug="testdrone-x1")
    case = next(c for c in bundle["cases"] if c["kind"] == "section")

    p4 = bundle["manuals"][0]["pages"]["4"]
    p5 = bundle["manuals"][0]["pages"]["5"]
    l4 = next(
        r["id"].rsplit(":", 1)[-1] for r in p4["lines"] if "O3 video transmission" in r["text"]
    )
    l5 = next(r["id"].rsplit(":", 1)[-1] for r in p5["lines"] if "Return to Home" in r["text"])

    extracted_payload = {
        "entities": [
            {
                "key": "e1",
                "surface_text": "O3 video transmission",
                "entity_type": "technology",
                "evidence": [{"page": 4, "text_ids": [l4]}],
            }
        ],
        "facts": [
            {
                "subject": "e0",
                "predicate": "uses",
                "object": "e1",
                "evidence": [{"page": 4, "text_ids": [l4]}],
            },
            {
                "subject": "e0",
                "predicate": "instruction",
                "value": (
                    "Return to Home automatically activates when the remote "
                    "controller signal is lost."
                ),
                "evidence": [{"page": 5, "text_ids": [l5]}],
            },
        ],
    }
    review_decisions = {
        "entities": [{"key": "e1", "accepted": True, "reason": "explicit in p4"}],
        "facts": [
            {"index": 0, "supported": True, "reason": "explicit uses"},
            {"index": 1, "supported": True, "reason": "explicit instruction in p5"},
        ],
    }

    captured_payloads = []

    async def fake_request_text(system, payload, *, root, stage):
        captured_payloads.append((stage, payload))
        if stage == "text_extraction":
            return extracted_payload
        return review_decisions

    client = SimpleNamespace(
        request=AsyncMock(),
        request_text=fake_request_text,
        settings=None,
    )
    result = await extract(bundle, case, client, out)
    client.request.assert_not_called()
    assert captured_payloads[0][1]["section_path"] == "Flight / Flight Modes"
    assert len(result["facts"]) == 2
    validate_result(bundle, case, result, result["review"]["policy"], root=out)


class _FakeSemanticEmbedding:
    """Deterministic bag-of-concept embedding for semantic synonym tests without API calls."""

    dimension = 4

    def embed(self, text: str) -> list[float]:
        t = text.casefold()
        # dim 0: endurance/battery; dim 1: transmission/o3; dim 2: camera/gimbal; dim 3: weight
        vec = [
            float(
                any(
                    k in t
                    for k in ("续航", "endurance", "flight time", "31 min", "battery", "电池")
                )
            ),
            float(any(k in t for k in ("图传", "o3", "transmission", "视频传输"))),
            float(any(k in t for k in ("云台", "相机", "gimbal", "camera"))),
            float(any(k in t for k in ("重量", "weight", "mass", "610 g"))),
        ]
        norm = math.sqrt(sum(v * v for v in vec))
        return [v / norm for v in vec] if norm > 0 else [0.25, 0.25, 0.25, 0.25]


class _InMemoryDocGraphStore:
    """Minimal store stub supporting queries.active_build / verify / hybrid_retrieve."""

    def __init__(self, artifacts_root: Path, bundle_key: str, bundle: dict, output: dict):
        self.artifacts_root = artifacts_root
        self.bundle_key = bundle_key
        self.bundle = bundle
        self.manual = bundle["manuals"][0]
        self.source_id = self.manual["id"]
        self.build_id = "build-1"
        self.withdrawn = False
        self.output = output

    def status(self, source_id: str):
        if source_id != self.source_id:
            return None
        return {
            "s": {
                "id": source_id,
                "withdrawn": self.withdrawn,
                "active_build_id": None if self.withdrawn else self.build_id,
                "desired_build_id": self.build_id,
            },
            "b": {
                "id": self.build_id,
                "source_id": source_id,
                "source_hash": self.bundle["source_hash"],
                "policy": next(iter(self.output["cases"].values()))["review"]["policy"],
                "bundle_key": self.bundle_key,
                "status": "success",
                "publication_id": getattr(self, "publication_id", None),
                "output_json": json.dumps(self.output),
            },
        }

    def read(self, cypher: str, **params):
        if "MATCH (s:DGManual)" in cypher:
            return [] if self.withdrawn else [{"id": self.source_id}]
        if "RETURN DISTINCT f.id AS fid" in cypher:
            eid = params["eid"]
            fids = []
            for cid, res in self.output["cases"].items():
                by_key = {e["key"]: e for e in res["entities"]}
                for f in res["facts"]:
                    p = f["proposal"]
                    sid = by_key[p["subject"]]["id"]
                    oid = by_key[p["object"]]["id"] if p.get("object") else None
                    if eid in {sid, oid}:
                        fids.append({"fid": fact_id(self.build_id, cid, f)})
            return fids[: params.get("k", 5)]
        return []


async def test_qdrant_semantic_sync_expansion_hydration_and_withdrawal(tmp_path, monkeypatch):
    bdir = tmp_path / "upstream"
    _write_synthetic_drone_bundle(bdir)
    artifacts_root = tmp_path / "runs"
    source_root = artifacts_root / "x1/source"
    bundle = prepare_from_bundle(bdir, source_root, model_slug="testdrone-x1")
    manual = bundle["manuals"][0]
    sec_case = next(c for c in bundle["cases"] if c["kind"] == "section")
    parts_case = next(c for c in bundle["cases"] if c["kind"] == "parts")

    # Build validated results for section + parts cases
    p3 = manual["pages"]["3"]
    p4 = manual["pages"]["4"]
    l3_cam = next(r["id"].rsplit(":", 1)[-1] for r in p3["lines"] if "Gimbal Camera" in r["text"])
    r3_id = p3["regions"][0]["id"].rsplit(":", 1)[-1]
    l4_o3 = next(
        r["id"].rsplit(":", 1)[-1] for r in p4["lines"] if "O3 video transmission" in r["text"]
    )

    async def run_extract(case, entities, facts):
        async def fake_text(system, payload, *, root, stage):
            if stage == "text_extraction":
                return {"entities": entities, "facts": facts}
            return {
                "entities": [{"key": e["key"], "accepted": True, "reason": "ok"} for e in entities],
                "facts": [
                    {"index": i, "supported": True, "reason": "ok"} for i in range(len(facts))
                ],
            }

        client = SimpleNamespace(
            request=AsyncMock(return_value={"observations": [], "labels": [1]}),
            request_text=fake_text,
            settings=None,
        )
        return await extract(bundle, case, client, source_root)

    sec_res = await run_extract(
        sec_case,
        [
            {
                "key": "e1",
                "surface_text": "O3 video transmission",
                "entity_type": "technology",
                "evidence": [{"page": 4, "text_ids": [l4_o3]}],
            }
        ],
        [
            {
                "subject": "e0",
                "predicate": "uses",
                "object": "e1",
                "evidence": [{"page": 4, "text_ids": [l4_o3]}],
            }
        ],
    )
    parts_res = await run_extract(
        parts_case,
        [
            {
                "key": "e1",
                "surface_text": "Gimbal Camera",
                "entity_type": "component",
                "evidence": [
                    {"page": 3, "text_ids": [l3_cam], "region_ids": [r3_id], "visual_label": "1"}
                ],
            }
        ],
        [
            {
                "subject": "e0",
                "predicate": "contains",
                "object": "e1",
                "evidence": [
                    {"page": 3, "text_ids": [l3_cam], "region_ids": [r3_id], "visual_label": "1"}
                ],
            }
        ],
    )
    # Minimal valid empty results for any remaining cases (e.g. specs)
    cases_output = {sec_case["id"]: sec_res, parts_case["id"]: parts_res}
    for c in bundle["cases"]:
        if c["id"] not in cases_output:
            cases_output[c["id"]] = await run_extract(c, [], [])

    store = _InMemoryDocGraphStore(artifacts_root, "x1/source", bundle, {"cases": cases_output})
    # Bypass Neo4j projection readback check in unit test by stubbing verify in semantic module
    import app.services.document_graph.semantic as sem_mod

    monkeypatch.setattr(
        sem_mod,
        "verify",
        lambda s, sid: {"verified": not s.withdrawn, "build_id": s.build_id},
    )

    vidx = DocumentGraphVectorIndex(
        "memory://doc-test", "test_doc_graph_sem", _FakeSemanticEmbedding()
    )
    stats = vidx.sync_source(store, manual["id"])
    assert stats["entities_indexed"] >= 3
    assert stats["facts_indexed"] == 2

    # Query in Chinese with ZERO substring overlap to English facts
    # ("图传" -> "O3 video transmission")
    res = hybrid_retrieve(
        store,
        "视频传输图传技术",
        vector_index=vidx,
        limit=5,
        upstream_bundle_dir=str(bdir),
    )
    assert res["trace"]["semantic_enabled"] is True
    assert res["trace"]["neo4j_expanded_hits"] >= 1
    assert res["items"][0]["object"] == "O3 video transmission"
    assert "semantic_fact" in res["items"][0]["match_sources"]
    assert "semantic_entity_expand" in res["items"][0]["match_sources"]
    assert res["items"][0]["parent_context"][0]["source"] == "upstream_bundle"
    assert "Full parent section" in res["items"][0]["parent_context"][0]["display_text"]

    # Query for camera/gimbal returns crop image metadata + native fallback when no bundle_dir
    cam_res = hybrid_retrieve(
        store,
        "云台相机",
        vector_index=vidx,
        limit=5,
        upstream_bundle_dir=None,
    )
    # Temporarily clear stored upstream bundle_dir to force native_page_fallback
    saved_dir = manual["upstream"]["bundle_dir"]
    manual["upstream"]["bundle_dir"] = None
    cam_fallback = hybrid_retrieve(store, "云台相机", vector_index=vidx, limit=5)
    manual["upstream"]["bundle_dir"] = saved_dir
    assert cam_res["items"][0]["evidence"][0]["images"][0]["sha256"]
    assert cam_fallback["items"][0]["parent_context"][0]["source"] == "native_page_fallback"

    # Withdrawn manual returns nothing
    store.withdrawn = True
    vidx.delete_source(manual["id"])
    empty = hybrid_retrieve(store, "视频传输", vector_index=vidx, limit=5)
    assert empty["items"] == []


def test_reserved_collection_rejected_and_api_degrades_gracefully(monkeypatch):
    with pytest.raises(ValueError, match="collection"):
        DocumentGraphVectorIndex(
            "memory://bad", "content_chunks_bge_m3_v1", _FakeSemanticEmbedding()
        )

    import app.api.document_graph as api_mod
    from app.document_graph_main import app

    fake_settings = SimpleNamespace(
        document_graph_qdrant_url=None,
        qdrant_url="http://localhost:6333",
        document_graph_qdrant_collection="document_graph_semantic_bge_m3_v1",
        embedding_provider="siliconflow",
        embedding_dimension=1024,
        embedding_model="BAAI/bge-m3",
        embedding_api_key=None,
        vlm_api_key=None,
        document_database_url=None,
    )
    monkeypatch.setattr(api_mod, "get_settings", lambda: fake_settings)

    class FakeApiStore:
        def __init__(self, _settings):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, *_args, **_kwargs):
            return []

    monkeypatch.setattr(api_mod, "DocumentGraphStore", FakeApiStore)
    client = TestClient(app)
    resp = client.get("/document-graph/hybrid-retrieve", params={"q": "battery"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["items"] == []
    assert body["trace"]["semantic_enabled"] is False
    assert body["trace"]["fallback_reason"].startswith("embedding_unavailable:")


def test_real_pilot_and_upstream_air2s_smoke(tmp_path):
    pilot_source = Path("data/document_graph_runs/isolated-20261111/source/source.json")
    if pilot_source.is_file():
        src = json.loads(pilot_source.read_text(encoding="utf-8"))
        matched = 0
        for case in src["cases"]:
            manual = next(m for m in src["manuals"] if m["id"] == case["source_id"])
            page = manual["pages"][str(case["pages"][0])]
            route = classify_page(page, total_pages=manual["pdf_pages"])
            if route.kind == case["kind"] and not route.skip:
                matched += 1
        assert matched >= 12

    air2s_bundle = Path("data/processed/drone-documents/air-2s-quality-20261027-v4")
    if air2s_bundle.is_dir():
        out = tmp_path / "air2s_full"
        bundle = prepare_from_bundle(
            air2s_bundle, out, model_slug="air-2s", document_types=["user_manual"]
        )
        assert bundle["manuals"][0]["upstream"]["excluded_caption_elements"] > 0
        kinds = {c["kind"] for c in bundle["cases"]}
        assert {"parts", "specifications", "procedure", "led_states", "section"} <= kinds
        assert len(bundle["skipped_pages"]) >= 3


async def test_section_general_indicator_allows_indicates_without_four_led_pattern(tmp_path):
    from app.services.document_graph.grounding import validate_fact
    from app.services.document_graph.schema import Evidence, Fact

    bdir = tmp_path / "upstream"
    _write_synthetic_drone_bundle(bdir)
    out = tmp_path / "source"
    bundle = prepare_from_bundle(bdir, out, model_slug="testdrone-x1")
    sec_case = next(c for c in bundle["cases"] if c["kind"] == "section")
    p4 = bundle["manuals"][0]["pages"]["4"]
    lid = p4["lines"][0]["id"].rsplit(":", 1)[-1]

    general_ind = Fact(
        subject="e0",
        predicate="indicates",
        attribute="Status LED",
        value="Solid green when powered on",
        evidence=[Evidence(page=4, text_ids=[lid])],
    )
    rows = validate_fact(bundle, sec_case, general_ind, {"e0"})
    assert len(rows) == 1

    led_case = {**sec_case, "kind": "led_states"}
    with pytest.raises(ValueError, match="电池灯态表"):
        validate_fact(bundle, led_case, general_ind, {"e0"})


async def test_document_display_and_api_endpoints(tmp_path, monkeypatch):
    import app.api.document_graph as api_mod
    import app.services.document_graph.display as disp_mod
    from app.document_graph_main import app
    from app.services.document_graph.display import DocumentDisplay

    bdir = tmp_path / "upstream"
    _write_synthetic_drone_bundle(bdir)
    artifacts_root = tmp_path / "runs"
    source_root = artifacts_root / "x1/source"
    bundle = prepare_from_bundle(bdir, source_root, model_slug="testdrone-x1")
    manual = bundle["manuals"][0]
    p3 = manual["pages"]["3"]
    l3_cam = next(r["id"].rsplit(":", 1)[-1] for r in p3["lines"] if "Gimbal Camera" in r["text"])
    r3_id = p3["regions"][0]["id"].rsplit(":", 1)[-1]
    parts_case = next(c for c in bundle["cases"] if c["kind"] == "parts")

    async def run_extract(case, entities, facts):
        async def fake_text(system, payload, *, root, stage):
            if stage == "text_extraction":
                return {"entities": entities, "facts": facts}
            return {
                "entities": [{"key": e["key"], "accepted": True, "reason": "ok"} for e in entities],
                "facts": [
                    {"index": i, "supported": True, "reason": "ok"} for i in range(len(facts))
                ],
            }

        client = SimpleNamespace(
            request=AsyncMock(return_value={"observations": [], "labels": [1]}),
            request_text=fake_text,
            settings=None,
        )
        return await extract(bundle, case, client, source_root)

    parts_res = await run_extract(
        parts_case,
        [
            {
                "key": "e1",
                "surface_text": "Gimbal Camera",
                "entity_type": "component",
                "evidence": [
                    {
                        "page": 3,
                        "text_ids": [l3_cam],
                        "region_ids": [r3_id],
                        "visual_label": "1",
                    }
                ],
            }
        ],
        [
            {
                "subject": "e0",
                "predicate": "contains",
                "object": "e1",
                "evidence": [
                    {
                        "page": 3,
                        "text_ids": [l3_cam],
                        "region_ids": [r3_id],
                        "visual_label": "1",
                    }
                ],
            }
        ],
    )
    cases_output = {parts_case["id"]: parts_res}
    for c in bundle["cases"]:
        if c["id"] not in cases_output:
            cases_output[c["id"]] = await run_extract(c, [], [])

    store = _InMemoryDocGraphStore(artifacts_root, "x1/source", bundle, {"cases": cases_output})
    store.settings = SimpleNamespace(document_graph_neo4j_uri="bolt://test")
    store.database = "neo4j"
    store.unified = False
    store.read = lambda cypher, **kw: (
        [{
            "id": manual["id"],
            "withdrawn": store.withdrawn,
            "status": "success",
            "active_build_id": store.build_id,
            "publication_id": getattr(store, "publication_id", None),
        }]
        if "MATCH (s:DGManual)" in cypher
        else []
    )
    metadata_reads = []
    read_metadata = disp_mod.read_json

    def track_metadata_read(path):
        metadata_reads.append(path.name)
        return read_metadata(path)

    monkeypatch.setattr(disp_mod, "read_json", track_metadata_read)
    # Published display uses metadata and does not read or rehash the PDF.
    (source_root / bundle["assets"][manual["pdf_asset_id"]]["storage_key"]).unlink()

    view = DocumentDisplay(store)
    ov = view.overview()
    assert ov["active_manuals"] == 1
    assert ov["entities"] == 2
    assert ov["facts"] == 1
    assert view.list_entities(q="Gimbal")["total"] == 1

    g = view.graph()
    assert len(g.nodes) == 2
    assert len(g.edges) == 1
    ev = view.evidence(g.edges[0].id)
    assert ev["items"][0]["page"] == 3
    assert ev["items"][0]["images"][0]["url"].startswith(f"/document-graph/assets/{manual['id']}/")

    fake_settings = SimpleNamespace(document_graph_display_source_id=manual["id"])
    monkeypatch.setattr(api_mod, "get_settings", lambda: fake_settings)

    class _CtxStore:
        def __init__(self, _s):
            pass

        def __enter__(self):
            return store

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(api_mod, "DocumentGraphStore", _CtxStore)
    from httpx import ASGITransport, AsyncClient

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
        assert (await client.get("/document-graph/overview")).json()["facts"] == 1
        assert (await client.get("/document-graph/entities", params={"q": "Gimbal"})).json()["total"] == 1
        graph_resp = (await client.get("/document-graph/graph")).json()
        assert len(graph_resp["edges"]) == 1
        ev_resp = (await client.get(f"/document-graph/facts/{graph_resp['edges'][0]['id']}/evidence")).json()
        assert ev_resp["items"][0]["visual_label"] == "1"
        assert metadata_reads == ["source.json"]

        store.build_id = "build-2"
        new_graph = (await client.get("/document-graph/graph")).json()
        assert new_graph["edges"][0]["id"] != graph_resp["edges"][0]["id"]
        assert metadata_reads == ["source.json"] * 2

        store.publication_id = "republished"
        assert (await client.get("/document-graph/graph")).json() == new_graph
        assert metadata_reads == ["source.json"] * 3

        store.withdrawn = True
        assert (await client.get("/document-graph/graph")).json()["edges"] == []
        assert metadata_reads == ["source.json"] * 3


async def test_review_retries_once_with_format_correction_on_incomplete_decisions(tmp_path):
    from app.services.document_graph.extraction import review
    from app.services.document_graph.schema import Proposal

    bdir = tmp_path / "upstream"
    _write_synthetic_drone_bundle(bdir)
    out = tmp_path / "source"
    bundle = prepare_from_bundle(bdir, out, model_slug="testdrone-x1")
    sec_case = next(c for c in bundle["cases"] if c["kind"] == "section")
    p4 = bundle["manuals"][0]["pages"]["4"]
    lid = next(
        r["id"].rsplit(":", 1)[-1]
        for r in p4["lines"]
        if "O3 video transmission" in r["text"]
    )
    prop = Proposal.model_validate(
        {
            "entities": [
                {
                    "key": "e1",
                    "surface_text": "O3 video transmission",
                    "entity_type": "technology",
                    "evidence": [{"page": 4, "text_ids": [lid]}],
                }
            ],
            "facts": [
                {
                    "subject": "e0",
                    "predicate": "uses",
                    "object": "e1",
                    "evidence": [{"page": 4, "text_ids": [lid]}],
                }
            ],
        }
    )

    calls = []

    async def fake_retry_succeeds(system, payload, *, root, stage):
        calls.append(payload)
        if len(calls) == 1:
            return {"entities": [{"key": "e1", ":false,": ""}], "facts": []}
        return {
            "entities": [{"key": "e1", "accepted": True, "reason": "ok"}],
            "facts": [{"index": 0, "supported": True, "reason": "ok"}],
        }

    res = await review(
        bundle,
        sec_case,
        prop,
        SimpleNamespace(request=AsyncMock(), request_text=fake_retry_succeeds, settings=None),
        out,
    )
    assert len(calls) == 2
    assert "format_correction" in calls[1]
    assert len(res["facts"]) == 1

    async def fake_always_bad(system, payload, *, root, stage):
        return {"entities": [], "facts": []}

    with pytest.raises(ValueError, match="逐项完整覆盖"):
        await review(
            bundle,
            sec_case,
            prop,
            SimpleNamespace(request=AsyncMock(), request_text=fake_always_bad, settings=None),
            out,
        )


def _read_jsonl_rows(path: Path) -> list[dict]:
    return [json.loads(row) for row in path.read_text().splitlines() if row]


def _make_distinct_m2_bundle(m2_dir: Path) -> str:
    import pymupdf

    _write_synthetic_drone_bundle(m2_dir)
    pdf2 = pymupdf.open()
    page = pdf2.new_page(width=400, height=560)
    page.insert_text((40, 60), "Product Profile", fontsize=13)
    page.insert_text((40, 100), "1. Airframe", fontsize=10)
    page.insert_text((40, 120), "2. Motor", fontsize=10)
    page.draw_rect(pymupdf.Rect(40, 160, 320, 320), color=(0, 0, 0), fill=(0.8, 0.8, 0.8))
    raw2 = pdf2.tobytes()
    pdf2.close()
    (m2_dir / "assets/manual.pdf").write_bytes(raw2)
    sha2 = sha256(raw2)
    m2_assets = _read_jsonl_rows(m2_dir / "assets.jsonl")
    for asset in m2_assets:
        if asset["id"] == "asset-pdf":
            asset["sha256"] = sha2
            asset["bytes"] = len(raw2)
    (m2_dir / "assets.jsonl").write_text("\n".join(json.dumps(a) for a in m2_assets) + "\n")
    model_row = {
        "id": "m2",
        "slug": "testdrone-x2",
        "name": "TestDrone X2",
        "manufacturer": "TestCo",
    }
    (m2_dir / "models.jsonl").write_text(json.dumps(model_row) + "\n")
    m2_docs = _read_jsonl_rows(m2_dir / "documents.jsonl")
    m2_docs[0]["id"] = "doc-2"
    m2_docs[0]["title"] = "TestDrone X2 User Manual"
    m2_docs[0]["model_slugs"] = ["testdrone-x2"]
    (m2_dir / "documents.jsonl").write_text(json.dumps(m2_docs[0]) + "\n")
    m2_pages = _read_jsonl_rows(m2_dir / "pages.jsonl")[:1]
    m2_pages[0]["included"] = True
    (m2_dir / "pages.jsonl").write_text(json.dumps(m2_pages[0]) + "\n")
    return sha2


def test_prepare_from_batch_root_filters_to_pdf_user_manuals_and_isolates_cases(tmp_path):
    batch = tmp_path / "batch"
    m1_dir = batch / "documents" / "pdf-m1"
    m2_dir = batch / "documents" / "pdf-m2"
    rn_dir = batch / "documents" / "rn-1"
    html_dir = batch / "documents" / "html-1"

    info1 = _write_synthetic_drone_bundle(m1_dir)
    sha2 = _make_distinct_m2_bundle(m2_dir)
    assert sha2 != info1["pdf_sha"]

    # Release notes PDF should be filtered out
    _write_synthetic_drone_bundle(rn_dir)
    rn_docs = _read_jsonl_rows(rn_dir / "documents.jsonl")
    rn_docs[0]["id"] = "doc-rn"
    rn_docs[0]["document_type"] = "release_notes"
    rn_docs[0]["title"] = "TestDrone Release Notes"
    (rn_dir / "documents.jsonl").write_text(json.dumps(rn_docs[0]) + "\n")

    # Non-PDF user_manual should also be excluded
    _write_synthetic_drone_bundle(html_dir)
    html_docs = _read_jsonl_rows(html_dir / "documents.jsonl")
    html_docs[0]["id"] = "doc-html"
    html_docs[0]["title"] = "TestDrone HTML Manual"
    (html_dir / "documents.jsonl").write_text(json.dumps(html_docs[0]) + "\n")
    html_assets = _read_jsonl_rows(html_dir / "assets.jsonl")
    for asset in html_assets:
        if asset["id"] == "asset-pdf":
            asset["mime_type"] = "text/html"
            asset["storage_key"] = "assets/manual.html"
    (html_dir / "assets.jsonl").write_text("\n".join(json.dumps(a) for a in html_assets) + "\n")

    with pytest.raises(ValueError, match="user_manual"):
        prepare_from_bundle(batch, tmp_path / "bad_out", document_types=["release_notes"])

    out = tmp_path / "batch_source"
    bundle = prepare_from_bundle(batch, out)
    assert len(bundle["manuals"]) == 2
    assert {m["id"] for m in bundle["manuals"]} == {info1["pdf_sha"], sha2}
    assert {m["upstream"]["document_type"] for m in bundle["manuals"]} == {"user_manual"}
    reasons = {row["reason"] for row in bundle["skipped_documents"]}
    assert {"non_user_manual_document_type", "non_pdf_asset"}.issubset(reasons)
    case_ids = [c["id"] for c in bundle["cases"]]
    assert len(case_ids) == len(set(case_ids))

    parents = fetch_parent_chunks_from_bundle(
        batch,
        document_sha256=info1["pdf_sha"],
        pages=[4],
        section_path="Flight / Flight Modes",
    )
    assert len(parents) == 1
    assert parents[0]["chunk_id"] == "chunk-p4-p5"


def test_load_bundle_manual_scoped_and_active_build_isolation(tmp_path):
    from app.services.document_graph.queries import active_build
    from app.services.document_graph.source import checked_path

    batch = tmp_path / "batch"
    m1_dir = batch / "documents" / "pdf-m1"
    m2_dir = batch / "documents" / "pdf-m2"
    info1 = _write_synthetic_drone_bundle(m1_dir)
    sha2 = _make_distinct_m2_bundle(m2_dir)

    artifacts_root = tmp_path / "runs"
    out = artifacts_root / "src"
    bundle = prepare_from_bundle(batch, out)

    # Verify active_build only validates cases for source_id=info1["pdf_sha"]
    m1_cases = [c for c in bundle["cases"] if c["source_id"] == info1["pdf_sha"]]
    output_cases = {}
    for c in m1_cases:
        pno = c["pages"][0]
        l0 = bundle["manuals"][0]["pages"][str(pno)]["lines"][0]
        output_cases[c["id"]] = {
            "review": {"result_hash": "rh-" + c["id"]},
            "entities": [
                {
                    "key": "e0",
                    "id": "ent-root",
                    "canonical_name": "TestDrone X1",
                    "entity_type": "drone_model",
                    "scope_key": f"model:{info1['pdf_sha']}",
                    "proposal": {
                        "key": "e0",
                        "surface_text": "TestDrone X1",
                        "entity_type": "drone_model",
                    },
                    "source": [
                        {
                            "document_sha256": info1["pdf_sha"],
                            "manual_version": "1.0",
                            "page": pno,
                            "page_id": bundle["manuals"][0]["pages"][str(pno)]["id"],
                            "quote": l0["text"],
                            "text_rows": [l0],
                            "regions": [],
                        }
                    ],
                }
            ],
            "facts": [],
        }

    # Stub active_build + test scoped asset corruption detection
    fake_store = SimpleNamespace(
        artifacts_root=artifacts_root,
        status=lambda sid: {
            "s": {"id": sid, "withdrawn": False},
            "b": {
                "id": "b1",
                "status": "success",
                "source_hash": bundle["source_hash"],
                "bundle_key": "src",
                "policy": "p1",
                "output_json": json.dumps({"cases": output_cases}),
            },
        },
    )
    loaded_m1 = load_bundle(out, manual_id=info1["pdf_sha"])
    assert len(loaded_m1["manuals"]) == 2

    # Corrupt m2's PDF bytes: m1 scoped load & active_build must stay unaffected while m2 fails
    m2_pdf_asset = next(
        bundle["assets"][m["pdf_asset_id"]]
        for m in bundle["manuals"]
        if m["id"] == sha2
    )
    checked_path(out, m2_pdf_asset["storage_key"]).write_bytes(b"corrupted")
    assert load_bundle(out, manual_id=info1["pdf_sha"])["source_hash"] == bundle["source_hash"]
    with pytest.raises(ValueError, match="损坏"):
        load_bundle(out, manual_id=sha2)
    with pytest.raises(ValueError, match="损坏"):
        load_bundle(out)

    # Restore valid m2 PDF? No need—active_build validates m1 only!
    import app.services.document_graph.queries as qmod

    orig_val = qmod.validate_result
    validated_cids = []
    qmod.validate_result = lambda b, c, r, p, root=None: validated_cids.append(c["id"])
    try:
        build_row, _, _ = active_build(fake_store, info1["pdf_sha"])
        assert build_row["id"] == "b1"
        assert set(validated_cids) == {c["id"] for c in m1_cases}
    finally:
        qmod.validate_result = orig_val


def test_cli_verify_without_source_id_checks_all_active_manuals(tmp_path, monkeypatch, capsys):
    import importlib.util

    cli_path = Path(__file__).resolve().parents[2] / "tools/document-knowledge-graph/build_graph.py"
    spec = importlib.util.spec_from_file_location("doc_build_graph_cli", cli_path)
    cli = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(cli)

    env_file = tmp_path / "doc.env"
    env_file.write_text("DOCUMENT_GRAPH_NEO4J_URI=bolt://localhost:7689\n")

    class FakeStore:
        def __init__(self, settings):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, query, **params):
            return [{"id": "sha-1"}, {"id": "sha-2"}]

    monkeypatch.setattr(cli, "DocumentGraphStore", FakeStore)
    monkeypatch.setattr(
        cli, "verify", lambda store, sid: {"verified": True, "source_id": sid}
    )
    rc = cli.main(["--env-file", str(env_file), "verify"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["verified"] is True
    assert out["total"] == 2
    assert out["verified_count"] == 2
    assert out["failed"] == []

    monkeypatch.setattr(
        cli,
        "verify",
        lambda store, sid: {"verified": sid == "sha-1", "source_id": sid},
    )
    rc2 = cli.main(["--env-file", str(env_file), "verify"])
    assert rc2 == 1
    out2 = json.loads(capsys.readouterr().out)
    assert out2["verified"] is False
    assert out2["verified_count"] == 1
    assert out2["failed"] == [{"verified": False, "source_id": "sha-2"}]


def test_entity_record_handles_short_root_model_with_brand_and_scoped_fallback():
    from app.services.document_graph.grounding import entity_record

    branded = entity_record({"model": "MG-1", "brand": "DJI"})
    assert branded["key"] == "e0"
    assert branded["canonical_name"] == "DJI MG-1"
    assert branded["scope_key"] == "v2:global"

    unbranded = entity_record({"model": "MG-1", "brand": ""})
    assert unbranded["key"] == "e0"
    assert unbranded["canonical_name"] == "MG-1"
    assert unbranded["scope_key"] == "v2:product:MG-1"


async def test_read_part_labels_accepts_zero_and_rejects_invalid(tmp_path):
    from app.services.document_graph.extraction import read_part_labels

    asset = {"id": "a0", "storage_key": "r0.png", "sha256": "0" * 64, "mime_type": "image/png"}
    ok_client = SimpleNamespace(
        request=AsyncMock(return_value={"labels": [9, 0, 1, 2, "0"]})
    )
    res = await read_part_labels(ok_client, [("p1/r0", asset)], tmp_path)
    assert res == {"observations": [{"image": "p1/r0", "visible_labels": ["9", "0", "1", "2"]}]}

    for bad in ([9, -1], [9, "1a"], [9, 1000]):
        bad_client = SimpleNamespace(request=AsyncMock(return_value={"labels": bad}))
        with pytest.raises(ValueError, match="部件图编号抄录格式不完整"):
            await read_part_labels(bad_client, [("p1/r0", asset)], tmp_path)


def test_schema_relaxed_bounds_still_enforce_semantic_constraints():
    from app.services.document_graph.schema import Evidence, Fact
    from pydantic import ValidationError

    ev = Evidence(
        page=1,
        text_ids=[f"l{i}" for i in range(18)],
        region_ids=[f"r{i}" for i in range(6)],
    )
    assert len(ev.text_ids) == 18
    assert len(ev.region_ids) == 6

    long_fact = Fact(
        subject="e0",
        predicate="has_parameter",
        attribute="Video Resolution",
        value="x" * 600,
        evidence=[Evidence(page=1, text_ids=["l0"])],
    )
    assert len(long_fact.value) == 600

    with pytest.raises(ValidationError):
        Evidence(page=1, text_ids=[f"l{i}" for i in range(33)])
    with pytest.raises(ValidationError):
        Evidence(page=1, region_ids=[f"r{i}" for i in range(9)])
    with pytest.raises(ValidationError):
        Fact(
            subject="e0",
            predicate="has_parameter",
            attribute="Video Resolution",
            value="x" * 1501,
            evidence=[Evidence(page=1, text_ids=["l0"])],
        )
    with pytest.raises(ValidationError):
        Evidence(page=1, text_ids=["l0"], region_ids=[], visual_label="1")


async def test_extract_salvage_proposal_isolates_invalid_facts_and_handles_e0_variants(tmp_path):
    bdir = tmp_path / "upstream"
    _write_synthetic_drone_bundle(bdir)
    out = tmp_path / "source"
    bundle = prepare_from_bundle(bdir, out, model_slug="testdrone-x1")
    manual = bundle["manuals"][0]
    sec_case = next(c for c in bundle["cases"] if c["kind"] == "section")
    p4 = manual["pages"]["4"]
    l4 = next(
        r["id"].rsplit(":", 1)[-1]
        for r in p4["lines"]
        if "O3 video transmission" in r["text"]
    )

    # 1) Mixed valid/invalid facts + same-model e0 alias ("TestDrone X1 飞行器")
    mixed_raw = {
        "entities": [
            {
                "key": "e0",
                "surface_text": "TestDrone X1 飞行器",
                "entity_type": "product",
                "evidence": [{"page": 4, "text_ids": [l4]}],
            },
            {
                "key": "e1",
                "surface_text": "O3 video transmission",
                "entity_type": "technology",
                "evidence": [{"page": 4, "text_ids": [l4]}],
            },
        ],
        "facts": [
            {
                "subject": "e0",
                "predicate": "uses",
                "object": "e1",
                "evidence": [{"page": 4, "text_ids": [l4]}],
            },
            {
                "subject": "e0",
                "predicate": "indicates",
                "value": "Full",
                "led_pattern": ["steady"] * 4,
                "operating_state": "charging",
                "evidence": [{"page": 4, "text_ids": [l4], "region_ids": []}],
            },
            {
                "subject": "e0",
                "predicate": "uses",
                "object": "e1",
                "evidence": [{"page": 4, "text_ids": [l4], "region_ids": [], "visual_label": "1"}],
            },
            {
                "subject": "e0",
                "predicate": "has_parameter",
                "attribute": "Weight",
                "value": "610g",
                "visual_label": "1",
                "evidence": [{"page": 4, "text_ids": [l4]}],
            },
            {
                "subject": "e0",
                "predicate": "has_parameter",
                "object": "e1",
                "attribute": "Tech",
                "evidence": [{"page": 4, "text_ids": [l4]}],
            },
            {
                "subject": "e0",
                "predicate": "indicates",
                "value": "Full",
                "led_pattern": ["steady"] * 4,
                "qualifiers": {"led_pattern": ["off"] * 4},
                "operating_state": "charging",
                "evidence": [{"page": 4, "text_ids": [l4], "region_ids": ["r0"]}],
            },
        ],
    }

    calls = []

    async def fake_text_mixed(system, payload, *, root, stage):
        calls.append((stage, payload))
        if stage == "text_extraction":
            return mixed_raw
        return {
            "entities": [{"key": "e1", "accepted": True, "reason": "ok"}],
            "facts": [{"index": 0, "supported": True, "reason": "ok"}],
        }

    client = SimpleNamespace(request=AsyncMock(), request_text=fake_text_mixed, settings=None)
    res = await extract(bundle, sec_case, client, out)
    assert len([c for c in calls if c[0] == "text_extraction"]) == 2
    assert "format_correction" in calls[1][1]
    assert [e["key"] for e in res["entities"]] == ["e0", "e1"]
    assert len(res["facts"]) == 1
    assert res["facts"][0]["proposal"]["predicate"] == "uses"
    assert len(res["rejected"]) == 5
    assert all(r["kind"] == "fact" and r["reason"].startswith("schema:") for r in res["rejected"])
    validate_result(bundle, sec_case, res, res["review"]["policy"], root=out)

    # 2) Different product in e0 (e.g., "DJI RC Mini AG") is remapped, not merged into root e0
    parts_case = next(c for c in bundle["cases"] if c["kind"] == "parts")
    p3 = manual["pages"]["3"]
    l3_cam = next(r["id"].rsplit(":", 1)[-1] for r in p3["lines"] if "Gimbal Camera" in r["text"])
    r3_id = p3["regions"][0]["id"].rsplit(":", 1)[-1]
    other_product_raw = {
        "entities": [
            {
                "key": "e0",
                "surface_text": "Gimbal Camera",
                "entity_type": "component",
                "evidence": [{"page": 3, "text_ids": [l3_cam], "region_ids": [r3_id]}],
            },
            {
                "key": "e1",
                "surface_text": "Vision Sensor",
                "entity_type": "component",
                "evidence": [{"page": 3, "text_ids": [l3_cam], "region_ids": [r3_id]}],
            },
        ],
        "facts": [
            {
                "subject": "e0",
                "predicate": "connected_to",
                "object": "e1",
                "evidence": [{"page": 3, "text_ids": [l3_cam], "region_ids": [r3_id]}],
            }
        ],
    }

    async def fake_text_remap(system, payload, *, root, stage):
        if stage == "text_extraction":
            return other_product_raw
        return {
            "entities": [
                {"key": e["key"], "accepted": True, "reason": "ok"} for e in payload["entities"]
            ],
            "facts": [{"index": 0, "supported": True, "reason": "ok"}],
        }

    remap_client = SimpleNamespace(
        request=AsyncMock(return_value={"observations": [], "labels": [1]}),
        request_text=fake_text_remap,
        settings=None,
    )
    remap_res = await extract(bundle, parts_case, remap_client, out)
    assert remap_res["entities"][0]["canonical_name"] == "TestDrone X1"
    remapped_keys = {e["key"] for e in remap_res["entities"][1:]}
    assert remapped_keys == {"e1", "e3"}
    assert remap_res["facts"][0]["proposal"]["subject"] == "e3"
    assert remap_res["facts"][0]["proposal"]["object"] == "e1"
    validate_result(bundle, parts_case, remap_res, remap_res["review"]["policy"], root=out)


async def test_vector_index_uses_embed_batch_and_skips_unchanged_source(tmp_path, monkeypatch):
    bdir = tmp_path / "upstream"
    _write_synthetic_drone_bundle(bdir)
    artifacts_root = tmp_path / "runs"
    source_root = artifacts_root / "x1/source"
    bundle = prepare_from_bundle(bdir, source_root, model_slug="testdrone-x1")
    manual = bundle["manuals"][0]
    sec_case = next(c for c in bundle["cases"] if c["kind"] == "section")
    p4 = manual["pages"]["4"]
    l4 = next(
        r["id"].rsplit(":", 1)[-1]
        for r in p4["lines"]
        if "O3 video transmission" in r["text"]
    )

    async def run_extract(case, entities, facts):
        async def fake_text(system, payload, *, root, stage):
            if stage == "text_extraction":
                return {"entities": entities, "facts": facts}
            return {
                "entities": [{"key": e["key"], "accepted": True, "reason": "ok"} for e in entities],
                "facts": [
                    {"index": i, "supported": True, "reason": "ok"} for i in range(len(facts))
                ],
            }

        client = SimpleNamespace(
            request=AsyncMock(return_value={"observations": [], "labels": [1]}),
            request_text=fake_text,
            settings=None,
        )
        return await extract(bundle, case, client, source_root)

    sec_res = await run_extract(
        sec_case,
        [
            {
                "key": "e1",
                "surface_text": "O3 video transmission",
                "entity_type": "technology",
                "evidence": [{"page": 4, "text_ids": [l4]}],
            }
        ],
        [
            {
                "subject": "e0",
                "predicate": "uses",
                "object": "e1",
                "evidence": [{"page": 4, "text_ids": [l4]}],
            }
        ],
    )
    cases_output = {sec_case["id"]: sec_res}
    for c in bundle["cases"]:
        if c["id"] not in cases_output:
            cases_output[c["id"]] = await run_extract(c, [], [])

    store = _InMemoryDocGraphStore(artifacts_root, "x1/source", bundle, {"cases": cases_output})
    import app.services.document_graph.semantic as sem_mod

    monkeypatch.setattr(
        sem_mod,
        "verify",
        lambda s, sid: {"verified": True, "build_id": s.build_id},
    )

    class _BatchTrackingEmbedding(_FakeSemanticEmbedding):
        def __init__(self):
            self.batch_calls: list[int] = []
            self.single_calls = 0

        def embed(self, text: str) -> list[float]:
            self.single_calls += 1
            return super().embed(text)

        def embed_batch(self, texts: list[str]) -> list[list[float]]:
            self.batch_calls.append(len(texts))
            return [super(_BatchTrackingEmbedding, self).embed(t) for t in texts]

    emb = _BatchTrackingEmbedding()
    vidx = DocumentGraphVectorIndex("memory://batch-skip-test", "test_batch_skip", emb)

    first = vidx.sync_source(store, manual["id"])
    assert first["skipped"] is False
    assert first["entities_indexed"] == 2
    assert first["facts_indexed"] == 1
    assert emb.batch_calls == [3]
    assert emb.single_calls == 0

    second = vidx.sync_source(store, manual["id"])
    assert second["skipped"] is True
    assert emb.batch_calls == [3]

    forced = vidx.sync_source(store, manual["id"], force=True)
    assert forced["skipped"] is False
    assert emb.batch_calls == [3, 3]
