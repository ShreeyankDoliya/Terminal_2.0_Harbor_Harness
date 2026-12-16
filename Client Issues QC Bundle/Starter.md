# QC Starter - complete client-issue review

Review one supplied input bundle for client-reported defects only. Do not modify it unless asked. Ask for its absolute path if none was supplied. Read [Final_checklist.md](Final_checklist.md) for the full format and release requirements.

## Review discipline

- Read instruction.md, every file it names, environment/Dockerfile, tests/test_output.py, tests/judge.toml, tests/reward.toml, tests/test.sh, tests/Dockerfile, and solution/ end to end. Search locates evidence, not validity.
- Quote the sentence or compute the figure that makes each finding true; mark missing evidence as unverified, not as pass.
- The instruction and the named agent-visible contracts define required behavior. Data can determine answers, but no arbitrary process, wording, or style requirement may be graded unless the instruction states it.
- Ground every check. Grading is acceptance-only: no negative weights and no `negate` keys. Exactness is legitimate when stated; accept alternates the contract permits. Do not double-count the same observation across items.
- `solution/requirements.toml` is an internal audit aid, not a Harbor requirement. A matching substring in instruction.md does not establish that a graded behavior is actually required there.
- No process or outcome quota establishes fairness. Do not add a requirement to satisfy a weight percentage, and do not accept an unstated conduct check because the judge channel share is small.
- This bundle covers only the client-reported defect items 2, 3, 4, 5, 6, 7, 8 plus CL-4 partial credit and the Gate 09 Crucible checks. It is not a substitute for the full [Input_Bundle_QC](../Input_Bundle_QC/Final_checklist.md) review.

## 1. Shared static runner

From `Terminal_2.0_Harbor_Harness`, replace `BUNDLE` with the bundle path and run:

```bash
python3 "Client Issues QC Bundle/run_qc.py" BUNDLE
```

Capture stdout and the exit status. This is the entry point for static approval on the client-item surface. Individual `item*_qc.py` scripts can help diagnose a single gate, but the runner prints `PASS`, `WARN`, or `FAIL` per script with its ID and message; static success verifies neither runtime nor semantics.

Confirm every reported defect against the actual bundle files before you cite it, and record any checker disagreement with evidence so it can be resolved against the contract rather than the tool.

## 2. Client-item gates

Each gate checks a distinct client-reported defect. Run every gate and report the listed evidence; the runner above invokes all of them.

| Gate | Subject | Required evidence |
|------|---------|-------------------|
| [02](02_Unstated_Behaviour_QC.md) | Graded tests check behaviour the instruction never states | Every positive test and criterion is grounded by a quoted instruction sentence or named contract; manifest status; open-case phrasing citations |
| [03](03_Task_Mismatch_QC.md) | Graded tests come from other work or contradict this task | `/app/...` paths grounded against instruction or shipped image; declared artifacts named; foreign UUIDs and command flags absent from corpus |
| [04](04_Rubric_Payment_QC.md) | Rubric pays for reference wording or unrequested work | Positive judge criteria classified against VERIFY, STYLE, WORDING, MESSAGE concerns; grounding in instruction or manifest; trajectory share reported |
| [05](05_Incidental_Choices_QC.md) | Graded tests require incidental reference choices | Message literals, code tokens, exception classes, exit codes, whole-output exact compares, key-order gates - all grounded in instruction or corpus |
| [06](06_Reward_Validity_QC.md) | Grader, rubric, or environment fails or writes no valid reward | `tests/test.sh`, `tests/Dockerfile`, `tests/reward.toml`, `tests/judge.toml`, check returns, grader normalisation, separate-mode input reads, subprocess timeouts |
| [07](07_Undisclosed_Process_QC.md) | Undisclosed process keeps correct solutions below 1.0 | ROUTE and WORKLOG rulings; reward cap and attainable max; TRUTH.md and reward.toml comment claims; timing thresholds and subprocess timeouts |
| [08](08_Answer_Key_QC.md) | Answer key is wrong or depends on invisible data | Instruction and positive-criterion `/app` paths are shipped; held-out inputs disclosed or held WARN; solution reads only visible material; numeric figures grounded in TRUTH.md |
| [09](09_Crucible_QC.md) | Bundle details the Crucible audit holds a task on | Judge annotations, 1/3/5 weights, Harbor release pin, clean bundle, environment `.dockerignore`, fault-hiding test code, recorded scores matching the reward details; manual CR checks |

Also run [CL4_Partial_Credit_QC.md](CL4_Partial_Credit_QC.md) for partial-credit diagnosis: whole-object container equalities and `all(...)` gates WARN so reviewers can decide whether to score pieces independently.

Run each gate as a complete pass; do not stop at the first finding. The runner already aggregates them, but individual gate docs explain what each check means and what the message cites so you can judge severity.

## 3. Runtime evidence for Item 6 (CL-15 and Step 10)

Static checks confirm the grader shape; a correct release also needs a target-configuration run. Build the verifier image on `linux/amd64` with the intended Harbor version (client target `0.23` rather than the local repository's `0.24`) and confirm the grader writes a valid reward on at least one shipping-configuration run. Keep both a tests-only diagnostic run and a shipping-configuration execution with its command, job or trial path, `result.json`, reward files, and per-check details. An errored trial is not a score.

If the target runtime cannot complete, mark the release verdict `BLOCKED` with the failure evidence; the static gates alone do not clear Item 6.

## 4. Final report

Lead the report with the release verdict and headline counts. List the static result (PASS, WARN, or FAIL) and release decision separately; a static PASS is not clearance to ship. Then give a per-gate summary (PASS, WARN, or FAIL with counts), evidence-backed findings (ID, file and line or run path, quoted or computed evidence, severity, fix), and a Coverage and Overlap note that acknowledges this bundle's narrow scope (client-reported defect items 2-8 plus CL-4) and what the matching [Input_Bundle_QC](../Input_Bundle_QC/Final_checklist.md) review covered.

No `PASS but not cleared to ship` verdict is permitted. If any evidence is missing or the target runtime is unverified, the release verdict is `BLOCKED`.
