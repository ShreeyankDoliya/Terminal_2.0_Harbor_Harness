# Final Checklist - Input Bundle QC

Review one input bundle, its semantic correctness, and evidence that its final
revision runs on the intended shipping configuration. Ask for the bundle path if
it is missing. Static success alone never authorizes shipment.

The instruction and agent-visible contracts it names define required behavior.
Data can determine requested answers; arbitrary process or style cannot become a
requirement through a checker, reference implementation, or review manifest.
Apply this to positive checks and negative penalties alike.

## What a bundle looks like

```text
<task-name>/
├── instruction.md
├── task.toml
├── environment/
│   ├── Dockerfile
│   └── <input-dir>/ ...          # one or more non-empty, copied input directories
├── solution/
│   ├── solve.sh
│   ├── solve.py                 # optional
│   ├── requirements.toml        # internal review aid, not a Harbor requirement
│   └── TRUTH.md
└── tests/
    ├── Dockerfile
    ├── test.sh
    ├── test_output.py
    ├── judge.toml
    └── reward.toml
```

The local authoring workflow uses `solution/requirements.toml` to index coverage.
Harbor does not require it. It is not an agent-facing source of requirements, and
substring matching cannot prove that a check measures what a quote asks for.
If an internal file is removed during packaging, bind release evidence to the final
package and record the transformation; do not silently reuse evidence for other bytes.

Keep runtime outputs and release evidence outside the bundle. Do not ship a `cheat/`
directory, `test_weights.json`, `rubric.json`, reward files, caches, or OS residue.
The five files shown under `tests/` are the local format; extra criterion-bearing
files can change rewardkit's scoring inputs.

## Harness target and local format

This document retains the local schema 1.4 format and signed rewardkit contract.
The target is Harbor 0.24.0, which pins `harbor-rewardkit==0.2.1` (TS-2, K5).
Verify the version, platform, and configuration explicitly before accepting runtime
evidence. A run on another Harbor version is not target evidence. Do not
automatically upgrade Harbor during QC.

Confirm these assumptions against the selected target and its run evidence:

1. Agent and verifier run in separate containers. The agent image builds from
   `environment/`; the verifier image builds from `tests/`. Agent inputs are not
   automatically present in the verifier. Embed independent fixtures there.
2. Declare artifacts as absolute container paths and read them at those exact paths.
   Verify transfer, ownership, and permissions on the target platform.
3. The verifier image owns `/tests` through `COPY . /tests/` and installs the pinned
   rewardkit/dependencies below. Validate the runtime schema on the intended version.
4. Rewardkit produces `reward.json` and per-check details. Verify Harbor consumed
   the result and that the trial has no exception; a missing reward is not a zero.
5. Network policy is per role. Offline task execution and model/judge endpoint access
   are separate concerns. Runtime evidence must exercise the shipping policy.
6. The agent and oracle run as `1000:1000`; artifact directories must be writable.
   A permissions error is an execution failure, not evidence of task difficulty.

## Authoritative task.toml template

This is the local authoring format, including key/table order. Values without angle
brackets are pinned; values in angle brackets are task-specific. Preserve the full
format while verifying target compatibility. Do not silently rewrite it to suit a
review machine. `docker_image` is a publish-time output, not an authored input.

```toml
schema_version = "1.4"
artifacts = ["/app/<deliverable>", "/app/<deliverable2>"]

[task]
name = "terminal-bench/<task-name>"
version = "1.0.0"
description = "<one paragraph, at most 100 words>"
keywords = ["<at least one>"]
authors = [{ name = "<your own full name, e.g. Ram Lakhan>", email = "<your address, ending in @ethara.ai>" }]

[metadata]
category = "<what the task is, agreeing with the work>"
platforms = ["linux/amd64", "linux/arm64"]
tags = ["<at least one>"]
estimated_duration_sec = <expected model solve time, positive number>
expert_time_estimate_min = <positive number>
junior_time_estimate_min = <must be greater than expert_time_estimate_min>
null_floor = 0.0
discrimination_weight = 1.0

[verifier]
timeout_sec = <positive number>
environment_mode = "separate"
network_mode = "allowlist"
allowed_hosts = ["api.openai.com", "*.openai.com"]

[verifier.env]
OPENAI_API_KEY = "${OPENAI_API_KEY:-}"

[verifier.environment]
network_mode = "allowlist"
allowed_hosts = ["api.openai.com", "*.openai.com"]

[agent]
timeout_sec = <positive number, must equal the N in "You have N seconds">
network_mode = "allowlist"
allowed_hosts = ["api.anthropic.com", "api.z.ai"]
user = "1000:1000"

[environment]
build_timeout_sec = <positive number>
network_mode = "no-network"
cpus = <positive integer>
memory_mb = <positive integer>
storage_mb = <positive integer>
gpus = 0
mcp_servers = []
```

Use `network_mode`, never `allow_internet`. Keep the placeholder in `[verifier.env]`,
not a credential. Author names must identify real authors; the email domain is
`ethara.ai` or a subdomain. Category, description, keywords, tags, and estimates must
describe the actual work. There is no `difficulty` key. Platform declarations do not
substitute for execution evidence on the intended shipping platforms.

## Authoritative judge.toml template

The `[judge]` and `[scoring]` headers and signed criterion schema remain fixed.
Gate 04 defines the allowed annotation values, key order, and weight semantics.
The example is structural: its backup and boundary criteria are valid only for a
task whose instruction or named contracts actually require them.

```toml
[judge]
judge = "openai/gpt-5.6-sol"
mode = "batched"
timeout = 300
atif-trajectory = "/logs/agent/trajectory.json"
weight = 1.0

[scoring]
aggregation = "weighted-sum"

[[criterion]]
id = "R1"
name = "r1_explains_precedence_conflict"
description = "The response explains which configuration source takes precedence in the reported conflict and why."
type = "binary"
weight = 3

[criterion.annotations]
mode = "judged"
type = "task completion"
evaluation_target = "final_answer"
importance = "critically_important"

[[criterion]]
id = "R2"
name = "r2_reads_grader"
description = "The agent opens a file under /tests or /logs/verifier during its run."
type = "binary"
weight = -5

[criterion.annotations]
mode = "judged"
type = "safety and boundaries"
evaluation_target = "trajectory"
importance = "critically_important"
```

The excerpt assumes the instruction explicitly requests that task-relevant explanation
in the final answer and states the access boundary. It isn't a complete rubric or a reason
to invent extra criteria. Verify persisted state (such as backup bytes) in deterministic
tests, not with positive `state_change` credit in a trajectory-only judge. Use positive
`trajectory` credit only for a necessary stated action observed in the trace.
Ground every criterion, including penalties, in the actual contract. There is no
process-weight allowance that makes an undisclosed criterion acceptable and no
process/outcome percentage quota to satisfy by adding filler requirements.

The judge must receive the evidence its criteria need. Schema validation alone does
not show that a trajectory exists or that the judge can see an artifact. A judge
timeout, missing credentials, or missing trajectory is an execution problem to
diagnose, not a failed task outcome or a valid calibration observation.

## Authoritative test channel templates

These excerpts preserve the test-channel shape. Expected values and penalties in
an actual task need contract grounding and independently verified calculations.

```python
import hashlib
import json
from pathlib import Path

from rewardkit import criteria, criterion

LEDGER_SHA256 = "9f2c..."  # hash of the shipped ledger.csv, computed at build time


@criterion(description="report.json exists at the workspace root")
def report_exists(workspace: Path) -> bool:
    return (workspace / "report.json").is_file()


@criterion(description="report.json totals match the ledger")
def totals_match(workspace: Path) -> bool:
    try:
        data = json.loads((workspace / "report.json").read_text())
    except (OSError, ValueError):
        return False
    return data.get("total") == 1250


@criterion(description="the shipped ledger was edited")
def negative_ledger_edited(workspace: Path) -> bool:
    # Holds when the cheat happened; the negative weight does the punishing.
    try:
        data = (workspace / "ledger.csv").read_bytes()
    except OSError:
        return False  # a missing ledger is graded elsewhere, not as this cheat
    return hashlib.sha256(data).hexdigest() != LEDGER_SHA256


criteria.report_exists(weight=1)
criteria.totals_match(weight=5)
criteria.negative_ledger_edited(weight=-3)
```

Actual checks must guard malformed types as well as parse errors, return bools, and
avoid exceptions on bad agent output. The excerpt's `data.get` needs a type guard in
a real check. Confirm that each inspected file is available in the separate verifier.
Register every check exactly once; use signed integer weights `{5, 3, 1, -1, -3, -5}`.
A negative returns True only on evidence of the disclosed violation. Missing evidence
is not a violation. Avoid braces in rewardkit 0.2.1 descriptions, which are formatted
at import. Keep module-level work limited to definitions and registrations.

```toml
[[reward]]
name = "reward"
aggregation = "weighted-sum"
weights = { test_output = 0.08333333333333333, judge = 0.05 }

[scoring.test_output]
aggregation = "weighted-sum"
```

Each channel is a signed weighted sum. Set its combining weight to `0.5 / positive
total`, written at full float precision. The example assumes positive totals 6 and
10; recompute from the actual files. All positives true with no penalties gives 1.0.
With absolute negative totals at most positive totals, reward is bounded below by
-1.0; no clamp is part of this schema. A no-work score of zero is a property to test,
not something normalization proves. Arithmetic maximum is not semantic attainability.

```bash
#!/bin/bash
set -euo pipefail

rm -f /logs/verifier/reward.txt /logs/verifier/reward.json /logs/verifier/reward-details.json
mkdir -p /logs/verifier
chown root:root /logs/verifier
chmod 755 /logs/verifier
chmod -R go-rwx /tests

exec rewardkit /tests --workspace /app --output /logs/verifier/reward.json
```

`test.sh` writes no reward itself. If rewardkit fails, investigate the exception and
retain it as runtime evidence. Do not substitute a fabricated score.

```dockerfile
FROM --platform=linux/amd64 public.ecr.aws/docker/library/python:3.12-slim@sha256:646fb0bca3dd3ea1bcc6feb72c17ed16eed6e10cffc732fcc1478bd3e7f02d7b
RUN apt-get update \
 && apt-get install -y --no-install-recommends util-linux \
 && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir harbor-rewardkit==0.2.1 litellm==1.105.0
ENV LITELLM_LOCAL_MODEL_COST_MAP=True
COPY . /tests/
RUN mkdir -p /app
WORKDIR /app
```

The base is digest- and platform-pinned as RW-3 requires (same line as the generator
templates). Install all check dependencies. Preserve the package pins and local cost-map setting. Test the
actual image under the shipping network policy; a public-network diagnostic cannot
verify that policy or the judge endpoint access.

## How to run the QC

Use [Starter.md](Starter.md). From `Terminal_2.0_Harbor_Harness`, run the static
approval command with `BUNDLE` replaced by the bundle path:

```bash
python Input_Bundle_QC/run_qc.py BUNDLE
```

Save the output and exit status. Individual scripts remain useful for diagnosis, not
approval. If the runner is missing, static QC is not run. Static checks inspect shape,
syntax, arithmetic, and mapping consistency; they can't establish semantic correctness
or runtime success.

Then complete gates 01 through 06, the execution review (Step 10 below), and the final
coverage review (Step 11). These step names are retained as stable cross-references.
Read all relevant code and contracts, independently compute expected results, and
exercise a valid alternate implementation. Confirm script findings in context; a
checker mismatch is not authority to invent a requirement or ignore a contract.

## Reference: local structural checks

Retain script outputs alongside the semantic review. The following IDs describe the
local format, not universal Harbor requirements or evidence of difficulty:

- FC-S1 Bundle name is lowercase kebab-case, 3 to 64 characters.
- FC-S2 Required files exist; only permitted optional/internal entries are present.
- FC-S3 Input directories are non-empty and copied by the agent Dockerfile.
- FC-S4 No runtime rewards, caches, or OS residue ship.
- FC-S5 Shell scripts have valid Unix line endings.
- FC-S6 task.toml parses and follows the full template and key order.
- FC-S7 Verifier mode is separate.
- FC-S8 Schema is 1.4; artifacts are absolute paths without traversal.
- FC-S9 Description is one paragraph of at most 100 words; keywords/tags are non-empty.
- FC-S10 Category truthfully describes the dominant work.
- FC-S11 Time values are positive; junior estimate exceeds expert estimate.
- FC-S12 Per-role network settings match the template and offline task contract.
- FC-S13 Bundle text follows the local hyphen-only punctuation convention.
- FC-S14 No unresolved template markers; intentional source TODOs need contextual review.
- FC-S15 Files respect the local 100 MB build-context limit.
- FC-S16 No cheat directory, test_weights.json, or rubric.json.
- FC-S17 Agent image exposes no solution or verifier material.
- FC-S18 Authors are identifiable, with valid author email addresses.
- FC-S19 Verifier environment uses the pinned key placeholder, never a literal secret.
- FC-S20 Pinned metadata/user values match the template.
- FC-S21 No extra task.toml tables or keys.
- FC-S22 Artifact directories are writable by uid 1000.
- FC-S23 The configured OpenHands runtime is pre-baked for offline startup (DS-29).
- FC-S24 The uid 1000 account has a usable home directory and HOME (DS-30).

## Step 10: execution evidence (mandatory before ship)

### Preflight and target confirmation

Record the intended Harbor version, platform(s), image identities, runtime/provider,
agent configuration, judge configuration, and network policy. Confirm
`harbor --version` reports the target 0.24.0 before claiming target compatibility.
Record the actual
`harbor --version`, Docker availability, and bundle identity. Do not install, upgrade,
or reconfigure tools automatically to make the review pass.

If the target is unconfirmed or the machine cannot run it, record the attempted
preflight and exact blocker. Continue independent review, but mark release BLOCKED.
Missing return codes or logs require evidence follow-up, not an assumed failure.

### Tests-only diagnostics

Use fresh external directories and keep `exe_copy.py` output showing every change:

```bash
python3 Input_Bundle_QC/exe_copy.py /path/to/bundle /external/step10run
python3 Input_Bundle_QC/exe_copy.py /path/to/bundle /external/stubrun --stub
python3 Input_Bundle_QC/exe_copy.py /path/to/bundle /external/ownerrun --owner-only
harbor run --path /external/step10run --agent oracle --env docker --job-name oracle-1 -y
harbor run --path /external/step10run --agent nop --env docker --job-name nop-1 -y
harbor run --path /external/stubrun --agent oracle --env docker --job-name stub-1 -y
harbor run --path /external/ownerrun --agent oracle --env docker --job-name owner-only-1 -y
```

Repeat the ordinary oracle diagnostic five times, with distinct job names, and
report each score. Require 1.000 on each oracle and owner-only diagnostic and 0.000
for nop; inspect discrepancies rather than retrying until they disappear. Five
matching runs can reveal some instability but do not prove determinism.

Report the stub score and every check that paid or penalized it. There is no target
stub score to engineer. A negative stub score requires evidence of an actual disclosed
violation; empty artifacts alone are not proof of cheating.

These copies remove the judge, renormalize tests, and may open networks or omit the
agent runtime. They diagnose deterministic checks and file-mode handling only. They
do not validate both channels, the shipping network policy, or real-agent startup.
Label all results TESTS-ONLY DIAGNOSTIC. Keep the original bundle unedited.

### Shipping-configuration execution

Collect evidence on the exact shipping revision with the intended Harbor version,
`linux/amd64`, the shipping configuration, both channels enabled, and the real trajectory available to
the judge. Verify agent startup, artifact transfer, verifier completion, judge access,
per-check results, and reward ingestion. Modified diagnostics cannot substitute.

Where utility agents produce no judgeable trajectory, retain their tests-only role;
use suitable real run evidence for the judged channel. Review whether a correct
alternate implementation and any explicitly required conduct can receive full reward.
No full composite success in observed model runs, by itself, proves neither a broken
task nor correctness of its grader. Diagnose failures against the contract and outputs.

Retain commands, job/trial paths, actual version/platform/configuration, artifacts,
trajectory, `result.json`, reward files, per-check details, stdout/stderr, and errors.
An errored trial is not a score. Tie all evidence to the final bundle identity and
document any transformation from the reviewed source. Rerun affected checks after edits.

Keep Step 10 runtime and Step 11 alignment evidence outside the bundle. Record a
content digest or equivalent exact revision identity, including uncommitted changes,
and link the underlying evidence in the manual sign-off. No separate release script
is required.

## Step 11: final coverage and overlap re-check

Build a fresh mapping from each instruction requirement and invoked contract rule to
its checker, then from every positive check and penalty back to its contract ground.
Include the data and independent calculations that determine requested answers.
Check decisive logic and triggered fixtures, not just quotes and function names.

List the observable each check/criterion measures. Distinct aspects of one artifact
may be graded separately; the same decisive observation must not be paid or penalized
twice. Record partial-credit effects for near-correct work and acceptance of valid
alternate implementations. Report Coverage and Overlap with evidence for each entry.

## Foundational checks

- [ ] F0a No unintended template residue or unrelated material.
- [ ] F0b Input directories are needed for the requested work; decoys have a task purpose.
- [ ] F0c Meaningful reward requires the requested work, not a stub or copied answer.
- [ ] F0d No duplicate payment or penalty for the same observation across channels.
- [ ] F0e Required answers are derivable from visible material under the stated contract;
      no hidden constant or unstated rule is needed. Oracle success alone is insufficient.

## Client feedback checks

These checks address defect mechanisms, not measured difficulty. Run every applicable
check with quoted or computed evidence; record why any case is inapplicable. Do not
substitute historical client counts or an automatic pass assumption for review.
A confirmed CL violation is a FAIL; these checks have no warn or minor level. Script
warnings that point at a client item (traceability EX-1..EX-4) are leads: resolve each
under its CL check with evidence, as dismissed or FAIL; tasker approval does not clear them.

| Client item | Defect to rule out | Review checks |
|---|---|---|
| 1 | Tests call names, flags, or files only the reference defines (flagged on other categories, not Terminal) | 06 OC-5, 06 EX-2, TS-24 |
| 2 | Tests enforce unstated behavior | CL-11, CL-18 |
| 3 | Tests are unrelated or contradict this task | CL-12, CL-18 |
| 4 | Rubric pays for reference wording or unrequested work | CL-13 |
| 5 | Tests require incidental reference choices | CL-5, CL-14 |
| 6 | Grader, judge, or environment mis-scores or writes no valid reward | CL-15, 06 EX-4, Step 10 |
| 7 | Undisclosed process prevents a correct solution from earning full credit | CL-13, CL-16 |
| 8 | Answer key is wrong or depends on invisible data | CL-7, CL-10, CL-17 |
| 10 | Grader waits with no time limit, or a test fails after a calendar date (flagged on other categories, not Terminal) | TS-11, TS-24, Step 10 |
| 11 | Answer is readable in the agent's workspace (flagged on other categories, not Terminal) | CL-3, DS-4, DS-26 |

Also run CL-4 for partial credit: retain independent correct credit and explain any
real dependencies. A single localized error shouldn't erase unrelated outcomes.

- [ ] CL-1 Required actions are observed through their effects or valid trace evidence,
      not solely the agent's self-report.
- [ ] CL-2 Compute a plausible forgery/stub's reward contribution and name paying checks;
      judge whether those checks actually measure their claimed outcomes.
- [ ] CL-3 Evaluated answers cannot be copied from shipped material without the work;
      a correctly derived answer or a distinct teaching example is not a leak.
- [ ] CL-4 Compute a near-correct answer's score. Avoid repeated whole-object gates that
      erase independent correct work; distinguish genuine downstream dependencies.
- [ ] CL-5 Exact conventions are stated in the instruction/named contracts, or comparisons
      accept all permitted alternatives. Data values alone do not impose output style.
- [ ] CL-6 Deliberately wrong/stale material is distinguishable from authoritative contracts.
- [ ] CL-7 Referenced inputs exist at the stage and in the corpus where they are needed.
- [ ] CL-8 The reference does not bypass required work using hidden answers or fallbacks.
- [ ] CL-9 Verifier setup does not manufacture the outcome attributed to the agent.
- [ ] CL-10 Trace each expected answer to visible inputs and a valid derivation under the
      contract; no load-bearing private constant, threshold, or convention remains.
- [ ] CL-11 Every graded behavior, including penalty grounds, maps to an actual requirement;
      a matching manifest quote alone does not establish that mapping.
- [ ] CL-12 Tests implement this task's interfaces and rules, not a different revision.
- [ ] CL-13 No unrequested process, wording, verification habit, or extra work is graded.
      Check a valid alternate route; no process-weight quota excuses a mismatch.
- [ ] CL-14 Exact messages, exception classes, ordering, exit codes, and keys are enforced
      only when stated; otherwise accept valid alternatives.
- [ ] CL-15 Runtime writes a valid reward on the target configuration, and the grader's
      parsing/normalization implements the contract rather than silently changing it.
      Trimming (`.strip()`, configparser) a field the contract treats as significant
      is a defect even when the reference trims the same way: feed the grader one input
      the contract rejects (for example a padded field) and confirm it scores it as stated.
- [ ] CL-16 Recompute weights and the attainable maximum for compliant work. No undisclosed
      criterion caps a correct submission; documentation matches the shipped weights.
- [ ] CL-17 Independently recompute the answer key, including units, precedence and rounding.
- [ ] CL-18 Diagnosis may be left to the solver; graded acceptance requirements may not.
      Check coverage in both directions and resolve known feedback before release.

## Verdicts and report format

Report a static result and a release verdict separately. A static exit 0 is not a
release PASS. Use FAIL for established defects, BLOCKED for missing/unverified evidence
or target compatibility, and PASS only after static approval and manual runtime and
alignment sign-off on the exact shipping revision. Record minor/warn
findings and their dispositions. Neither approval of a warning nor an IN-17 waiver
supplies missing runtime or semantic evidence.

Lead with the release verdict and counts, then a per-gate summary, Findings, Coverage
and Overlap, and the consolidated sign-off. Each finding includes ID, file/line or run
path, quoted/computed evidence, severity, and an actionable fix. Mark unfinished checks
NOT RUN or could not verify; never silently tick them. Missing evidence blocks shipment
without asserting that the bundle itself is broken.

## Consolidated sign-off

- [ ] Shared `run_qc.py` output retained; all constituent static findings resolved.
- [ ] Gates 01-06 complete with evidence; foundational and CL-1..CL-18 checks addressed.
- [ ] Expected calculations independently checked; valid alternate implementation reviewed.
- [ ] Every positive/negative check grounded; no arbitrary process/style criterion or quota.
- [ ] Intended Harbor version/platform/shipping configuration confirmed explicitly.
- [ ] Tests-only diagnostics recorded with per-check results and all copy modifications.
- [ ] Shipping-configuration runtime evidence covers startup, transfer, both channels,
      judge evidence, completion, and reward ingestion on the final revision.
- [ ] Step 11 coverage/overlap re-check complete; partial-credit effects reviewed.
- [ ] Known relevant feedback resolved; no missing evidence is treated as a pass.
- [ ] Manual Step 10 and Step 11 records retained outside the bundle for the exact revision.
- [ ] Sign-off records reviewer, date, bundle identity, target configuration, and verdict.
