#!/usr/bin/env python3
"""
account_allocator.py — minimal SQLite-backed account allocator.

Purpose: let many parallel `run_trajectory.sh` invocations share ONE credential
pool without ever grabbing the same account. Each run claims a distinct idle
account, heartbeats while it runs, and releases on exit. A run that crashes
stops heartbeating; the next claim reaps it (frees any account whose heartbeat
went stale). This is opt-in — the runner only calls it under `--allocate`, so
default behavior is unchanged.

SECURITY: stores ONLY metadata (account file path, owner, heartbeat time).
It NEVER stores tokens — the credential files remain the source of truth.

Schema (one table, three columns):
    accounts(
        account      TEXT PRIMARY KEY,  -- credential file path (identifies it)
        engaged_by   TEXT,              -- owner string if busy; NULL => idle
        heartbeat_at INTEGER            -- unix seconds of last liveness ping
    )
  engaged_by IS NULL  -> idle (free to claim)
  engaged_by = <owner> -> in use by that owner
  heartbeat_at         -> used only for crash reaping

Concurrency: WAL + a busy timeout + `BEGIN IMMEDIATE` make `claim` atomic across
processes, so two runs can never win the same account.

Commands (exit codes in parentheses):
    claim   --pool P --owner O [--stale N]   print chosen account path (0); none free (3)
    release --owner O
    heartbeat --owner O
    status
    reap    [--stale N]

`--db PATH` (before the subcommand) overrides the DB file; default is
$WCB_ALLOC_DB or ~/.mephisto-secrets/accounts.db.
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
import time

DEFAULT_DB = os.path.expanduser(
    os.environ.get("WCB_ALLOC_DB", "~/.mephisto-secrets/accounts.db")
)
DEFAULT_STALE = int(os.environ.get("WCB_ALLOC_STALE", "180"))  # seconds


def _now() -> int:
    return int(time.time())


def _connect(db: str, retries: int = 60, backoff: float = 0.2) -> sqlite3.Connection:
    """Open the DB, race-proof against many processes cold-starting at once.

    Order matters: set busy_timeout FIRST so every later statement (including the
    WAL switch) waits for a lock instead of failing. WAL is best-effort (it is a
    persistent, database-level setting — once any process enables it, it stays),
    and the whole setup retries on a transient "database is locked".
    """
    d = os.path.dirname(db)
    if d and not os.path.isdir(d):
        os.makedirs(d, exist_ok=True)
    last: Exception | None = None
    for _ in range(retries):
        try:
            con = sqlite3.connect(db, timeout=15)
            con.execute("PRAGMA busy_timeout=10000")  # FIRST: make locks wait, not fail
            try:
                con.execute("PRAGMA journal_mode=WAL")  # best-effort; persistent once set
            except sqlite3.OperationalError:
                pass
            con.execute(
                "CREATE TABLE IF NOT EXISTS accounts ("
                "account TEXT PRIMARY KEY, engaged_by TEXT, heartbeat_at INTEGER)"
            )
            return con
        except sqlite3.OperationalError as e:
            last = e
            if "locked" in str(e).lower() or "busy" in str(e).lower():
                time.sleep(backoff)
                continue
            raise
    raise last if last is not None else sqlite3.OperationalError("cannot open database")


def _reap(con: sqlite3.Connection, stale: int) -> None:
    """Free accounts whose holder stopped heartbeating (crashed/killed)."""
    cutoff = _now() - stale
    con.execute(
        "UPDATE accounts SET engaged_by=NULL, heartbeat_at=NULL "
        "WHERE engaged_by IS NOT NULL AND (heartbeat_at IS NULL OR heartbeat_at < ?)",
        (cutoff,),
    )


def cmd_claim(a: argparse.Namespace) -> int:
    pool = [p for p in a.pool.split(":") if p]
    if not pool:
        print("claim: empty pool", file=sys.stderr)
        return 2
    con = _connect(a.db)
    try:
        con.execute("BEGIN IMMEDIATE")
        # Register any not-yet-known pool accounts as idle.
        for p in pool:
            con.execute(
                "INSERT OR IGNORE INTO accounts(account, engaged_by, heartbeat_at) "
                "VALUES(?, NULL, NULL)",
                (p,),
            )
        _reap(con, a.stale)
        # Idempotent: if this owner already holds a pool account, reuse it.
        qmarks = ",".join("?" * len(pool))
        row = con.execute(
            f"SELECT account FROM accounts "
            f"WHERE engaged_by=? AND account IN ({qmarks}) ORDER BY account LIMIT 1",
            [a.owner, *pool],
        ).fetchone()
        if row is None:
            row = con.execute(
                f"SELECT account FROM accounts "
                f"WHERE engaged_by IS NULL AND account IN ({qmarks}) "
                f"ORDER BY account LIMIT 1",
                pool,
            ).fetchone()
        if row is None:
            con.execute("COMMIT")
            print("claim: no idle account available", file=sys.stderr)
            return 3
        acct = row[0]
        con.execute(
            "UPDATE accounts SET engaged_by=?, heartbeat_at=? WHERE account=?",
            (a.owner, _now(), acct),
        )
        con.execute("COMMIT")
        print(acct)
        return 0
    except Exception as e:  # pragma: no cover - defensive
        try:
            con.execute("ROLLBACK")
        except Exception as _exc:
            print(f"ROLLBACK failed (continuing): {_exc}", file=sys.stderr)
        print(f"claim: error: {e}", file=sys.stderr)
        return 1
    finally:
        con.close()


def cmd_release(a: argparse.Namespace) -> int:
    con = _connect(a.db)
    try:
        con.execute("BEGIN IMMEDIATE")
        con.execute(
            "UPDATE accounts SET engaged_by=NULL, heartbeat_at=NULL WHERE engaged_by=?",
            (a.owner,),
        )
        con.execute("COMMIT")
        return 0
    finally:
        con.close()


def cmd_heartbeat(a: argparse.Namespace) -> int:
    con = _connect(a.db)
    try:
        con.execute("BEGIN IMMEDIATE")
        con.execute(
            "UPDATE accounts SET heartbeat_at=? WHERE engaged_by=?",
            (_now(), a.owner),
        )
        con.execute("COMMIT")
        return 0
    finally:
        con.close()


def cmd_reap(a: argparse.Namespace) -> int:
    con = _connect(a.db)
    try:
        con.execute("BEGIN IMMEDIATE")
        _reap(con, a.stale)
        con.execute("COMMIT")
        return 0
    finally:
        con.close()


def cmd_status(a: argparse.Namespace) -> int:
    con = _connect(a.db)
    try:
        now = _now()
        rows = con.execute(
            "SELECT account, engaged_by, heartbeat_at FROM accounts ORDER BY account"
        ).fetchall()
        if not rows:
            print("(no accounts registered yet)")
        for acct, owner, hb in rows:
            if owner is None:
                state = "idle"
            else:
                age = "?" if hb is None else f"{now - hb}s ago"
                state = f"engaged_by={owner} (heartbeat {age})"
            print(f"{os.path.basename(acct)}\t{state}\t{acct}")
        return 0
    finally:
        con.close()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="account_allocator")
    p.add_argument("--db", default=DEFAULT_DB)
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("claim")
    c.add_argument("--pool", required=True, help="colon-separated account file paths")
    c.add_argument("--owner", required=True)
    c.add_argument("--stale", type=int, default=DEFAULT_STALE)
    c.set_defaults(fn=cmd_claim)

    r = sub.add_parser("release")
    r.add_argument("--owner", required=True)
    r.set_defaults(fn=cmd_release)

    h = sub.add_parser("heartbeat")
    h.add_argument("--owner", required=True)
    h.set_defaults(fn=cmd_heartbeat)

    rp = sub.add_parser("reap")
    rp.add_argument("--stale", type=int, default=DEFAULT_STALE)
    rp.set_defaults(fn=cmd_reap)

    s = sub.add_parser("status")
    s.set_defaults(fn=cmd_status)

    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
