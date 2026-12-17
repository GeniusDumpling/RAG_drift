"""Consume upstream drone_documents artifacts (bundle or PostgreSQL) without historical captions."""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from app.services.video_graph.identity import stable_hash

from .router import build_cases
from .source import (
    PREPARE_VERSION,
    add_asset,
    extract_page_lines,
    extract_page_regions,
    load_bundle,
    normalized_box,
    read_json,
    save_json,
    sha256,
)

UPSTREAM_VERSION = "document-upstream-v1"
CAPTION_ELEMENT_TYPE = "figure_description"
ALLOWED_GRAPH_DOCUMENT_TYPES = ("user_manual",)
PDF_MIME_TYPE = "application/pdf"


def _normalize_document_types(
    document_types: list[str] | tuple[str, ...] | None,
) -> tuple[str, ...]:
    if not document_types:
        return ALLOWED_GRAPH_DOCUMENT_TYPES
    normalized = [str(dt).strip() for dt in document_types if str(dt).strip()]
    if not normalized:
        return ALLOWED_GRAPH_DOCUMENT_TYPES
    unsupported = [dt for dt in normalized if dt not in ALLOWED_GRAPH_DOCUMENT_TYPES]
    if unsupported:
        raise ValueError(
            f"多模态文档构图管线仅支持 {ALLOWED_GRAPH_DOCUMENT_TYPES} 类型的 PDF 文档，"
            f"不支持: {unsupported}"
        )
    return tuple(sorted(set(normalized)))


def _discover_bundle_dirs(bundle_dir: Path) -> list[Path]:
    if (bundle_dir / "documents.jsonl").is_file():
        return [bundle_dir]
    docs_root = bundle_dir / "documents"
    if docs_root.is_dir():
        return sorted(
            child
            for child in docs_root.iterdir()
            if child.is_dir() and (child / "documents.jsonl").is_file()
        )
    return sorted(
        child
        for child in bundle_dir.iterdir()
        if child.is_dir() and (child / "documents.jsonl").is_file()
    )


def _psycopg_dsn(database_url: str) -> str:
    if database_url.startswith("postgresql+"):
        return "postgresql://" + database_url.split("://", 1)[1]
    return database_url


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def _resolve_upstream_asset(
    storage_key: str,
    expected_sha256: str,
    *,
    allowed_roots: list[Path],
) -> bytes:
    stored = Path(storage_key)
    resolved_roots = [r.resolve() for r in allowed_roots if r is not None]
    candidates: list[Path] = []
    if stored.is_absolute():
        candidates.append(stored.resolve())
    else:
        for root in resolved_roots:
            candidates.append((root / stored).resolve())

    # Also support remapping an absolute path recorded on another host under allowed_roots
    if stored.is_absolute() and len(resolved_roots) >= 2:
        source_root = resolved_roots[1]
        target_root = resolved_roots[0]
        if stored.resolve().is_relative_to(source_root):
            candidates.insert(
                0, (target_root / stored.resolve().relative_to(source_root)).resolve()
            )

    for candidate in candidates:
        if any(candidate.is_relative_to(r) for r in resolved_roots) and candidate.is_file():
            raw = candidate.read_bytes()
            if sha256(raw) != expected_sha256:
                raise ValueError(f"上游资产校验损坏: {expected_sha256}")
            return raw
    raise ValueError(f"上游资产路径不存在或越界: {storage_key}")


def _filter_non_caption_elements(elements: list[dict]) -> tuple[list[dict], int]:
    """Enforce document_graph iron rule: never feed historical VLM captions as graph source."""
    kept = []
    excluded = 0
    for elem in elements:
        if elem.get("element_type") == CAPTION_ELEMENT_TYPE:
            excluded += 1
            continue
        kept.append(elem)
    return kept, excluded


def _choose_page_section(page_elements: list[dict], fallback_title: str) -> str:
    sections = [
        (e.get("section_path") or "").strip()
        for e in sorted(page_elements, key=lambda x: x.get("reading_order", 0))
        if (e.get("section_path") or "").strip()
    ]
    if not sections:
        return fallback_title
    # Prefer the most specific (longest / most frequent non-root) section on the page
    non_root = [s for s in sections if "/" in s] or sections
    counts = Counter(non_root)
    return max(non_root, key=lambda s: (counts[s], len(s)))


def _materialize_from_records(
    *,
    records: list[dict[str, Any]],
    assets_by_id: dict[str, dict],
    models_by_slug: dict[str, dict],
    output: Path,
    allowed_roots_fn,
    config_payload: Any,
    page_numbers: list[int] | None = None,
    include_general: bool = True,
    skipped_documents: list[dict[str, Any]] | None = None,
) -> dict:
    import pymupdf

    root = Path(output)
    config_hash = stable_hash(
        [PREPARE_VERSION, UPSTREAM_VERSION, pymupdf.VersionBind, config_payload]
    )
    if (root / "source.json").exists():
        existing = load_bundle(root)
        if existing["config_hash"] != config_hash:
            raise ValueError("上游来源或构图路由规则已变，请使用新的输出目录")
        return existing
    if root.exists() and any(root.iterdir()):
        plan = root / "prepare.plan.json"
        if not plan.exists() or read_json(plan).get("config_hash") != config_hash:
            raise ValueError("未完成准备目录的上游来源/规则不同，请使用新目录")

    root.mkdir(parents=True, exist_ok=True)
    save_json(root / "prepare.plan.json", dict(config_hash=config_hash))
    bundle: dict[str, Any] = dict(
        format_version=1,
        config_hash=config_hash,
        manuals=[],
        cases=[],
        skipped_pages=[],
        skipped_documents=list(skipped_documents or []),
        assets={},
    )
    selected_pages = set(page_numbers) if page_numbers else None
    seen_source_ids: set[str] = set()

    for idx, rec in enumerate(records, 1):
        doc = rec["document"]
        proc = rec["processing"]
        rec_assets = rec.get("assets_by_id") or assets_by_id
        if doc.get("document_type") not in ALLOWED_GRAPH_DOCUMENT_TYPES:
            bundle["skipped_documents"].append(
                dict(
                    document_id=doc.get("id"),
                    title=doc.get("title"),
                    document_type=doc.get("document_type"),
                    reason="non_user_manual_document_type",
                )
            )
            continue

        src_asset = rec_assets.get(doc.get("source_asset_id"))
        if (
            not src_asset
            or src_asset.get("mime_type") != PDF_MIME_TYPE
            or not str(src_asset.get("storage_key") or "").lower().endswith(".pdf")
        ):
            bundle["skipped_documents"].append(
                dict(
                    document_id=doc.get("id"),
                    title=doc.get("title"),
                    document_type=doc.get("document_type"),
                    reason="non_pdf_asset",
                )
            )
            continue

        source_id = src_asset["sha256"]
        if source_id in seen_source_ids:
            bundle["skipped_documents"].append(
                dict(
                    document_id=doc.get("id"),
                    title=doc.get("title"),
                    document_type=doc.get("document_type"),
                    source_id=source_id,
                    reason="duplicate_source_sha256",
                )
            )
            continue

        allowed_roots = allowed_roots_fn(rec)
        pdf_raw = _resolve_upstream_asset(
            src_asset["storage_key"], src_asset["sha256"], allowed_roots=allowed_roots
        )
        if not pdf_raw.startswith(b"%PDF-"):
            bundle["skipped_documents"].append(
                dict(
                    document_id=doc.get("id"),
                    title=doc.get("title"),
                    document_type=doc.get("document_type"),
                    source_id=source_id,
                    reason="invalid_pdf_header",
                )
            )
            continue

        seen_source_ids.add(source_id)
        pdf_asset = add_asset(root, pdf_raw, ".pdf", "application/pdf")
        bundle["assets"][pdf_asset["id"]] = pdf_asset
        source_id = src_asset["sha256"]

        model_slugs = rec.get("model_slugs") or []
        primary_model = models_by_slug.get(model_slugs[0]) if model_slugs else None
        brand = (primary_model or {}).get("manufacturer") or "DJI"
        model_name = (primary_model or {}).get("name") or doc["title"]
        language = (
            "zh-Hans"
            if any(p.get("language_state") in {"zh", "mixed", "zh-Hans"} for p in rec["pages"])
            else "en"
        )

        filtered_elements, excluded_captions = _filter_non_caption_elements(rec["elements"])
        chunks = [c for c in rec["chunks"] if c.get("chunk_type") != CAPTION_ELEMENT_TYPE]

        # Build element_id -> chunk_ids mapping
        elem_to_chunks: dict[str, list[str]] = {}
        for chunk in chunks:
            for eid in chunk.get("element_ids") or []:
                elem_to_chunks.setdefault(eid, []).append(chunk["id"])

        # Group non-caption elements by source_page_no
        elements_by_page: dict[int, list[dict]] = {}
        for elem in filtered_elements:
            for reg in elem.get("regions") or []:
                pno = int(reg["source_page_no"])
                elements_by_page.setdefault(pno, []).append(elem)

        with pymupdf.open(stream=pdf_raw, filetype="pdf") as pdf:
            document: dict[str, Any] = dict(
                id=source_id,
                brand=brand,
                model=model_name,
                title=doc["title"],
                language=language,
                manual_version=doc.get("official_version") or "1.0",
                manual_date=str(doc.get("published_at") or ""),
                date_basis="upstream_metadata",
                source_url=doc.get("source_url") or "",
                sha256=source_id,
                pdf_pages=len(pdf),
                pdf_asset_id=pdf_asset["id"],
                pages={},
                upstream=dict(
                    source_mode=rec["source_mode"],
                    document_version_id=doc["id"],
                    document_type=doc.get("document_type"),
                    processing_id=proc["id"],
                    parser_version=proc.get("parser_version"),
                    model_slugs=model_slugs,
                    bundle_dir=rec.get("bundle_dir"),
                    excluded_caption_elements=excluded_captions,
                ),
            )

            upstream_pages = sorted(rec["pages"], key=lambda p: int(p["source_page_no"]))
            for upage in upstream_pages:
                pno = int(upage["source_page_no"])
                if selected_pages is not None and pno not in selected_pages:
                    continue
                if selected_pages is None and not upage.get("included", True):
                    continue
                if not 1 <= pno <= len(pdf):
                    continue

                pdf_page = pdf[pno - 1]
                page_id = f"{source_id[:16]}:p{pno}"
                width, height = pdf_page.rect.width, pdf_page.rect.height

                render_asset_id = upage.get("render_asset_id")
                if render_asset_id and render_asset_id in rec_assets:
                    r_meta = rec_assets[render_asset_id]
                    full_raw = _resolve_upstream_asset(
                        r_meta["storage_key"], r_meta["sha256"], allowed_roots=allowed_roots
                    )
                else:
                    full_raw = pdf_page.get_pixmap(
                        matrix=pymupdf.Matrix(1.6, 1.6), alpha=False
                    ).tobytes("png")
                full = add_asset(root, full_raw, ".png", "image/png")
                bundle["assets"][full["id"]] = full

                lines = extract_page_lines(pdf_page, page_id)
                page_elems = elements_by_page.get(pno, [])
                sec_path = _choose_page_section(page_elems, doc["title"])
                page_chunk_ids = list(
                    dict.fromkeys(
                        cid for elem in page_elems for cid in elem_to_chunks.get(elem["id"], [])
                    )
                )

                # Reuse upstream figure crops (pixels + bbox only, NEVER descriptions),
                # and supplement non-overlapping native vector/bitmap regions (e.g. LED tables
                # classified as table upstream) so visual evidence is never missed.
                regions: list[dict] = []
                seen_region_assets: set[str] = set()
                for elem in sorted(page_elems, key=lambda e: e.get("reading_order", 0)):
                    if elem.get("element_type") != "figure" or not elem.get("asset_id"):
                        continue
                    fig_asset_id = elem["asset_id"]
                    if fig_asset_id not in rec_assets:
                        continue
                    page_regs = [
                        r for r in (elem.get("regions") or []) if int(r["source_page_no"]) == pno
                    ]
                    if not page_regs:
                        continue
                    raw_bbox = page_regs[0]["bbox"]
                    box = pymupdf.Rect(raw_bbox) & pdf_page.rect
                    area = box.get_area() / max(1e-6, pdf_page.rect.get_area())
                    if area < 0.008 or area > 0.88:
                        continue
                    f_meta = rec_assets[fig_asset_id]
                    crop_raw = _resolve_upstream_asset(
                        f_meta["storage_key"], f_meta["sha256"], allowed_roots=allowed_roots
                    )
                    crop = add_asset(root, crop_raw, ".png", f_meta.get("mime_type", "image/png"))
                    if crop["id"] in seen_region_assets:
                        continue
                    seen_region_assets.add(crop["id"])
                    bundle["assets"][crop["id"]] = crop
                    regions.append(
                        dict(
                            id=f"{page_id}:r{len(regions)}",
                            bbox=normalized_box(box, pdf_page.rect),
                            asset_id=crop["id"],
                        )
                    )

                proxy_bundle: dict[str, Any] = {"assets": {}}
                native_regions, fallback = extract_page_regions(
                    pdf_page, root, proxy_bundle, page_id
                )
                for cand in native_regions:
                    cb = cand["bbox"]
                    c_area = max(1e-6, (cb[2] - cb[0]) * (cb[3] - cb[1]))
                    overlaps_existing = any(
                        (
                            max(0.0, min(cb[2], eb[2]) - max(cb[0], eb[0]))
                            * max(0.0, min(cb[3], eb[3]) - max(cb[1], eb[1]))
                            / c_area
                        )
                        >= 0.5
                        for eb in (r["bbox"] for r in regions)
                    )
                    if overlaps_existing or cand["asset_id"] in seen_region_assets:
                        continue
                    seen_region_assets.add(cand["asset_id"])
                    bundle["assets"][cand["asset_id"]] = proxy_bundle["assets"][cand["asset_id"]]
                    regions.append(
                        dict(
                            id=f"{page_id}:r{len(regions)}",
                            bbox=cb,
                            asset_id=cand["asset_id"],
                        )
                    )

                document["pages"][str(pno)] = dict(
                    id=page_id,
                    number=pno,
                    width=width,
                    height=height,
                    asset_id=full["id"],
                    lines=lines,
                    regions=regions,
                    geometry_fallback=fallback,
                    section_path=sec_path,
                    parent_chunk_ids=page_chunk_ids,
                )

        if not document["pages"]:
            continue
        cases, skipped = build_cases(document, include_general=include_general)
        bundle["manuals"].append(document)
        bundle["cases"].extend(cases)
        for row in skipped:
            bundle["skipped_pages"].append({"source_id": source_id, "model": model_name, **row})
        if len(records) > 1:
            print(
                f"[prepare] {idx}/{len(records)} {model_name} "
                f"({len(document['pages'])} pages, {len(cases)} windows)",
                file=sys.stderr,
                flush=True,
            )

    if not bundle["manuals"]:
        raise ValueError("上游来源中未找到可构图的 PDF 手册或页面")
    bundle["source_hash"] = stable_hash(bundle)
    save_json(root / "source.json", bundle)
    return load_bundle(root)


def prepare_from_bundle(
    bundle_dir: Path | str,
    output: Path | str,
    *,
    model_slug: str | None = None,
    document_ids: list[str] | None = None,
    document_types: list[str] | tuple[str, ...] | None = ALLOWED_GRAPH_DOCUMENT_TYPES,
    page_numbers: list[int] | None = None,
    include_general: bool = True,
) -> dict:
    """Prepare a document_graph source bundle of PDF user manuals from drone_documents."""
    bdir = Path(bundle_dir).resolve()
    target_doc_ids = set(document_ids) if document_ids else None
    target_types = set(_normalize_document_types(document_types))

    models_by_slug: dict[str, dict] = {}
    records: list[dict[str, Any]] = []
    skipped_documents: list[dict[str, Any]] = []

    for sub in _discover_bundle_dirs(bdir):
        docs = _read_jsonl(sub / "documents.jsonl")
        if not docs:
            continue
        matched_docs = []
        for doc in docs:
            if target_doc_ids and doc["id"] not in target_doc_ids:
                continue
            slugs = doc.get("model_slugs") or []
            if model_slug and model_slug not in slugs:
                continue
            if doc.get("document_type") not in target_types:
                skipped_documents.append(
                    dict(
                        document_id=doc.get("id"),
                        title=doc.get("title"),
                        document_type=doc.get("document_type"),
                        reason="non_user_manual_document_type",
                    )
                )
                continue
            matched_docs.append(doc)
        if not matched_docs:
            continue

        for m in _read_jsonl(sub / "models.jsonl"):
            models_by_slug.setdefault(m["slug"], m)
        sub_assets = {row["id"]: row for row in _read_jsonl(sub / "assets.jsonl")}
        pages = _read_jsonl(sub / "pages.jsonl")
        elements = _read_jsonl(sub / "elements.jsonl")
        chunks = _read_jsonl(sub / "chunks.jsonl")

        for doc in matched_docs:
            pid = doc["processing_id"]
            slugs = doc.get("model_slugs") or []
            records.append(
                dict(
                    source_mode="drone_bundle",
                    bundle_dir=str(sub),
                    assets_by_id=sub_assets,
                    document=doc,
                    processing=dict(
                        id=pid,
                        parser_version=doc.get("parser_version"),
                        artifact_root=str(sub),
                    ),
                    model_slugs=slugs,
                    pages=[p for p in pages if p["processing_id"] == pid],
                    elements=[e for e in elements if e["processing_id"] == pid],
                    chunks=[c for c in chunks if c["processing_id"] == pid],
                )
            )

    return _materialize_from_records(
        records=records,
        assets_by_id={},
        models_by_slug=models_by_slug,
        output=Path(output),
        allowed_roots_fn=lambda rec: [Path(rec["bundle_dir"]).resolve()],
        config_payload=dict(
            mode="drone_bundle",
            bundle_dir=str(bdir),
            model_slug=model_slug,
            document_ids=sorted(document_ids or []),
            document_types=sorted(target_types),
            pdf_only=True,
            page_numbers=sorted(page_numbers or []),
            include_general=include_general,
        ),
        page_numbers=page_numbers,
        include_general=include_general,
        skipped_documents=skipped_documents,
    )


def prepare_from_postgres(
    database_url: str,
    output: Path | str,
    *,
    artifacts_root: Path | str | None = None,
    source_root: Path | str | None = None,
    model_slug: str | None = None,
    document_ids: list[str] | None = None,
    document_types: list[str] | tuple[str, ...] | None = ALLOWED_GRAPH_DOCUMENT_TYPES,
    page_numbers: list[int] | None = None,
    include_general: bool = True,
) -> dict:
    """Prepare a document_graph source bundle of PDF user manuals from PostgreSQL."""
    import psycopg
    from psycopg.rows import dict_row

    target_types = set(_normalize_document_types(document_types))
    records: list[dict[str, Any]] = []
    skipped_documents: list[dict[str, Any]] = []
    assets_by_id: dict[str, dict] = {}
    models_by_slug: dict[str, dict] = {}

    with psycopg.connect(
        _psycopg_dsn(database_url), row_factory=dict_row, connect_timeout=10
    ) as conn:
        for m in conn.execute("SELECT id, slug, name, manufacturer FROM drone_models").fetchall():
            models_by_slug[m["slug"]] = {**m, "id": str(m["id"])}

        doc_rows = conn.execute(
            """
            SELECT d.id, d.document_key, d.title, d.document_type, d.official_version,
                   d.published_at, d.source_url, d.source_asset_id, d.active_processing_id,
                   p.parser_version, p.artifact_root
            FROM document_versions d
            JOIN document_processings p ON p.id = d.active_processing_id
            WHERE d.active_processing_id IS NOT NULL
            ORDER BY d.id
            """
        ).fetchall()

        target_doc_ids = set(document_ids) if document_ids else None

        for doc in doc_rows:
            doc_id = str(doc["id"])
            if target_doc_ids and doc_id not in target_doc_ids:
                continue
            slug_rows = conn.execute(
                """
                SELECT m.slug FROM document_model_links l
                JOIN drone_models m ON m.id = l.model_id
                WHERE l.document_version_id = %s
                ORDER BY m.slug
                """,
                (doc["id"],),
            ).fetchall()
            slugs = [r["slug"] for r in slug_rows]
            if model_slug and model_slug not in slugs:
                continue
            if target_types and doc.get("document_type") not in target_types:
                skipped_documents.append(
                    dict(
                        document_id=doc_id,
                        title=doc.get("title"),
                        document_type=doc.get("document_type"),
                        reason="non_user_manual_document_type",
                    )
                )
                continue

            pid = doc["active_processing_id"]
            page_rows = conn.execute(
                """
                SELECT id, processing_id, source_page_no, printed_page_label, width, height,
                       rotation, language_state, included, inclusion_reason, render_asset_id
                FROM document_pages
                WHERE processing_id = %s
                ORDER BY source_page_no
                """,
                (pid,),
            ).fetchall()

            # SQL-level enforcement: explicitly exclude historical VLM captions
            elem_rows = conn.execute(
                """
                SELECT e.id, e.processing_id, e.element_type, e.reading_order, e.section_path,
                       e.language, e.text, e.asset_id,
                       COALESCE((
                           SELECT jsonb_agg(jsonb_build_object(
                               'page_id', p.id::text,
                               'source_page_no', p.source_page_no,
                               'bbox', r.bbox
                           ) ORDER BY p.source_page_no, r.region_index)
                           FROM element_regions r
                           JOIN document_pages p ON p.id = r.page_id
                           WHERE r.element_id = e.id
                       ), '[]'::jsonb) AS regions
                FROM document_elements e
                WHERE e.processing_id = %s AND e.element_type <> %s
                ORDER BY e.reading_order
                """,
                (pid, CAPTION_ELEMENT_TYPE),
            ).fetchall()

            chunk_rows = conn.execute(
                """
                SELECT c.id, c.processing_id, c.chunk_index, c.chunk_type, c.section_path,
                       c.display_text, c.content_hash, c.index_language,
                       COALESCE((
                           SELECT jsonb_agg(ce.element_id::text ORDER BY ce.sequence_no)
                           FROM chunk_elements ce
                           WHERE ce.chunk_id = c.id
                       ), '[]'::jsonb) AS element_ids
                FROM content_chunks c
                WHERE c.processing_id = %s AND c.chunk_type <> %s
                ORDER BY c.chunk_index
                """,
                (pid, CAPTION_ELEMENT_TYPE),
            ).fetchall()

            asset_ids = {doc["source_asset_id"]}
            asset_ids.update(p["render_asset_id"] for p in page_rows if p.get("render_asset_id"))
            asset_ids.update(e["asset_id"] for e in elem_rows if e.get("asset_id"))
            if asset_ids:
                a_rows = conn.execute(
                    "SELECT id, sha256, storage_key, mime_type, bytes "
                    "FROM file_assets WHERE id = ANY(%s)",
                    (list(asset_ids),),
                ).fetchall()
                for a in a_rows:
                    assets_by_id[str(a["id"])] = {**a, "id": str(a["id"])}

            records.append(
                dict(
                    source_mode="drone_postgres",
                    bundle_dir=None,
                    document={
                        "id": doc_id,
                        "document_key": doc["document_key"],
                        "title": doc["title"],
                        "document_type": doc["document_type"],
                        "official_version": doc["official_version"],
                        "published_at": doc["published_at"],
                        "source_url": doc["source_url"],
                        "source_asset_id": str(doc["source_asset_id"]),
                    },
                    processing={
                        "id": str(pid),
                        "parser_version": doc["parser_version"],
                        "artifact_root": doc["artifact_root"],
                    },
                    model_slugs=slugs,
                    pages=[
                        {
                            **p,
                            "id": str(p["id"]),
                            "processing_id": str(p["processing_id"]),
                            "render_asset_id": (
                                str(p["render_asset_id"]) if p.get("render_asset_id") else None
                            ),
                        }
                        for p in page_rows
                    ],
                    elements=[
                        {
                            **e,
                            "id": str(e["id"]),
                            "processing_id": str(e["processing_id"]),
                            "asset_id": str(e["asset_id"]) if e.get("asset_id") else None,
                        }
                        for e in elem_rows
                    ],
                    chunks=[
                        {
                            **c,
                            "id": str(c["id"]),
                            "processing_id": str(c["processing_id"]),
                        }
                        for c in chunk_rows
                    ],
                )
            )

    def _allowed_roots(rec: dict) -> list[Path]:
        roots = []
        if artifacts_root is not None:
            roots.append(Path(artifacts_root))
        elif rec["processing"].get("artifact_root"):
            roots.append(Path(rec["processing"]["artifact_root"]))
        if source_root is not None:
            roots.append(Path(source_root))
        return roots

    return _materialize_from_records(
        records=records,
        assets_by_id=assets_by_id,
        models_by_slug=models_by_slug,
        output=Path(output),
        allowed_roots_fn=_allowed_roots,
        config_payload=dict(
            mode="drone_postgres",
            model_slug=model_slug,
            document_ids=sorted(document_ids or []),
            document_types=sorted(target_types),
            pdf_only=True,
            page_numbers=sorted(page_numbers or []),
            include_general=include_general,
        ),
        page_numbers=page_numbers,
        include_general=include_general,
        skipped_documents=skipped_documents,
    )


def fetch_parent_chunks_from_bundle(
    bundle_dir: Path | str,
    *,
    document_sha256: str,
    pages: list[int],
    section_path: str | None = None,
    chunk_ids: list[str] | None = None,
    limit: int = 4,
) -> list[dict]:
    """Hydrate parent section chunks from a local tools/drone_documents bundle or batch root."""
    bdir = Path(bundle_dir)
    if not bdir.is_dir():
        return []
    direct = bdir / "documents" / f"pdf-{document_sha256}"
    if (bdir / "documents.jsonl").is_file():
        candidates = [bdir]
    elif (direct / "documents.jsonl").is_file():
        candidates = [direct]
    else:
        candidates = _discover_bundle_dirs(bdir)

    matched_sub: Path | None = None
    matched_doc: dict | None = None
    for sub in candidates:
        assets = {a["id"]: a for a in _read_jsonl(sub / "assets.jsonl")}
        docs = _read_jsonl(sub / "documents.jsonl")
        matched_doc = next(
            (
                d
                for d in docs
                if assets.get(d["source_asset_id"], {}).get("sha256") == document_sha256
            ),
            None,
        )
        if matched_doc is not None:
            matched_sub = sub
            break
    if not matched_doc or matched_sub is None:
        return []
    pid = matched_doc["processing_id"]
    chunks = [
        c
        for c in _read_jsonl(matched_sub / "chunks.jsonl")
        if c["processing_id"] == pid and c.get("chunk_type") != CAPTION_ELEMENT_TYPE
    ]
    return _rank_parent_chunks(
        chunks, pages=pages, section_path=section_path, chunk_ids=chunk_ids, limit=limit
    )


try:
    import psycopg as _psycopg_mod

    _REAL_PSYCOPG_CONNECT = _psycopg_mod.connect
except ImportError:
    _REAL_PSYCOPG_CONNECT = None


def fetch_parent_chunks_from_postgres(
    database_url: str,
    *,
    document_sha256: str,
    pages: list[int],
    section_path: str | None = None,
    chunk_ids: list[str] | None = None,
    limit: int = 4,
    chunks_cache: dict[str, list[dict]] | None = None,
) -> list[dict]:
    """Hydrate parent section chunks from the drone_documents PostgreSQL database."""
    if chunks_cache is not None and document_sha256 in chunks_cache:
        chunks = chunks_cache[document_sha256]
    else:
        import psycopg
        from psycopg.rows import dict_row

        if _REAL_PSYCOPG_CONNECT is not None and psycopg.connect is _REAL_PSYCOPG_CONNECT:
            from sqlalchemy import text
            from sqlalchemy.engine import make_url

            from app.services.graph_storage import get_shared_sync_engine

            sync_url = (
                make_url(database_url)
                .set(drivername="postgresql+psycopg")
                .render_as_string(hide_password=False)
            )
            engine = get_shared_sync_engine(sync_url)
            with engine.connect() as conn:
                rows = (
                    conn.execute(
                        text(
                            """
                            SELECT c.id, c.chunk_index, c.chunk_type, c.section_path,
                                   c.display_text, c.metadata_json
                            FROM content_chunks c
                            JOIN document_versions d ON d.active_processing_id = c.processing_id
                            JOIN file_assets a ON a.id = d.source_asset_id
                            WHERE a.sha256 = :sha AND c.chunk_type <> :caption
                            ORDER BY c.chunk_index
                            """
                        ),
                        {"sha": document_sha256, "caption": CAPTION_ELEMENT_TYPE},
                    )
                    .mappings()
                    .all()
                )
            chunks = [{**dict(r), "id": str(r["id"])} for r in rows]
        else:
            with psycopg.connect(
                _psycopg_dsn(database_url), row_factory=dict_row, connect_timeout=10
            ) as conn:
                rows = conn.execute(
                    """
                    SELECT c.id, c.chunk_index, c.chunk_type, c.section_path,
                           c.display_text, c.metadata_json
                    FROM content_chunks c
                    JOIN document_versions d ON d.active_processing_id = c.processing_id
                    JOIN file_assets a ON a.id = d.source_asset_id
                    WHERE a.sha256 = %s AND c.chunk_type <> %s
                    ORDER BY c.chunk_index
                    """,
                    (document_sha256, CAPTION_ELEMENT_TYPE),
                ).fetchall()
            chunks = [{**r, "id": str(r["id"])} for r in rows]
        if chunks_cache is not None:
            chunks_cache[document_sha256] = chunks
    return _rank_parent_chunks(
        chunks, pages=pages, section_path=section_path, chunk_ids=chunk_ids, limit=limit
    )


def _rank_parent_chunks(
    chunks: list[dict],
    *,
    pages: list[int],
    section_path: str | None,
    chunk_ids: list[str] | None,
    limit: int,
) -> list[dict]:
    wanted_pages = set(int(p) for p in pages)
    wanted_ids = set(chunk_ids or [])
    scored: list[tuple[tuple[int, int, int, int], dict]] = []
    for chunk in chunks:
        meta = chunk.get("metadata_json") or {}
        c_pages = [int(p) for p in (meta.get("source_pages") or [])]
        id_hit = int(chunk["id"] in wanted_ids)
        page_overlap = len(wanted_pages & set(c_pages))
        sec_hit = int(bool(section_path and chunk.get("section_path") == section_path))
        if not id_hit and not page_overlap and not sec_hit:
            continue
        scored.append(
            (
                (id_hit, page_overlap, sec_hit, -int(chunk.get("chunk_index", 0))),
                dict(
                    chunk_id=chunk["id"],
                    chunk_index=chunk.get("chunk_index"),
                    chunk_type=chunk.get("chunk_type"),
                    section_path=chunk.get("section_path") or "",
                    pages=c_pages,
                    display_text=chunk.get("display_text") or "",
                ),
            )
        )
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [row for _, row in scored[:limit]]
