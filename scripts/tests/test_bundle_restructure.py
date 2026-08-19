"""Tests for the finished-bundle layout: ``trajectory/<model>/Run <N>/``.

Two rules carry real risk and are pinned here.

*Nothing moves before grading.* ``finalize_pending.sh`` finds unfinalized work
by looking for a bundle with a result.json and no pass_summary.json beside it.
Gathering those files into the model directory too early would hide an ungraded
bundle from that sweep permanently.

*The sent-marker moves with the bundle.* ``trajectory_usage.sent.json`` is the
only thing stopping ``--post`` from submitting a usage record twice. Reading it
from the old path on a restructured bundle would book a duplicate billing row
per run, and nothing downstream would flag it.
"""

from __future__ import annotations

import json
from pathlib import Path

import bundle_layout as layout
import pytest
from build_trajectory_usage import load_sent_ids, record_sent, run_index_for
from reshape_trajectories import _reshape_job

MODEL = "claude-opus-4-8"


def _job(root: Path, name: str = "job-1", *, finalized: bool = True) -> Path:
    job = root / name
    job.mkdir(parents=True)
    (job / "config.json").write_text(
        json.dumps({"job_name": name, "agents": [{"name": "claude-code", "model_name": MODEL}]})
    )
    (job / "result.json").write_text(json.dumps({"finished_at": "2026-08-18T07:00:00Z"}))
    (job / "lock.json").write_text("{}")
    (job / "job.log").write_text("started\n")
    if finalized:
        (job / "pass_summary.json").write_text(json.dumps({"model": MODEL, "runs": 1}))
    return job


def _trial(job: Path, hash_name: str, run_index: int) -> Path:
    trial = job / hash_name
    (trial / "agent").mkdir(parents=True)
    (trial / "config.json").write_text(
        json.dumps({"trial_name": hash_name, "agent": {"model_name": MODEL}})
    )
    (trial / "result.json").write_text(json.dumps({"task_name": "tb/demo"}))
    (trial / "report.json").write_text(json.dumps({"run_index": run_index}))
    return trial


def _usage(job: Path, *trajectory_ids: str) -> Path:
    path = job / "trajectory_usage.json"
    path.write_text(json.dumps([{"trajectory_id": t, "_diagnostics": {}} for t in trajectory_ids]))
    return path


class TestReshape:
    def test_runs_and_job_files_land_in_the_model_directory(self, tmp_path):
        job = _job(tmp_path)
        _trial(job, "demo__aaa", 1)
        _trial(job, "demo__bbb", 2)
        _usage(job, "demo__aaa", "demo__bbb")

        _reshape_job(job, force=False)

        model_dir = job / "trajectory" / MODEL
        assert [p.name for p in layout.list_run_dirs(model_dir)] == ["Run 1", "Run 2"]
        for name in layout.BUNDLE_FILES:
            if name == "trajectory_usage.sent.json":
                continue  # only written once a record has been accepted
            assert (model_dir / name).is_file(), name
            assert not (job / name).exists(), f"{name} left at the job root"

    def test_usage_records_are_tagged_with_their_run(self, tmp_path):
        job = _job(tmp_path)
        _trial(job, "demo__aaa", 1)
        _trial(job, "demo__bbb", 2)
        _usage(job, "demo__bbb", "demo__aaa")  # deliberately not in run order

        _reshape_job(job, force=False)

        records = json.loads(
            (job / "trajectory" / MODEL / "trajectory_usage.json").read_text()
        )
        tagged = {r["trajectory_id"]: r["_diagnostics"]["run_label"] for r in records}
        assert tagged == {"demo__aaa": "Run 1", "demo__bbb": "Run 2"}

    def test_an_ungraded_bundle_keeps_its_files_at_the_root(self, tmp_path):
        """Moving them would hide the bundle from finalize_pending.sh for good."""
        job = _job(tmp_path, finalized=False)
        _trial(job, "demo__aaa", 1)

        _reshape_job(job, force=False)

        assert (job / "result.json").is_file()
        assert (job / "config.json").is_file()
        assert (job / "trajectory" / MODEL / "Run 1").is_dir()

    def test_a_live_trial_is_never_touched(self, tmp_path):
        job = _job(tmp_path)
        trial = _trial(job, "demo__aaa", 1)
        (trial / "result.json").unlink()  # harbor writes this only when it ends

        _reshape_job(job, force=False)

        assert (job / "demo__aaa").is_dir()
        assert not (job / "trajectory").exists()
        assert (job / "config.json").is_file()

    def test_legacy_bundles_are_migrated(self, tmp_path):
        """trajectory/Run <N>/ predates the model directory."""
        job = _job(tmp_path)
        legacy = job / "trajectory" / "Run 1"
        legacy.mkdir(parents=True)
        (legacy / "config.json").write_text(json.dumps({"trial_name": "demo__aaa"}))
        (legacy / "result.json").write_text("{}")

        _reshape_job(job, force=False)

        assert (job / "trajectory" / MODEL / "Run 1" / "config.json").is_file()
        assert not (job / "trajectory" / "Run 1").exists()
        assert (job / "trajectory" / MODEL / "result.json").is_file()

    def test_is_idempotent(self, tmp_path):
        job = _job(tmp_path)
        _trial(job, "demo__aaa", 1)
        _usage(job, "demo__aaa")

        _reshape_job(job, force=False)
        before = sorted(p.relative_to(job).as_posix() for p in job.rglob("*"))
        _reshape_job(job, force=False)
        after = sorted(p.relative_to(job).as_posix() for p in job.rglob("*"))

        assert before == after

    def test_appended_runs_continue_the_numbering(self, tmp_path):
        job = _job(tmp_path)
        _trial(job, "demo__aaa", 1)
        _reshape_job(job, force=False)

        _trial(job, "demo__bbb", 1)  # a second launch numbers its own trial 1
        _reshape_job(job, force=False)

        assert [p.name for p in layout.run_dirs(job)] == ["Run 1", "Run 2"]
        report = json.loads((job / "trajectory" / MODEL / "Run 2" / "report.json").read_text())
        assert report["run_index"] == 2


class TestLayoutLookups:
    def test_job_file_prefers_the_newer_copy(self, tmp_path):
        job = _job(tmp_path)
        _trial(job, "demo__aaa", 1)
        _reshape_job(job, force=False)

        # A re-finalize writes a fresh summary to the job root.
        (job / "pass_summary.json").write_text(json.dumps({"runs": 2}))

        found = layout.job_file(job, "pass_summary.json")
        assert json.loads(found.read_text()) == {"runs": 2}

    def test_model_name_falls_back_to_the_trial_config(self, tmp_path):
        job = _job(tmp_path)
        (job / "config.json").write_text(json.dumps({"job_name": "job-1"}))  # no agents
        _trial(job, "demo__aaa", 1)

        _reshape_job(job, force=False)

        assert (job / "trajectory" / MODEL / "Run 1").is_dir()

    @pytest.mark.parametrize("name", ["Run 1", "Run 12", "run 3"])
    def test_run_dirs_are_recognised(self, tmp_path, name):
        (tmp_path / name).mkdir()
        assert layout.is_run_dir(tmp_path / name)

    @pytest.mark.parametrize("name", [MODEL, "logs", "Run", "Runner 1"])
    def test_other_directories_are_not_runs(self, tmp_path, name):
        (tmp_path / name).mkdir()
        assert not layout.is_run_dir(tmp_path / name)


class TestUsageMarkers:
    def test_sent_marker_is_found_after_restructuring(self, tmp_path):
        """Missing it would re-post every record: one duplicate row per run."""
        job = _job(tmp_path)
        _trial(job, "demo__aaa", 1)
        _usage(job, "demo__aaa")
        record_sent(job, "demo__aaa", "ok")
        _reshape_job(job, force=False)

        assert (job / "trajectory" / MODEL / "trajectory_usage.sent.json").is_file()
        assert load_sent_ids(job) == {"demo__aaa"}

    def test_new_marks_are_written_beside_the_bundle(self, tmp_path):
        job = _job(tmp_path)
        _trial(job, "demo__aaa", 1)
        _reshape_job(job, force=False)

        record_sent(job, "demo__aaa", "ok")

        assert (job / "trajectory" / MODEL / "trajectory_usage.sent.json").is_file()
        assert not (job / "trajectory_usage.sent.json").exists()
        assert load_sent_ids(job) == {"demo__aaa"}

    def test_run_index_reads_the_directory_then_the_report(self, tmp_path):
        job = _job(tmp_path)
        trial = _trial(job, "demo__aaa", 3)
        assert run_index_for(trial) == 3  # from report.json, pre-reshape

        _reshape_job(job, force=False)
        assert run_index_for(job / "trajectory" / MODEL / "Run 3") == 3

    def test_run_index_is_none_when_nothing_records_it(self, tmp_path):
        job = _job(tmp_path)
        trial = _trial(job, "demo__aaa", 1)
        (trial / "report.json").unlink()
        assert run_index_for(trial) is None
