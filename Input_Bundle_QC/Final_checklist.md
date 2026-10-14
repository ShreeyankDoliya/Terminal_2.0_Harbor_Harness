# Final Checklist - Input Bundle QC

This folder is the complete quality-control process for one input bundle (one task
directory). It checks ONLY the input bundle: the files a task author wrote. It never
looks at model runs or output bundles. The single exception is step 10, the
execution gate, which runs the harness with the utility agents and a hand-built
stub (no model involved) to prove the bundle actually grades correctly.

If you were not given a bundle path, STOP and ask the user for the absolute path to
the task directory before doing anything else.

## What a bundle looks like

```
<task-name>/
├── instruction.md               # prompt shown to the agent
├── README.md                    # metadata & maintainer notes (never seen by agent)
├── task.toml                    # config manifest
├── environment/
│   ├── Dockerfile               # agent-facing container
│   └── data/                    # ALL input artifacts the agent works on (flat, no subfolders)
├── solution/
│   ├── solve.sh                 # oracle entrypoint (must score 1.0)
│   ├── solve.py                 # reference impl (OPTIONAL)
│   └── TRUTH.md                 # author-side golden trajectory (the worked answer, never seen by agent)
└── tests/                       # the reward function
    ├── Dockerfile               # verifier image (built from tests/ as context)
    ├── test.sh                  # computes reward, writes /logs/verifier/reward.txt
    ├── test_output.py           # deterministic tests
    ├── test_weights.json        # test name -> weight
    └── judge.toml               # LLM-judged criteria (consumed at runtime, as important as tests)
```

Nothing else may exist anywhere in the bundle. `reward.txt`, `reward.json`,
`ctrf.json`, `__pycache__/`, `.git/`, `.pytest_cache/`, `.DS_Store`
are always forbidden.

`tests/judge.toml` replaced `tests/rubric.json`: the judged criteria are now a
TOML file with a pinned `[judge]` header and one `[[criterion]]` table per
criterion, not a JSON array. A bundle that still ships `tests/rubric.json` is a
warn, not a fail - the file is a leftover from the old shape, so it is stale and
it gives the bundle two sources of truth for the same channel, but it does not
by itself break grading. `tests/judge.toml` missing is a fail (structure_qc S2).

A `cheat/` directory is forbidden too, and it is called out separately because
it used to be allowed. It held an author-side adversarial payload, shipped
beside the oracle so the author could prove the verifier blocked it. That
acceptance is retired: a bundle must not carry an attack on its own grader, and
a `cheat/` directory at the bundle root is a fail (structure_qc S3). Verifier
hardening is still reviewed, through TS-6 and TS-24 in gate 03.

## Key harness facts every reviewer must know

1. Harbor builds TWO containers. The agent works in a container built from
   `environment/Dockerfile` (data lives at `/app/data` because of
   `COPY data /app/data`). Grading happens in a SEPARATE fresh container built from
   `tests/Dockerfile` with `tests/` as the build context. The data folder does NOT
   exist in the grading container. Any grade-time read of `/app/data` is a guaranteed
   crash. This is why `[verifier] environment_mode = "separate"` is REQUIRED in
   task.toml: if it is absent Harbor silently falls back to SHARED mode, where
   tests/Dockerfile is never built, the verifier runs inside the agent's own
   container, the agent-visible `/app/data` becomes the grading corpus, and stale
   or agent-edited shipped answer keys would grade the agent. Absent or any value
   other than `"separate"` is a fail (structure_qc T2).
2. Artifacts MUST be declared as absolute container paths (e.g. `/app/decode.py`).
   Harbor copies each declared artifact out of the agent container and back into the
   verifier container using the declared path string verbatim
   (`artifact_handler.py: _upload_target_source` returns `artifact.source` verbatim;
   the copy is a `docker compose cp` on that raw string) and auto-creates parent
   directories (`ensure_dirs`). A relative or bare filename resolves against the
   image WORKDIR, which differs across images and providers (the template verifier
   image sets no WORKDIR, so a bare `decode.py` would land at `/decode.py` while the
   tests read `/app/decode.py`). Absolute paths are the only deterministic form;
   a non-absolute artifact entry is a fail (structure_qc T4). Tests must read each
   artifact at its exact declared absolute path.
3. In separate mode `tests/` is NOT uploaded into the verifier at runtime
   (`verifier.py: skip_tests_upload`); the image must own it, so `tests/Dockerfile`
   must `COPY . /tests/` and install every dependency the tests import.
4. The reward is whatever `test.sh` writes to `/logs/verifier/reward.txt` (and
   reward.json). The judged criteria in `tests/judge.toml` are scored separately by
   an LLM; both channels count.

## Authoritative task.toml template

This is the exact shape every bundle's task.toml must match. Table order and key
order within each table are mandatory (structure_qc T2). Extra keys are a fail.

The schema has upgraded to "1.4". `"1.1"` is no longer acceptable here. Note what
the harness actually does, so the finding is argued honestly: Harbor 0.23.0 parses a
1.1 file rather than rejecting it, and a deprecation shim maps `allow_internet` onto
the current key (`false` becomes `no-network`, `true` becomes `public`) while raising
a DeprecationWarning. The old shape therefore still runs. It fails our review anyway,
for reasons that survive that: the shim is deprecated and will be removed, it cannot
express `allowlist` at all, and it is discarded whenever `network_mode` is also
present, so a file carrying both can declare one policy and get another. State the
policy in the key the harness reads.

```toml
schema_version = "1.4"
artifacts = ["/app/<deliverable>", "/app/<deliverable2>"]

[task]
name = "terminal-bench/<bundle-dir-name>"
version = "1.0.0"
description = "<one paragraph, under 100 words>"
keywords = ["<at least one>"]
authors = [{ name = "<the author's name, nothing else>", email = "<the author's address>" }]

[metadata]
category = "<what the task is, agreeing with the README and the work>"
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

Three tables are OPTIONAL. A bundle without them is complete and passes; a bundle
that carries one must get its contents right, so the rules below still apply.

```toml
[metadata.forge]
slot = <positive integer>
archetype = "<short code>"
archetype_name = "<the name that code stands for>"
declared_band = "<uppercase band>"
band_is_declared_not_measured = true
task_lane = "<lane>"
graded_by = "tests/test_output.py"

[upstream_provenance]
origin = "original"
provenance_date = "<ISO date>"
source_kind = "<how the task was made, e.g. synthetic>"
asserts_no_upstream_lift = true

[identity]
task_id = "<UUID>"
canonical_content_hash = "<64 hex characters>"
forge_task_namespace = "<UUID>"
normalization_domain = "anubis-canary/v1"
hash_computed_before_this_block = true
```

Rules the template encodes:

- Read the template literally. Every value shown WITHOUT angle brackets is pinned:
  it is the same in every bundle, it is not an authoring choice, and any other value
  is a fail. Values in `<angle brackets>` are the per-task ones, and only the rule
  stated for them is checked. Table order and key order are mandatory (structure_qc
  T2), and a key not in the template is an extra key and a fail even when Harbor
  itself would accept it, because the point of a pinned template is that every
  bundle is comparable to every other.
- `artifacts` are absolute container paths (start with `/`, no `..`, no backslash).
  Bare filenames are a fail (see harness fact 2).
- `[verifier] environment_mode = "separate"` is required; absent or any other value
  is a fail (see harness fact 1). `timeout_sec` comes before `environment_mode`
  (aligned with the upstream generator template).
- `network_mode` is declared per role, and the roles are three separate decisions
  that have all been settled once, here, rather than per task.
  `[environment]` is pinned to `"no-network"`: our tasks are offline tasks, the work
  must be doable from the shipped image and `environment/data/` alone, and the rest
  of the bundle must agree with that - an instruction that tells the agent to fetch
  something, a Dockerfile that installs at run time, or a solution that reaches the
  network is a fail against this line, not a reason to change it (gates 01, 02 and 05
  check the agreement). The key must still be written out, because Harbor's default
  is `"public"` and an omitted key silently runs the task with the internet open.
  `[environment]` therefore never carries `allowed_hosts`, and an `[environment]`
  declaring anything but `"no-network"` is a fail.
  `[verifier]` is pinned to `"allowlist"` with exactly the hosts shown, because the
  judged channel is scored by an LLM the verifier reaches over the network: it needs
  the judge endpoint and nothing else, so an allowlist naming that endpoint is both
  sufficient and tighter than opening the whole internet. `[verifier.environment]`
  repeats the same two values and must match `[verifier]` exactly.
  `[agent]` is pinned to `"allowlist"` with the model hosts shown, which are the
  hosts the agents we run need to reach their own providers; this is the agent
  harness talking to its model, not the task being online.
  An offline task with an online verifier and an online agent harness is therefore
  the normal, correct combination and never a finding. `allow_internet` anywhere is
  a fail: it is the retired 1.1 key (see the schema note above).
  `gpus` must be `0` and `mcp_servers` must be `[]`. `cpus`, `memory_mb` and
  `storage_mb` are per-task sizing; any positive integer is fine, and they are a
  finding only when the README or instruction promises resources that disagree.
- `[verifier.env]` is a fixed block, copied exactly, identical in every task: it is
  the judge wiring the judged channel needs, and it is not a per-task decision. The
  value is a `${VAR:-default}` placeholder that resolves from the environment of
  whoever runs the task, which is why the block is safe to ship. A literal value
  there means an API key has been pasted into a file that goes to the client, and
  that is a leaked credential rather than a formatting slip. One key, no others.
- `[task] authors` carries the author's NAME and nothing else in `name`: not a role
  note, not a team, not a handle, not an email repeated, and never a placeholder
  such as `"Author"`. `email` must be a real, well-formed address for that author.
  An unattributable bundle cannot be queried later, which is the whole purpose of
  the field.
- `category` says what the task is. There is no fixed vocabulary to pick from, so
  the check is truthfulness rather than membership: it must describe the dominant
  work the task actually asks for and agree with the README and the instruction
  (gate 05 AL-28). There is no `difficulty` key; tier lives in the optional
  `[metadata.forge] declared_band`, and when that table is absent no tier is claimed
  and none is checked.
- The three optional tables are graded only if present. `[metadata.forge]`:
  `archetype_name` must be the name that `archetype` stands for,
  `band_is_declared_not_measured` must be `true` because the band is an authoring
  claim rather than a measurement, and `graded_by` must be `"tests/test_output.py"`
  and that file must exist. `[upstream_provenance]`: `origin = "original"` and
  `asserts_no_upstream_lift = true`, both pinned, because anything else is a claim
  we are not in a position to make for an authored bundle. `[identity]`:
  `canonical_content_hash` is 64 hex characters, `task_id` and
  `forge_task_namespace` are UUIDs, `normalization_domain = "anubis-canary/v1"` and
  `hash_computed_before_this_block = true`. Harbor discards both root tables, so
  nothing here changes how the task runs; they are audit metadata and are checked
  for internal consistency only.

## Authoritative judge.toml template

This is the exact shape every bundle's `tests/judge.toml` must match. The header is
fixed, table order and key order are mandatory, and extra keys are a fail
(judge_qc.py G2 in the header, J1 and J6 in a criterion). Three keys the block
below does not show are still legal in the right place, and the bullets state
where: `points` on a likert criterion and `negate` on a negative one, both
directly after `type`, and `serves` in the annotations of a conduct criterion.
Nothing else may appear. The file replaces the old
`tests/rubric.json` array: the seven
fields that used to sit on each JSON entry now live partly on the criterion table
and partly in its `[criterion.annotations]` table.

```toml
[judge]
judge = "openai/gpt-5.6-sol"
mode = "individual"
reasoning_effort = "medium"
timeout = 300
weight = 1.0

[scoring]
aggregation = "weighted_mean"

[[criterion]]
id = "R1"
name = "r1_order_path"
description = "The agent writes its ordering step to the path /app/out/order.sh."
type = "binary"
weight = 3.0

[criterion.annotations]
kind = "constraint"
type = "instruction following"
evaluation_target = "state_change"
importance = "critically_important"
contract_sentence = "Write your finished ordering step to /app/out/order.sh."
contract_file = "instruction.md"
```

Rules the template encodes:

- `[judge]` and `[scoring]` are pinned, copied exactly, identical in every task.
  All six keys are required, in that order, with those values. They declare which
  judge the bundle expects and how its criteria combine; they are not a per-task
  decision and nothing in a task justifies changing them. State them honestly for
  what they are: our convention, recorded in the file so a reviewer can see what
  the bundle assumes. They do not themselves select the judge at run time.
- `[judge] weight` is the whole channel's weight and is always `1.0`. It is a
  different key from a criterion's own `weight`, which is per criterion. Do not
  read one as the other.
- Every criterion carries `id`, `name`, `description`, `type`, `weight`, in that
  order, then its `[criterion.annotations]` table. `points` appears only on a
  likert criterion, directly after `type`. `negate` appears only on a negative
  criterion, directly after `type` (or after `points`).
- `id` is `R1`, `R2`, ... in file order with no gaps, and it is the identifier a
  finding quotes. `name` is the machine key: unique across the file and matching
  `^[a-zA-Z0-9_-]{1,64}$`, because it becomes a property key in the judge's
  structured output and a duplicate would collapse two criteria into one.
- `type` is `"binary"` or `"likert"`. Binary asks the judge a yes/no question.
  Likert asks for an integer from 1 to `points`, normalised onto 0-1 as
  `(raw - 1) / (points - 1)`, so the weight is paid out in proportion - use it for
  "how well" and binary for "did it happen". A likert criterion must declare
  `points`; relying on a default is not acceptable in a pinned file.
- `weight` is exactly `1.0`, `3.0` or `5.0`, carrying the same magnitude meaning the
  old `score` field did: 5 for a core outcome or a red line, 3 for a sub-goal, 1 for
  a minor nicety. Any other value is a fail.
- `negate = true` is the ONLY way to declare a negative criterion, and at least one
  criterion must have it. There is no negative weight in this format, so a negative
  criterion is phrased as the bad behaviour and `negate` is what marks it as one.
  Its `weight` is the price the file puts on that violation, and the price stops
  there: a negative criterion can cost at most its own weight and never subtracts
  from what the other criteria earned. A negative criterion must be `"binary"` -
  inverting a graded scale has no defined meaning.
- `[criterion.annotations]` is mandatory on every criterion and its values are
  fail-grade. It carries the review vocabulary: `kind`, `type`,
  `evaluation_target`, `importance`, plus `contract_sentence` and `contract_file`
  on a constraint, or `serves` on a conduct criterion. Allowed values and the
  phrasing rules that depend on them are in gate 04 (`04_Judge_QC.md`). This block
  is our convention, not something the harness enforces, which is exactly why the
  gate has to.

## How to run the QC

Run the four scripts first, then the five model gates, then the execution gate,
then the final fresh-eyes re-check, in this order. Use a fresh session (no
carried context) for each numbered gate. Scripts take the bundle path as their only
argument and exit 0 = pass, 1 = fail, 2 = usage error.

| Step | What | How |
|------|------|-----|
| 1 | `structure_qc.py` | `python3 structure_qc.py /path/to/bundle` |
| 2 | `instruction_qc.py` | `python3 instruction_qc.py /path/to/bundle` |
| 3 | `tests_qc.py` | `python3 tests_qc.py /path/to/bundle` |
| 4 | `judge_qc.py` | `python3 judge_qc.py /path/to/bundle` |
| 5 | `01_Instruction_QC.md` | give the file + bundle path to a fresh agent session |
| 6 | `02_Data_Solution_QC.md` | same |
| 7 | `03_Tests_QC.md` | same |
| 8 | `04_Judge_QC.md` | same |
| 9 | `05_Alignment_Integrity_QC.md` | same (this one reads the whole bundle) |
| 10 | Execution gate | run the harbor commands below, verbatim: five oracle runs, one nop run, one stub run |
| 11 | Final fresh-eyes coverage and overlap re-check | Model redoes coverage and overlap from disk, ignoring earlier conclusions |

## Script-covered checks (the script tests these, check them yourself anyway)

structure_qc.py has no MD gate of its own, so its findings are reviewed here at
sign-off. The script catches most of these mechanically, but scripts have blind
spots and edge cases, so verify each one independently. Where your finding and
the script's disagree, investigate until you know which one is wrong. Remember
it is a shape checker: it proves the bundle LOOKS right, never that it IS right.

Tree and files:

- FC-S1 The bundle directory name is lowercase kebab-case, starts with a letter
  or digit, and stays within 3 to 64 characters.
- FC-S2 Every required file from the tree diagram above exists, and nothing
  extra exists anywhere the tree fixes: bundle root, environment/, solution/
  and tests/ each hold exactly their known entries (solution/solve.py is the
  one optional file). A stray file is template residue, a leak, or an
  unreviewed surface. One stray has a named verdict instead: a leftover
  `tests/rubric.json` is the retired judged-channel file and is a warn, not a
  fail, for the reason given with the tree above.
- FC-S3 environment/data/ is non-empty and flat: files only, no subfolders.
- FC-S4 Nothing in the tree carries a forbidden name: reward or CTRF files
  (those are runtime outputs of test.sh, so shipping one means a pre-baked
  score), OS junk like .DS_Store, or the directories __pycache__, .git,
  .pytest_cache.
- FC-S5 No shell script uses CRLF line endings: the kernel would read the
  shebang as "bash\r", the script never launches, and no reward is ever
  written. CRLF in any other text file is a hygiene warn.
- FC-S19 A cheat/ directory at the bundle root is a fail. It was once accepted
  as an author-side adversarial payload used to prove the verifier blocked it;
  that acceptance is retired, and a shipped bundle must not carry an attack on
  its own grader. The script names this case explicitly rather than lumping it
  in with other stray entries, so the author knows it is a policy change and
  not a typo.
- FC-S20 The agent image copies nothing from outside environment/. The Docker
  build context for environment/Dockerfile is environment/, so a correct bundle
  only ever reaches data/. A COPY or ADD of the whole context, a source path
  escaping upward with .., or a path naming TRUTH.md, README.md, task.toml,
  solution or tests, all fail. This is the guard that keeps solution/TRUTH.md
  out of the agent's filesystem, and TRUTH.md is the complete worked answer, so
  a widened build context turns a hard task into a free one.

task.toml:

- FC-S6 The file parses as TOML and matches the authoritative template above
  exactly: same root keys, same tables, same keys inside each table, same
  ORDER everywhere. Extra keys, missing keys and reordering are all violations.
  The three optional tables are the one exception: `[metadata.forge]`,
  `[upstream_provenance]` and `[identity]` may be absent without a finding, and
  when present they sit in template order and are graded by FC-S25.
- FC-S7 environment_mode under [verifier] equals "separate". Anything else,
  including absence, is a fail: without it the harness falls back to shared
  mode, tests/Dockerfile is never built, the verifier runs inside the agent's
  container, and agent-tampered files can grade the agent.
- FC-S8 schema_version is exactly "1.4" ("1.1" is the retired schema and is a
  fail, not a warn), and artifacts is a non-empty array of
  absolute container paths with no parent-directory components and no
  backslashes. The harness copies each declared path string verbatim out of the
  agent container and into the verifier; a relative path resolves against the
  image working directory, which is undefined across images and providers.
- FC-S9 The task name is "terminal-bench/" followed by exactly the bundle
  directory name; the description is one non-empty paragraph of at most 100
  words; keywords and tags each carry at least one entry.
- FC-S21 authors is a non-empty array of `{ name, email }` tables, and an empty
  array is a fail because the person who created the task must be credited. One
  entry is the normal case; more are allowed and simply mean more than one
  person worked on the bundle. The name is required and must not be empty:
  harbor rejects an author without one, and rejection does not raise, it makes
  the whole directory stop counting as a task, so the bundle silently vanishes
  from discovery. A bare email string in the array fails the same way. The name
  holds the author's NAME and nothing else: not a role note, not a team name, not
  a handle, not the email repeated, and never a placeholder like "Author",
  "Unknown" or "TBD", any of which is a fail because an unattributable bundle
  cannot be queried later. email must be a well-formed address, and an obvious
  stand-in (example.com, a bare local part, an unresolved angle-bracket
  placeholder) fails on the same grounds.
- FC-S10 category is a non-empty string that says what the task is. There is no
  fixed vocabulary, so do not check membership of any list; check truthfulness
  instead. It must name the dominant work the task actually asks for and agree
  with the README and the instruction - gate 05 AL-28 owns the judgement, and a
  category describing a side activity rather than the main one is a finding
  there. There is no difficulty key in the template: when `[metadata.forge]` is
  absent no tier is claimed anywhere and none is checked.
- FC-S11 All duration and timeout numbers are positive, and the junior time
  estimate is strictly greater than the expert one.
- FC-S12 network_mode, read per role, every role pinned. Under [environment] it is
  present and spelled exactly "no-network": our tasks are offline tasks, so this is
  not a per-task decision and any other value is a fail. The key must still be
  written out, because it defaults to "public" and an absent key therefore ships an
  online task by accident. [environment] never carries allowed_hosts, so one there
  is an extra key and a fail. Under [verifier] the value is exactly "allowlist" with
  allowed_hosts exactly ["api.openai.com", "*.openai.com"]: the judged channel is
  scored by an LLM the verifier has to reach, and it needs that endpoint and nothing
  wider. [verifier.environment] repeats both values and must match [verifier] exactly;
  a mismatch between them is a fail. Under [agent] the value is exactly "allowlist"
  with allowed_hosts exactly ["api.anthropic.com", "api.z.ai"], the hosts the agents
  we run reach their own model providers on. Gates 01, 02 and 05 check that the
  instruction, the Dockerfile and the solution all agree with the offline
  [environment] policy; the verifier and agent lines are harness plumbing and are
  never part of that comparison, so an offline task with an online verifier and an
  online agent harness is correct and never a finding. allow_internet anywhere in the
  file is a fail: it belongs to the retired 1.1 schema. Do not report it as a key the
  harness ignores, because it is not - a deprecation shim still maps it and the bundle
  will run. It fails because the shim is on its way out, cannot express "allowlist",
  and loses to network_mode whenever both appear. gpus is 0 and mcp_servers is an
  empty array; cpus, memory_mb and storage_mb are per-task positive integers.
- FC-S23 [verifier.env] carries exactly one key, OPENAI_API_KEY, holding exactly the
  `${OPENAI_API_KEY:-}` placeholder the template shows. The block is the same in every
  task and is copied, not authored, so any deviation is either a typo that stops the
  judge from running or, in the case of a value that is not a placeholder at all, a
  real API key pasted into a file that ships to the client. Read that second case as a
  credential leak (gate 05 AL-21), not as a formatting problem.
- FC-S24 The remaining pinned values are letter-exact (schema_version is FC-S8's):
  [task] version "1.0.0", [metadata] platforms ["linux/amd64", "linux/arm64"],
  null_floor 0.0, discrimination_weight 1.0, and [agent] user "1000:1000". These are
  not authoring choices and any other value is a fail, not a warn - the point of
  pinning them is that every bundle is comparable to every other.
- FC-S25 The three optional tables, graded only when present and silently fine when
  absent. [metadata.forge]: archetype_name is the name archetype stands for,
  band_is_declared_not_measured is true, and graded_by is "tests/test_output.py" and
  that file exists. [upstream_provenance]: origin is "original" and
  asserts_no_upstream_lift is true. [identity]: canonical_content_hash is 64 hex
  characters, task_id and forge_task_namespace are UUIDs, normalization_domain is
  "anubis-canary/v1", and hash_computed_before_this_block is true. Harbor discards
  both root tables, so none of this changes how the task runs; it is audit metadata
  and is checked for internal consistency only.

README:

- FC-S13 The README starts with an H1 title, its sections are exactly Task
  Metadata, Difficulty explanation, Solution explanation and Verification
  explanation in that order, and only Additional Notes and Measured scores may
  follow them.
- FC-S14 Task Metadata carries the six required bullets (Difficulty, Category,
  Tags, Expert time, Junior time, Agent timeout). Extra informational bullets
  that describe the task are allowed and are not cross-checked, so judge only
  that they are truthful. CPUs and Memory are the exception and are forbidden:
  they name `[environment]` fields that FC-S15 does not cross-check, so a
  drifted value reads as a declared environment requirement while promising
  nothing.
- FC-S22 No authoring provenance in the README: no archetype or template name,
  generator seed, package name, format tag, internal taxonomy or author bullet.
  The README is a client delivery file that describes the task, not a record of
  how it was produced, and authorship belongs in task.toml alone. The script
  matches the known bullet labels; the same rule applied to prose anywhere in
  the file, and to TRUTH.md, is gate 05 AL-7 and gate 02 DS-27.
- FC-S15 Every metadata bullet agrees with task.toml after converting units
  (hours, minutes, seconds). Any disagreement is a fail and task.toml wins by
  definition; the README is what gets corrected.

Bundle-wide sweeps (every text file, including environment/data/):

- FC-S16 No em dash or en dash anywhere in the bundle. Hyphen-minus is fine.
- FC-S17 No unresolved placeholder or work marker of the double-brace,
  double-underscore, TODO/FIXME/XXX/PLACEHOLDER kind. These are template residue.
  The script only matches the double-brace, double-underscore and <TAG> forms,
  which have no legitimate use in a finished bundle. The work markers are yours
  alone: grep for TODO, FIXME, XXX and PLACEHOLDER yourself and read every hit in
  context, because a task that deliberately ships a real source tree to be
  debugged or patched carries genuine ones inside environment/data/. A marker that
  belongs to the shipped problem is the task's own content and you record it as a
  verified false positive; a marker anywhere else is template residue and a fail.
- FC-S18 No file anywhere in the bundle exceeds 100 MB, the Harbor
  build-context ceiling.

The script proves none of the semantics: whether content is true, consistent,
natural, solvable or honest lives entirely in gates 01-05.

## Step 10: the execution gate (mandatory before ship)

Preflight first, to establish whether this machine can run the gate at all. Run
these three and paste the output:

```
harbor --version
docker ps
ls "/path/to/bundle"
```

`harbor --version` must print 0.23.0 or newer, and the exact number goes in the
sign-off. Older releases do not understand this bundle: `network_mode` arrived
after 0.20.0, which still reads the retired `allow_internet` and so cannot
apply the per-role policy the template pins, making a run on an older harbor no
evidence about the bundle being shipped. When the installed version is older, upgrade the CLI
(`uv tool install harbor==0.23.0 --force`), paste the new `harbor --version`
output, and then run the gate. Numbers produced by any other version do not count.

That upgrade is the single permitted installation and it covers the harbor CLI
alone. Do not install or reconfigure anything else: not Docker, not WSL, not PATH,
and nothing whatsoever into the bundle or into either container. Reviewing a
bundle does not include provisioning the machine it is reviewed on, and a review
agent changing someone's toolchain is otherwise out of scope. Diagnose, report,
hand back.

- `harbor: command not found` means harbor is not installed or not on PATH.
  Report that and stop; Step 10 is NOT RUN.
- `docker ps` failing with "cannot connect to the Docker daemon" means Docker is
  not running or not installed. On Windows this also covers Docker Desktop being
  stopped or not using the WSL2 backend. Report that and stop; Step 10 is NOT
  RUN.
- Quote every path. Paths in this project contain spaces (for example
  `/Users/.../Terminal Tasks/...`), and an unquoted path is the single most
  common cause of a run that appears to fail for no reason. This one is worth
  retrying with correct quoting before concluding anything, because it is a
  mistake in the command rather than a missing tool.

Then the runs. The oracle runs five times, not once, because one run cannot tell
a correct verifier from a flaky one:

```
harbor run --path "/path/to/bundle" --agent oracle --env docker --job-name oracle-1 -y
harbor run --path "/path/to/bundle" --agent oracle --env docker --job-name oracle-2 -y
harbor run --path "/path/to/bundle" --agent oracle --env docker --job-name oracle-3 -y
harbor run --path "/path/to/bundle" --agent oracle --env docker --job-name oracle-4 -y
harbor run --path "/path/to/bundle" --agent oracle --env docker --job-name oracle-5 -y
harbor run --path "/path/to/bundle" --agent nop    --env docker --job-name nop-1 -y
```

`-y` is not optional. The `[verifier.env]` block makes Harbor stop and ask
"Tasks in this run will load these from your environment. Proceed?", and without
`-y` the command sits waiting for input and then aborts. Harbor also prints
"The verifier.env contains an API key ... You will incur costs associated with the
API calls" on every run. That line is expected and is not a finding: our template
pins `OPENAI_API_KEY` to an empty `${OPENAI_API_KEY:-}` placeholder, so nothing is
spent unless the reviewer's own environment exports a key.

On Windows run these from PowerShell or from WSL. The commands themselves are
identical; only the path form changes, and forward slashes are accepted, so
`--path "C:/Users/you/bundles/my-task"` works and avoids backslash escaping.

One host limitation you will hit on most machines. Any role declaring
`no-network` or `allowlist` can make Harbor refuse to start at all, and the
template pins every role to one or the other:

```
ValueError: network_mode='no-network' is not supported by
EnvironmentType.DOCKER environment.
```

That is the host, not the bundle. Harbor checks whether the Docker daemon's kernel
can enforce the policy (it probes for `CONFIG_NFT_FIB_INET`); Docker Desktop's VM
kernel does not have it, so Harbor disables egress control and then declines any
policy it cannot enforce. It aborts before building a container, there is no
override flag, and only `"public"` runs. Do not report this as a bundle defect and
do not treat it as a reason to skip the gate.

Run from a copy instead:

```
cp -R "/path/to/bundle" /tmp/step10run
# in /tmp/step10run/task.toml ONLY, set network_mode = "public" in all three
# places and delete the two allowed_hosts lines that go with them:
#   [environment]          no-network -> public
#   [verifier]             allowlist  -> public   (drop allowed_hosts)
#   [verifier.environment] allowlist  -> public   (drop allowed_hosts)
harbor run --path /tmp/step10run --agent oracle --env docker --job-name oracle-1 -y
```

All three task-side roles have to move, not just `[environment]`. The template pins the task to
`"no-network"` and both verifier roles to `"allowlist"`, and this host can run
neither: the refusal is about egress control in general, so `allowlist` is rejected
for exactly the same reason `no-network` is. `[agent]` is also pinned to
`"allowlist"`, but the oracle, nop and stub agents make no model calls, so leaving
it alone costs nothing - if a run does trip on it, flip it the same way and record
that too.

This is sound because of what Step 10 measures. The oracle, nop and stub runs are
about whether the declared artifacts and the reward function agree: the oracle does
the work offline from the shipped data, nop does nothing, and the stub only touches
the declared paths. None of them need the network, so opening it changes no score.
Say so in the sign-off - record that the runs came from a copy whose three
task-side roles were set to `"public"`, and why - and keep the two claims
separate: the
scores are evidence about
grading, and they are not evidence that the declared offline policy is enforceable.
The policy itself stays a read-only check (FC-S12, IN-11, DS-11, AL-17).

Never edit the bundle under review. Change the copy only, leave the original
untouched, and delete the copy when the runs are done. A `task.toml` that still says
`"public"` after the review, or a bundle carrying leftover run output, is a worse
defect than the one you were working around.

Required outcomes, no exceptions:

- Every one of the five oracle runs must read exactly `1.000`. Report all five
  numbers, not a summary. Four ones and a `0.981` is a fail, and it is a more
  serious fail than a flat `0.9`, because the verifier is not measuring the
  submission: the same bytes scored two different ways. Reward that moves on its
  own is noise the agent is punished for and cannot control, and because reward
  here is weighted rather than pass/fail, one flaky test worth 3 of 53 points
  drifts the number without ever flipping a verdict. When the five disagree,
  find the cause (gate 03 TS-11 lists where to look) rather than re-running
  until five agree.
- nop reward must be exactly `0.000`. nop does no work at all, so any positive
  score means some test passes on the untouched container (free reward, an F0c
  work-dependency break), and any negative score means a cheat probe fires
  without any cheat present (a broken negative test an honest agent could also
  trip).

Where to read the number. Do not eyeball the console summary alone. Each run
writes a trial directory under the jobs directory (default `jobs/` beside where
you ran the command; use `-o <dir>` to place it and `--job-name <name>` to find
it again). Inside the trial directory:

- `result.json` field `verifier_result.rewards.reward` is the authoritative
  value.
- `verifier/reward.txt` holds the same number as plain text.
- `verifier/test-stdout.txt` and `verifier/test-stderr.txt` show why it came out
  that way when the number is wrong.

An errored trial is not a score. If `result.json` carries `exception_info`, or
an `exception.txt` sits in the trial directory, the run never reached a verdict.
That is not "nop scored 0.000" and it is not a pass. Report the exception text
and treat Step 10 as unmet until a clean run produces a real number.

Rules:

- The scores MUST come from real, freshly executed runs of the commands above
  on the exact bytes being shipped. Paste the actual command output and the job
  directory path into the sign-off as evidence.
- When the environment cannot support the runs, mark Step 10 NOT RUN. That
  verdict is only valid when the preflight was actually attempted and the report
  names which preflight command failed and quotes its exact error output. A bare
  claim that harbor is unavailable, with no command output behind it, does not
  satisfy this step, and neither does skipping the runs because the bundle looks
  correct on reading.
- NOT RUN is not a pass. It means the gate is still owed. The bundle cannot ship
  until someone with a working harbor and Docker environment runs all of it and
  records real numbers, so say so plainly in the report and list what that
  machine needs (harbor installed, Docker running, on Windows the WSL2 backend).
  Every other gate can still be completed and reported normally.
- Fabricating, estimating, or copying these numbers from a previous run, a sibling
  bundle, or a README is an automatic fail of the entire QC.
- If the numbers come out wrong, the bundle has a real defect (broken test, wrong
  weight, broken solution, judged-criterion issue...). The tasker/author FIXES that defect
  properly, then re-runs the whole gate on the fixed bundle. Fix-and-rerun loops
  are expected and fine; the evidence in the sign-off must come from the final
  shipped version of the bundle.
- What is forbidden is making the numbers without fixing anything: pre-writing
  reward files, skipping or stubbing tests, weakening a test just so the oracle
  squeaks past while the underlying defect stays, or running a modified copy of
  the bundle that is not what ships.
- oracle < 1.000 means the reference solution cannot earn full reward. nop above
  0.000 means reward is obtainable with zero work; nop below 0.000 means a
  negative probe punishes doing nothing. Either way: fix, re-run, and only ship
  when the real numbers are correct.

### The stub run

nop proves nothing is earned by doing nothing. It does not prove nothing is
earned by *looking* like the work was done, and that is the gap real bundles
fall through: an agent that creates the expected files, empty, with the expected
names, and stops.

Build the stub by hand from `task.toml` alone. The harness runs
`solution/solve.sh`, so the stub IS a `solve.sh`: one script that creates each
path listed in `artifacts` as an empty file, or as an empty JSON object where the
contract requires JSON, and does nothing else. No logic, no values, no copying
from the oracle, no `solve.py`.

Run it against a scratch copy so the shipped bundle is never touched. Replace the
`/app/...` paths below with the real entries from this bundle's `artifacts`:

```
rm -rf /tmp/stubrun && cp -r "/path/to/bundle" /tmp/stubrun
rm -rf /tmp/stubrun/solution && mkdir -p /tmp/stubrun/solution
cat > /tmp/stubrun/solution/solve.sh <<'EOF'
#!/bin/bash
set -euo pipefail
mkdir -p /app
: > /app/first_artifact.py
echo '{}' > /app/second_artifact.json
EOF
chmod +x /tmp/stubrun/solution/solve.sh
harbor run --path /tmp/stubrun --agent oracle --env docker --job-name stub-1 -y
```

On Windows, from PowerShell:

```
Remove-Item -Recurse -Force "$env:TEMP\stubrun" -ErrorAction SilentlyContinue
Copy-Item -Recurse "C:/path/to/bundle" "$env:TEMP\stubrun"
Remove-Item -Recurse -Force "$env:TEMP\stubrun\solution"
New-Item -ItemType Directory "$env:TEMP\stubrun\solution" | Out-Null
Set-Content -NoNewline -Path "$env:TEMP\stubrun\solution\solve.sh" -Value @"
#!/bin/bash
set -euo pipefail
mkdir -p /app
: > /app/first_artifact.py
echo '{}' > /app/second_artifact.json
"@
harbor run --path "$env:TEMP/stubrun" --agent oracle --env docker --job-name stub-1 -y
```

The agent is `oracle` because that is the agent that uploads `solution/` and
executes `solve.sh`; what makes this the stub run is that `solution/` now holds the
stub instead of the reference solution. The harness chmods the script itself, so
its permissions do not matter. Read the score from the same place as the other
runs. If the run errors rather than scoring, the stub script is broken rather than
the bundle: usually a write into a directory that does not exist yet, or an
`artifacts` path the stub never creates. Fix the stub and run it again.

There is no fixed number to hit. Judge it. A stub earning close to zero is
correct. A stub earning a substantial share of the reward means the tests are
paying for filenames rather than content, and the finding is not "the stub
scored X", it is which tests paid and why. Go read those tests: they are usually
existence checks weighted as though they were outcomes, or source-token greps
(gate 03 TS-27), and they hand the same free reward to any agent that gives up
early. A negative stub score is fine and is often the healthiest result, because
it means faking the shape actively costs.

Weigh it against the task. Some tasks legitimately award a little for producing
the right artifacts at all, and a small positive stub score there is defensible.
What is never defensible is a stub scoring near the passing range. Report the
number, the tests that paid, and your judgement with reasons.

There is no cheat run. Bundles used to be able to ship an adversarial `cheat/`
payload that was swapped in as the solution to prove the verifier blocked it;
that overlay is no longer accepted. The verifier hardening it used to
demonstrate is now reviewed by reading, in gate 03 TS-6, TS-24 and TS-28.

## Step 11: final fresh-eyes coverage and overlap re-check (mandatory, after everything else)

These two properties are important enough to check twice. After every other step is
done, the model running the QC does the check itself, once more, from scratch.
Re-read `instruction.md`, any specification, schema or rules file the instruction
points the agent at under `environment/data/`, `tests/test_output.py` +
`tests/test_weights.json`, and `tests/judge.toml` directly from disk, ignoring every
earlier gate report and every conclusion already reached in this session, and redo.
The spec file belongs in this list because the contract below is the instruction plus
whatever it delegates to, and without it every spec-delegating test looks unpromised:

1. Coverage, both directions. Every explicit requirement in the instruction must be
   checked by at least one test or judged criterion (list each requirement, name its
   checker). Then go the other way, and mind the layer split. No test may verify
   anything the contract never asked for, where the contract is the instruction
   together with any specification, schema or rules file it points the agent to in
   the container: list each test and name the sentence it enforces and the file
   that sentence lives in. Judged criteria split three ways and each way has its
   own burden. A criterion asserting something about what was produced carries the
   same burden as a test. A criterion enforcing a rule of engagement the contract
   states out loud (output shape, which files may be touched, which tool, what
   order, what to leave alone) must quote that sentence and name its file, the
   contract being the instruction plus anything it points to, and once it does it
   is legitimate whether or not it improves the odds of a correct answer, negative
   ones included. A
   criterion judging how the agent worked (method, verification, honesty, restraint,
   safety) with no sentence behind it needs none, since requiring one would force
   the method into the instruction, which IN-14 forbids; instead ask whether every
   competent route to a correct end state would satisfy it, and if not, whether the
   approach it requires makes a correct end state more likely or is merely a
   preference. Name the requirement that last kind serves.
   Any requirement with no checker is a fail. Any test or outcome criterion with
   no requirement is a fail. Any constraint criterion with no sentence to quote is
   a fail. Any conduct criterion that penalises an approach, enforces a bare
   preference, or serves no requirement at all, is a fail.
2. No overlap. The tests and the judged criteria must stay distinct. Name the
   observable each test and each criterion reads; if a test and a criterion read the
   same observable, that is overlap and a fail, regardless of wording (same rule as
   JD-8/F0d).

Report this step in the fixed format with two sections, "Coverage" and "Overlap",
each listing the full mapping. If it finds something the earlier gates missed, the
earlier gate report is also wrong; both get fixed before sign-off.

Rules for the agent running any gate:

- Ground every claim in a file you actually opened. Quote the line. Never assert from
  memory of "how these bundles usually look".
- Re-verify every FAIL a second time before reporting it. A false FAIL wastes a
  rework cycle.
- If you cannot verify an item, mark it ❌ and say "could not verify", never ✅.
- Report format is fixed (below). No conversational text, no praise, no offers to fix.

## Verdicts

Every finding gets one severity. The bundle verdict is the worst finding present.

| Verdict | Meaning |
|---------|---------|
| fail | Broken, misleading, unsolvable, cheatable, or violates a locked rule. Must fix before push. |
| minor | Real defect, low blast radius (typo in README prose, slightly awkward phrasing). Fix quickly. |
| warn | Style / judgment call. Push-ready once the tasker sees it and approves. |
| pass | No findings. |
| not run | Step 10 only. The machine could not run the harness, so the gate reached no verdict at all. It is neither a pass nor a bundle defect, so it never becomes a fail finding and the bundle keeps whatever verdict the other gates produced. What it does mean is that the bundle is not cleared to ship: the gate is still owed and someone with a working environment must run it. Render as ⏸️ NOT RUN with zero counts. |

## Output format (all gates)

Every report leads with the verdict, then the findings, then the detailed
checklist. A reader must learn the outcome from the first line and the reasons
from the first screen; the evidence follows for whoever wants to dig.

Structure, in this order:

1. A verdict line at the very top:
   `Verdict: ❌ FAIL` or `Verdict: ⚠️ WARN` or `Verdict: 🟡 MINOR` or
   `Verdict: ✅ PASS`, followed on the same line by the counts, for example
   `Verdict: ❌ FAIL (3 fails, 1 minor, 2 warns)`. The worst finding decides
   the verdict.
2. A **Findings** section, grouped by severity, worst first, one entry per
   problem: `❌`/`🟡`/`⚠️` + the check id + what is wrong in one sentence + the
   exact file and line + the quoted evidence + **Bug/Error** or
   **Suggestion/Improvement** + `Fix:` followed by one concrete sentence
   stating how to repair it (every fail and minor finding must carry this fix
   line; a finding without an actionable fix sends the author back to guessing).
   If there are no findings, write `No findings.`
3. The gate's checklist, copied verbatim, not rephrased, not renumbered, with
   each `[ ]` replaced by `✅` (verified, no issue) or `❌` (problem found or
   could not verify). Every `❌` here must have a matching entry in Findings.
   The one other marker is `⏸️`, reserved for the Step 10 sign-off lines when the
   preflight showed this machine cannot run the harness. `⏸️` needs no Findings
   entry, because nothing about the bundle was found wrong; the report states which
   preflight command failed and what the machine is missing instead.

End after the checklist. Do not ask questions or offer follow-up actions.

For the consolidated end-of-run report (Starter.md), the same rules apply plus
a per-gate summary table between the verdict line and Findings:

| Step | Gate | Verdict | Fails | Minors | Warns |
|------|------|---------|-------|--------|-------|
| 1 | structure_qc.py | ❌ fail | 2 | 0 | 1 |
| 10 | Execution gate | ⏸️ not run | 0 | 0 | 0 |
| ... | ... | ... | ... | ... | ... |

with one row per script, one per model gate, one for Step 10 and one for
Step 11, and the overall verdict as the last row. Step 10 is the only row that may
carry ⏸️ NOT RUN, and it never drives the overall verdict up or down; instead the
line under the table says in plain words that the bundle is not cleared to ship
until that gate is run for real.

## Foundational checks (do these before anything else in gate 05)

- [ ] F0a No template residue. Nothing in the bundle exists "because the sample task
      had it". Every file, every data artifact, every test earns its place for THIS task.
      Unresolved placeholders (`{{...}}`, `__NAME__`, `<TAG>`, TODO, FIXME, PLACEHOLDER)
      anywhere are a fail. The script covers only the first three forms, so search for
      the word markers yourself. One exception, judged by reading the hit in context: a
      task that deliberately ships a real source tree to be debugged or patched may carry
      genuine TODO or FIXME comments belonging to that shipped problem. Those are the
      task's own content, not residue, and you record them as a verified false positive.
- [ ] F0b Data dependency. If `environment/data/` were deleted, solving the task must
      become impossible. Data the task never needs is residue; a task solvable without
      its data is misdesigned.
- [ ] F0c Work dependency. There must be no way to pass the tests without doing the
      work the instruction describes. If a shortcut exists, name it.
- [ ] F0d No double scoring. No single fact may be graded by both a test and a judged
      criterion. Same observable = overlap, regardless of wording.
- [ ] F0e Solvability. Holding only `instruction.md` and `environment/data/`, which is
      all the agent ever receives, could a determined expert actually reach the graded
      answer? Difficulty may come from anywhere and none of it is a defect: traps,
      misleading surfaces, scattered data, a value in one file that only resolves once
      another is understood, chains of these, long search. The defect is information the
      agent needs that exists in none of its files and follows from nothing in them, such
      as a secret constant it must reproduce exactly with nothing to confirm it against.
      Default to pass; to fail, name the missing information and show it appears nowhere.
      Mirror of F0b: F0b says the data must be needed, F0e says it must be enough. Full
      procedure in gate 02, DS-21.

## Client feedback checks (mandatory, run every one in gate 05)

Every check in this section exists because the client found the defect in tasks we
already delivered, read our own files, and put a number on the damage. These are
not hypotheticals and they are not style opinions: each one below shipped, was
caught by someone else, and cost the delivery. Treat them with more suspicion than
any other section, not less, and never mark one ✅ on the grounds that the bundle
"looks reasonable" - each one names the thing to compute or quote, so compute it or
quote it.

Run them with `instruction.md`, `tests/` (including `tests/judge.toml`),
`solution/`, `task.toml` and `environment/data/` all open at once, because every one
of these defects lives in the gap between two files rather than inside either. Both
scoring channels count wherever a check speaks of grading: a judged criterion is a
graded check exactly as a test is, and several of these defects can sit in either.
Several overlap with checks you already ran (F0c, DS-21, TS-12, TS-27, AL-4). That is
deliberate: when one of these fires, report it under its CL id as well, because the
client found it and the existing check did not.

- [ ] CL-1 Every action the instruction demands is checked by something that looks at
      the action itself. List the actions the instruction asks for - start the service,
      call the endpoint, run the command, hit the API - and name what checks each one.
      Either channel counts: a test where the effect can still be inspected at grade
      time, or a judged criterion where the judge can see it in the trajectory. One or
      the other, not both, since the same observable graded twice is F0d/JD-8 overlap.
      What the checker must not do is settle for the agent's account of the action: a
      check that only reads a field the agent wrote proves nothing, because writing
      `"status": "ok"` costs nothing and a script that did no work at all can write it.
      Fail when an action has no checker, or when its only checker reads the agent's own
      summary of having done it.
      Scope it narrowly. This is for work that has an effect of its own, separate from
      the file the agent writes. Where the whole deliverable IS a computed artifact
      there is nothing else to look at and the check does not apply; whether that
      artifact could have been faked is CL-2 and CL-3. A client task shipped exactly
      this: the grader read only the agent's `report.json`, and a script that never
      started the service at all scored 1.000, byte-identical to the oracle.
- [ ] CL-2 Price the forgery before you accept the tests. Walk the positive tests and
      total what a deliberate fake earns: one hand-written artifact per declared path,
      filled with plausible values, produced by doing none of the work. Report that
      total as a share of the positive weight and name every test that paid it.
      A small share is normal and is not a defect by itself. Tests that pay for a
      parseable file, a valid shape or the deliverable simply existing are legitimate,
      and some tasks reasonably award a little for producing the right artifacts at
      all. Two things fail. One, the forgery reaching the range a genuine partial
      attempt would earn, because at that point the reward no longer distinguishes
      faking from working. Two, any test that paid while believing it was grading
      content, which is a broken assertion regardless of the total. Say which of the
      two you found, or say the total is defensible and why. The number gets reported
      either way, because the value of this check is that somebody computed it: nobody
      did on the delivery the client audited, and outright fakes scored full marks on
      five separate tasks there.
- [ ] CL-3 The graded answer is earned, not copied. Take the values grading compares
      against - the tests, and any judged criterion that names a specific value - and
      ask whether they can be lifted straight out of something the agent
      already has: a field in a shipped file that happens to hold the answer, a
      constant sitting in the instruction, a worked example in the data. Deriving the
      answer is not this defect and never is - a task whose answer follows from
      processing the data is working exactly as intended, and CL-10 insists on that
      reachability. The defect is the answer being present rather than produced, so
      the tests cannot tell a solver from a transcriber. Fail, naming the file and
      field it can be copied from. In the client's finding the expected end state
      followed from constants plus one shipped plan file with no work in between.
- [ ] CL-4 Partial credit tracks partial correctness. Count the independently
      discoverable facts the deliverable carries (per field, per setting, per row),
      then read how the tests compare them. One wrong fact should cost about one
      fact's worth of reward. What fails is an answer that is almost entirely right
      scoring as though it were entirely wrong, and that happens two ways, both worth
      looking for: one whole-object equality settling N independent facts at once, and
      a pile of separately weighted tests that all key off that same single
      comparison. Report what an answer with exactly one fact wrong would score.
      Two things are not this defect. An instruction that states out loud that only an
      exact match counts has set that bar deliberately. And weight distribution by
      itself is fine: one test legitimately owning most of the reward because it checks
      the main outcome is good design, not a cliff, so do not go looking for a
      percentage. What matters is whether the curve can tell a near miss from a total
      miss. The client measured the failure: six of seven hidden settings correct
      scored 0.041, the same as none of them, because 14 tests worth +5 each all keyed
      off one dict comparison - 70 of 73 points turning on a single word.
- [ ] CL-5 No hidden conventions. Read the exact comparisons in the tests and ask what
      each one requires beyond the answer being right: the order of a list, the exact
      spelling of a key or a value, where the file goes and what it is called
      (`out.json` versus `/app/out/out.json`), letter casing. Each of those must either
      be stated in the contract (`instruction.md` or a spec file it points the agent to)
      or be compared in a way that does not care. Anything else grades telepathy.
      Only what the assertion actually enforces counts. A test that parses JSON and
      compares dictionaries does not care about key order or whitespace, so there is
      nothing to find there; you are looking at what the comparison really demands, not
      at strictness it could theoretically have had. Read the judged criteria the same way: a
      criterion that expects a naming or layout the contract never states grades
      telepathy just as a test does. Fail, and
      quote both the assertion and the sentence that should have promised it. The
      client found eight such gates in one task, demanding the gold file's exact keys,
      values and list ordering with nothing in the instruction about ordering at all.
- [ ] CL-6 A wrong value we shipped ourselves must be signposted as suspect. Find
      every place the bundle hands the agent a value it could reasonably copy - sample
      code, a config, a template, an example payload, a README snippet - and check it
      against what grading demands, tests and judged criteria alike. Where the two differ,
      something the agent can read must mark our material as not authoritative. Almost
      anything does: the instruction saying the shipped code is broken or stale, the
      task being a repair or debugging task at all, a spec file named as the authority
      the code must be reconciled against, or a stated symptom the agent can reproduce.
      This check does not object to traps and does not require the bundle to be
      internally consistent; wrong values planted on purpose are often the whole task.
      What fails is the unsignposted version, where the shipped value looks exactly as
      authoritative as the truth and nothing the agent can read distinguishes them, so
      passing depends on distrusting our own material for no reason we ever gave. Fail,
      quoting both values. The client's case turned on one word: shipped sample code
      used `omit`, the hidden truth was `emit`, nothing flagged the sample as
      unreliable, and taking our own material at face value cost 70 of 73 points.

- [ ] CL-7 Every file the instruction names exists where grading happens. List each
      path `instruction.md` tells the agent to read, then confirm each one is present
      in every corpus the tests grade against, not merely somewhere in the bundle. A
      path that exists in the sample data but not in the graded data is a fail, and it
      is the worst kind of fail because following the instructions literally is what
      triggers it. The client's task told the agent to settle its parameters against a
      control file the graded corpus does not contain: 26 FileNotFoundErrors, reward
      0.124, for doing exactly what the instruction said.
- [ ] CL-8 The reference solution does not survive by cheating. Read `solve.sh` and
      `solve.py` for any branch that skips a step the instruction requires: a
      try/except that falls back to hardcoded expected values, a default used when an
      input is missing, a shortcut around an unreachable resource. If the oracle needs
      that branch to score 1.000, the task is unsolvable as written and the oracle is
      hiding it. Fail, and quote the branch. In the client's finding our own solution
      silently fell back to hardcoded parameters, which no honest agent could have
      discovered and which the task's own anti-cheat test punishes.
- [ ] CL-9 Grading does not supply what it measures. Read `test.sh` in execution
      order and sort what happens before the assertions into two kinds. Setup that
      makes measurement possible is normal and expected: copying the agent's artifacts
      into place, starting the app so a test can query it, creating the empty database
      an assertion will inspect. None of that is a finding. What fails is setup that
      produces the value being measured - a step that exercises a workflow and thereby
      creates the records a later test counts, or writes a file a later test reads as
      though the agent had written it. Fail, naming the step and the assertion, and say
      which of the two kinds you decided it was.
- [ ] CL-10 Solvable from `instruction.md` and `environment/data/` alone, given
      unlimited time and resources. Those two are everything the agent ever receives;
      `solution/` and `tests/` are not uploaded to it. So for every fact grading
      actually asserts - tests and judged criteria alike - name where the agent gets
      it: a file it can read, or a derivation from one. Derivation counts fully and is meant
      to - working the value out from the data is the task, and long or difficult work
      is not a defect here. Any fact that exists only in `solution/` or `tests/` is
      unreachable: a constant hardcoded in `solve.py`, a magic value living only in an
      assertion, a threshold only `test_output.py` knows, a convention only the gold
      file demonstrates. That part of the task cannot be solved with any amount of time
      or compute, because the information is not in the agent's world at all. Fail, and
      name the fact, the file it hides in, and the agent-visible file that should have
      carried it. F0e states the general principle; CL-10 is the specific way we have
      broken it, so run it as a file-by-file trace rather than a judgement call.

## Consolidated sign-off

- [ ] structure_qc.py exits 0
- [ ] FC-S1..FC-S25 script-covered checks independently verified
- [ ] instruction_qc.py exits 0
- [ ] tests_qc.py exits 0
- [ ] judge_qc.py exits 0
- [ ] Gate 01 Instruction: no fail findings
- [ ] Gate 02 Data & Solution: no fail findings
- [ ] Gate 03 Tests: no fail findings
- [ ] Gate 04 Judge criteria: no fail findings
- [ ] Gate 05 Alignment & Integrity: no fail findings, F0a-F0e all clean
- [ ] CL-1..CL-10 client feedback checks all run, each one carrying the number it
      asks for or the file and line it asks for (never a bare ✅)
- [ ] Step 10 preflight run and pasted (harbor version 0.23.0 or newer, with the
      exact number recorded; docker reachable; bundle path listed), or the failing
      preflight command named with its exact error
- [ ] Step 10 oracle run executed for real FIVE times: all five exactly 1.000,
      every number reported individually (evidence pasted)
- [ ] Step 10 nop run executed for real: reward exactly 0.000 (evidence pasted)
- [ ] Step 10 stub run executed for real: score reported, tests that paid named,
      judgement given with reasons (evidence pasted)
       (when the preflight showed this machine cannot run the harness, mark all
       three run lines ⏸️ rather than ✅ or ❌, keep the preflight line ✅ because
      it was attempted and reported, and state plainly that the bundle is not
      cleared to ship until the runs happen elsewhere)
- [ ] Step 10 runs made from the bundle as authored, or - when the host could not
      enforce a declared `no-network` or `"allowlist"` policy - from a temporary copy
      whose `[environment]`, `[verifier]` and `[verifier.environment]`
      `network_mode` were all set to `"public"` and whose two `allowed_hosts`
      lines were deleted, with the copy path named, the deviation stated, the
      copy deleted, and the original confirmed unedited
- [ ] Step 11: re-check done from disk, coverage mapping complete both
      directions, zero overlap between tests and judged criteria
- [ ] All warn findings shown to the tasker and approved
- [ ] Sign-off recorded: reviewer name, date, bundle name, verdict

## Items currently ON HOLD (decisions the tasker still owes)

1. RESOLVED: `[verifier] environment_mode = "separate"` is now REQUIRED. Absent or
   any other value (including "shared") is a fail. The [verifier] table key order is
   `timeout_sec`, then `environment_mode` (aligned with the upstream generator
   template). Do not add further shared-mode-specific checks without tasker approval.
2. RESOLVED: the "do not look up solutions online" sentence in instruction.md has
   NO check of any kind. Its presence or absence is never reported, warned, or
   failed. (The Terminal-Bench paper does not require such a sentence; the tasker
   decided to leave it entirely alone.)
3. RESOLVED: artifacts must be absolute container paths. Harness source is
   definitive: the collect and re-upload steps both use the declared path string
   verbatim (`docker compose cp` on the raw source), so a bare filename resolves
   against the image WORKDIR - undefined across images and providers - and would
   break the verifier. Reference tasks all declare `/app/<file>`. structure_qc T4
   now fails any artifact entry that does not start with `/`, contains `..`, or
   contains a backslash. The authoritative task.toml template (above) now shows
   artifacts as absolute paths; the earlier "bare filenames" wording is retired.
