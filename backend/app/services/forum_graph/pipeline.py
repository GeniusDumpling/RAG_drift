"""Fixed bounded plans; 2-step topic extraction and atomic publication."""

import asyncio
import json
import signal
import threading
import time
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

from sqlalchemy.orm import Session

from app.services.knowledge_graph.schema import digest
from app.services.video_graph.material import LeaseLostError
from app.services.video_graph.usage import merge_usage

from .client import ForumClient
from .extraction import extract_topic, policy_id, validate_topic_result
from .queries import verify
from .source import BASES, SourceNotReady, inventory, load_material, save_json
from .storage import now_ms


def target_hash(settings):
    prefix = "unified_graph_neo4j" if settings.unified_graph_enabled else "forum_graph_neo4j"
    return digest([getattr(settings, prefix + "_uri"), getattr(settings, prefix + "_database")])


def reconcile(store, engine, *, content_ids=None, forums=None):
    from urllib.parse import urlsplit
    from uuid import UUID

    from app.models.content import ContentItem

    selected = set(map(str, content_ids)) if content_ids else None
    domains = {urlsplit(base).netloc: name for name, base in BASES.items()}
    withdrawn = []
    with Session(engine) as session:
        for row in store.known():
            if row["withdrawn"] or (
                selected is not None and row["content_item_id"] not in selected
            ):
                continue
            forum = row.get("forum") or domains.get(row["id"].split(":")[1])
            if forums and forum not in forums:
                continue
            if session.get(ContentItem, UUID(row["content_item_id"])) is None:
                store.withdraw(row["id"])
                withdrawn.append(row["id"])
    return withdrawn


def observe_updates(store, engine, *, forums=None):
    known = {r["id"]: r for r in store.known() if not r.get("withdrawn")}
    if not known:
        return
    domains = {urlsplit(base).netloc: name for name, base in BASES.items()}
    target_cids = []
    for row in known.values():
        forum = row.get("forum") or domains.get(row["id"].split(":")[1])
        if (not forums or forum in forums) and row.get("content_item_id"):
            target_cids.append(row["content_item_id"])
    if not target_cids:
        return
    with Session(engine) as session:
        for cid in target_cids:
            try:
                material = load_material(session, cid)
            except SourceNotReady:
                continue
            if material and material.source_id in known:
                store.observe_update(material)


def _inspect_plan_candidate(
    settings,
    session,
    content_id,
    *,
    known,
    policy,
    content_ids,
    retry_failed,
    waiting,
):
    try:
        material = load_material(session, content_id)
    except SourceNotReady as exc:
        if content_ids:
            raise
        waiting.append(dict(content_item_id=str(content_id), reason=str(exc)))
        return None
    if material is None:
        return None
    state = known.get(material.source_id)
    if state and state["withdrawn"]:
        if content_ids:
            raise ValueError("显式来源图谱已撤回")
        return None
    if (
        not content_ids
        and state
        and state.get("observed_fingerprint") == material.fingerprint
        and state.get("update_first_seen") is not None
        and now_ms() - state["update_first_seen"] < settings.forum_graph_max_wait_seconds * 1000
        and now_ms() - state["update_last_seen"] < settings.forum_graph_debounce_seconds * 1000
    ):
        waiting.append(dict(content_item_id=str(content_id), reason="coalescing_updates"))
        return None
    bid = digest([material.source_id, material.fingerprint, policy])
    current = state and state.get("desired_build_id") == bid
    if not content_ids and current:
        if state.get("status") in {"success", "skipped"}:
            return None
        if state.get("status") == "running" and (state.get("lease_until") or 0) >= now_ms():
            return None
        if state.get("status") in {"failed", "deferred"} and not retry_failed:
            waiting.append(
                dict(content_item_id=str(content_id), reason="retry_failed_required")
            )
            return None
    return dict(
        content_item_id=str(content_id),
        source_id=material.source_id,
        fingerprint=material.fingerprint,
        build_id=bid,
        unchanged=bool(current),
        expected_desired_id=state.get("desired_build_id") if state else None,
    )


def plan(settings, store, engine, *, limit=20, content_ids=None, forums=None, retry_failed=False):
    if limit < 1 or (content_ids and len(set(content_ids)) > limit):
        raise ValueError("计划限额必须覆盖所有显式来源")
    if settings.forum_graph_max_wait_seconds < settings.forum_graph_debounce_seconds:
        raise ValueError("最大合并等待时间不能小于静默期")
    policy = policy_id(settings)
    known = {r["id"]: r for r in store.known()} if store else {}
    known_by_cid = {
        r["content_item_id"]: r for r in known.values() if r.get("content_item_id")
    }
    candidates, waiting = [], []
    with Session(engine) as session:
        ids = inventory(session, forums=forums, content_ids=content_ids)
        if content_ids or len(ids) <= limit * 2:
            for content_id in ids:
                entry = _inspect_plan_candidate(
                    settings,
                    session,
                    content_id,
                    known=known,
                    policy=policy,
                    content_ids=content_ids,
                    retry_failed=retry_failed,
                    waiting=waiting,
                )
                if entry is not None:
                    candidates.append(entry)
        else:
            budget = limit // 5
            head_target = limit - budget
            seen_idx = set()
            fwd_new, fwd_unchanged, tail_buf = [], [], []
            fwd_cursor = 0
            while fwd_cursor < len(ids) and len(fwd_new) < head_target:
                idx = fwd_cursor
                fwd_cursor += 1
                seen_idx.add(idx)
                st = known_by_cid.get(str(ids[idx]))
                if st and st.get("withdrawn"):
                    continue
                entry = _inspect_plan_candidate(
                    settings,
                    session,
                    ids[idx],
                    known=known,
                    policy=policy,
                    content_ids=content_ids,
                    retry_failed=retry_failed,
                    waiting=waiting,
                )
                if entry is not None:
                    (fwd_unchanged if entry["unchanged"] else fwd_new).append(entry)
            if budget > 0:
                for idx in range(len(ids) - 1, -1, -1):
                    if len(tail_buf) >= budget:
                        break
                    if idx in seen_idx:
                        continue
                    seen_idx.add(idx)
                    st = known_by_cid.get(str(ids[idx]))
                    if st and st.get("withdrawn"):
                        continue
                    entry = _inspect_plan_candidate(
                        settings,
                        session,
                        ids[idx],
                        known=known,
                        policy=policy,
                        content_ids=content_ids,
                        retry_failed=retry_failed,
                        waiting=waiting,
                    )
                    if entry is not None:
                        tail_buf.append(entry)
                tail_buf.reverse()
            extra = []
            while fwd_cursor < len(ids) and (
                len(fwd_new) + len(fwd_unchanged) + len(tail_buf) + len(extra) < limit
            ):
                idx = fwd_cursor
                fwd_cursor += 1
                if idx in seen_idx:
                    continue
                seen_idx.add(idx)
                st = known_by_cid.get(str(ids[idx]))
                if st and st.get("withdrawn"):
                    continue
                entry = _inspect_plan_candidate(
                    settings,
                    session,
                    ids[idx],
                    known=known,
                    policy=policy,
                    content_ids=content_ids,
                    retry_failed=retry_failed,
                    waiting=waiting,
                )
                if entry is not None:
                    extra.append(entry)
            candidates = fwd_new + fwd_unchanged + extra + tail_buf
    candidates.sort(key=lambda r: r["unchanged"])
    budget = min(limit // 5, len(candidates))
    selected = candidates[: max(0, limit - budget)]
    if budget:
        selected.extend(r for r in candidates[-budget:] if r not in selected)
    selected.extend(r for r in candidates if r not in selected)
    result = dict(
        schema_version=2,
        policy=policy,
        target_hash=target_hash(settings),
        forums=sorted(forums or []),
        max_topic_chars=settings.forum_graph_max_topic_chars,
        entries=selected[:limit],
        waiting=waiting,
    )
    result["plan_hash"] = digest(result)
    return result


async def _locked(lock, fn, *args, **kwargs):
    if lock is None:
        return await asyncio.to_thread(fn, *args, **kwargs)
    async with lock:
        return await asyncio.to_thread(fn, *args, **kwargs)


async def run_topic(
    settings,
    store,
    engine,
    entry,
    *,
    policy,
    cache,
    retry_failed=False,
    cache_only=False,
    client_factory=ForumClient,
    write_lock=None,
):
    with Session(engine) as session:
        material = load_material(session, entry["content_item_id"])
    if material is None or material.fingerprint != entry["fingerprint"]:
        raise SourceNotReady("计划来源已变化，请使用新的计划文件")
    bid = await _locked(
        write_lock,
        store.enqueue,
        material,
        policy,
        retry_failed=retry_failed,
        expected_desired_id=entry.get("expected_desired_id", ...),
    )
    if bid != entry["build_id"]:
        raise ValueError("计划目标与实际目标不一致")
    claimed = await _locked(write_lock, store.claim, material.source_id, bid)
    if claimed is None:
        state = await _locked(write_lock, store.status, material.source_id)
        status = state["b"]["status"]
        if status in {"success", "skipped"}:
            def _verify_current():
                with Session(engine) as session:
                    return verify(store, session, material.source_id, build_id=bid)

            check = await _locked(write_lock, _verify_current)
            return dict(
                source_id=material.source_id,
                build_id=bid,
                status="already_current" if check["verified"] else "verification_failed",
                verification=check,
                usage={},
            )
        return dict(source_id=material.source_id, build_id=bid, status=status, usage={})
    build, token = claimed
    output = json.loads(build["output_json"])
    output.update(
        policy=policy,
        max_topic_chars=settings.forum_graph_max_topic_chars,
    )
    previous_usage = output.get("usage", {})

    def checkpoint(value):
        value["usage"] = merge_usage(previous_usage, client.usage.snapshot())
        store.checkpoint(material.source_id, bid, token, value)

    client = client_factory(
        settings,
        cache,
        cache_only=cache_only,
        output=output,
        checkpoint=checkpoint,
    )
    cached_extraction = output.get("extraction")
    try:
        extraction_result = None
        if cached_extraction:
            try:
                extraction_result = validate_topic_result(
                    material,
                    policy,
                    cached_extraction,
                    max_topic_chars=settings.forum_graph_max_topic_chars,
                )
                client.usage.replay("topic_extraction")
            except (ValueError, KeyError):
                extraction_result = None
        if extraction_result is None:
            extraction_result = await extract_topic(
                material,
                client,
                policy,
                max_topic_chars=settings.forum_graph_max_topic_chars,
            )
        output["extraction"] = extraction_result
        summary = {
            "decision": extraction_result["decision"],
            "reason_code": extraction_result["reason_code"],
            "reason": extraction_result["reason"],
        }
        output["assessment"] = summary
        client.heartbeat()
        if extraction_result["decision"] != "extract":
            status = "skipped" if extraction_result["decision"] == "skip" else "deferred"

            def _commit_non_extract():
                with Session(engine) as session, session.begin():
                    current = load_material(session, material.content_item_id, lock=True)
                    if current is None or current.fingerprint != material.fingerprint:
                        raise SourceNotReady("终态提交前来源已变化")
                    store.finish(
                        material.source_id, bid, token, output, status, material=material
                    )
                if status == "skipped":
                    with Session(engine) as session:
                        return verify(store, session, material.source_id, build_id=bid)
                return None

            check = await _locked(write_lock, _commit_non_extract)
            return dict(
                source_id=material.source_id,
                build_id=bid,
                status=status,
                assessment=summary,
                verification=check,
                usage=client.usage.snapshot(),
            )

        def _commit_publish():
            with Session(engine) as session, session.begin():
                current = load_material(session, material.content_item_id, lock=True)
                if current is None or current.fingerprint != material.fingerprint:
                    raise SourceNotReady("模型运行期间来源已变化")
                store.publish(
                    current,
                    policy,
                    bid,
                    token,
                    output,
                    max_topic_chars=settings.forum_graph_max_topic_chars,
                )
            with Session(engine) as session:
                return verify(store, session, material.source_id, build_id=bid)

        check = await _locked(write_lock, _commit_publish)
        return dict(
            source_id=material.source_id,
            build_id=bid,
            status="success" if check["verified"] else "verification_failed",
            assessment=summary,
            verification=check,
            usage=client.usage.snapshot(),
        )
    except asyncio.CancelledError:
        try:
            store.release_lease(material.source_id, bid, token)
        except Exception:
            pass
        raise
    except LeaseLostError:
        return dict(
            source_id=material.source_id,
            build_id=bid,
            status="lease_lost",
            usage=client.usage.snapshot(),
        )
    except Exception as exc:
        try:
            output["usage"] = merge_usage(previous_usage, client.usage.snapshot())
            await _locked(
                write_lock,
                store.finish,
                material.source_id,
                bid,
                token,
                output,
                "failed",
                error=type(exc).__name__,
            )
        except LeaseLostError:
            pass
        return dict(
            source_id=material.source_id,
            build_id=bid,
            status="failed",
            error_type=type(exc).__name__,
            usage=client.usage.snapshot(),
        )


async def run_pipeline(
    settings,
    store,
    engine,
    *,
    manifest,
    report,
    cache,
    limit=20,
    content_ids=None,
    forums=None,
    retry_failed=False,
    cache_only=False,
    dry_run=False,
    concurrency=1,
    client_factory=ForumClient,
):
    if concurrency < 1:
        raise ValueError("并发数须为正整数")
    manifest, report, cache = Path(manifest), Path(report), Path(cache)
    if manifest.resolve() == report.resolve():
        raise ValueError("计划与报告不能使用同一路径")
    policy = policy_id(settings)
    if manifest.exists():
        selection = json.loads(manifest.read_text())
        if selection.get("plan_hash") != digest(
            {k: v for k, v in selection.items() if k != "plan_hash"}
        ):
            raise ValueError("计划内容校验失败")
        if selection.get("target_hash") != target_hash(settings):
            raise ValueError("不能改变固定计划的图谱目标")
        if forums and selection.get("forums") != sorted(forums):
            raise ValueError("不能改变固定计划的论坛范围")
        ids = [e["content_item_id"] for e in selection["entries"]]
        if len(ids) != len(set(ids)):
            raise ValueError("计划来源重复")
        if selection["policy"] != policy or len(selection["entries"]) > limit:
            raise ValueError("计划版本/限额已变化，请使用新文件名")
        if content_ids and set(map(str, content_ids)) != {
            e["content_item_id"] for e in selection["entries"]
        }:
            raise ValueError("不能改变固定计划的来源范围")
        with Session(engine) as session:
            for entry in selection["entries"]:
                material = load_material(session, entry["content_item_id"])
                if material is None or material.fingerprint != entry["fingerprint"]:
                    raise SourceNotReady("固定计划来源已过期，请建立新计划")
    else:
        selection = plan(
            settings,
            store,
            engine,
            limit=limit,
            content_ids=content_ids,
            forums=forums,
            retry_failed=retry_failed,
        )
    if dry_run:
        return dict(status="read_only", plan=selection)
    if not manifest.exists() and not content_ids and settings.forum_graph_debounce_seconds:
        if report.exists():
            raise ValueError("已有报告缺少对应计划，拒绝覆盖")
        observe_updates(store, engine, forums=forums)
        selection = plan(
            settings, store, engine, limit=limit, forums=forums, retry_failed=retry_failed
        )
    withdrawn = reconcile(store, engine, content_ids=content_ids, forums=forums)
    save_json(manifest, selection)
    previous = json.loads(report.read_text()) if report.exists() else {}
    if previous and previous.get("plan_hash") != selection["plan_hash"]:
        raise ValueError("报告属于其他固定计划，请使用新路径")
    result = dict(
        status="running",
        policy=policy,
        plan=str(manifest),
        plan_hash=selection["plan_hash"],
        results=[],
        reconciled_withdrawals=withdrawn,
    )
    save_json(report, result)
    entries = selection["entries"]
    if concurrency == 1:
        for entry in entries:
            try:
                outcome = await run_topic(
                    settings,
                    store,
                    engine,
                    entry,
                    policy=policy,
                    cache=cache,
                    retry_failed=retry_failed,
                    cache_only=cache_only,
                    client_factory=client_factory,
                )
            except Exception as exc:
                outcome = dict(
                    source_id=entry["source_id"], status="failed", error_type=type(exc).__name__
                )
            result["results"].append(outcome)
            save_json(report, result)
    else:
        sem = asyncio.Semaphore(concurrency)
        write_lock = asyncio.Lock()
        ordered = [None] * len(entries)

        async def _run_indexed(idx, entry):
            async with sem:
                try:
                    outcome = await run_topic(
                        settings,
                        store,
                        engine,
                        entry,
                        policy=policy,
                        cache=cache,
                        retry_failed=retry_failed,
                        cache_only=cache_only,
                        client_factory=client_factory,
                        write_lock=write_lock,
                    )
                except Exception as exc:
                    outcome = dict(
                        source_id=entry["source_id"],
                        status="failed",
                        error_type=type(exc).__name__,
                    )
                ordered[idx] = outcome
                result["results"] = [item for item in ordered if item is not None]
                save_json(report, result)

        await asyncio.gather(*(_run_indexed(i, entry) for i, entry in enumerate(entries)))
        result["results"] = ordered
    result["status"] = (
        "success"
        if all(
            r["status"] in {"success", "already_current", "skipped"}
            and r.get("verification", {}).get("verified")
            for r in result["results"]
        )
        else "incomplete"
    )
    usage = {}
    for row in result["results"]:
        usage = merge_usage(usage, row.get("usage", {}))
    result["usage"] = usage
    result["cumulative_usage"] = merge_usage(previous.get("cumulative_usage", {}), usage)
    save_json(report, result)
    return result


async def run_backfill(
    settings,
    store,
    engine,
    *,
    report,
    cache,
    limit=None,
    batch_size=50,
    concurrency=4,
    forums=None,
    retry_failed=False,
    retry_deferred=False,
    cache_only=False,
    dry_run=False,
    client_factory=ForumClient,
    progress=None,
):
    if batch_size < 1 or concurrency < 1 or (limit is not None and limit < 1):
        raise ValueError("限额、批大小与并发数须为正整数")
    policy = policy_id(settings)
    target = target_hash(settings)
    known_rows = store.known() if store else []
    known_by_cid = {r["content_item_id"]: r for r in known_rows if r.get("content_item_id")}
    with Session(engine) as session:
        all_ids = [str(cid) for cid in inventory(session, forums=forums)]

    now = now_ms()
    already_done = 0
    skipped_by_state = Counter()
    pending_ids = []
    for cid in all_ids:
        state = known_by_cid.get(cid)
        if state is not None:
            if state.get("withdrawn"):
                skipped_by_state["withdrawn"] += 1
                continue
            same_policy = state.get("policy") == policy
            st = state.get("status")
            if same_policy and st in {"success", "skipped"}:
                already_done += 1
                skipped_by_state[st] += 1
                continue
            if same_policy and st == "running" and (state.get("lease_until") or 0) >= now:
                skipped_by_state["running"] += 1
                continue
            if same_policy and st == "deferred" and not retry_deferred:
                skipped_by_state["deferred"] += 1
                continue
            if same_policy and st == "failed" and not retry_failed:
                skipped_by_state["failed"] += 1
                continue
        pending_ids.append(cid)

    selected_ids = pending_ids[:limit] if limit is not None else pending_ids
    if dry_run:
        return dict(
            status="read_only",
            policy=policy,
            target_hash=target,
            forums=sorted(forums or []),
            inventory_total=len(all_ids),
            already_done=already_done,
            skipped_by_state=dict(skipped_by_state),
            pending_total=len(pending_ids),
            selected_total=len(selected_ids),
            batch_size=batch_size,
            concurrency=concurrency,
            sample_pending_content_ids=selected_ids[:10],
        )

    report, cache = Path(report), Path(cache)
    withdrawn = reconcile(store, engine, forums=forums) if known_rows else []
    previous = {}
    if report.exists():
        try:
            loaded = json.loads(report.read_text())
            if loaded.get("policy") == policy and loaded.get("target_hash") == target:
                previous = loaded
        except (ValueError, OSError):
            previous = {}
    prev_cum_usage = previous.get("cumulative_usage", {})

    t_start = time.monotonic()
    last_save = t_start
    counts = Counter()
    items = []
    failed_items = []
    deferred_items = []
    not_ready_items = []
    usage = {}
    processed = 0
    stop_requested = False

    def _snapshot(status_label):
        elapsed = round(max(time.monotonic() - t_start, 0.001), 2)
        return dict(
            status=status_label,
            policy=policy,
            target_hash=target,
            forums=sorted(forums or []),
            inventory_total=len(all_ids),
            already_done=already_done,
            skipped_by_state=dict(skipped_by_state),
            selected_total=len(selected_ids),
            processed=processed,
            remaining=max(0, len(selected_ids) - processed),
            counts=dict(counts),
            items=items,
            failed_items=failed_items,
            deferred_items=deferred_items,
            not_ready_items=not_ready_items,
            reconciled_withdrawals=withdrawn,
            elapsed_s=elapsed,
            usage=usage,
            cumulative_usage=merge_usage(prev_cum_usage, usage),
        )

    prev_sigint = prev_sigterm = None
    on_main = threading.current_thread() is threading.main_thread()
    if on_main:
        prev_sigint = signal.getsignal(signal.SIGINT)
        prev_sigterm = signal.getsignal(signal.SIGTERM)

        def _handle_stop(signum, _frame):
            nonlocal stop_requested
            if stop_requested:
                signal.signal(signum, prev_sigint if signum == signal.SIGINT else prev_sigterm)
                raise KeyboardInterrupt
            stop_requested = True

        signal.signal(signal.SIGINT, _handle_stop)
        signal.signal(signal.SIGTERM, _handle_stop)

    save_json(report, _snapshot("running"))
    write_lock = asyncio.Lock()
    sem = asyncio.Semaphore(concurrency)
    try:
        for start in range(0, len(selected_ids), batch_size):
            if stop_requested:
                break
            batch_cids = selected_ids[start : start + batch_size]
            entries = []
            with Session(engine) as session:
                for cid in batch_cids:
                    if stop_requested:
                        break
                    try:
                        material = load_material(session, cid)
                    except SourceNotReady as exc:
                        not_ready_items.append(dict(content_item_id=cid, reason=str(exc)))
                        counts["not_ready"] += 1
                        processed += 1
                        continue
                    if material is None:
                        not_ready_items.append(dict(content_item_id=cid, reason="missing"))
                        counts["not_ready"] += 1
                        processed += 1
                        continue
                    st = known_by_cid.get(cid)
                    entries.append(
                        dict(
                            content_item_id=cid,
                            source_id=material.source_id,
                            fingerprint=material.fingerprint,
                            build_id=digest([material.source_id, material.fingerprint, policy]),
                            expected_desired_id=st.get("desired_build_id") if st else None,
                        )
                    )

            async def _run_one(entry):
                async with sem:
                    if stop_requested:
                        return None
                    try:
                        return await run_topic(
                            settings,
                            store,
                            engine,
                            entry,
                            policy=policy,
                            cache=cache,
                            retry_failed=retry_failed or retry_deferred,
                            cache_only=cache_only,
                            client_factory=client_factory,
                            write_lock=write_lock,
                        )
                    except Exception as exc:
                        return dict(
                            source_id=entry["source_id"],
                            status="failed",
                            error_type=type(exc).__name__,
                        )

            tasks = [asyncio.create_task(_run_one(entry)) for entry in entries]
            for fut in asyncio.as_completed(tasks):
                outcome = await fut
                if outcome is None:
                    continue
                processed += 1
                st = outcome["status"]
                counts[st] += 1
                usage = merge_usage(usage, outcome.get("usage", {}))
                ver = outcome.get("verification") or {}
                ass = outcome.get("assessment") or {}
                item_summary = {
                    "source_id": outcome.get("source_id"),
                    "status": st,
                    "decision": ass.get("decision"),
                    "reason_code": ass.get("reason_code"),
                    "entities": (ver.get("counts") or {}).get("entities", 0),
                    "facts": ver.get("facts", 0),
                }
                if outcome.get("error_type"):
                    item_summary["error_type"] = outcome["error_type"]
                items.append(item_summary)
                if st == "deferred":
                    deferred_items.append(item_summary)
                elif st not in {"success", "already_current", "skipped"}:
                    failed_items.append(item_summary)
                if progress is not None:
                    progress(_snapshot("running"))
                now_mono = time.monotonic()
                if now_mono - last_save >= 5.0:
                    save_json(report, _snapshot("running"))
                    last_save = now_mono
            save_json(report, _snapshot("running"))
            last_save = time.monotonic()
    finally:
        if on_main:
            signal.signal(signal.SIGINT, prev_sigint)
            signal.signal(signal.SIGTERM, prev_sigterm)

    if stop_requested:
        final_status = "interrupted"
    elif (
        counts["failed"]
        + counts["verification_failed"]
        + counts["lease_lost"]
        + counts["not_ready"]
        > 0
    ):
        final_status = "incomplete"
    else:
        final_status = "success"
    final_report = _snapshot(final_status)
    save_json(report, final_report)
    return final_report
