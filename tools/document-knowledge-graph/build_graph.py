#!/usr/bin/env python3
"""Build and verify source-grounded multimodal graphs from fixed technical manual pages."""

import argparse
import asyncio
import json
import sys
from collections import Counter
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]

from app.core.config import Settings  # noqa: E402
from app.services.document_graph.pipeline import run_pipeline  # noqa: E402
from app.services.document_graph.queries import retrieve, verify  # noqa: E402
from app.services.document_graph.semantic import (  # noqa: E402
    DocumentGraphVectorIndex,
    hybrid_retrieve,
)
from app.services.document_graph.source import prepare  # noqa: E402
from app.services.document_graph.storage import DocumentGraphStore  # noqa: E402
from app.services.document_graph.upstream import (  # noqa: E402
    prepare_from_bundle,
    prepare_from_postgres,
)
from app.services.embeddings import build_embedding_service  # noqa: E402


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--env-file", type=Path, help="文档连接配置；模型配置仍读取项目 .env")
    sub = p.add_subparsers(dest="command", required=True)
    prep = sub.add_parser("prepare")
    prep.add_argument("--selection", type=Path, required=True)
    prep.add_argument("--output", type=Path, required=True)
    prep.add_argument("--source-root", type=Path, default=ROOT)

    up = sub.add_parser(
        "prepare-upstream", help="从 drone_documents 数据包或 PostgreSQL 准备来源包"
    )
    up_src = up.add_mutually_exclusive_group(required=True)
    up_src.add_argument("--drone-bundle", type=Path, help="drone_documents 输出数据包目录")
    up_src.add_argument("--database-url", help="drone_documents PostgreSQL 连接串")
    up.add_argument("--output", type=Path, required=True)
    up.add_argument("--artifacts-root", type=Path, help="PostgreSQL 模式下文档资产根目录")
    up.add_argument("--source-root", type=Path, help="PostgreSQL 模式下原始路径重映射前缀")
    up.add_argument("--model", dest="model_slug", help="按机型 slug 过滤，如 air-2s")
    up.add_argument(
        "--document-type",
        action="append",
        dest="document_types",
        help="文档类型过滤（默认且仅允许 user_manual PDF）",
    )
    up.add_argument("--pages", type=int, nargs="+", help="仅处理指定物理页码")
    up.add_argument(
        "--skip-general", action="store_true", help="跳过普通 section 页，只保留结构化/视觉页"
    )

    run = sub.add_parser("pipeline")
    run.add_argument("--source-bundle", type=Path, required=True)
    run.add_argument("--report", type=Path, required=True)
    run.add_argument("--response-cache", type=Path, required=True)
    run.add_argument("--retry-failed", action="store_true")
    run.add_argument("--cache-only", action="store_true")
    run.add_argument("--dry-run", action="store_true")

    idx = sub.add_parser("index-vectors", help="同步有效文档图谱实体与事实到 Qdrant 语义索引")
    idx.add_argument("--source-id", help="仅同步指定手册 SHA-256（或统一模式 source_id）")
    idx.add_argument("--qdrant-url", help="覆盖 DOCUMENT_GRAPH_QDRANT_URL")
    idx.add_argument("--collection", help="覆盖 DOCUMENT_GRAPH_QDRANT_COLLECTION")
    idx.add_argument("--unified", action="store_true", help="同步统一图谱 KGEntity/KGFact")
    idx.add_argument("--force", action="store_true", help="强制全量重建语义索引，不跳过已存在版本")

    hq = sub.add_parser("hybrid-query", help="执行 Qdrant 语义 + Neo4j 子图扩展 + 父块回源检索")
    hq.add_argument("--q", default="")
    hq.add_argument("--source-id")
    hq.add_argument("--limit", type=int, default=10)
    hq.add_argument("--qdrant-url")
    hq.add_argument("--collection")
    hq.add_argument("--database-url", help="PostgreSQL drone_documents 连接串，用于回源父块")
    hq.add_argument("--drone-bundle", type=Path, help="本地 drone_documents 目录，用于回源父块")
    hq.add_argument("--no-expand", action="store_true")
    hq.add_argument("--no-hydrate", action="store_true")

    for name in ["query", "verify", "withdraw", "restore"]:
        cmd = sub.add_parser(name)
        cmd.add_argument("--source-id", required=name not in {"query", "verify"})
        if name == "query":
            cmd.add_argument("--q", default="")
            cmd.add_argument("--limit", type=int, default=10)
    return p


def _build_vector_index(settings, qdrant_url=None, collection=None):
    url = qdrant_url or settings.document_graph_qdrant_url or settings.qdrant_url
    col = collection or settings.document_graph_qdrant_collection
    embedding = build_embedding_service(settings)
    return DocumentGraphVectorIndex(url, col, embedding)


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        if args.command == "prepare":
            b = prepare(args.selection, args.output, source_root=args.source_root)
            result = dict(
                status="prepared",
                manuals=len(b["manuals"]),
                windows=len(b["cases"]),
                source_hash=b["source_hash"],
            )
        elif args.command == "prepare-upstream":
            if args.drone_bundle:
                b = prepare_from_bundle(
                    args.drone_bundle,
                    args.output,
                    model_slug=args.model_slug,
                    document_types=args.document_types,
                    page_numbers=args.pages,
                    include_general=not args.skip_general,
                )
            else:
                b = prepare_from_postgres(
                    args.database_url,
                    args.output,
                    artifacts_root=args.artifacts_root,
                    source_root=args.source_root,
                    model_slug=args.model_slug,
                    document_types=args.document_types,
                    page_numbers=args.pages,
                    include_general=not args.skip_general,
                )
            result = dict(
                status="prepared",
                manuals=len(b["manuals"]),
                windows=len(b["cases"]),
                skipped_pages=len(b.get("skipped_pages", [])),
                skipped_documents=len(b.get("skipped_documents", [])),
                skipped_documents_by_reason=dict(
                    Counter(d.get("reason", "unknown") for d in b.get("skipped_documents", []))
                ),
                excluded_caption_elements=sum(
                    m.get("upstream", {}).get("excluded_caption_elements", 0) for m in b["manuals"]
                ),
                source_hash=b["source_hash"],
            )
        else:
            if args.env_file and not args.env_file.is_file():
                raise ValueError("图谱配置文件不存在，拒绝回退")
            settings = (
                Settings(_env_file=(ROOT / ".env", args.env_file)) if args.env_file else Settings()
            )
            if args.command == "pipeline" and args.dry_run:
                result = asyncio.run(
                    run_pipeline(
                        settings,
                        None,
                        args.source_bundle,
                        args.report,
                        cache=args.response_cache,
                        dry_run=True,
                    )
                )
            else:
                with DocumentGraphStore(settings) as store:
                    if args.command == "pipeline":
                        store.initialize()
                        result = asyncio.run(
                            run_pipeline(
                                settings,
                                store,
                                args.source_bundle,
                                args.report,
                                cache=args.response_cache,
                                retry_failed=args.retry_failed,
                                cache_only=args.cache_only,
                            )
                        )
                    elif args.command == "index-vectors":
                        vidx = _build_vector_index(settings, args.qdrant_url, args.collection)
                        if args.unified:
                            if not args.source_id:
                                rows = store.read(
                                    "MATCH (s:KGSource) WHERE s.active_build_id IS NOT NULL "
                                    "AND NOT s.withdrawn RETURN s.id AS id ORDER BY id"
                                )
                                sids = [r["id"] for r in rows]
                            else:
                                sids = [args.source_id]
                        else:
                            if not args.source_id:
                                rows = store.read(
                                    "MATCH (s:DGManual) WHERE s.active_build_id IS NOT NULL "
                                    "AND NOT s.withdrawn RETURN s.id AS id ORDER BY id"
                                )
                                sids = [r["id"] for r in rows]
                            else:
                                sids = [args.source_id]
                        synced = []
                        total = len(sids)
                        for pos, sid in enumerate(sids, 1):
                            res = (
                                vidx.sync_unified_source(store, sid, force=args.force)
                                if args.unified
                                else vidx.sync_source(store, sid, force=args.force)
                            )
                            synced.append(res)
                            if total > 1:
                                mode = "skipped" if res.get("skipped") else "indexed"
                                print(
                                    f"[index-vectors] {pos}/{total} {sid[:12]} -> "
                                    f"entities={res['entities_indexed']} "
                                    f"facts={res['facts_indexed']} ({mode})",
                                    file=sys.stderr,
                                    flush=True,
                                )
                        result = dict(status="indexed", sources=synced)
                    elif args.command == "hybrid-query":
                        try:
                            vidx = _build_vector_index(settings, args.qdrant_url, args.collection)
                        except ValueError:
                            vidx = None
                        result = hybrid_retrieve(
                            store,
                            args.q,
                            vector_index=vidx,
                            source_id=args.source_id,
                            limit=args.limit,
                            expand_entities=not args.no_expand,
                            hydrate_parent=not args.no_hydrate,
                            document_database_url=args.database_url
                            or settings.document_database_url,
                            upstream_bundle_dir=str(args.drone_bundle)
                            if args.drone_bundle
                            else None,
                        )
                    elif args.command == "query":
                        result = retrieve(store, args.q, source_id=args.source_id, limit=args.limit)
                    elif args.command == "verify":
                        if args.source_id:
                            result = verify(store, args.source_id)
                        else:
                            rows = store.read(
                                "MATCH (s:DGManual) WHERE s.active_build_id IS NOT NULL "
                                "AND NOT coalesce(s.withdrawn, false) RETURN s.id AS id ORDER BY id"
                            )
                            results = [verify(store, r["id"]) for r in rows]
                            result = dict(
                                verified=bool(results) and all(r["verified"] for r in results),
                                total=len(results),
                                verified_count=sum(1 for r in results if r["verified"]),
                                failed=[r for r in results if not r["verified"]],
                                manuals=results,
                            )
                    else:
                        store.withdraw(args.source_id, restore=args.command == "restore")
                        if args.command == "withdraw":
                            try:
                                _build_vector_index(settings).delete_source(args.source_id)
                            except Exception:
                                pass
                        result = dict(status=args.command, source_id=args.source_id)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1 if result.get("status") == "incomplete" or result.get("verified") is False else 0
    except Exception as exc:
        err_payload: dict[str, object] = dict(status="error", error_type=type(exc).__name__)
        if isinstance(exc, httpx.HTTPStatusError):
            err_payload["http_status"] = exc.response.status_code
            reason = ""
            try:
                body = exc.response.json()
                if isinstance(body, dict):
                    reason = str(body.get("message") or body.get("code") or "")
            except Exception:
                reason = ""
            if not reason:
                reason = exc.response.reason_phrase or ""
            if reason:
                err_payload["http_reason"] = reason[:200]
        print(json.dumps(err_payload, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
