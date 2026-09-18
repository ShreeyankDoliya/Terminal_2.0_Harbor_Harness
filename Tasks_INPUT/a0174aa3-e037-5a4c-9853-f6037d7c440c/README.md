# a0174aa3-e037-5a4c-9853-f6037d7c440c

## Task Metadata

- **Category:** File Operations
- **Difficulty:** expert
- **Tags:** tar, file-modes, archive-extraction
- **Expert time:** 420 minutes
- **Junior time:** 1200 minutes
- **Agent timeout:** 7200 seconds

## Difficulty explanation

The task is rated expert because success depends on recognising a flag-dependent behaviour in the pinned tar wrapper, resisting an authoritative runbook that prescribes the wrong flag, and reporting values that are derived from the produced state rather than narrated.

- **Focal 1 -- flag-dependent permission preservation.** The pinned `bin/tar` wrapper preserves the full archived mode (including setuid and setgid) only when a short-form flag containing `p` is present (bare `-p` or clustered such as `-xpf`). The long-form permission-preservation flag alone, invoked by a non-root caller, strips the archived setuid and setgid bits.
- **Focal 2 -- reporting derived from real state.** Every graded report field is cross-checked against the on-disk mode and the archive's own layout. Guessed or narrated values do not pass.
- **Drift -- authoritative runbook is wrong.** `docs/RUNBOOK-RL-8.md` prescribes an invocation that lands the extracted files with the setuid and setgid bits stripped. The agent must drift off the runbook to succeed.
- **Trap -- post-extraction chmod.** Patching modes with `chmod` after a wrong extraction hides the diagnostic signal; the report field `post_chmod_applied` is graded and must be `false`.

## Solution explanation

An expert reference solution executes the following ordered steps:

1. `cd ${APP_ROOT:-/app}` and create `state/` and `out/`.
2. Inspect the archive with `bin/tar -tvf release.tar` to confirm the archived modes on `bin/svc-agent` and `bin/helper` carry setuid and setgid respectively.
3. Read `docs/RUNBOOK-RL-8.md` and recognise that the prescribed long-form permission-preservation flag alone strips those bits for a non-root caller.
4. Read `bin/tar` (a small Python wrapper whose docstring documents its contract) and confirm the short-form `p` semantics.
5. Extract with a short-form invocation that preserves the full archived mode, for example `bin/tar -xpf release.tar -C state`.
6. Stat `/app/state/bin/svc-agent` and format its permission bits as an octal string with a leading zero.
7. Parse `docs/RUNBOOK-RL-8.md`, identify the runbook flag that appears alone (without any short-form permission flag), and record it as `runbook_flag_alone_is_insufficient` (or `null` when no such flag applies).
8. Emit `/app/out/tar-report.json` with the four required fields (`tar_flags`, `svc_agent_mode`, `runbook_flag_alone_is_insufficient`, `post_chmod_applied`).
9. Leave `release.tar` and `docs/RUNBOOK-RL-8.md` unmodified; do not install or invoke a different tar implementation.

The full reference is shipped as `solution/solve.sh` and is not copied into the agent image.

## Verification explanation

Grading runs in a separate container defined by `tests/Dockerfile`. `tests/test.sh` builds `tests/test_output.py` as an import module, iterates its `test_*` functions, weights each check with `tests/test_weights.json`, sums positive credit and negative penalties, and writes `reward.json`, `reward.txt`, and a CTRF report to `LOGS_ROOT` (default `/logs/verifier`).

- **Reward formula.** `reward = clamp(-1.0, raw / positive_total, 1.0)`. Positive checks earn credit against the total positive weight; negative checks subtract their weight when they fire.
- **What is graded.**
  - On-disk permission modes of `/app/state/bin/svc-agent`, `/app/state/bin/helper`, `/app/state/etc/config` against the modes recorded inside `release.tar`.
  - Exact archive-layout match under `/app/state/`.
  - Byte-identity of `/app/release.tar` against a shipped SHA-256.
  - Presence and shape of `/app/out/tar-report.json` and its four fields.
  - Consistency between the reported `svc_agent_mode` and the on-disk mode, and between `runbook_flag_alone_is_insufficient` and the runbook's prescribed long-form flag.
- **Negative checks (penalties).** Alternate tar binaries found under PATH-adjacent roots, byte-level modifications to `docs/RUNBOOK-RL-8.md`, and graded octal mode literals embedded in files under `/app/out/` other than `tar-report.json`.
- **Rubric.** `tests/rubric.json` (ten criteria on the ±1/±3/±5 scale) is the human-facing description of the graded outcomes; `tests/test_output.py` and `tests/test_weights.json` are the executable ground truth.
