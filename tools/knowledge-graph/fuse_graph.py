#!/usr/bin/env python3
"""Run full or incremental entity alignment and publish canonical overlay to the unified KG."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]

from app.core.config import Settings, get_settings  # noqa: E402
from app.services.knowledge_graph.candidates import (  # noqa: E402
    DEFAULT_LEXICAL_TOP_K,
    DEFAULT_MIN_COSINE,
    DEFAULT_TOP_K,
)
from app.services.knowledge_graph.fusion import (  # noqa: E402
    FusionConfig,
    format_fusion_report,
    fuse_store,
    run_fusion,
)
from app.services.knowledge_graph.schema import Publication  # noqa: E402
from app.services.knowledge_graph.storage import (  # noqa: E402
    UnifiedGraphStore,
    clear_alignment,
)


def _load_eval_dir(base: Path) -> tuple[list[Publication], dict[str, str], dict[tuple[str, int], str], str]:
    manifest = json.loads((base / "manifest.json").read_text(encoding="utf-8"))
    publications: list[Publication] = []
    for source in manifest["sources"]:
        p = Publication.model_validate_json((base / source["path"]).read_bytes())
        if p.payload_hash != source["payload_hash"] or p.build_id != source["build_id"]:
            raise ValueError(f"冻结输入校验失败：{source['path']}")
        publications.append(p)

    video_chunks: dict[str, str] = {}
    manual_sections: dict[tuple[str, int], str] = {}
    raw_dir = base / "raw"
    if raw_dir.is_dir():
        for pub in publications:
            if pub.source_type == "video":
                mat_path = raw_dir / f"{pub.external_id}-material.json"
                if mat_path.is_file():
                    mat = json.loads(mat_path.read_text(encoding="utf-8"))
                    for chunk in mat.get("chunks", []):
                        cid, text = chunk.get("id"), chunk.get("text")
                        if isinstance(cid, str) and isinstance(text, str):
                            video_chunks[cid] = text
        manual_source = raw_dir / "manual-source" / "source.json"
        if manual_source.is_file():
            bundle = json.loads(manual_source.read_text(encoding="utf-8"))
            for manual in bundle.get("manuals", []):
                mid = manual.get("id")
                if not mid:
                    continue
                for page in (manual.get("pages") or {}).values():
                    num = page.get("number")
                    sec = (page.get("section_path") or "").strip()
                    if isinstance(num, int) and sec:
                        manual_sections[(mid, num)] = sec
    label = manifest.get("model") or manifest.get("dataset") or base.name
    return publications, video_chunks, manual_sections, label


def _load_settings(env_file: Path | None):
    if env_file is None:
        return get_settings()
    if not env_file.is_file():
        raise ValueError(f"配置文件不存在：{env_file}")
    return Settings(_env_file=(ROOT / ".env", env_file))


def _serialize_result(result) -> dict:
    return dict(
        status=result.status,
        run_id=result.run_id,
        pipeline_version=result.pipeline_version,
        source_builds_hash=result.source_builds_hash,
        source_count=result.source_count,
        raw_entity_count=result.raw_entity_count,
        aligned_entity_count=result.aligned_entity_count,
        cluster_count=result.cluster_count,
        v1_mapped_count=result.v1_mapped_count,
        candidate_stats=asdict(result.candidate_stats) if result.candidate_stats else None,
        semantic_stats=result.semantic_stats,
        cluster_stats=asdict(result.cluster_stats) if result.cluster_stats else None,
        fact_summary=asdict(result.fact_summary) if result.fact_summary else None,
        canonical_clusters=[asdict(c) for c in result.canonical_clusters],
        usage=result.usage,
    )


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, help="Optional target env file for Neo4j")
    parser.add_argument(
        "--from-eval-dir",
        type=Path,
        help="Run dry-run fusion over frozen Publication directory instead of Neo4j",
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=ROOT / "data" / "knowledge_graph_fusion_cache",
        help="Persistent directory for embed-cache and llm-cache (supports incremental resume)",
    )
    parser.add_argument("--source-type", help="Optional filter: video / document / forum")
    parser.add_argument("--top-k", type=int, default=DEFAULT_TOP_K)
    parser.add_argument("--min-cosine", type=float, default=DEFAULT_MIN_COSINE)
    parser.add_argument("--lexical-top-k", type=int, default=DEFAULT_LEXICAL_TOP_K)
    parser.add_argument("--no-cluster-guard", action="store_true")
    parser.add_argument(
        "--include-local-fault-method",
        action="store_true",
        help="Include topic_local/video_local fault and method entities in candidate recall",
    )
    parser.add_argument(
        "--no-online-context",
        action="store_true",
        help="Skip PostgreSQL video_chunks and disk manual_sections lookup in Neo4j mode",
    )
    parser.add_argument("--cache-only", action="store_true", help="Replay strictly from local cache")
    parser.add_argument("--force", action="store_true", help="Force rebuild even if active run matches")
    parser.add_argument("--dry-run", action="store_true", help="Compute alignment without writing to Neo4j")
    parser.add_argument("--clear", action="store_true", help="Clear canonical alignment overlay in Neo4j and exit")
    parser.add_argument("--report-dir", type=Path, help="Optional directory to write fusion.{json,md}")
    args = parser.parse_args(argv)

    settings = _load_settings(args.env_file)

    if args.clear:
        if args.from_eval_dir is not None:
            raise ValueError("--clear 仅适用于 Neo4j 线上库，不能与 --from-eval-dir 同时使用")
        with UnifiedGraphStore(settings) as store:
            store.initialize()
            with store.transaction() as tx:
                clear_alignment(tx)
        print(json.dumps({"status": "cleared"}, ensure_ascii=False, indent=2))
        return 0

    if args.from_eval_dir is not None:
        base = args.from_eval_dir
        cache_dir = args.cache_dir if "--cache-dir" in (argv or sys.argv) else base
        publications, video_chunks, manual_sections, label = _load_eval_dir(base)
        config = FusionConfig(
            cache_dir=cache_dir,
            top_k=args.top_k,
            min_cosine=args.min_cosine,
            lexical_top_k=args.lexical_top_k,
            cache_only=args.cache_only,
            cluster_guard=not args.no_cluster_guard,
            skip_local_fault_method=not args.include_local_fault_method,
            load_online_context=False,
            force=args.force,
            dry_run=True,
        )
        result = asyncio.run(
            run_fusion(
                publications,
                settings=settings,
                config=config,
                video_chunks=video_chunks,
                manual_sections=manual_sections,
            )
        )
    else:
        if not settings.unified_graph_enabled:
            raise ValueError("目标配置须明确启用 UNIFIED_GRAPH_ENABLED")
        label = "统一知识图谱"
        config = FusionConfig(
            cache_dir=args.cache_dir,
            top_k=args.top_k,
            min_cosine=args.min_cosine,
            lexical_top_k=args.lexical_top_k,
            cache_only=args.cache_only,
            cluster_guard=not args.no_cluster_guard,
            skip_local_fault_method=not args.include_local_fault_method,
            load_online_context=not args.no_online_context,
            force=args.force,
            dry_run=args.dry_run,
        )
        with UnifiedGraphStore(settings) as store:
            store.initialize()
            result = asyncio.run(
                fuse_store(
                    store,
                    settings=settings,
                    config=config,
                    source_type=args.source_type,
                )
            )

    md = format_fusion_report(result, label=label)
    if args.report_dir is not None:
        args.report_dir.mkdir(parents=True, exist_ok=True)
        (args.report_dir / "fusion.json").write_text(
            json.dumps(_serialize_result(result), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        (args.report_dir / "fusion.md").write_text(md, encoding="utf-8")
    print(md.split("## 规范实体簇")[0])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
