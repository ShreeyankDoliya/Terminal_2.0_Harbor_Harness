# Gate 06 - Reward validity QC

Read `tests/test.sh`, `tests/Dockerfile`, `tests/test_output.py`, `tests/judge.toml`, `tests/reward.toml`, and `solution/TRUTH.md` for this bundle. This gate confirms that the verifier writes a valid reward on the target Harbor version (CL-15) and that the grader, rubric and verifier image implement the contract instead of silently changing it (Step 10 of [Final_checklist.md](Final_checklist.md)). The static leads come from `run_qc.py` invoking `item6_qc.py`, which aggregates `verifier_runtime.py` and `verifier_scoring.py`. Static matching locates lines; the grounding comes from reading the contract, so open each flagged line in context before writing it up.

## Grounding rule

A bundle is CL-15 compliant when the shipping configuration runs the agent, writes a reward file whose arithmetic matches the documented weights, and leaves the attainable maximum at exactly 1.0 for a correct deliverable. The grader may normalise data only to the extent the instruction or a named contract permits; it may not trim whitespace that a stated contract treats as significant, lowercase tokens the contract pins, or accept values the contract rejects. The verifier image must install every third-party import, pin `harbor-rewardkit==0.2.1`, and set `ENV LITELLM_LOCAL_MODEL_COST_MAP=True` whenever `judge.toml` ships, so the judge call does not fetch the LiteLLM cost map from GitHub and deadlock on the verifier allowlist.

Any failure writes no valid reward or writes the wrong one. Treat missing runtime evidence as BLOCKED rather than PASS: static approval here is necessary but not sufficient for release, which also requires a recorded run on the target Harbor version with linux/amd64 and both channels active.

## Verifier runtime

- **I6-1 test.sh posture:** The last code line must be `exec rewardkit /tests --workspace /app --output /logs/verifier/reward.json` and that line must appear exactly once. Any SKIP switch, any `exit`/`return` statement, any `||` chain around the rewardkit call, any write to a reward file outside the initial `rm -f` cleanup, any `source /app/...` or PATH prefix that pulls agent-writable paths (`/app`, `$PWD`, `.`), or any test file naming a reward path or `/logs/verifier` raises a separate FAIL. These rules exist because any other posture lets the shell swallow rewardkit's exit code or overwrite the reward file after the run.
- **I6-5 tests/Dockerfile posture:** The file must exist, declare a FROM line, run `COPY . /tests/`, pin `harbor-rewardkit==0.2.1`, install every third-party import named in `tests/test_output.py` (with `PIP_ALIASES` for `yaml`, `PIL`, `cv2`, `sklearn`, `bs4`, `dateutil`, `Crypto`), and base on Python 3.12 or newer (older bases FAIL and cite 26a9a5dd where a 3.10 base broke `tomllib`). A judged bundle also needs `ENV LITELLM_LOCAL_MODEL_COST_MAP=(True|true|1)` because without it the LiteLLM import deadlocks behind the GitHub cost-map fetch. `litellm==1.107.0` FAILs under the quarantine. `litellm` without a pin WARNs, and the FROM clause WARNs when it omits `@sha256:` because a client bundle must ship a reproducible image. The final stage must end with `USER 1000:1000`; anything else FAILs.
- **I6-6 separate-mode input reads:** When `task.verifier_mode == "separate"` the verifier container does not mount `/app/data`. Any test-file string constant equal to or under an input mount that is used inside a function whose source lacks a guard (`.exists()`, `.is_dir()`, `.is_file()`, `os.path.exists/isdir/isfile`, `os.environ`, `environ.get`) FAILs because the first run on a clean host crashes. Module-level string constants WARN instead; they often feed the same path into tests by indirection.
- **I6-7 subprocess timeouts:** Every `subprocess.run/call/check_call/check_output` must pass `timeout=`; a missing timeout FAILs because a hung subprocess silently blocks reward production until the Harbor-level cap kills the whole run and writes no reward. `.communicate()` or `.wait()` without `timeout=` WARNs. Calls inside a `subprocess.TimeoutExpired` handler are intentionally ignored so cleanup scaffolding does not raise spurious alarms.

## Task runtime

- **I6-11 task.toml runtime:** `[agent] user` must be `"1000:1000"`, `[verifier] user` must be `"root"` (test.sh locks `/tests` and `/logs/verifier`, which only root can do, and drops the agent's program to `nobody`), and `[metadata] platforms` must list both `linux/amd64` and `linux/arm64`. Any other value FAILs.
- **I6-12 image pins:** `[environment] docker_image` and, in separate verifier mode, `[verifier.environment] docker_image` should be pinned by `@sha256:` digest. A missing or unpinned image only WARNs, because images are usually built after the task files. Once pushed, read the digest back from the registry with `aws ecr batch-get-image` (not from the build output), pin it, regrade, and update every recorded score field to match the new run.

## Rubric arithmetic

- **I6-8 reward.toml shape:** The file must parse, hold exactly one `[[reward]]` with name `reward`, aggregation `weighted-mean`, and `weights = { test_output = 0.9, judge = 0.1 }`; any other aggregation or weight FAILs, as does a paid channel with zero positive weight. Extra channel entries WARN. `[scoring.test_output]` must exist with aggregation `weighted-mean`. Any other criteria-bearing TOML under `tests/` WARNs because the runtime loads only `reward.toml` and will silently ignore an alternate rubric.
- **I6-9 judge.toml shape:** The file must exist whenever reward weights the judge channel, parse, declare `mode` in `{batched, individual}`, carry an `atif-trajectory` when any criterion targets trajectory, avoid criterion-level `files` under `batched` mode, and reference a `prompt_template` whose file exists and contains `{criteria}`. `[scoring].aggregation` must be `weighted-mean`, and no criterion may carry `annotations.evaluation_target`; either FAILs. Every criterion needs a description, binary `type` (anything else WARNs), and a recognised set of keys in `[judge]` and under each criterion. Zero positive criteria while reward weights judge FAIL because the channel can never earn a point. Unknown settings WARN rather than FAIL so the reviewer can confirm against the rewardkit changelog.

## Check robustness

- **I6-2 braced descriptions:** Every `@criterion(description=...)` description is run through `str.format` at import. A stray `{` or `}` that is not a `{{`, `}}`, or named placeholder raises `KeyError` and the whole rewardkit run exits with no reward.json written. The check strips doubled braces and named placeholders first, then FAILs on any remaining brace.
- **I6-3 check returns:** A rewardkit check must return a boolean. A literal `str`, `None`, or bare `return` FAILs because the aggregator treats the result as zero without flagging the author error. Numeric returns pass (rewardkit coerces them), bare `return True`/`False` passes, and no explicit return WARNs for review.
- **I6-4 unguarded reads:** Reads directly in a check body (`Path.read_text/read_bytes/open(`, bare `open(`, `json.load(s)`, `subprocess.`) that are not nested inside `try`, `with`, or an `if` whose test matches the guard regex produce one aggregated WARN. Any raised exception aborts rewardkit entirely, so reads must either live behind a guard or be wrapped in a try block that converts the failure into a scored finding.

## Grader normalisation

- **I6-10 strict-whitespace clash:** When the corpus or named contract uses language such as "no case or whitespace variants", "surrounding spaces", "exactly the token", "case-sensitive", or `str.strip()`, the grader must not normalise the field it compares. Tests that call `.strip()/.lstrip()/.rstrip()`, `.lower()/.upper()/.casefold()`, or load values through `configparser` WARN per occurrence (up to five lines per bundle). This is the client Item 6 defect in 4ee62df1 (TRUTH.md L302-304 agrees with the client), repeated in 8d3e20fb, 956d185a, 9e96e588, 9f9d7ac2, and af6f42c3. Treat any WARN here as a defect candidate; reconcile the grader with the contract before release.

## Checklist

- [ ] test.sh ends with the required rewardkit line exactly once, writes no reward bytes before it, and uses no `exit`/`return`/`||` path that could skip the call (I6-1).
- [ ] tests/Dockerfile pins `harbor-rewardkit==0.2.1`, installs every third-party import, bases on Python 3.12 or newer, sets `LITELLM_LOCAL_MODEL_COST_MAP=True` when judge.toml ships, keeps `@sha256:` on the FROM line, and ends with `USER 1000:1000` (I6-5).
- [ ] In separate verifier mode, every function that reads `/app/data` or another input mount guards the read; no module-level constant silently captures an input path (I6-6).
- [ ] Every subprocess call carries a `timeout=`, with `.communicate`/`.wait` reviewed for WARNs (I6-7).
- [ ] No `@criterion` description contains a stray `{` or `}` once literal and named placeholders are removed; every check returns a boolean (I6-2, I6-3).
- [ ] Unguarded reads in check bodies are documented or wrapped (I6-4).
- [ ] task.toml sets `[agent] user = "1000:1000"`, `[verifier] user = "root"` and both platforms (I6-11).
- [ ] Both images are pinned by a digest read back with `aws ecr batch-get-image`; after any rebuild the task was regraded and every score field updated (I6-12, WARN until the images exist).
- [ ] reward.toml is a weighted mean of test_output 0.9 and judge 0.1 with `[scoring.test_output]` also `weighted-mean`; judge.toml `[scoring]` is `weighted-mean`, has no `evaluation_target`, carries a trajectory endpoint when needed, and lists only recognised keys (I6-8, I6-9).
- [ ] The grader does not normalise fields the contract calls strict; any WARN here feeds the written release decision (I6-10).

Report established mismatches as defects and missing evidence as unverified or blocking. Use the [Final_checklist.md](Final_checklist.md) verdict model. A static PASS here is not a release PASS: the recorded Step 10 run on the target Harbor version, linux/amd64, with both channels active is still required. If the target run cannot complete, record the trial path and raise BLOCKED instead of PASS.
