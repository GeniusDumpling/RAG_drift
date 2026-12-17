"""Neo4j worker; PostgreSQL is read only except for source row locks at activation."""

import uuid
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.db.base import utcnow
from app.models.content import ContentItem
from app.schemas.video_graph import ChunkExtraction, VideoAssessment
from app.services.video_graph.diagnostics import describe_graph_error, graph_error_summary
from app.services.video_graph.extraction import LLMVideoExtractor, VideoExtractor
from app.services.video_graph.identity import neighbor_context
from app.services.video_graph.material import (
    LeaseLostError,
    chunk_fingerprint,
    load_material,
    locate_quote,
)
from app.services.video_graph.storage import GraphStore, decode
from app.services.video_graph.validation import update_coverage, validate_extraction


def enqueue_videos(
    engine,
    store,
    *,
    extractor_version,
    content_ids=None,
    retry_failed=False,
    retry_partial=False,
    expected_fingerprints=None,
    expected_active_ids=None,
):
    counts = dict(scanned=0, queued=0, unchanged=0, withdrawn=0, no_evidence=0)
    with Session(engine) as session:
        query = select(ContentItem.id).where(ContentItem.item_type == "video_description")
        if content_ids:
            query = query.where(ContentItem.id.in_(content_ids))
        ids = session.scalars(query.order_by(ContentItem.created_at, ContentItem.id)).all()
        for content_id in ids:
            material = load_material(session, content_id)
            if material is None:
                continue
            if (
                expected_fingerprints is not None
                and material.fingerprint != expected_fingerprints[content_id]
            ):
                raise ValueError("回补材料在排队前已变化，请重新生成清单")
            counts["scanned"] += 1
            if not material.extraction_chunks:
                counts["no_evidence"] += 1
            expected = expected_active_ids[content_id] if expected_active_ids is not None else ...
            counts[
                store.enqueue(
                    material,
                    extractor_version,
                    retry_failed,
                    retry_partial,
                    expected_active_id=expected,
                )
            ] += 1
    # PostgreSQL cannot cascade into Neo4j. Reconcile deletions within this scan's scope.
    known = store.read(
        "MATCH (v:VGVideo) WHERE NOT coalesce(v.deleted,false) "
        "AND ($ids IS NULL OR v.id IN $ids) RETURN v.id AS id",
        ids=[str(v) for v in content_ids] if content_ids else None,
    )
    present = {str(v) for v in ids}
    for row in known:
        if row["id"] not in present:
            store.withdraw(row["id"], deleted=True)
    return counts


def process_next(
    engine: Engine,
    store: GraphStore,
    extractor: VideoExtractor,
    *,
    content_ids: list[uuid.UUID] | None = None,
) -> dict[str, Any] | None:
    claimed = store.claim(extractor.version, content_ids)
    if claimed is None:
        return None
    build, token = claimed
    build_id = build["id"]
    content_id = uuid.UUID(build["content_item_id"])
    with Session(engine) as session:
        material = load_material(session, content_id)
    output = decode(build.get("output_json"))
    expected_version = build["extractor_version"]
    stage = "prepare"
    current_chunk = None
    chunk_index = None
    extraction = None
    output.pop("last_error", None)
    try:
        if expected_version != extractor.version:
            raise ValueError("worker 抽取版本与任务版本不一致，请使用 scan 对齐配置")
        if material is None:
            raise LeaseLostError("源视频已删除")
        if isinstance(extractor, LLMVideoExtractor):
            extractor.heartbeat = lambda: store.renew_lease(build_id, content_id, token)
            from app.services.video_graph.request_checkpoint import RequestCheckpoint

            extractor.request_checkpoint = RequestCheckpoint(
                output,
                extractor,
                lambda: store.checkpoint(build_id, content_id, token, output),
            )
        if "assessment" not in output:
            stage = "assessment"
            assessment = (
                extractor.assess(material)
                if material.extraction_chunks
                else VideoAssessment(relevant=False, reason="没有可用的字幕或摘要切片")
            )
            output["assessment"] = assessment.model_dump()
            if isinstance(extractor, LLMVideoExtractor):
                extractor.request_checkpoint.clear()
            stage = "checkpoint"
            store.checkpoint(build_id, content_id, token, output)
        output["chunks"] = dict(output.get("chunks", {}))
        output["chunk_errors"] = dict(output.get("chunk_errors", {}))
        output["chunk_fingerprints"] = {
            str(chunk.id): chunk_fingerprint(chunk) for chunk in material.extraction_chunks
        }
        update_coverage(output, material)

        def skip_chunk(exc: ValueError) -> None:
            assert current_chunk is not None
            if isinstance(extractor, LLMVideoExtractor):
                extractor.request_checkpoint.clear()
            key = str(current_chunk.id)
            previous_error = output["chunk_errors"].get(key, {})
            detail = describe_graph_error(
                exc,
                stage=stage,
                chunk=current_chunk,
                chunk_index=chunk_index,
                extraction=extraction,
                locate=locate_quote,
            )
            output["chunk_errors"][key] = {
                **detail,
                "fingerprint": chunk_fingerprint(current_chunk),
                "attempts": previous_error.get("attempts", 0) + 1,
                "last_attempt_at": utcnow().isoformat(),
            }
            update_coverage(output, material)
            store.checkpoint(build_id, content_id, token, output)

        if output["assessment"]["relevant"]:
            chunks = material.extraction_chunks
            for index, chunk in enumerate(chunks):
                key = str(chunk.id)
                if key in output["chunks"]:
                    try:
                        validate_extraction(
                            chunk,
                            ChunkExtraction.model_validate(output["chunks"][key]),
                            material=material,
                            require_review=True,
                        )
                    except ValueError:
                        del output["chunks"][key]
                    else:
                        output["chunk_errors"].pop(key, None)
                        continue
                current_chunk, chunk_index = chunk, index + 1
                extraction = None
                neighbors = neighbor_context(material, chunk)
                if isinstance(extractor, LLMVideoExtractor):
                    extractor.request_checkpoint.namespace = key
                stage = "extraction"
                try:
                    extraction = extractor.extract(material, chunk, neighbors)
                except ValidationError as exc:
                    skip_chunk(exc)
                    continue
                stage = "validation"
                try:
                    extracted = validate_extraction(
                        chunk,
                        extraction,
                        material=material,
                        require_review=True,
                    )
                except ValueError as exc:
                    skip_chunk(exc)
                    continue
                output["chunks"][key] = extracted.model_dump()
                if isinstance(extractor, LLMVideoExtractor):
                    extractor.request_checkpoint.clear()
                output["chunk_errors"].pop(key, None)
                update_coverage(output, material)
                stage = "checkpoint"
                store.checkpoint(build_id, content_id, token, output)
        stage = "activation"
        current_chunk, chunk_index, extraction = None, None, None
        with Session(engine) as session, session.begin():
            current_material = load_material(session, content_id, lock=True)
            if current_material is None:
                store.withdraw(content_id, deleted=True)
                raise LeaseLostError("源视频已删除")
            result = store.activate(current_material, build_id, token, output)
        return {
            "build_id": str(build_id),
            "content_item_id": str(content_id),
            "status": result,
            "assessment": output["assessment"],
            "chunks": len(output["chunks"]),
            "coverage": output["coverage"],
            "quality": output.get("quality"),
            "chunk_errors": output["chunk_errors"],
            "projection_activated": output.get("projection_activated", False),
            **(
                {
                    "error": output["last_error"]["error_type"],
                    "error_detail": output["last_error"],
                }
                if "last_error" in output
                else {}
            ),
        }
    except LeaseLostError:
        return {
            "build_id": str(build_id),
            "content_item_id": str(content_id),
            "status": "lease_lost",
        }
    except Exception as exc:
        if (
            isinstance(exc, ValueError)
            and isinstance(extractor, LLMVideoExtractor)
            and extractor.request_checkpoint is not None
        ):
            extractor.request_checkpoint.clear()
            try:
                store.checkpoint(build_id, content_id, token, output)
            except LeaseLostError:
                pass
        detail = describe_graph_error(
            exc,
            stage=stage,
            chunk=current_chunk,
            chunk_index=chunk_index,
            extraction=extraction,
            locate=locate_quote,
        )
        try:
            store.fail(build_id, content_id, token, detail, graph_error_summary(detail))
        except LeaseLostError:
            pass
        return {
            "build_id": str(build_id),
            "content_item_id": str(content_id),
            "status": "failed",
            "error": type(exc).__name__,
            "error_detail": detail,
        }
    finally:
        if isinstance(extractor, LLMVideoExtractor):
            extractor.heartbeat = None
            extractor.request_checkpoint = None
