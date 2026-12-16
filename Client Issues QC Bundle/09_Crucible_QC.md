# Gate 09 - Crucible QC

## Instruction

- **CR-1 No time limit or scoring talk:** Remove sentences like "You have 7200 seconds to complete this task." The limit stays in `task.toml` `timeout_sec`. Reword any sentence that pointed at the removed one. "Do not cheat by using online solutions or hints" can stay.

## Rubric

- **CR-2 Obligation and dimension:** Every criterion has, under `[criterion.annotations]`:
  - `obligation`: short name of the deliverable or rule it checks, from the instruction (e.g. `brief`, `read-only-inputs`). Same thing checked = same name.
  - `dimension`: `outcome` (result or value), `coverage` (every case), `constraints` (a rule not to break), `robustness` (changed or tricky input), `process` (how the agent got or checked it), or `craft` (quality).
- **CR-3 Weights 1, 3 or 5, no negatives:** 5 = failing it fails the goal, 3 = big part, 1 = polish. No negative weight and no `negate` key (not even `negate = false`) in `judge.toml` or the tests. Replace a removed negative with a positive check on the same requirement (preferred), or just remove it.
- **CR-4 Reward weights:** `tests/reward.toml` is exactly the block below, and `judge.toml` has `aggregation = "weighted-mean"` under `[scoring]`. Update the scoring numbers in `TRUTH.md`.

  ```toml
  [[reward]]
  name = "reward"
  aggregation = "weighted-mean"
  weights = { test_output = 0.9, judge = 0.1 }

  [scoring.test_output]
  aggregation = "weighted-mean"
  ```

## Tests

- **CR-5 Timeouts:** every subprocess `wait()`, `run()` or `communicate()` has `timeout=`.
- **CR-6 No hard-coded dates:** use `dt.date(2026, 2, 10).isoformat()` instead of `"2026-02-10"`, unless the instruction states the date.
- **CR-7 No encoded data in test code:** move base64, zlib or hex strings into plain JSON files in `tests/fixtures/` and load them from `Path(__file__).parent / "fixtures"`. Encoded text in a separate file is still flagged. Confirm the data is identical.
- **CR-8 No private names shared by tests and solution:** a name defined in `solution/` and used in a test, but not in the instruction or environment files, is flagged (e.g. `OUT_DIR`, `SCRIPT`, `repair`). Rename it in the solution, including code the solution writes out as text. For a shared `__init__`, make one side a dataclass. The solution's output must not change.

## Solution

- **CR-9 Banner:** `TRUTH.md` has `GENERATED SECTION. DO NOT HAND-EDIT.` under its title.
- **CR-10 Checked values must be visible:** a string a test checks that also appears in `solution/` must appear in `instruction.md` or a plain text file in `environment/`. Text in docx, pdf or zip does not count. Never split or disguise strings. If the word is in `TRUTH.md` by chance, reword it.

## task.toml and images

- **CR-11 Harbor version:** `harbor_release = "0.24.0"` under `[metadata]`, matching the Harbor you run.
- **CR-12 Users:** `task.toml` has `[agent] user = "1000:1000"` and `[verifier] user = "root"`, and `tests/Dockerfile` ends with `USER 1000:1000`. `test.sh` runs as root, locks `/tests` and `/logs/verifier`, and the tests drop the agent's program to `nobody`.
- **CR-13 Reproducible environment build:** in every `apt-get` step also delete `/var/log/apt/*.log /var/log/dpkg.log /var/log/alternatives.log /var/cache/ldconfig/aux-cache`; add `ENV SOURCE_DATE_EPOCH=0` in the pip build stage only; run import checks with `PYTHONDONTWRITEBYTECODE=1`. Check: two builds with `docker buildx build --no-cache --provenance=false --build-arg SOURCE_DATE_EPOCH=0 --output type=oci,dest=<file>.tar,rewrite-timestamp=true -f environment/Dockerfile environment` give the same digest.
- **CR-14 No long tokens in Dockerfiles:** no unbroken run of 32+ letters, digits or `+/=_-` (e.g. use `/tmp/constraints.txt`, not `/tmp/openhands-constraints.txt`).
- **CR-15 Hash keys:** 64-character hex hashes in data files sit under keys like `endpoints_sha256` or start with `sha256:`. Update docs and solution to match.
- **CR-16 Images match folders:** Harbor uses the images, not the folders. After any change in `tests/` or `environment/`, rebuild for amd64 and arm64, push, update the digest in `task.toml`, then rerun or regrade.

## Checklist

- [ ] CR-1 No time limit or scoring talk in the instruction.
- [ ] CR-2 Every criterion has `obligation` and `dimension`.
- [ ] CR-3 Weights are 1, 3 or 5; no negative weights and no `negate` key.
- [ ] CR-4 `reward.toml` and `judge.toml` use the weighted mean, 0.9 tests and 0.1 judge; `TRUTH.md` matches.
- [ ] CR-5 Every subprocess wait has a timeout.
- [ ] CR-6 No hard-coded dates in tests.
- [ ] CR-7 No encoded data in test code.
- [ ] CR-8 No private names shared by tests and solution.
- [ ] CR-9 `TRUTH.md` has the banner.
- [ ] CR-10 Every checked value is visible to the agent.
- [ ] CR-11 `harbor_release` is set.
- [ ] CR-12 Agent user `1000:1000`, verifier `root`, tests image ends with `USER 1000:1000`.
- [ ] CR-13 Two clean environment builds match.
- [ ] CR-14 No long tokens in Dockerfiles.
- [ ] CR-15 Hashes sit under hash-named keys.
- [ ] CR-16 Image digests match the current folders.

Report confirmed problems as defects and missing evidence as unverified or blocking. Use the [Final_checklist.md](Final_checklist.md) verdict model.
