#!/usr/bin/env python3
"""Replay one build farm scenario and write its four reports.

Usage: replay.py SCENARIO_DIR OUT_DIR

The scenario is replayed once for every plan of plans.csv. The plan named by
farm.json "active_plan" gives actions.csv, builds.csv and summary.json; all
plans together give plan_report.json.
"""
from __future__ import annotations

import csv
import hashlib
import json
import sys
from pathlib import Path

RANK = {"release": 0, "main": 1, "pr": 2}
RETRY_BACKOFF = 45  # seconds before attempt 2 may start; doubles for each further attempt
AGING_AFTER = 900  # a queued action is treated one class more urgent after this wait
LAYER = {"lib": ("lib",), "bin": ("lib",), "test": ("lib", "bin")}


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


class Tree:
    """One accepted revision: file states, dependency edges and derived keys."""

    def __init__(self, files: dict, deps: dict):
        self.files = files  # path -> (target, content, api)
        self.deps = deps  # target -> frozenset of direct dependencies
        self._closure: dict[str, frozenset] = {}
        self._iface: dict[str, str] = {}
        self._key: dict[str, str] = {}
        self._own: dict[str, list] | None = None

    def own(self, target: str) -> list:
        if self._own is None:
            table: dict[str, list] = {}
            for path, (owner, content, api) in self.files.items():
                table.setdefault(owner, []).append((path, content, api))
            self._own = table
        return self._own.get(target, [])

    def closure(self, target: str) -> frozenset:
        found = self._closure.get(target)
        if found is None:
            acc = set()
            for dep in self.deps.get(target, ()):
                acc.add(dep)
                acc |= self.closure(dep)
            found = self._closure[target] = frozenset(acc)
        return found

    def iface(self, target: str) -> str:
        found = self._iface.get(target)
        if found is None:
            own = ",".join(sorted(f"{p}={a}" for p, _, a in self.own(target)))
            below = ",".join(sorted(self.iface(d) for d in self.deps.get(target, ())))
            found = self._iface[target] = digest(f"I|{target}|{own}|{below}")
        return found

    def key(self, target: str, kinds: dict) -> str:
        found = self._key.get(target)
        if found is None:
            own = ",".join(sorted(f"{p}={c}" for p, c, _ in self.own(target)))
            if kinds[target] == "lib":
                below = ",".join(sorted(self.iface(d) for d in self.deps.get(target, ())))
            else:
                below = ",".join(sorted(self.key(d, kinds) for d in self.closure(target)))
            found = self._key[target] = digest(f"K|{target}|{own}|{below}")
        return found

    def inputs(self, target: str, kinds: dict) -> list:
        if kinds[target] == "lib":
            return sorted(self.deps.get(target, ()))
        return sorted(self.closure(target))

    def cyclic(self) -> bool:
        state: dict[str, int] = {}
        for root in self.deps:
            if state.get(root):
                continue
            stack = [(root, iter(sorted(self.deps.get(root, ()))))]
            state[root] = 1
            while stack:
                node, it = stack[-1]
                for nxt in it:
                    mark = state.get(nxt, 0)
                    if mark == 1:
                        return True
                    if mark == 0:
                        state[nxt] = 1
                        stack.append((nxt, iter(sorted(self.deps.get(nxt, ())))))
                        break
                else:
                    state[node] = 2
                    stack.pop()
        return False


class Scenario:
    def __init__(self, root: Path):
        self.farm = json.loads((root / "farm.json").read_text(encoding="utf-8"))
        self.targets = {row["target"]: row for row in read_csv(root / "targets.csv")}
        self.kinds = {name: row["kind"] for name, row in self.targets.items()}
        self.workers = read_csv(root / "workers.csv")
        self.outages = read_csv(root / "outages.csv")
        self.plans = read_csv(root / "plans.csv")
        files = {r["path"]: (r["target"], r["content"], r["api"]) for r in read_csv(root / "sources.csv")}
        deps: dict[str, set] = {}
        for row in read_csv(root / "deps.csv"):
            deps.setdefault(row["target"], set()).add(row["dep"])
        root_tree = Tree(files, {t: frozenset(d) for t, d in deps.items()})
        self.commits = []
        with (root / "commits.jsonl").open(encoding="utf-8") as handle:
            for line in handle:
                if line.strip():
                    self.commits.append(json.loads(line))
        self.trees: dict[int, Tree] = {0: root_tree}
        self.kind_of: dict[int, str] = {}
        self.parent_of: dict[int, int] = {}
        self.reject: dict[int, str] = {}
        for commit in self.commits:
            self._admit(commit)

    def _admit(self, commit: dict) -> None:
        seq, parent = commit["seq"], commit["parent"]
        if parent not in self.trees:
            self.reject[seq] = "parent"
            return
        base = self.trees[parent]
        files = dict(base.files)
        deps = {t: set(d) for t, d in base.deps.items()}
        for change in commit["changes"]:
            if not self._apply(change, files, deps):
                self.reject[seq] = "change"
                return
        tree = Tree(files, {t: frozenset(d) for t, d in deps.items() if d})
        if tree.cyclic():
            self.reject[seq] = "cycle"
            return
        self.trees[seq] = tree
        self.kind_of[seq] = commit["kind"]
        self.parent_of[seq] = parent

    def _apply(self, change: dict, files: dict, deps: dict) -> bool:
        op = change["op"]
        if op == "modify":
            if change["path"] not in files:
                return False
            owner = files[change["path"]][0]
            files[change["path"]] = (owner, change["content"], change["api"])
        elif op == "add":
            if change["path"] in files or change["target"] not in self.targets:
                return False
            files[change["path"]] = (change["target"], change["content"], change["api"])
        elif op == "delete":
            if change["path"] not in files:
                return False
            del files[change["path"]]
        elif op == "dep_add":
            target, dep = change["target"], change["dep"]
            if target not in self.targets or dep not in self.targets or target == dep:
                return False
            if dep in deps.get(target, ()) or self.kinds[dep] not in LAYER[self.kinds[target]]:
                return False
            deps.setdefault(target, set()).add(dep)
        else:  # dep_del
            target, dep = change["target"], change["dep"]
            if dep not in deps.get(target, ()):
                return False
            deps[target].discard(dep)
        return True

    def base_of(self, seq: int) -> int:
        cur = self.parent_of[seq]
        while cur != 0 and self.kind_of[cur] == "pr":
            cur = self.parent_of[cur]
        return cur

    def goals(self, seq: int) -> list:
        tree = self.trees[seq]
        wanted = [t for t, k in self.kinds.items() if k in ("bin", "test")]
        if self.kind_of[seq] == "pr":
            base = self.trees[self.base_of(seq)]
            wanted = [t for t in wanted if tree.key(t, self.kinds) != base.key(t, self.kinds)]
        return sorted(wanted)


class Action:
    __slots__ = ("key", "target", "state", "waiting", "dependents", "subscribers",
                 "done_attempts", "worker", "start", "end", "queued_at", "not_before")

    def __init__(self, key: str, target: str):
        self.key = key
        self.target = target
        self.state = "blocked"
        self.waiting: set = set()
        self.dependents: set = set()
        self.subscribers: set = set()
        self.done_attempts = 0
        self.worker = None
        self.start = 0
        self.end = 0
        self.queued_at = 0
        self.not_before = 0


class Build:
    def __init__(self, seq: int, kind: str, start: int):
        self.seq = seq
        self.kind = kind
        self.start = start
        self.finish = start
        self.status = ""
        self.reason = ""
        self.goal_count = 0
        self.hits = 0
        self.created = 0
        self.shared = 0
        self.pending: dict[str, Action] = {}
        self.failed_goal = False
        self.branch = ""


class Replay:
    def __init__(self, scenario: Scenario, plan: dict):
        self.sc = scenario
        self.plan = plan
        enabled = set(filter(None, plan["workers"].split(";")))
        self.workers = sorted(
            (w for w in scenario.workers if w["worker"] in enabled), key=lambda w: w["worker"]
        )
        self.pools = {w["pool"] for w in self.workers}
        self.capacity = int(plan["cache_bytes"])
        self.cache: dict[str, list] = {}
        self.used = 0
        self.live: dict[str, Action] = {}
        self.running: dict[str, Action] = {}
        self.warm: dict[str, str] = {}
        self.down: set = set()
        self.rows: list = []
        self.builds: list = []
        self.open_pr: dict[str, Build] = {}
        self.stats = {"hits": 0, "inserts": 0, "evictions": 0, "skipped": 0}
        self.now = 0

    # ----- cache -----
    def insert(self, key: str, size: int) -> None:
        if size > self.capacity:
            self.stats["skipped"] += 1
            return
        if self.used + size > self.capacity:
            for victim in sorted(self.cache, key=lambda k: (self.cache[k][1], k)):
                self.used -= self.cache.pop(victim)[0]
                self.stats["evictions"] += 1
                if self.used + size <= self.capacity:
                    break
        self.cache[key] = [size, self.now]
        self.used += size
        self.stats["inserts"] += 1

    # ----- action graph -----
    def collect(self, action: Action) -> None:
        """Drop a live action nobody holds any more, then re-check its inputs."""
        if self.live.get(action.key) is not action or action.subscribers or action.dependents:
            return
        del self.live[action.key]
        if action.state == "running":
            self.rows.append((action.start, self.now, action.worker, action.target, action.key,
                              action.done_attempts + 1, "cancelled"))
            del self.running[action.worker]
        action.state = "gone"
        for upstream in sorted(action.waiting, key=lambda a: a.key):
            upstream.dependents.discard(action)
            self.collect(upstream)
        action.waiting = set()

    def end_build(self, build: Build, status: str) -> None:
        build.status = status
        build.finish = self.now
        if self.open_pr.get(build.branch) is build:
            del self.open_pr[build.branch]
        pending = sorted(build.pending.values(), key=lambda a: a.key)
        build.pending = {}
        for action in pending:
            action.subscribers.discard(build)
        for action in pending:
            self.collect(action)

    def goal_done(self, build: Build, target: str, ok: bool) -> None:
        if build.status or target not in build.pending:
            return
        del build.pending[target]
        if not ok:
            build.failed_goal = True
            if build.kind == "pr":
                self.end_build(build, "failed")
                return
        if not build.pending:
            self.end_build(build, "failed" if build.failed_goal else "passed")

    def succeed(self, action: Action) -> None:
        del self.live[action.key]
        action.state = "gone"
        self.insert(action.key, int(self.sc.targets[action.target]["out_bytes"]))
        for dependent in sorted(action.dependents, key=lambda a: a.key):
            dependent.waiting.discard(action)
            if not dependent.waiting and dependent.state == "blocked":
                dependent.state = "queued"
                dependent.queued_at = self.now
        action.dependents = set()
        for build in sorted(action.subscribers, key=lambda b: b.seq):
            self.goal_done(build, action.target, True)
        action.subscribers = set()

    def fail(self, action: Action) -> None:
        if self.live.get(action.key) is not action:
            return
        del self.live[action.key]
        action.state = "gone"
        for upstream in sorted(action.waiting, key=lambda a: a.key):
            upstream.dependents.discard(action)
        waiting, action.waiting = action.waiting, set()
        dependents, action.dependents = action.dependents, set()
        subscribers, action.subscribers = action.subscribers, set()
        for dependent in sorted(dependents, key=lambda a: a.key):
            dependent.waiting.discard(action)
            self.fail(dependent)
        for build in sorted(subscribers, key=lambda b: b.seq):
            self.goal_done(build, action.target, False)
        for upstream in sorted(waiting, key=lambda a: a.key):
            self.collect(upstream)

    # ----- phases -----
    def complete(self, worker: str) -> None:
        action = self.running.get(worker)
        if action is None or action.end != self.now:
            return
        del self.running[worker]
        action.done_attempts += 1
        attempt = action.done_attempts
        pct = int(self.sc.targets[action.target]["flaky_pct"])
        flaky = pct > 0 and int(digest(f"F|{action.key}|{attempt}"), 16) % 100 < pct
        self.rows.append((action.start, self.now, worker, action.target, action.key, attempt,
                          "flaky" if flaky else "ok"))
        action.worker = None
        if not flaky:
            self.succeed(action)
        elif attempt >= int(self.sc.farm["max_attempts"]):
            self.fail(action)
        else:
            action.state = "queued"
            action.queued_at = self.now
            action.not_before = self.now + RETRY_BACKOFF * 2 ** (attempt - 1)

    def outage_start(self, worker: str) -> None:
        self.down.add(worker)
        self.warm.pop(worker, None)
        action = self.running.pop(worker, None)
        if action is not None:
            self.rows.append((action.start, self.now, worker, action.target, action.key,
                              action.done_attempts + 1, "outage"))
            action.worker = None
            action.state = "queued"
            action.queued_at = self.now

    def arrive(self, commit: dict) -> None:
        seq = commit["seq"]
        build = Build(seq, commit["kind"], self.now)
        build.branch = commit["branch"]
        self.builds.append(build)
        if seq in self.sc.reject:
            build.status, build.reason = "rejected", self.sc.reject[seq]
            return
        if build.kind == "pr":
            older = self.open_pr.get(build.branch)
            if older is not None:
                self.end_build(older, "cancelled")
        goals = self.sc.goals(seq)
        build.goal_count = len(goals)
        if not goals:
            build.status = "empty"
            return
        tree = self.sc.trees[seq]
        kinds = self.sc.kinds
        memo: dict[str, Action | None] = {}
        created: list[Action] = []

        def resolve(target: str):
            if target in memo:
                return memo[target]
            key = tree.key(target, kinds)
            entry = self.cache.get(key)
            if entry is not None:
                entry[1] = self.now
                build.hits += 1
                self.stats["hits"] += 1
                memo[target] = None
                return None
            action = self.live.get(key)
            if action is not None:
                build.shared += 1
                memo[target] = action
                return action
            action = Action(key, target)
            self.live[key] = action
            memo[target] = action
            build.created += 1
            created.append(action)
            for dep in tree.inputs(target, kinds):
                upstream = resolve(dep)
                if upstream is not None:
                    action.waiting.add(upstream)
                    upstream.dependents.add(action)
            action.state = "blocked" if action.waiting else "queued"
            action.queued_at = self.now
            return action

        if build.kind == "pr":
            self.open_pr[build.branch] = build
        for goal in goals:
            action = resolve(goal)
            if action is not None:
                action.subscribers.add(build)
                build.pending[goal] = action
        for action in sorted(created, key=lambda a: a.target):
            if self.sc.targets[action.target]["pool"] not in self.pools:
                self.fail(action)
        if not build.status and not build.pending:
            self.end_build(build, "failed" if build.failed_goal else "passed")

    def dispatch(self) -> None:
        queued = [a for a in self.live.values() if a.state == "queued" and a.not_before <= self.now]
        if not queued:
            return
        idle = [w for w in self.workers if w["worker"] not in self.running and w["worker"] not in self.down]
        if not idle:
            return
        memo: dict[int, tuple] = {}

        def urgency(action: Action) -> tuple:
            found = memo.get(id(action))
            if found is None:
                best = [(RANK[b.kind], b.seq) for b in action.subscribers]
                best += [urgency(d) for d in action.dependents]
                found = memo[id(action)] = min(best)
            return found

        def order(action: Action) -> tuple:
            rank, seq = urgency(action)
            if self.now - action.queued_at >= AGING_AFTER:
                rank = max(0, rank - 1)
            return (rank, seq, action.target, action.key)

        queued.sort(key=order)
        setup = self.sc.farm["setup_seconds"]
        for action in queued:
            if not idle:
                break
            row = self.sc.targets[action.target]
            best = None
            for worker in idle:
                if worker["pool"] != row["pool"]:
                    continue
                speed = int(worker["speed_pct"])
                span = (int(row["work"]) * 100 + speed - 1) // speed
                cold = self.warm.get(worker["worker"]) != row["toolchain"]
                if cold:
                    span += int(setup[row["toolchain"]])
                if best is None or (cold, span) < best[:2]:
                    best = (cold, span, worker)
            if best is None:
                continue
            _, span, worker = best
            idle.remove(worker)
            name = worker["worker"]
            self.warm[name] = row["toolchain"]
            action.state = "running"
            action.worker = name
            action.start = self.now
            action.end = self.now + span
            self.running[name] = action

    def run(self) -> None:
        enabled = {w["worker"] for w in self.workers}
        starts: dict[int, list] = {}
        ends: dict[int, list] = {}
        for row in self.sc.outages:
            if row["worker"] in enabled:
                starts.setdefault(int(row["start"]), []).append(row["worker"])
                ends.setdefault(int(row["end"]), []).append(row["worker"])
        arrivals: dict[int, list] = {}
        for commit in self.sc.commits:
            arrivals.setdefault(commit["time"], []).append(commit)
        fixed = sorted(set(starts) | set(ends) | set(arrivals))
        last_arrival = max(arrivals) if arrivals else -1
        cursor = 0
        while True:
            moments = [a.end for a in self.running.values()]
            moments += [a.not_before for a in self.live.values()
                        if a.state == "queued" and a.not_before > self.now]
            if cursor < len(fixed) and (self.live or fixed[cursor] <= last_arrival):
                moments.append(fixed[cursor])
            if not moments:
                break
            self.now = min(moments)
            while cursor < len(fixed) and fixed[cursor] <= self.now:
                cursor += 1
            for worker in sorted(w for w, a in self.running.items() if a.end == self.now):
                self.complete(worker)
            for worker in sorted(ends.get(self.now, ())):
                self.down.discard(worker)
            for worker in sorted(starts.get(self.now, ())):
                self.outage_start(worker)
            for commit in sorted(arrivals.get(self.now, ()), key=lambda c: c["seq"]):
                self.arrive(commit)
            self.dispatch()

    # ----- reports -----
    def metrics(self) -> dict:
        rate = {w["worker"]: int(w["rate_milli"]) for w in self.workers}
        busy = sum(end - start for start, end, *_ in self.rows)
        cost = sum((end - start) * rate[worker] for start, end, worker, *_ in self.rows)
        failed = [b for b in self.builds if b.status == "failed" and b.kind != "pr"]
        cost += int(self.plan["rental_milli"])
        cost += int(self.sc.farm["failed_build_penalty_milli"]) * len(failed)
        turn = sorted(b.finish - b.start for b in self.builds
                      if b.kind == "pr" and b.status in ("passed", "failed"))
        p95 = turn[(95 * len(turn) + 99) // 100 - 1] if turn else 0
        feasible = p95 <= int(self.sc.farm["pr_slo_seconds"]) and not any(
            b.kind == "release" for b in failed)
        return {"busy": busy, "cost": cost, "failed": len(failed), "p95": p95, "feasible": feasible}


def write_reports(scenario: Scenario, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    report = []
    active = None
    for plan in scenario.plans:
        replay = Replay(scenario, plan)
        replay.run()
        m = replay.metrics()
        report.append({"plan": plan["plan"], "cost_milli": m["cost"], "pr_p95": m["p95"],
                       "failed_builds": m["failed"], "feasible": m["feasible"]})
        if plan["plan"] == scenario.farm["active_plan"]:
            active = (replay, m)
    feasible = [r for r in report if r["feasible"]]
    if feasible:
        chosen = min(feasible, key=lambda r: (r["cost_milli"], r["plan"]))
    else:
        chosen = min(report, key=lambda r: (r["pr_p95"], r["cost_milli"], r["plan"]))
    (out / "plan_report.json").write_text(
        json.dumps({"plans": report, "chosen": chosen["plan"]}, indent=1) + "\n", encoding="utf-8")
    replay, m = active
    with (out / "actions.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["start", "end", "worker", "target", "key", "attempt", "outcome"])
        writer.writerows(sorted(replay.rows, key=lambda r: (r[0], r[2])))
    with (out / "builds.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["seq", "kind", "status", "reason", "start", "finish", "goals", "hits",
                         "created", "shared"])
        for b in sorted(replay.builds, key=lambda b: b.seq):
            writer.writerow([b.seq, b.kind, b.status, b.reason, b.start, b.finish, b.goal_count,
                             b.hits, b.created, b.shared])
    counts = {s: 0 for s in ("passed", "failed", "cancelled", "empty", "rejected")}
    for b in replay.builds:
        counts[b.status] += 1
    summary = {
        "plan": replay.plan["plan"],
        "builds": counts,
        "actions_started": len(replay.rows),
        "busy_seconds": m["busy"],
        "cache": {"hits": replay.stats["hits"], "inserts": replay.stats["inserts"],
                  "evictions": replay.stats["evictions"], "skipped": replay.stats["skipped"],
                  "final_entries": len(replay.cache), "final_bytes": replay.used},
        "cost_milli": m["cost"],
        "pr_p95": m["p95"],
        "feasible": m["feasible"],
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("usage: replay.py SCENARIO_DIR OUT_DIR", file=sys.stderr)
        return 2
    write_reports(Scenario(Path(argv[1])), Path(argv[2]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
