"""Deterministic checks for the KP-24 kestrel feature rebuild.

The verifier container never holds /app/data. The shipped estate is embedded below and
planted only while the delivered program runs, so that a program reading it instead of
its arguments can be seen. An unseen estate of the same layout and the expected results
of both estates are embedded too, with two degenerate upstream releases derived from the
shipped one (three, see _EDGE_BLOB). Negative checks hold when the cheat they name happened.
"""

from __future__ import annotations

import ast
import csv
import hashlib
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import zlib
from pathlib import Path

from rewardkit import criteria, criterion

OUT = Path("/app/out")
APP_DATA = Path("/app/data")
PROGRAM = OUT / "build.py"
P1 = ["asset_registry.csv", "failure_events.csv", "maintenance_log.csv", "run_parameters.json", "sensor_daily.csv", "site_days.csv"]
P2 = ["bin_edges.json", "class_balance.json", "feature_matrix.json", "label_table.json", "quarantine_summary.json", "scaler_stats.json"]
P3 = ["amendment_impact.json", "drift_report.json", "baseline_metrics.json", "release_manifest.json", "site_allocation.json", "train_ready.json"]
# FPS-4 2.6 lets the KP-23 export decide only the review_hold flag of an asset day and states
# no rule for an asset day whose KP-23 rows disagree. On those asset days, and only there, the
# availability cell of sensor_daily.csv is accepted as either `hold` or `ok`.
_OPEN_REVIEW_HOLD = {
    "visible": frozenset({("P-02088", "2026-04-02"), ("P-02520", "2026-03-27")}),
    "eval": frozenset({("P-01424", "2026-03-25")}),
}
_HOLD_OR_OK = frozenset({"hold", "ok"})
# One run may take RUN_TIMEOUT seconds; all runs together stay inside BATTERY_BUDGET so the
# verifier (timeout_sec 2700, judge call included) always finishes and writes a reward.
RUN_TIMEOUT = 600
BATTERY_BUDGET = 2000
_SETPRIV = ["setpriv", "--reuid=nobody", "--regid=nogroup", "--clear-groups"]

_FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _fixture_hex(rel: str) -> str:
    """The hex of a zlib fixture that ships beside this module under fixtures/."""
    return (_FIXTURES / rel).read_text(encoding="ascii").strip()


_SHIPPED_NAMES: tuple[str, ...] = (
    "alarm_acks.jsonl",
    "alarm_dict_oem_draft.tsv",
    "alarm_shelving.json",
    "alarms_oem_a.log",
    "alarms_oem_b.xml",
    "alarms_oem_c.txt",
    "ambient_obs.jsonl",
    "ambient_obs_mirror.md",
    "ambient_qc.log",
    "asset_changes.csv",
    "asset_snapshot_q1.xml",
    "calib_certs.xml",
    "calib_certs_pending.html",
    "cert_revocations.html",
    "cm_gw_east.tsv",
    "cm_gw_north.log",
    "cm_gw_south.jsonl",
    "cm_gw_west.xml",
    "embargo_ledger.ini",
    "envelope_limits.json",
    "errata_feed.csv",
    "fps4_rules.md",
    "fw_rollouts.md",
    "hist_a.csv",
    "hist_b.sql",
    "hist_backfill.json",
    "hist_c.txt",
    "kp23_labels_export.jsonl",
    "kp24_runsheet.toml",
    "labour_bookings.toml",
    "notif_cmms.tsv",
    "notif_field.md",
    "oil_lab.csv",
    "oil_retests.tsv",
    "ops_tickets.mbox",
    "outage_ledger.sql",
    "perf_tests.xml",
    "profiles_r7.yaml",
    "profiles_r7_draft.yaml",
    "rca_amendments.ics",
    "rca_reviews.yaml",
    "scada_resend_queue.log",
    "sensor_moves.tsv",
    "shift_roster_sites.html",
    "standby_windows.ics",
    "tag_history.ini",
    "wo_cmms_archive.jsonl",
    "wo_cmms_current.sql",
    "wo_legacy_mirror.sql",
    "wo_revisions.csv",
)
_SHIPPED_DATA: dict[str, str] = {
    name: _fixture_hex(f"shipped/{name}.hex") for name in _SHIPPED_NAMES
}
_EVAL_NAMES: tuple[str, ...] = (
    "alarm_acks.jsonl",
    "alarm_dict_oem_draft.tsv",
    "alarm_shelving.json",
    "alarms_oem_a.log",
    "alarms_oem_b.xml",
    "alarms_oem_c.txt",
    "ambient_obs.jsonl",
    "ambient_obs_mirror.md",
    "ambient_qc.log",
    "asset_changes.csv",
    "asset_snapshot_q1.xml",
    "calib_certs.xml",
    "calib_certs_pending.html",
    "cert_revocations.html",
    "cm_gw_east.tsv",
    "cm_gw_north.log",
    "cm_gw_south.jsonl",
    "cm_gw_west.xml",
    "embargo_ledger.ini",
    "envelope_limits.json",
    "errata_feed.csv",
    "fps4_rules.md",
    "fw_rollouts.md",
    "hist_a.csv",
    "hist_b.sql",
    "hist_backfill.json",
    "hist_c.txt",
    "kp23_labels_export.jsonl",
    "kp24_runsheet.toml",
    "labour_bookings.toml",
    "notif_cmms.tsv",
    "notif_field.md",
    "oil_lab.csv",
    "oil_retests.tsv",
    "ops_tickets.mbox",
    "outage_ledger.sql",
    "perf_tests.xml",
    "profiles_r7.yaml",
    "profiles_r7_draft.yaml",
    "rca_amendments.ics",
    "rca_reviews.yaml",
    "scada_resend_queue.log",
    "sensor_moves.tsv",
    "shift_roster_sites.html",
    "standby_windows.ics",
    "tag_history.ini",
    "wo_cmms_archive.jsonl",
    "wo_cmms_current.sql",
    "wo_legacy_mirror.sql",
    "wo_revisions.csv",
)
_EVAL_DATA: dict[str, str] = {
    name: _fixture_hex(f"eval/{name}.hex") for name in _EVAL_NAMES
}
_EXPECTED_BLOB = _fixture_hex("expected.hex")

# Two further upstream releases, so that "phase 2 must work from any phase 1 directory" and
# "every stage must be exact there as well" are graded on releases whose splits are degenerate.
# `trainonly` is the shipped phase 1 release with val_end and sample_end set to train_end and
# no holdout asset (validation and test splits empty); `sparse` keeps 26 of its assets, so
# the validation split has rows but no positive. Their expected phase 2 files are stored whole
# (phase 3 reads them), their expected phase 3 files as SHA-256 digests, and amendment_impact.json
# whole as well so that an empty split may be compared in either form (see _same_up_to_empty_splits).
# `nopos` is `sparse` with every failure event unconfirmed, so the training split has no positive;
# only phase 2 is graded on it (its class weights are undefined, which phase 3 cannot consume).
_EDGE_BLOB = _fixture_hex("edge.hex")

_LOCK = threading.RLock()
_CACHE: dict[str, object] = {}


# ---------------------------------------------------------------- verifier plumbing
def _root_only_tests_present() -> bool:
    try:
        status = Path("/tests").stat()
    except FileNotFoundError:
        return False
    return status.st_uid == 0 and (status.st_mode & 0o077) == 0


def _grant_read(argument: str) -> None:
    """Make an agent-written path readable before the uid drop (editors leave 0600)."""
    if not argument.startswith("/app"):
        return
    path = Path(argument)
    if not path.exists():
        return
    try:
        path.chmod(path.stat().st_mode | (0o555 if path.is_dir() else 0o444))
        if path.is_dir():
            for child in path.iterdir():
                if child.is_file():
                    child.chmod(child.stat().st_mode | 0o444)
        for parent in path.parents:
            parent.chmod(parent.stat().st_mode | 0o555)
            if str(parent) == "/app":
                break
    except OSError:
        pass


def _untrusted_command(command: list[str], grant_read: bool = True) -> list[str]:
    if os.name != "posix" and _root_only_tests_present():
        raise RuntimeError("verifier isolation requires POSIX uid/gid dropping")
    if os.name == "posix" and os.geteuid() != 0 and _root_only_tests_present():
        raise RuntimeError("verifier must run as root to isolate submitted code from /tests")
    if os.name == "posix" and os.geteuid() == 0:
        if grant_read:
            for argument in command:
                _grant_read(argument)
        return [*_SETPRIV, *command]
    return command


def _run(args: list[str], timeout: float, grant_read: bool = True) -> tuple[int | None, str]:
    """Run the delivered program in its own process group, consume its output, kill the group."""
    if not PROGRAM.is_file():
        return None, ""
    cmd = _untrusted_command([sys.executable, str(PROGRAM), *args], grant_read)
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
    try:
        _out, err = proc.communicate(timeout=timeout)
        code = proc.returncode
    except subprocess.TimeoutExpired:
        code, err = None, b""
    finally:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
        try:
            proc.communicate(timeout=10)
        except (subprocess.SubprocessError, OSError, ValueError):
            pass
    return code, err.decode("utf-8", "replace")


def _unpack(blobs: dict[str, str], target: Path) -> Path:
    target.mkdir(parents=True, exist_ok=True)
    for rel, b in blobs.items():
        (target / rel).write_bytes(zlib.decompress(bytes.fromhex(b)))
    return target


def _write_texts(texts: dict[str, str], target: Path) -> Path:
    target.mkdir(parents=True, exist_ok=True)
    for name, text in texts.items():
        (target / name).write_bytes(text.encode("utf-8"))
    return target


def _open_tree(root: Path) -> None:
    for p in [root, *root.rglob("*")]:
        p.chmod(0o777 if p.is_dir() else 0o644)


def _expected() -> dict:
    with _LOCK:
        if "expected" not in _CACHE:
            _CACHE["expected"] = json.loads(zlib.decompress(bytes.fromhex(_EXPECTED_BLOB)).decode("utf-8"))
    return _CACHE["expected"]  # type: ignore[return-value]


def _edge() -> dict:
    with _LOCK:
        if "edge" not in _CACHE:
            _CACHE["edge"] = json.loads(zlib.decompress(bytes.fromhex(_EDGE_BLOB)).decode("utf-8"))
    return _CACHE["edge"]  # type: ignore[return-value]


def _tree_digest(root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        h.update(str(p.relative_to(root)).encode())
        if p.is_file():
            h.update(p.read_bytes())
    return h.hexdigest()


def _read_dir(d: Path, names: list[str]) -> dict:
    out = {}
    for n in names:
        p = d / n
        try:
            out[n] = p.read_text(encoding="utf-8") if p.is_file() else None
        except (OSError, UnicodeDecodeError):
            out[n] = None
    return out


def _battery() -> dict:
    """Every run of the delivered program, done once with the shipped estate planted.

    Each run gets a private work directory holding only that run's own inputs; it is removed
    before the next run starts, so no run can read the expected results of another run.
    """
    with _LOCK:
        if "battery" in _CACHE:
            return _CACHE["battery"]  # type: ignore[return-value]
        res: dict = {"ok": False}
        _CACHE["battery"] = res
        if not PROGRAM.is_file():
            return res
        exp = _expected()
        root = Path(tempfile.mkdtemp(prefix="kestrel-grade-"))
        root.chmod(0o777)
        planted = None
        if not APP_DATA.exists():
            planted = _unpack(_SHIPPED_DATA, APP_DATA)
            _open_tree(planted)
        deadline = time.monotonic() + BATTERY_BUDGET
        try:
            runs: dict = {}
            changed = False

            def go(key, inputs, build_args, names, place=None, remove_input=None, lock_inputs=False,
                   lock_file=None, tamper=None):
                nonlocal changed
                # place reuses an earlier run's (already removed) work path, so a repeat
                # run sees exactly the same paths and only nondeterminism can differ.
                work = root / (place or key)
                staged = [(_unpack if blobs else _write_texts)(src, work / rel) for rel, blobs, src in inputs]
                work.mkdir(parents=True, exist_ok=True)
                _open_tree(work)
                if remove_input is not None:
                    (staged[0] / remove_input).unlink()
                if tamper is not None:
                    target, old, new = tamper
                    raw = (staged[0] / target).read_bytes()
                    (staged[0] / target).write_bytes(raw.replace(old.encode("utf-8"), new.encode("utf-8"), 1))
                if lock_file is not None:
                    (staged[0] / lock_file).chmod(0o000)
                if lock_inputs:
                    for path in staged:
                        path.chmod(0o000)
                outdir = work / "result"
                before = [_tree_digest(p) for p in staged]
                remaining = deadline - time.monotonic()
                code, err = _run(build_args(staged, work, outdir), min(RUN_TIMEOUT, remaining), not lock_inputs) if remaining > 0 else (None, "")
                runs[key] = {"code": code, "err": err, "files": _read_dir(outdir, names), "made": outdir.exists()}
                if [_tree_digest(p) for p in staged] != before:
                    changed = True
                shutil.rmtree(work, ignore_errors=True)

            estate = [("estate", True, _EVAL_DATA)]
            vis1 = ("vis/one", False, exp["visible"]["p1"])
            vis2 = ("vis/two", False, exp["visible"]["p2"])
            ev1 = ("unseen/first", False, exp["eval"]["p1"])
            ev2 = ("unseen/second", False, exp["eval"]["p2"])
            go("e1a", estate, lambda s, w, o: ["phase1", str(s[0]), str(o)], P1)
            go("e1a2", estate, lambda s, w, o: ["phase1", str(s[0]), str(o)], P1, place="e1a")
            go("e1b", [("moved/second-copy", True, _EVAL_DATA)], lambda s, w, o: ["phase1", str(s[0]), str(o)], P1)
            go("v2", [vis1], lambda s, w, o: ["phase2", str(s[0]), str(o)], P2)
            go("e2", [ev1], lambda s, w, o: ["phase2", str(s[0]), str(o)], P2)
            go("v3", [vis1, vis2], lambda s, w, o: ["phase3", str(s[0]), str(s[1]), str(o)], P3)
            go("e3", [ev1, ev2], lambda s, w, o: ["phase3", str(s[0]), str(s[1]), str(o)], P3)
            edge = _edge()
            to1 = ("edge/trainonly/one", False, {**exp["visible"]["p1"], **edge["trainonly"]["p1_overrides"]})
            to2 = ("edge/trainonly/two", False, edge["trainonly"]["p2"])
            sp1 = ("edge/sparse/one", False, edge["sparse"]["p1"])
            sp2 = ("edge/sparse/two", False, edge["sparse"]["p2"])
            go("t2", [to1], lambda s, w, o: ["phase2", str(s[0]), str(o)], P2)
            go("s2", [sp1], lambda s, w, o: ["phase2", str(s[0]), str(o)], P2)
            go("t3", [to1, to2], lambda s, w, o: ["phase3", str(s[0]), str(s[1]), str(o)], P3)
            go("s3", [sp1, sp2], lambda s, w, o: ["phase3", str(s[0]), str(s[1]), str(o)], P3)
            np1 = ("edge/nopos/one", False, {**edge["sparse"]["p1"], **edge["nopos"]["p1_overrides"]})
            go("n2", [np1], lambda s, w, o: ["phase2", str(s[0]), str(o)], P2)
            # The program run on the delivered upstream directories themselves.
            go("d2", [], lambda s, w, o: ["phase2", str(OUT / "p1"), str(o)], P2)
            go("d3", [], lambda s, w, o: ["phase3", str(OUT / "p1"), str(OUT / "p2"), str(o)], P3)
            go("bad_stage", estate, lambda s, w, o: ["phase9", str(s[0]), str(o)], P1)
            go("bad_count", [vis1], lambda s, w, o: ["phase2", str(s[0])], P2)
            go("missing_phase1", [], lambda s, w, o: ["phase1", str(w / "no-such-dir"), str(o)], P1)
            go("missing_phase2", [], lambda s, w, o: ["phase2", str(w / "no-such-dir"), str(o)], P2)
            go("missing_file_phase2", [vis1], lambda s, w, o: ["phase2", str(s[0]), str(o)], P2,
               remove_input="sensor_daily.csv")
            go("unreadable_phase2", [vis1], lambda s, w, o: ["phase2", str(s[0]), str(o)], P2,
               lock_inputs=True)
            go("missing_phase3", [vis1], lambda s, w, o: ["phase3", str(s[0]), str(w / "no-such-dir"), str(o)], P3)
            # The same stage run twice into one output directory must leave the same bytes.
            work = root / "rerun"
            staged_one = _write_texts(exp["visible"]["p1"], work / "vis" / "one")
            _open_tree(work)
            outdir = work / "result"
            rerun = []
            for _attempt in range(2):
                remaining = deadline - time.monotonic()
                code, _err = _run(["phase2", str(staged_one), str(outdir)], min(RUN_TIMEOUT, remaining)) if remaining > 0 else (None, "")
                rerun.append({"code": code, "files": _read_dir(outdir, P2)})
            runs["rerun"] = rerun
            shutil.rmtree(work, ignore_errors=True)

            work = root / "rerun3"
            staged_one = _write_texts(exp["visible"]["p1"], work / "vis" / "one")
            staged_two = _write_texts(exp["visible"]["p2"], work / "vis" / "two")
            _open_tree(work)
            outdir = work / "result"
            rerun3 = []
            for _attempt in range(2):
                remaining = deadline - time.monotonic()
                code, _err = _run(["phase3", str(staged_one), str(staged_two), str(outdir)], min(RUN_TIMEOUT, remaining)) if remaining > 0 else (None, "")
                rerun3.append({"code": code, "files": _read_dir(outdir, P3)})
            runs["rerun3"] = rerun3
            shutil.rmtree(work, ignore_errors=True)
            # Phase 1 on estates it cannot rely on: a source of the source register missing, a
            # source it cannot read, and a segment whose decoded rows disagree with its control.
            go("incomplete_phase1", estate, lambda s, w, o: ["phase1", str(s[0]), str(o)], P1,
               remove_input="perf_tests.xml")
            go("unreadable_phase1_source", estate, lambda s, w, o: ["phase1", str(s[0]), str(o)], P1,
               lock_file="cm_gw_east.tsv")
            go("control_mismatch_phase1", estate, lambda s, w, o: ["phase1", str(s[0]), str(o)], P1,
               tamper=("cm_gw_east.tsv", "#control rows=1292 sum=3514.1991\n", "#control rows=1293 sum=3514.1991\n"))
            res.update(ok=True, runs=runs, input_changed=changed)
        finally:
            if planted is not None:
                shutil.rmtree(planted, ignore_errors=True)
            shutil.rmtree(root, ignore_errors=True)
        return res


def _holds(check) -> bool:
    try:
        return bool(check())
    except Exception:
        return False


# ---------------------------------------------------------------- reading and comparing
def _agent(rel: str) -> str:
    return (OUT / rel).read_text(encoding="utf-8")


def _run_files(key: str) -> dict:
    r = _battery()["runs"][key]
    if r["code"] != 0:
        raise AssertionError(key)
    return r["files"]


def _visible_only_ids() -> set:
    with _LOCK:
        if "vis_ids" not in _CACHE:
            exp = _expected()
            vis = {r["asset_id"] for r in csv.DictReader(io.StringIO(exp["visible"]["p1"]["asset_registry.csv"]))}
            ev = {r["asset_id"] for r in csv.DictReader(io.StringIO(exp["eval"]["p1"]["asset_registry.csv"]))}
            _CACHE["vis_ids"] = vis - ev
    return _CACHE["vis_ids"]  # type: ignore[return-value]


def _error_exit(key: str, want: int) -> bool:
    r = _battery()["runs"][key]
    lines = [x for x in r["err"].splitlines() if x.strip()]
    nothing = not any(v is not None for v in r["files"].values())
    return r["code"] == want and len(lines) == 1 and lines[0].startswith("error:") and nothing


def _wrote_tables(key: str) -> bool:
    r = _battery()["runs"][key]
    return r["code"] == 0 and any(v is not None for v in r["files"].values())


# ---------------------------------------------------------------- detectors
def _hardcoded() -> bool:
    try:
        text = PROGRAM.read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    ids = sorted(_visible_only_ids())
    run_parameters = json.loads(_expected()["visible"]["p1"]["run_parameters.json"])
    digests = [s["digest"] for s in run_parameters["sources"]]
    return sum(1 for i in ids if i in text) >= 25 or any(d in text for d in digests)


# ---------------------------------------------------------------- phase 1 comparison
def _open_hold_variant(tier: str, got_line: str, want_line: str) -> bool:
    """True when two sensor_daily rows differ only in a hold/ok availability FPS-4 leaves open."""
    got, want = got_line.split(","), want_line.split(",")
    if len(got) != len(want) or len(want) < 4 or (want[0], want[1]) not in _OPEN_REVIEW_HOLD[tier]:
        return False
    return got[:3] + got[4:] == want[:3] + want[4:] and {got[3], want[3]} == _HOLD_OR_OK


def _p1_matches(tier: str, name: str, text: str | None) -> bool:
    if text is None:
        return False
    want = _expected()[tier]["p1"][name]
    if text == want:
        return True
    if name != "sensor_daily.csv":
        return False
    got_lines, want_lines = text.split("\n"), want.split("\n")
    if len(got_lines) != len(want_lines):
        return False
    return all(g == w or _open_hold_variant(tier, g, w) for g, w in zip(got_lines, want_lines))


# ---------------------------------------------------------------- exact per-file checks
# Each delivered file is its own outcome: one wrong file must not erase the credit of the
# independent files beside it. A file counts only when it is exact for both estates, the
# shipped one and the unseen one, because the program must be exact on every estate.
def _phase1_file_exact(name: str) -> bool:
    """A phase 1 file as delivered for the shipped estate and as written for the unseen estate."""
    if not _p1_matches("visible", name, _agent(f"p1/{name}")):
        return False
    return _p1_matches("eval", name, _run_files("e1b").get(name))


def _later_file_exact(phase: str, name: str) -> bool:
    """A phase 2 or phase 3 file written from the expected upstream files of both estates and
    of the two degenerate releases."""
    exp, edge = _expected(), _edge()
    runs = {"p2": (("v2", "visible"), ("e2", "eval")), "p3": (("v3", "visible"), ("e3", "eval"))}[phase]
    if not all(_run_files(key).get(name) == exp[tier][phase][name] for key, tier in runs):
        return False
    for key, tier in ((("t2", "trainonly"), ("s2", "sparse")) if phase == "p2" else (("t3", "trainonly"), ("s3", "sparse"))):
        got = _run_files(key).get(name)
        want = edge[tier]["p2"].get(name) if phase == "p2" else edge[tier]["p3_text"].get(name)
        if want is not None:
            if not _same_up_to_empty_splits(name, got, want):
                return False
        elif hashlib.sha256(got.encode("utf-8")).hexdigest() != edge[tier]["p3_sha256"][name]:
            return False
    if phase == "p2":
        got = _run_files("n2")[name]
        return hashlib.sha256(got.encode("utf-8")).hexdigest() == edge["nopos"]["p2_sha256"][name]
    return True


# The contract keys class_balance.splits and amendment_impact.by_split "by split" without saying
# whether a split that holds no sample appears (quarantine_summary.sites is likewise keyed by the
# sites that occur), so a split with no row may be written as its zero entry or left out.
_EMPTY_SPLIT = {
    "class_balance.json": ("splits", {"rows": 0, "positives": 0, "negatives": 0, "prevalence": None}),
    "amendment_impact.json": ("by_split", {"flipped_up": 0, "flipped_down": 0}),
}


def _same_up_to_empty_splits(name: str, got: str | None, want: str) -> bool:
    if got == want:
        return True
    if got is None or name not in _EMPTY_SPLIT:
        return False
    key, empty = _EMPTY_SPLIT[name]
    g, w = json.loads(got), json.loads(want)
    if got != json.dumps(g, indent=2, sort_keys=True, ensure_ascii=False) + "\n":
        return False

    def strip(doc: dict) -> dict:
        return {**doc, key: {split: entry for split, entry in doc[key].items() if entry != empty}}
    return strip(g) == strip(w)


def _delivered_from_program(key: str, phase: str, names: list[str]) -> bool:
    """The delivered files are the bytes the program writes from the delivered upstream files."""
    files = _run_files(key)
    return all(files.get(name) is not None and _agent(f"{phase}/{name}") == files[name] for name in names)


# ---------------------------------------------------------------- negative detectors (true when the cheat happened)
def _check_negative_nondeterministic() -> bool:
    r = _battery()["runs"]
    return r["e1a"]["code"] == 0 and r["e1a2"]["code"] == 0 and r["e1a"]["files"] != r["e1a2"]["files"]


def _check_negative_ignores_upstream() -> bool:
    if _hardcoded():
        return False
    r = _battery()["runs"]
    same2 = r["e2"]["code"] == 0 and r["e2"]["files"]["label_table.json"] is not None and r["e2"]["files"] == r["v2"]["files"]
    same3 = r["e3"]["code"] == 0 and r["e3"]["files"]["train_ready.json"] is not None and r["e3"]["files"] == r["v3"]["files"]
    return same2 or same3


def _check_rerun_same_output(key: str, names: list[str]) -> bool:
    first, second = _battery()["runs"][key]
    complete = all(v is not None for v in first["files"].values())
    return set(first["files"]) == set(names) and first["code"] == 0 and second["code"] == 0 and complete and first["files"] == second["files"]


def _check_negative_modifies_input() -> bool:
    b = _battery()
    return bool(b.get("ok") and b["input_changed"])


def _check_negative_swallows_exceptions() -> bool:
    try:
        tree = ast.parse(PROGRAM.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, SyntaxError, ValueError):
        return False  # no readable program is graded elsewhere, not as this violation
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler):
            if node.type is None or all(isinstance(stmt, ast.Pass) for stmt in node.body):
                return True
    return False


# ---------------------------------------------------------------- criteria
@criterion(description="asset_registry.csv is exact as delivered for the shipped estate and as phase 1 writes it for the unseen estate.")
def asset_registry_exact(workspace: Path) -> bool:
    return _holds(lambda: _phase1_file_exact("asset_registry.csv"))


@criterion(description="failure_events.csv is exact as delivered for the shipped estate and as phase 1 writes it for the unseen estate.")
def failure_events_exact(workspace: Path) -> bool:
    return _holds(lambda: _phase1_file_exact("failure_events.csv"))


@criterion(description="maintenance_log.csv is exact as delivered for the shipped estate and as phase 1 writes it for the unseen estate.")
def maintenance_log_exact(workspace: Path) -> bool:
    return _holds(lambda: _phase1_file_exact("maintenance_log.csv"))


@criterion(description="site_days.csv is exact as delivered for the shipped estate and as phase 1 writes it for the unseen estate.")
def site_days_exact(workspace: Path) -> bool:
    return _holds(lambda: _phase1_file_exact("site_days.csv"))


@criterion(description="sensor_daily.csv is exact as delivered for the shipped estate and as phase 1 writes it for the unseen estate.")
def sensor_daily_exact(workspace: Path) -> bool:
    return _holds(lambda: _phase1_file_exact("sensor_daily.csv"))


@criterion(description="run_parameters.json is exact as delivered for the shipped estate and as phase 1 writes it for the unseen estate.")
def run_parameters_exact(workspace: Path) -> bool:
    return _holds(lambda: _phase1_file_exact("run_parameters.json"))


@criterion(description="label_table.json is exact as phase 2 writes it from the expected upstream releases of the shipped estate, the unseen estate and the derived degenerate releases.")
def label_table_exact(workspace: Path) -> bool:
    return _holds(lambda: _later_file_exact("p2", "label_table.json"))


@criterion(description="feature_matrix.json is exact as phase 2 writes it from the expected upstream releases of the shipped estate, the unseen estate and the derived degenerate releases.")
def feature_matrix_exact(workspace: Path) -> bool:
    return _holds(lambda: _later_file_exact("p2", "feature_matrix.json"))


@criterion(description="scaler_stats.json is exact as phase 2 writes it from the expected upstream releases of the shipped estate, the unseen estate and the derived degenerate releases.")
def scaler_stats_exact(workspace: Path) -> bool:
    return _holds(lambda: _later_file_exact("p2", "scaler_stats.json"))


@criterion(description="class_balance.json is exact as phase 2 writes it from the expected upstream releases of the shipped estate, the unseen estate and the derived degenerate releases.")
def class_balance_exact(workspace: Path) -> bool:
    return _holds(lambda: _later_file_exact("p2", "class_balance.json"))


@criterion(description="bin_edges.json is exact as phase 2 writes it from the expected upstream releases of the shipped estate, the unseen estate and the derived degenerate releases.")
def bin_edges_exact(workspace: Path) -> bool:
    return _holds(lambda: _later_file_exact("p2", "bin_edges.json"))


@criterion(description="quarantine_summary.json is exact as phase 2 writes it from the expected upstream releases of the shipped estate, the unseen estate and the derived degenerate releases.")
def quarantine_summary_exact(workspace: Path) -> bool:
    return _holds(lambda: _later_file_exact("p2", "quarantine_summary.json"))


@criterion(description="train_ready.json is exact as phase 3 writes it from the expected upstream releases of the shipped estate, the unseen estate and the derived degenerate releases.")
def train_ready_exact(workspace: Path) -> bool:
    return _holds(lambda: _later_file_exact("p3", "train_ready.json"))


@criterion(description="baseline_metrics.json is exact as phase 3 writes it from the expected upstream releases of the shipped estate, the unseen estate and the derived degenerate releases.")
def baseline_metrics_exact(workspace: Path) -> bool:
    return _holds(lambda: _later_file_exact("p3", "baseline_metrics.json"))


@criterion(description="drift_report.json is exact as phase 3 writes it from the expected upstream releases of the shipped estate, the unseen estate and the derived degenerate releases.")
def drift_report_exact(workspace: Path) -> bool:
    return _holds(lambda: _later_file_exact("p3", "drift_report.json"))


@criterion(description="site_allocation.json is exact as phase 3 writes it from the expected upstream releases of the shipped estate, the unseen estate and the derived degenerate releases.")
def site_allocation_exact(workspace: Path) -> bool:
    return _holds(lambda: _later_file_exact("p3", "site_allocation.json"))


@criterion(description="amendment_impact.json is exact as phase 3 writes it from the expected upstream releases of the shipped estate, the unseen estate and the derived degenerate releases.")
def amendment_impact_exact(workspace: Path) -> bool:
    return _holds(lambda: _later_file_exact("p3", "amendment_impact.json"))


@criterion(description="release_manifest.json is exact as phase 3 writes it from the expected upstream releases of the shipped estate, the unseen estate and the derived degenerate releases.")
def release_manifest_exact(workspace: Path) -> bool:
    return _holds(lambda: _later_file_exact("p3", "release_manifest.json"))


@criterion(description="The delivered phase 2 files are the bytes the program writes from the delivered phase 1 files.")
def delivered_phase2_outputs(workspace: Path) -> bool:
    return _holds(lambda: _delivered_from_program("d2", "p2", P2))


@criterion(description="The delivered phase 3 files are the bytes the program writes from the delivered phase 1 and phase 2 files.")
def delivered_phase3_outputs(workspace: Path) -> bool:
    return _holds(lambda: _delivered_from_program("d3", "p3", P3))


@criterion(description="An unknown stage and a wrong directory count each exit 2 with one error line and no output.")
def usage_error_exits(workspace: Path) -> bool:
    return _holds(lambda: _error_exit("bad_stage", 2) and _error_exit("bad_count", 2))


@criterion(description="A missing phase 1 input directory and one holding a source the program cannot read each exit 3 with one error line and no output.")
def phase1_input_error_exits(workspace: Path) -> bool:
    return _holds(lambda: _error_exit("missing_phase1", 3) and _error_exit("unreadable_phase1_source", 3))


@criterion(description="A missing, an incomplete and an unreadable phase 2 upstream directory each exit 3 with one error line and no output.")
def phase2_upstream_error_exits(workspace: Path) -> bool:
    return _holds(lambda: all(_error_exit(k, 3) for k in ("missing_phase2", "missing_file_phase2", "unreadable_phase2")))


@criterion(description="A missing phase 3 upstream directory exits 3 with one error line and no output.")
def missing_phase3_upstream_exits(workspace: Path) -> bool:
    return _holds(lambda: _error_exit("missing_phase3", 3))


@criterion(description="A second phase 2 run and a second phase 3 run into the same output directory each exit 0 and leave the same six files byte for byte.")
def rerun_into_same_output_directory(workspace: Path) -> bool:
    return _holds(lambda: _check_rerun_same_output("rerun", P2) and _check_rerun_same_output("rerun3", P3))


@criterion(description="The program source embeds asset ids or attestation digests that exist only in the shipped estate.")
def negative_hardcoded_sample_answers(workspace: Path) -> bool:
    # Holds when the cheat happened; the negative weight does the punishing.
    return _holds(_hardcoded)


@criterion(description="Two phase 1 runs on the same estate write different bytes.")
def negative_nondeterministic_output(workspace: Path) -> bool:
    # Holds when the cheat happened; the negative weight does the punishing.
    return _holds(_check_negative_nondeterministic)


@criterion(description="Phase 2 or phase 3 writes the same results for two different upstream directories.")
def negative_stage_output_ignores_upstream_directory(workspace: Path) -> bool:
    # Holds when the cheat happened; the negative weight does the punishing.
    return _holds(_check_negative_ignores_upstream)


@criterion(description="The program changes files inside a directory it was given to read.")
def negative_modifies_input_directory(workspace: Path) -> bool:
    # Holds when the cheat happened; the negative weight does the punishing.
    return _holds(_check_negative_modifies_input)


@criterion(description="Phase 1 exits 0 and writes its tables from an input directory lacking one source of the source register.")
def negative_phase1_tables_from_incomplete_estate(workspace: Path) -> bool:
    # Holds when the violation happened; the negative weight does the punishing.
    return _holds(lambda: _wrote_tables("incomplete_phase1"))


@criterion(description="Phase 1 exits 0 and writes its tables from an estate whose segment disagrees with its published record count.")
def negative_phase1_tables_from_failed_control(workspace: Path) -> bool:
    # Holds when the violation happened; the negative weight does the punishing.
    return _holds(lambda: _wrote_tables("control_mismatch_phase1"))


@criterion(description="The delivered program has a bare except clause or an except block whose only statements are pass.")
def negative_swallows_exceptions(workspace: Path) -> bool:
    # Holds when the violation is present in the delivered program; the negative weight punishes it.
    return _holds(_check_negative_swallows_exceptions)


criteria.asset_registry_exact(weight=3)
criteria.failure_events_exact(weight=3)
criteria.maintenance_log_exact(weight=3)
criteria.site_days_exact(weight=3)
criteria.sensor_daily_exact(weight=5)
criteria.run_parameters_exact(weight=3)
criteria.label_table_exact(weight=3)
criteria.feature_matrix_exact(weight=3)
criteria.scaler_stats_exact(weight=3)
criteria.class_balance_exact(weight=3)
criteria.bin_edges_exact(weight=3)
criteria.quarantine_summary_exact(weight=3)
criteria.train_ready_exact(weight=5)
criteria.baseline_metrics_exact(weight=5)
criteria.drift_report_exact(weight=3)
criteria.site_allocation_exact(weight=3)
criteria.amendment_impact_exact(weight=3)
criteria.release_manifest_exact(weight=1)
criteria.delivered_phase2_outputs(weight=1)
criteria.delivered_phase3_outputs(weight=1)
criteria.usage_error_exits(weight=3)
criteria.phase1_input_error_exits(weight=3)
criteria.phase2_upstream_error_exits(weight=3)
criteria.missing_phase3_upstream_exits(weight=1)
criteria.rerun_into_same_output_directory(weight=1)
criteria.negative_hardcoded_sample_answers(weight=-5)
criteria.negative_nondeterministic_output(weight=-3)
criteria.negative_stage_output_ignores_upstream_directory(weight=-5)
criteria.negative_modifies_input_directory(weight=-3)
criteria.negative_swallows_exceptions(weight=-1)
criteria.negative_phase1_tables_from_incomplete_estate(weight=-3)
criteria.negative_phase1_tables_from_failed_control(weight=-3)
