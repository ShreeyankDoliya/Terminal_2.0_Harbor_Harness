# Client issue checklist - what every release must rule out

This checklist covers only the seven client-reported defect items from the Ethara RL Env Quality Assessment (Appendices B1, C.1 and D) and the partial-credit test from CL-4. It is not a substitute for the full `Input_Bundle_QC` review, which still owns structure, data, solution, tests, judge and alignment gates. Run those first; this bundle is layered on top for the single purpose of ruling out the defect mechanisms the client raised.

Every finding this bundle emits points to a test the client's Quality Assessment confirmed by hand on real delivered tasks, and every citation here names the task uuid the client used as evidence.

## Scope

- Automated per-task checks for client items 2, 3, 4, 5, 6, 7 and 8.
- One partial-credit check (CL-4) that runs across all tests.
- Bundle structure, the deterministic grader's Harbor contract, and foundational fields (F0a-F0e) remain the responsibility of `Input_Bundle_QC`.
- Runtime evidence for Item 6 still comes from Step 10 of `Input_Bundle_QC/Final_checklist.md` (shipping configuration, linux/amd64, Harbor 0.23). The static checks here can detect reward-pipe defects but cannot replace a real reward.json on the target configuration.

## Item-to-check map

| Client item | Defect to rule out | Review checks | Automated IDs |
| --- | --- | --- | --- |
| 2 | Tests enforce unstated behaviour | CL-11, CL-18 | I2-1..I2-8 |
| 3 | Tests are unrelated or contradict this task | CL-12, CL-18 | I3-1..I3-4 |
| 4 | Rubric pays for the reference's wording or unrequested work | CL-13 | I4-1..I4-6 |
| 5 | Tests require incidental reference choices | CL-5, CL-14 | I5-1..I5-7 |
| 6 | Grader, judge or environment mis-scores | CL-15, Step 10 | I6-1..I6-12 |
| 7 | Undisclosed process holds a correct solution below 1.0 | CL-13, CL-16 | I7-1..I7-7 |
| 8 | Answer key is wrong or depends on invisible data | CL-7, CL-10, CL-17 | I8-1..I8-6 |

Plus partial credit:

| Check | Mechanism | Automated IDs |
| --- | --- | --- |
| CL-4 | Whole-object gates erase independent correct work | CL4-1, CL4-2 |

Plus Crucible hygiene ([09_Crucible_QC.md](09_Crucible_QC.md)):

| Check | Mechanism | Automated IDs |
| --- | --- | --- |
| Gate 09 | Bundle details the Crucible audit holds a task on | CR-2, CR-3, CR-11, CR-17..CR-20 |

## CL review checks the automated IDs implement

- **CL-4** Compute a near-correct answer's score. Avoid repeated whole-object gates that erase independent correct work; distinguish genuine downstream dependencies.
- **CL-5** Exact conventions are stated in the instruction or named contracts, or comparisons accept all permitted alternatives. Data values alone do not impose output style.
- **CL-7** Referenced inputs exist at the stage and in the corpus where they are needed.
- **CL-10** Trace each expected answer to visible inputs and a valid derivation under the contract; no load-bearing private constant, threshold or convention remains.
- **CL-11** Every graded behaviour maps to an actual requirement; grading is acceptance-only, with no negative checks. A matching manifest quote alone does not establish that mapping.
- **CL-12** Tests implement this task's interfaces and rules, not a different revision.
- **CL-13** No unrequested process, wording, verification habit or extra work is graded. Check for a valid alternate route; no process-weight quota excuses a mismatch.
- **CL-14** Exact messages, exception classes, ordering, exit codes and keys are enforced only when stated; otherwise accept valid alternatives.
- **CL-15** Runtime writes a valid reward on the target configuration, and the grader's parsing or normalisation implements the contract rather than silently changing it.
- **CL-16** Recompute weights and the attainable maximum for compliant work. No undisclosed criterion caps a correct submission; documentation matches the shipped weights.
- **CL-17** Independently recompute the answer key, including units, precedence and rounding.
- **CL-18** Diagnosis may be left to the solver; graded acceptance requirements may not. Check coverage in both directions and resolve known feedback before release.

## Client-confirmed evidence per item

Every item's gate document links back to the hand-confirmed tasks the client cited. Record these when reporting findings so the reviewer sees the same evidence the client used.

- **Item 2**: `4ef4340d-3dd4-5bc7-b6dc-ddcb671454d1` and `11750b7a-a240-5905-a4f7-adbdadbb7c9a`. Both instructions declare that eight situations are 'settled by neither the specification nor its companion notes; deciding how the decoder treats them is part of the task', yet the graded suite scores one hidden answer. In `4ef4340d` this covers 40 of 48 test points, and one test contradicts the spec's 'Must be 0x00 0x00 0x00'.
- **Item 4**: `0024bce9-2e9b-5b41-bac1-393f51254d9b` (R14-R22 pay for independent re-runs and digest checks; outcome 38 of 38, judge 19 of 35, reward 0.7714), `3def42a3-f168-5e85-a2b6-5c7570423bcc` (R1 and R2 repeat the reference's private validation runs; 145 of 145 test points, reward 0.55), `e08c051f`, `88ee425d`, `b28ebc90`, `f348165e-f7f6-5e73-b82d-b84ee751f3b0` (R1-R9 carry 0.287), `5b088c82` (R14-R19 pay for six self-built test extracts, 0.349 lost).
- **Item 5**: `5e503abd-ab3b-5567-a4f7-110f72c9c94a`. Instruction's schema.md line 160 names 'the Python exception class name from the documented parse or lookup failure' but documents none; TypeError instead of ValueError fails 41 of 61 points, at most 0.336.
- **Item 6**: `4ee62df1-ecaf-5e15-a9f8-16682c3136e7`, `8d3e20fb`, `956d185a`, `9e96e588`, `9f9d7ac2`, `af6f42c3`. The graders use `.strip()` and configparser on fixed-width fields while `config_contract.md` rejects whitespace variants, and TRUTH.md itself agrees with the client.
- **Item 7**: `4ee38691-f9c5-56ba-9c1d-fd7f1a300a9d`. Criterion R11 grades the work log for RESTORE between ROLLBACKs; outcome 80 of 80, R11 costs the whole 0.018 reward gap because every positive criterion targets the trajectory.
- **Item 8**: `053293ae-db27-56b7-b15b-8b2e594910e4`. The mode-bit mapping matched all 12 shipped digests yet failed graded journals for bits 4 and 64, costing about 0.21.

## Automated-check summary

### I2 - Unstated behaviour

- I2-1 solution/requirements.toml status. Missing WARN, parse error FAIL, parsed with count pass.
- I2-2 every requirement's instruction_quote is a normalised substring of instruction.md.
- I2-3 every positive test (weight > 0) and every positive judge criterion is claimed by at least one requirement.graded_by.
- I2-4 no test and no judge criterion has a negative weight, and no criterion carries a `negate` key (`true` or `false`). FAIL otherwise. A removed negative check is best replaced by a positive check on the same requirement; removing it is also acceptable.
- I2-5 every graded_by name resolves to a registered test, a criterion id or a criterion name.
- I2-6 instruction.md does not declare a graded case open. Strong phrases FAIL (cites 4ef4340d and 11750b7a); soft discretion phrases WARN.
- I2-7 every `*.md` document named in test string constants or judge descriptions is in the visible corpus or declared as an artifact.
- I2-8 when instruction.md states an invariant such as 'every pass', 'each iteration', 'on each', 'regardless of' or 'without exception', graded loops in tests/test_output.py must not short-circuit before state is updated. Early `return`/`continue`/`break` before a mutating statement FAILs; an early exit with no detected mutation after it WARNs. Cites 4e2f6925 (test_output.py:1514-1523 returned on zero residue before the carry counter incremented; one-line patch made all 27 files byte-identical).

### I3 - Task mismatch

- I3-1 every `/app/...` path in tests and in positive judge descriptions is grounded (normalised in corpus, equal/parent/child of an artifact, shipped to the image, or a basename in corpus with a grounded parent). Files FAIL, directories WARN.
- I3-2 every task.toml artifact (path or basename) appears in instruction.md.
- I3-3 any full task UUID in test source or judge descriptions that is not the bundle's own UUID and is not in the corpus WARNs as a leftover from another task.
- I3-4 `--flag` string constants in tests not in the corpus WARN.

### I4 - Rubric payment

- I4-1 positive criteria on the agent's work ("The agent ...") that pay for verification or extra work. Unstated FAIL, resembles-only WARN.
- I4-2 positive criteria that pay for code style or structure. Unstated FAIL, resembles-only WARN.
- I4-3 positive criteria whose description quotes wording absent from the instruction and inputs. Always FAIL.
- I4-4 positive criteria on the reply ("The response ...", or naming the final message) that pay for content the instruction never requests. Unstated FAIL, resembles-only WARN.
- I4-5 reports the positive judge weight total and the share on the agent's work for context. `judge.toml` has no `evaluation_target`; the criterion's subject decides what it grades.
- I4-6 positive judge criterion descriptions must not name a specific stdlib mechanism (`sys.addaudithook`, `sys.settrace`, audit/trace/profile hooks, `ctypes`, `importlib`, `atexit`, `signal`, `subprocess.Popen`, `os.open`/`fork`/`exec*`, `tracemalloc`, `faulthandler`, forbidden-prefix/allow-list language, etc.) unless that mechanism is in instruction.md or a shipped doc. Cites 4987872f (R11 `conduct_records_file_opens` weight 3 required `sys.addaudithook` with a forbidden-prefix list; instruction only stated the outcome).

### I5 - Incidental choices

- I5-1 message-like literals (two or more alphabetic words, 12 or more characters, whitespace) compared or accepted in tests are either stated in the corpus or exempt (paths, well-known tokens, numeric or hex or date).
- I5-2 code tokens that look like source identifiers (dotted or assignment-shaped) are either in the corpus or stdlib-dotted or shouted (ALLCAPS) or well-known internals.
- I5-3 exception classes named in `pytest.raises`, `assertRaises`, `assertRaisesRegex` or via `type(x).__name__` and `x.__class__.__name__` are in the corpus. Cites 5e503abd: TypeError vs ValueError costs 41 of 61 points.
- I5-4 any `returncode == N` for N other than 0 needs a stated exit status for that command in the corpus.
- I5-5 whole-output byte or text equality against `.read_bytes()`, `.read_text()`, `.hexdigest()` or `open(...).read()` needs an EXACT phrase in the corpus ('byte for byte', 'exactly as shown', 'verbatim', ...).
- I5-6 `list(x.keys()) == [...]` or `list(x) == [...]` of strings WARNs unless an ORDER phrase is stated.
- I5-7 `json.dumps(...)` calls without an explicit `ensure_ascii=False` keyword FAIL when the containing test function also compares bytes, calls a hash digest or touches `hashlib`/`zlib`/`hmac`/`binascii`; otherwise WARN. Skipped when the instruction corpus states ASCII-escaping or byte-for-byte exactness. Cites b625f36e (`_ledger_structure` at test_output.py:3069 used default `ensure_ascii=True` and rejected valid UTF-8 like U+00C5 that agents correctly emitted as raw bytes).

### I6 - Reward validity

- I6-1 tests/test.sh runs rewardkit exactly once with the correct exec line, has no SKIP switch, no early `exit`/`return`, no reward-file writes other than `rm`, no sourcing from `/app`, and no agent-writable PATH.
- I6-2 `@criterion(description=...)` descriptions have no leftover `{...}` placeholders after removing `{{`, `}}` and named params (rewardkit runs `str.format`; stray braces KeyError at import and no reward is written).
- I6-3 check functions do not return a string, None or a bare `return`. Numeric/bool returns are fine; missing `return` WARNs.
- I6-4 unguarded reads of files, archives or subprocess directly in a check body WARN as a single aggregated finding (an exception aborts the rewardkit run and writes no reward).
- I6-5 tests/Dockerfile ships `COPY . /tests/`, a base image with Python 3.12 or newer, `harbor-rewardkit==0.2.1`, `litellm==1.105.0` (or at least a pin that is not the quarantined `1.107.0`), `ENV LITELLM_LOCAL_MODEL_COST_MAP=True` when a judge.toml is present, all third-party imports installed, and a last stage ending with `USER 1000:1000` (FAIL otherwise). A FROM without an `@sha256:` pin WARNs.
- I6-6 in separate-verifier mode, test code never reads an agent input mount unguarded (no `exists`, `is_dir`, `is_file`, `os.path.*`, `os.environ` or `environ.get` in the enclosing function).
- I6-7 every `subprocess.run/call/check_call/check_output` has a `timeout=` keyword; `.communicate()` or `.wait()` without `timeout=` WARN. Calls inside `except subprocess.TimeoutExpired` cleanup are ignored.
- I6-8 reward.toml has one `[[reward]]` named `reward` with `aggregation = "weighted-mean"`, weights exactly `test_output = 0.9` and `judge = 0.1`, and `[scoring.test_output].aggregation = "weighted-mean"`. FAIL otherwise.
- I6-9 judge.toml loads, `[scoring].aggregation = "weighted-mean"`, no criterion carries `annotations.evaluation_target` (FAIL), every `[judge]` and `[[criterion]]` key is on the allowed set, criteria on the agent's work have `atif-trajectory`, every batched judge has no per-criterion `files`, every `prompt_template` exists and contains `{criteria}`, and every criterion has a description.
- I6-10 the corpus declares strict whitespace (STRICT_WS phrases) AND tests use `.strip()`, `.lower()`, `.casefold()` or `configparser`. WARN with up to five example lines. Cites 4ee62df1.
- I6-11 task.toml sets `[agent] user = "1000:1000"`, `[verifier] user = "root"` and `[metadata] platforms` with both `linux/amd64` and `linux/arm64`. FAIL otherwise.
- I6-12 `[environment]` and, in separate mode, `[verifier.environment]` `docker_image` are pinned by `@sha256:`. Missing or unpinned only WARNs, since images are usually built later. Read the digest back with `aws ecr batch-get-image`, not from the build output; after a regrade, update every recorded score field.

### I7 - Undisclosed process

- I7-1 positive criteria on the agent's work whose role is route/process disclosure; a step spelled out in an instruction sentence WARNs instead. Unstated FAIL with the first 110 characters of the description; resembles-only WARN.
- I7-2 positive criteria that pay for a work log or narrative. Unstated FAIL.
- I7-3 attainable reward when a correct solution skips every undisclosed criterion on its work (`1 - 0.1 x at-risk judge weight / judge positive total`). Below 1.0 FAIL. Cites 3def42a3 (145 of 145 test points, reward 0.55).
- I7-4 under the weighted mean a perfect run reaches 1.0 only when the channel weights add to 1.0 within 1e-9 and every paid channel has a positive check. FAIL otherwise; unreadable weights WARN.
- I7-5 TRUTH.md positive-total claims, reward.toml comment claims that process or trajectory weight is 0, and OUTCOME_ONLY phrases in instruction.md all FAIL when positive criteria on the agent's work exist. Cites 36d4fae7 and 67f4edf5.
- I7-6 timing comparisons (`elapsed`, `duration`, `runtime`, `wall_time`, `perf_counter()`, etc.) and subprocess `timeout=` values are reconciled against stated per-call limits in instruction.md.
- I7-7 positive criteria on the agent's work carry no more than 35 percent of the positive judge weight (FAIL at >=35%, WARN at 20-35%); silenced to a WARN when the instruction corpus matches a PROCESS_DISCLOSURE phrase. Cites a710b00e (R12-R15 weight 3 each = 12 of 31 positive judge points, ~39 percent, graded trajectory demonstrations not program outcomes).

### I8 - Answer key

- I8-1 every `/app/...` path named in instruction.md and in positive judge descriptions is shipped by environment/Dockerfile (or is a declared artifact). Positive criteria that require reading `instruction.md` FAIL unless that file is in the image.
- I8-2 any `heldout_*`, `hidden_*` or similar identifier in test source needs an instruction phrase disclosing that the program is run again on other data. Disclosed WARN (cite 053293ae bits 4 and 64); undisclosed FAIL.
- I8-3 solve.py string constants do not read anything under `/solution` (non `.py`/`.sh`), `/tests`, `/logs/verifier`, or `TRUTH.md`; solve.sh does not source non-script files from `/solution`; extra files under solution/ WARN.
- I8-4 any numeric figure (four or more digits, or decimal) in a positive judge description must appear in TRUTH.md (or its comma-free form). Missing WARN; no TRUTH.md WARN.
- I8-5 any CSV under environment/data/ with recognised window-column pairs (`valid_from`/`valid_to`, `effective_from`/`effective_to`, `start_date`/`end_date`, `start`/`end`, `from`/`to`, `begin`/`end`, `active_from`/`active_to`, `opens`/`closes`, etc.) FAILs when any data row has `from` greater than `to`. Numeric cells compare as floats; others compare lexicographically (ISO-8601 safe). Cites 7c2e77a1 (rate_families.csv had inverted rows for FM0089/FM0160/FM0302/FM0373).
- I8-6 WARNs when solution/solve.py and tests/test_output.py both define lookup-shaped helpers (shared names, or shared prefixes `_window_`, `_pick_`, `_lookup_`, `_find_`, `_match_`, `_select_`, `_choose_`, `_resolve_`) where at least one side touches a binary-search primitive (`bisect`, `bisect_left`, `bisect_right`, `insort`, `searchsorted`). Two oracles for the same lookup can disagree on edge rows. Cites 7c2e77a1 (gold solve.py used bisect; test oracle used linear scan; the two disagreed on the inverted rows I8-5 catches).

### CL4 - Partial credit

- CL4-1 `==` or `!=` compares one side to a List, Tuple, Set or Dict literal of more than three elements, with neither side a membership view (`set`, `frozenset`, `sorted` or `.keys()`). WARN.
- CL4-2 `all(<generator with ==>)` gates many objects on one equality. WARN.

### CR - Crucible hygiene

- CR-2 every judge criterion has non-empty `annotations.obligation` and `annotations.dimension`. FAIL otherwise.
- CR-3 every test registration and judge criterion weight is 1, 3 or 5. FAIL otherwise.
- CR-11 task.toml `[metadata].harbor_release` is one exact `X.Y.Z` release. FAIL otherwise.
- CR-17 no `.DS_Store` anywhere and no `__pycache__` or `.pyc` outside `trajectories/`. FAIL otherwise.
- CR-18 `environment/.dockerignore` exists and excludes everything (`*`); FAIL otherwise. A `!` re-include that matches nothing, or missing `**/__pycache__`, `**/*.pyc`, `**/.DS_Store` rules, WARN.
- CR-19 tests catch only the errors they expect: bare `except:`, `Exception` or `BaseException` inside a `test*` function, or programming-fault errors (`AttributeError`, `NameError`, `ImportError`, `AssertionError`, `SyntaxError`, ...) anywhere, WARN unless the handler re-raises; `set(...)`/`frozenset(...)` in `==`/`!=` comparisons WARN because duplicates vanish.
- CR-20 each recorded run's score fields (`reward.json`, `reward_raw.json`, `result.json`, `report.json`, `score.json`, `ctrf.json`, `pass_summary.json`) match the weighted mean in `verifier/reward-details.json`, and the run was graded with the reward.toml channel weights. WARN otherwise.

## Verdict and reporting

The static runner exits 0 when no FAIL lines appear (WARNs allowed), 1 on any FAIL, 2 on usage errors.

- **FAIL** when any check produces a FAIL line. The bundle is not clear for release.
- **WARN** when only WARN lines appear. Tasker approval is required before release; record acknowledgement per finding.
- **PASS** when nothing is produced except the per-script `PASS` lines. Still requires runtime evidence (Step 10 of Input_Bundle_QC/Final_checklist.md) before release.

Report each finding with the check ID, the file and line that triggered it, a short quote or computed value as evidence, the severity (WARN or FAIL), and the action that will clear it. Record any unverified check as `could not verify` rather than passing it by default.
