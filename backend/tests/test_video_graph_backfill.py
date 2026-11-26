"""Bounded backfills, optimistic source checks and resumability independent of model output."""

import json
from unittest.mock import patch

import pytest
from app.services.video_graph import backfill as backfill
from app.services.video_graph.identity import stable_hash

from backend.tests.test_video_graph_quality import material

pytestmark = pytest.mark.no_db


class SourceSession:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass


def plan_for(materials):
    items = [
        dict(
            content_id=str(m.id),
            fingerprint=m.fingerprint,
            baseline_active_id="legacy",
            baseline_version="video-graph-v1:old",
            title=m.title,
            chunks=1,
        )
        for m in materials
    ]
    return {
        "format_version": 1,
        "target_version": "test-v2",
        "items": items,
        "plan_hash": stable_hash({"target_version": "test-v2", "items": items}),
    }


class Extractor:
    version = "test-v2"


def test_plan_mutation_and_version_drift_refused():
    plan = plan_for([material()])
    backfill.validate_plan(plan, "test-v2")
    with pytest.raises(ValueError, match="目标版本"):
        backfill.validate_plan(plan, "different")
    plan["items"][0]["content_id"] = str(material().id)
    with pytest.raises(ValueError, match="内容已变化"):
        backfill.validate_plan(plan, "test-v2")


def test_only_selected_batch_is_enqueued_and_resume_uses_database_truth(tmp_path):
    materials = [material() for _ in range(5)]
    path = tmp_path / "plan.json"
    backfill.save_plan(path, plan_for(materials))
    by_id = {m.id: m for m in materials}
    states = {m.id: dict(active_id="legacy", version="video-graph-v1:old") for m in materials}
    enqueued = []

    def enqueue(*args, content_ids, **kwargs):
        enqueued.append(list(content_ids))

    def process(*args, content_ids):
        cid = next((c for c in content_ids if states[c]["version"] != "test-v2"), None)
        if cid is None:
            return None
        states[cid] = dict(
            active_id=f"new-{cid}",
            version="test-v2",
            fingerprint=by_id[cid].fingerprint,
            status="success",
        )
        return dict(content_item_id=str(cid), status="success", projection_activated=True)

    with (
        patch.object(backfill, "Session", return_value=SourceSession()),
        patch.object(backfill, "load_material", side_effect=lambda _, cid: by_id[cid]),
        patch.object(backfill, "state_snapshot", side_effect=lambda _, cid, store: states[cid]),
        patch("app.services.video_graph.backfill.enqueue_videos", side_effect=enqueue),
        patch("app.services.video_graph.backfill.process_next", side_effect=process),
    ):
        first = list(
            backfill.apply_plan(None, Extractor(), path, store=object(), limit=2, batch_size=1)
        )
        assert first[0]["selected"] == 2
        assert enqueued == [[materials[0].id], [materials[1].id]]
        second = list(
            backfill.apply_plan(None, Extractor(), path, store=object(), limit=2, batch_size=2)
        )
        assert second[0]["selected"] == 2
        assert enqueued[-1] == [materials[2].id, materials[3].id]
    saved = json.loads(path.read_text())
    assert saved["results"][str(materials[0].id)]["status"] == "already_current"
    assert str(materials[4].id) not in saved["results"]


def test_stale_source_withdrawal_and_competing_active_version_do_not_enqueue(tmp_path):
    materials = [material() for _ in range(3)]
    plan = plan_for(materials)
    plan["items"][0]["fingerprint"] = "changed-before-run"
    plan["plan_hash"] = stable_hash({"target_version": "test-v2", "items": plan["items"]})
    path = tmp_path / "plan.json"
    backfill.save_plan(path, plan)
    states = {
        materials[0].id: {},
        materials[1].id: {"withdrawn": True},
        materials[2].id: {"active_id": "newer-unrelated"},
    }
    with (
        patch.object(backfill, "Session", return_value=SourceSession()),
        patch.object(
            backfill,
            "load_material",
            side_effect=lambda _, cid: next(m for m in materials if m.id == cid),
        ),
        patch.object(backfill, "state_snapshot", side_effect=lambda _, cid, store: states[cid]),
        patch("app.services.video_graph.backfill.enqueue_videos") as enqueue,
    ):
        events = list(backfill.apply_plan(None, Extractor(), path, store=object()))
    assert events[0]["selected"] == 0
    enqueue.assert_not_called()
    assert {r["status"] for r in json.loads(path.read_text())["results"].values()} == {
        "stale_source",
        "withdrawn",
        "active_version_conflict",
    }


def test_create_plan_unbuilt_only_skips_legacy_and_current_active_builds():
    legacy, current, unbuilt, failed_unbuilt, withdrawn = [material() for _ in range(5)]
    ordered = [legacy, current, unbuilt, failed_unbuilt, withdrawn]
    by_id = {m.id: m for m in ordered}
    states = {
        legacy.id: dict(
            active_id="old-build",
            version="video-graph-v2:old",
            fingerprint=legacy.fingerprint,
            status="success",
        ),
        current.id: dict(
            active_id="cur-build",
            version="test-v2",
            fingerprint=current.fingerprint,
            status="success",
        ),
        unbuilt.id: {},
        failed_unbuilt.id: dict(
            active_id=None,
            version=None,
            fingerprint=None,
            status=None,
        ),
        withdrawn.id: dict(withdrawn=True),
    }

    class QuerySession(SourceSession):
        def scalars(self, query):
            return [m.id for m in ordered]

    with (
        patch.object(backfill, "Session", return_value=QuerySession()),
        patch.object(backfill, "load_material", side_effect=lambda _, cid: by_id[cid]),
        patch.object(backfill, "state_snapshot", side_effect=lambda _, cid, store: states[cid]),
    ):
        default_plan = backfill.create_plan(None, "test-v2", store=object(), include_current=True)
        unbuilt_plan = backfill.create_plan(
            None, "test-v2", store=object(), include_current=True, unbuilt_only=True
        )

    assert [row["content_id"] for row in default_plan["items"]] == [
        str(legacy.id),
        *sorted([str(unbuilt.id), str(failed_unbuilt.id)]),
        str(current.id),
    ]
    assert unbuilt_plan["unbuilt_only"] is True
    assert [row["content_id"] for row in unbuilt_plan["items"]] == sorted(
        [str(unbuilt.id), str(failed_unbuilt.id)]
    )
    assert all(row["reason"] == "unbuilt" for row in unbuilt_plan["items"])
    assert unbuilt_plan["counts"] == {
        "scanned": 5,
        "current": 1,
        "withdrawn": 1,
        "skipped_built": 1,
        "candidates": 2,
    }


def test_run_pipeline_unbuilt_only_enforces_manifest_mode_and_cli_parsing(tmp_path):
    import importlib.util
    from pathlib import Path

    from app.services.video_graph import pipeline as pipeline_mod

    m = material()
    manifest, report = tmp_path / "p.json", tmp_path / "r.json"
    plan = plan_for([m])
    plan["unbuilt_only"] = True
    plan["counts"] = {"scanned": 1, "selected": 1}
    backfill.save_plan(manifest, plan)
    with pytest.raises(ValueError, match="unbuilt-only"):
        list(
            pipeline_mod.run_pipeline(
                None,
                Extractor(),
                manifest,
                report,
                store=object(),
                dry_run=True,
                unbuilt_only=False,
            )
        )
    events = list(
        pipeline_mod.run_pipeline(
            None,
            Extractor(),
            manifest,
            report,
            store=object(),
            dry_run=True,
            unbuilt_only=True,
        )
    )
    assert events[-1]["stage"] == "pipeline_plan" and events[-1]["selected"] == 1

    cli_path = Path(__file__).resolve().parents[2] / "tools/video-knowledge-graph/build_graph.py"
    spec = importlib.util.spec_from_file_location("vg_cli_unbuilt_test", cli_path)
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    parsed = cli.parse_args(
        ["pipeline", "--manifest", "m.json", "--report", "r.json", "--unbuilt-only"]
    )
    assert parsed.unbuilt_only is True
    parsed_plan = cli.parse_args(["plan-backfill", "--manifest", "m.json", "--unbuilt-only"])
    assert parsed_plan.unbuilt_only is True
