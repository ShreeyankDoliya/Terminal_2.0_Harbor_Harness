"""Tests for scripts/account_allocator.py — the cross-process account lease.

The bridge already rotates *within* one pool. What it cannot do is stop two
concurrent `run-with-subscription.sh` processes from both starting at slot 0,
which quietly funnels two runs onto one subscription while the rest idle. The
allocator is the only thing preventing that, and the failure is invisible —
both runs succeed, just against a single account — so these tests pin the
properties that make it work: claims are exclusive, releases are exact, and a
crashed holder's lease is reaped instead of leaking forever.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

ALLOCATOR = Path(__file__).resolve().parents[1] / "account_allocator.py"


def _alloc(db: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(ALLOCATOR), "--db", str(db), *args],
        capture_output=True,
        text=True,
        timeout=60,
    )


@pytest.fixture
def pool(tmp_path: Path) -> str:
    """A three-account pool spec in the colon-separated form the bridge parses."""
    paths = []
    for name in ("a", "b", "c"):
        p = tmp_path / f"{name}.json"
        p.write_text('{"claudeAiOauth": {"accessToken": "sk-ant-oat01-TEST"}}')
        paths.append(str(p))
    return ":".join(paths)


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "accounts.db"


class TestClaimExclusivity:
    def test_two_owners_never_get_the_same_account(self, db, pool):
        first = _alloc(db, "claim", "--pool", pool, "--owner", "run1#1").stdout.strip()
        second = _alloc(db, "claim", "--pool", pool, "--owner", "run2#1").stdout.strip()
        assert first and second
        assert first != second

    def test_claim_is_idempotent_for_one_owner(self, db, pool):
        """Same owner claiming twice reuses its row — so multi-slot leases MUST
        use distinct owner suffixes, which is what the wrapper does."""
        first = _alloc(db, "claim", "--pool", pool, "--owner", "run1#1").stdout.strip()
        again = _alloc(db, "claim", "--pool", pool, "--owner", "run1#1").stdout.strip()
        assert first == again

    def test_distinct_suffixes_lease_distinct_accounts(self, db, pool):
        """The wrapper's `owner#N` scheme is what lets one run hold several
        accounts and keep in-run failover."""
        got = {
            _alloc(db, "claim", "--pool", pool, "--owner", f"run1#{i}").stdout.strip()
            for i in (1, 2)
        }
        assert len(got) == 2

    def test_exhausted_pool_reports_none_free(self, db, tmp_path):
        one = tmp_path / "only.json"
        one.write_text("{}")
        assert _alloc(db, "claim", "--pool", str(one), "--owner", "a#1").returncode == 0
        drained = _alloc(db, "claim", "--pool", str(one), "--owner", "b#1")
        assert drained.returncode == 3
        assert not drained.stdout.strip()


class TestConcurrency:
    def test_simultaneous_claims_never_double_book(self, db, tmp_path):
        """The reason this module exists. Eight processes race for six accounts
        at once: six must win distinct accounts and two must be told the pool is
        drained. A non-atomic claim shows up here as a duplicate — which in
        production is two runs silently burning one subscription."""
        paths = []
        for i in range(6):
            p = tmp_path / f"acct{i}.json"
            p.write_text("{}")
            paths.append(str(p))
        spec = ":".join(paths)

        procs = [
            subprocess.Popen(
                [sys.executable, str(ALLOCATOR), "--db", str(db),
                 "claim", "--pool", spec, "--owner", f"racer{i}#1"],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            )
            for i in range(8)
        ]
        results = [(p.wait(timeout=60), p.stdout.read().strip()) for p in procs]

        won = [out for rc, out in results if rc == 0 and out]
        drained = [rc for rc, _ in results if rc == 3]
        assert len(won) == 6, f"expected 6 winners, got {len(won)}"
        assert len(won) == len(set(won)), f"double-booked: {won}"
        assert len(drained) == 2


class TestRelease:
    def test_release_frees_only_that_owner(self, db, pool):
        mine = _alloc(db, "claim", "--pool", pool, "--owner", "run1#1").stdout.strip()
        theirs = _alloc(db, "claim", "--pool", pool, "--owner", "run2#1").stdout.strip()
        _alloc(db, "release", "--owner", "run1#1")

        status = _alloc(db, "status").stdout
        assert f"{os.path.basename(mine)}\tidle" in status
        assert "run2#1" in status
        assert theirs in status

    def test_released_account_is_claimable_again(self, db, tmp_path):
        one = tmp_path / "only.json"
        one.write_text("{}")
        _alloc(db, "claim", "--pool", str(one), "--owner", "a#1")
        _alloc(db, "release", "--owner", "a#1")
        again = _alloc(db, "claim", "--pool", str(one), "--owner", "b#1")
        assert again.returncode == 0
        assert again.stdout.strip() == str(one)


class TestCrashReaping:
    def test_stale_holder_is_reaped_on_next_claim(self, db, tmp_path):
        """A run killed with SIGKILL never releases. Without reaping, its
        account would be leased forever and the pool would shrink each crash."""
        one = tmp_path / "only.json"
        one.write_text("{}")
        _alloc(db, "claim", "--pool", str(one), "--owner", "dead#1")

        # Rewind the heartbeat an hour: exactly what the DB looks like once a
        # holder has been gone longer than the stale window.
        con = sqlite3.connect(db)
        con.execute("UPDATE accounts SET heartbeat_at = ?", (int(time.time()) - 3600,))
        con.commit()
        con.close()

        rescued = _alloc(db, "claim", "--pool", str(one), "--owner", "new#1")
        assert rescued.returncode == 0
        assert rescued.stdout.strip() == str(one)

    def test_live_holder_is_not_reaped(self, db, tmp_path):
        one = tmp_path / "only.json"
        one.write_text("{}")
        _alloc(db, "claim", "--pool", str(one), "--owner", "alive#1")
        _alloc(db, "heartbeat", "--owner", "alive#1")
        assert _alloc(db, "claim", "--pool", str(one), "--owner", "other#1").returncode == 3


SCRIPT = Path(__file__).resolve().parents[1] / "run-with-subscription.sh"
SCRIPTS_DIR = SCRIPT.parent

_needs_wrapper_env = pytest.mark.skipif(
    not (SCRIPTS_DIR / ".venv" / "bin" / "python3").exists()
    or shutil.which("docker") is None,
    reason="needs scripts/.venv and a docker daemon (the wrapper preflights both)",
)


def _wrapper(pool_spec: str, *args: str) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env.update(
        {
            "ANUBIS_CC_ACCOUNT_POOL": pool_spec,
            "ANUBIS_CC_BRIDGE_SECRET": "test-secret",
            "HARBOR_BIN": "/usr/bin/true",
            "PATH": f"{SCRIPTS_DIR / '.venv' / 'bin'}:{env.get('PATH', '')}",
        }
    )
    env.pop("ANTHROPIC_BASE_URL", None)
    return subprocess.run(
        ["bash", str(SCRIPT), "--dry-run", "-p", "T", *args],
        capture_output=True, text=True, env=env, timeout=180,
    )


@_needs_wrapper_env
class TestWrapperIntegration:
    def test_default_run_does_not_touch_the_allocator(self, db, pool):
        """The no-regression test. Without --allocate the wrapper must behave
        exactly as it did before the flag existed: whole pool, no lease, no DB."""
        out = _wrapper(pool, "--alloc-db", str(db))
        assert out.returncode == 0
        assert "allocator" not in (out.stdout + out.stderr).lower()
        assert not db.exists()

    def test_allocate_leases_the_requested_count(self, db, pool):
        out = _wrapper(pool, "--allocate", "2", "--alloc-db", str(db))
        assert out.returncode == 0, out.stdout + out.stderr
        assert "leased 2 account(s) of 2 requested" in out.stdout

    def test_allocate_releases_every_lease_on_exit(self, db, pool):
        """A lease that outlives its run permanently shrinks the pool."""
        _wrapper(pool, "--allocate", "2", "--alloc-db", str(db))
        status = _alloc(db, "status").stdout
        assert status.count("idle") == 3
        assert "engaged_by" not in status

    def test_bare_allocate_defaults_to_two_for_failover(self, db, pool):
        """Leasing 1 would pin the run to a single credential, so a mid-run
        session expiry would have nothing to fail over to."""
        out = _wrapper(pool, "--allocate", "--alloc-db", str(db))
        assert "leased 2 account(s) of 2 requested" in out.stdout

    def test_single_account_lease_warns_that_failover_is_gone(self, db, pool):
        out = _wrapper(pool, "--allocate", "1", "--alloc-db", str(db))
        assert "in-run failover is disabled" in out.stdout + out.stderr

    def test_default_pool_spec_is_refused(self, db):
        """`default` is the one-account spec; there is nothing to divide."""
        out = _wrapper("default", "--allocate", "--alloc-db", str(db))
        assert out.returncode == 1
        assert "needs a multi-account pool" in out.stdout + out.stderr

    def test_fully_leased_pool_fails_loudly(self, db, pool):
        for i, _ in enumerate(pool.split(":")):
            _alloc(db, "claim", "--pool", pool, "--owner", f"other{i}#1")
        out = _wrapper(pool, "--allocate", "--alloc-db", str(db))
        assert out.returncode == 1
        assert "already leased by another run" in out.stdout + out.stderr


class TestSecrecy:
    def test_db_stores_paths_and_never_token_material(self, db, pool):
        """The allocator's whole safety argument is that it holds metadata only.
        A token reaching this file would put credentials somewhere nobody
        thinks to protect."""
        _alloc(db, "claim", "--pool", pool, "--owner", "run1#1")
        blob = db.read_bytes()
        assert b"sk-ant-oat01" not in blob
        assert b"accessToken" not in blob
