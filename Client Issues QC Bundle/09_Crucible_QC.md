# Gate 09 - Crucible QC

Problems the Crucible audit found in our tasks (345b8449, 4a9d67f2, 725e575c) and how to fix them. Check by hand.

## Instruction

- **CR-1 No time limit or scoring talk:** Remove sentences like "You have 7200 seconds to complete this task." The limit stays in `task.toml` `timeout_sec`. Reword any sentence that pointed at the removed one. "Do not cheat by using online solutions or hints" can stay.

## Rubric

- **CR-2 Obligation and dimension:** Every criterion has, under `[criterion.annotations]`:
  - `obligation`: short name of the deliverable or rule it checks, from the instruction (e.g. `brief`, `read-only-inputs`). Same thing checked = same name.
  - `dimension`: `outcome` (result or value), `coverage` (every case), `constraints` (a rule not to break), `robustness` (changed or tricky input), `process` (how the agent got or checked it), or `craft` (quality).
- **CR-3 Weights 1, 3 or 5, no negatives:** 5 = failing it fails the goal, 3 = big part, 1 = polish. A "must not" criterion gets a positive weight and `negate = true`. Put `negate = true` right after `weight`, above `[criterion.annotations]`; below it, it is silently ignored.

  ```toml
  weight = 3
  negate = true

  [criterion.annotations]
  obligation = "read-only-inputs"
  dimension = "constraints"
  ```
- **CR-4 Rescale `reward.toml`:** new judge weight = old x P / (P + N). P = sum of positive weights before, N = sum of the weights you made positive. Example: 0.02 x 25 / 31 = 1/62. Update the scoring numbers in `TRUTH.md`.

## Tests

- **CR-5 Timeouts:** every subprocess `wait()`, `run()` or `communicate()` has `timeout=`.
- **CR-6 No hard-coded dates:** use `dt.date(2026, 2, 10).isoformat()` instead of `"2026-02-10"`, unless the instruction states the date.
- **CR-7 No encoded data in test code:** move base64, zlib or hex strings into plain JSON files in `tests/fixtures/` and load them from `Path(__file__).parent / "fixtures"`. Encoded text in a separate file is still flagged. Confirm the data is identical.
- **CR-8 No private names shared by tests and solution:** a name defined in `solution/` and used in a test, but not in the instruction or environment files, is flagged (e.g. 4a9d `OUT_DIR`, `SCRIPT`; 725e `repair`). Rename it in the solution, including code the solution writes out as text. For a shared `__init__`, make one side a dataclass. The solution's output must not change.

## Solution

- **CR-9 Banner:** `TRUTH.md` has `GENERATED SECTION. DO NOT HAND-EDIT.` under its title.
- **CR-10 Checked values must be visible:** a string a test checks that also appears in `solution/` must appear in `instruction.md` or a plain text file in `environment/`. Text in docx, pdf or zip does not count. Never split or disguise strings. If the word is in `TRUTH.md` by chance, reword it.

## task.toml and images

- **CR-11 Harbor version:** `harbor_release = "0.24.0"` under `[metadata]`, matching the Harbor you run.
- **CR-12 Verifier not root:** copy the setup from task 345b8449:
  - `tests/sandbox/grader-sandbox.c` unchanged (does the steps that need root).
  - `tests/Dockerfile`: the `sandbox` stage; in the last stage the `verifier` user (uid 1000), the program at `/usr/local/libexec/grader-sandbox` (`root:verifier`, mode 4750), `/tests` owned by 1000 and closed to others, and `USER 1000:1000` last.
  - `tests/test.sh`: `/usr/local/libexec/grader-sandbox prepare` first, replacing the `mkdir`/`chown`/`chmod` of `/logs/verifier`.
  - `task.toml`: `user = "1000"` under `[verifier]`.
  - `tests/test_output.py`: swap root steps for `_sandbox(...)` calls as in 345b (`setpriv`/`chroot` -> `run`, `os.killpg` -> `killpg`, `os.kill` -> `kill`, `os.chown` to nobody -> `give`, before reading agent files -> `grant`/`reclaim`, `os.geteuid() == 0` -> `os.access(SANDBOX, os.X_OK)`).
  - Check: old and new tests images give the same test scores on the same agent output.

  Setting `[verifier] user = "root"` with `USER 1000:1000` is not a fix.
- **CR-13 Reproducible environment build:** in every `apt-get` step also delete `/var/log/apt/*.log /var/log/dpkg.log /var/log/alternatives.log /var/cache/ldconfig/aux-cache`; add `ENV SOURCE_DATE_EPOCH=0` in the pip build stage only; run import checks with `PYTHONDONTWRITEBYTECODE=1`. Check: two builds with `docker buildx build --no-cache --provenance=false --build-arg SOURCE_DATE_EPOCH=0 --output type=oci,dest=<file>.tar,rewrite-timestamp=true -f environment/Dockerfile environment` give the same digest.
- **CR-14 No long tokens in Dockerfiles:** no unbroken run of 32+ letters, digits or `+/=_-` (e.g. use `/tmp/constraints.txt`, not `/tmp/openhands-constraints.txt`).
- **CR-15 Hash keys:** 64-character hex hashes in data files sit under keys like `endpoints_sha256` or start with `sha256:`. Update docs and solution to match.
- **CR-16 Images match folders:** Harbor uses the images, not the folders. After any change in `tests/` or `environment/`, rebuild for amd64 and arm64, push, update the digest in `task.toml`, then rerun or regrade.

## Checklist

- [ ] CR-1 No time limit or scoring talk in the instruction.
- [ ] CR-2 Every criterion has `obligation` and `dimension`.
- [ ] CR-3 Weights are 1, 3 or 5; "must not" criteria use `negate = true` above the annotations.
- [ ] CR-4 `reward.toml` and `TRUTH.md` match the new weights.
- [ ] CR-5 Every subprocess wait has a timeout.
- [ ] CR-6 No hard-coded dates in tests.
- [ ] CR-7 No encoded data in test code.
- [ ] CR-8 No private names shared by tests and solution.
- [ ] CR-9 `TRUTH.md` has the banner.
- [ ] CR-10 Every checked value is visible to the agent.
- [ ] CR-11 `harbor_release` is set.
- [ ] CR-12 Verifier runs as uid 1000 with unchanged scores.
- [ ] CR-13 Two clean environment builds match.
- [ ] CR-14 No long tokens in Dockerfiles.
- [ ] CR-15 Hashes sit under hash-named keys.
- [ ] CR-16 Image digests match the current folders.

Report confirmed problems as defects and missing evidence as unverified or blocking. Use the [Final_checklist.md](Final_checklist.md) verdict model.
