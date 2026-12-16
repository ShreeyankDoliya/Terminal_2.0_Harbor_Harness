# Gate 07 - Undisclosed process QC

Read `instruction.md`, `tests/judge.toml`, `tests/reward.toml`, `tests/test_output.py`, `solution/TRUTH.md` and `solution/requirements.toml` before applying these checks. This gate closes CL-13 (no unrequested process grading) and CL-16 (attainable maximum recomputation) by refusing any route, work-log, timing or weight pattern that caps a correct outcome-only solution below 1.0. Link back to [Final_checklist.md](Final_checklist.md) for the full verdict model. Run `run_qc.py item7_qc.py BUNDLE` for the automated leads and treat the output as review input only. Static matching cannot establish that a trajectory step is mandated by the task; open the quoted sentence in context and confirm the instruction imposes the exact conduct the criterion grades.

## Grounding rule

Instruction text and named agent-visible contracts define the required process. A judged route step is legitimate only when the instruction states it with enough specificity that any compliant solution must take it; otherwise the rubric grades the reference's working style instead of the task. Both channels apply. A compliant outcome-only solution that skips every unstated process criterion must still earn exactly 1.0 of reward. Reward arithmetic collapses when the `reward.toml` weights (test_output 0.9, judge 0.1, weighted mean) do not add to 1.0, when TRUTH.md claims positive totals that disagree with the shipped `judge.toml` or test registrations, when a comment in `reward.toml` promises process weight 0 while positive trajectory criteria carry weight, or when instruction wording claims outcome-only grading while the rubric contradicts it.

Time limits follow the same rule. An elapsed-time or duration threshold in the tests is binding only when the instruction states it with units that are at least as strict as the assertion. A per-call subprocess timeout shorter than the smallest stated per-call limit will fail a compliant solution. Timeout handlers for `subprocess.TimeoutExpired` cleanup are not graded limits and the checker ignores them.

## Process grading

- **I7-1 Route steps grounded:** Every `ROUTE`-class ruling from `rubric_audit.rulings(bundle)` must resolve to a manifest requirement with `observable = "process"` and a quote in the instruction, or to a `PROCESS_DISCLOSURE` phrase or an instruction sentence that matches the step under review. `UNSTATED` groundings fail with the criterion description trimmed to 110 characters so the reviewer can locate the clause; `RESEMBLES` groundings warn and need human confirmation that the instruction imposes the same step. The flag closes CL-13: an undisclosed criterion on the agent's work ("The agent ...") graded with positive weight makes a compliant outcome-only run lose reward it was never told to spend.

- **I7-2 Work log and narrative:** Any positive judge criterion whose description contains the `WORKLOG` phrase set (`work log`, `worklog`, `notes file`, `lab notebook`, `narrative`, `log of its/the/your work`, and so on) must map to an explicit instruction quote. Manifest claims that only resolve to summary paragraphs or best-sentence overlap do not pass: if the instruction never asks for a work log, the rubric cannot pay for one. The 4ee38691 defect (`r11_journal_nesting` grading RESTORE/ROLLBACK pairs while outcome tests scored 80/80) is the reference case and must FAIL here.

## Reward attainability

- **I7-3 Reward cap at 1.0:** `rubric_audit.reward_cap(bundle, rulings)` returns the cap a compliant outcome-only solution can reach when it skips every `UNSTATED` positive criterion: `1 - 0.1 * at_risk_judge_weight / judge_positive_total` under the weighted mean. A result below 1.0 fails. Cite 3def42a3 (145 of 145 test points scored, reward 0.55 because R1 and R2 grade an unstated re-run) when explaining the finding and reference the identical mechanism in 0024bce9, 4ee38691 and 5b088c82. The cap value itself goes in the finding so the reviewer can tie it back to the at-risk judge weight.

- **I7-4 Attainable maximum exactly 1.0:** `reward.toml` takes the weighted mean of the two channels, so a perfect run reaches 1.0 when the channel weights (test_output 0.9, judge 0.1) add to 1.0 within 1e-9 and each paid channel has at least one positive check or criterion. Anything else fails. Unreadable `reward.toml` weights warn and must be resolved before release; without numeric weights CL-16 cannot be recomputed.

- **I7-5 Claimed totals and documentation:** TRUTH.md phrases matching `positive (?:weight )?total(?:s)?[^\d]{0,16}(\d+)` must name an integer that equals either the test positive total or the judge positive total; any other number is a documentation defect and fails. A comment in `reward.toml` matching `#.*process.*weight\s*0` or `#.*trajectory.*weight\s*0` while positive trajectory criteria exist fails because the documentation and the arithmetic disagree (36d4fae7 and 67f4edf5). Instruction text matching the `OUTCOME_ONLY` phrase set while positive trajectory criteria exist fails: the agent is told the route does not count, yet the rubric pays for it.

## Time limits

- **I7-6 Elapsed thresholds and subprocess timeouts:** `timing_limits.threshold_findings(bundle)` and `timing_limits.timeout_call_findings(bundle)` emit the automated leads. A threshold comparison that reads an `elapsed`, `duration`, `runtime`, `wall_?time`, `wall_?clock`, `took`, `time_taken` or `latency` identifier, or `monotonic()`, `perf_counter()`, `time.time()`, against a numeric constant must be supported by a stated limit at least as strict in the instruction; stated limits come from phrases like `within N seconds`, `at most N seconds`, `no more than N`, `inside N minutes`, `N-second limit` and so on. A subprocess `run/call/check_call/check_output`, `communicate(timeout=...)` or `wait(timeout=...)` with a `timeout=` value below the smallest stated per-call limit fails per call. When no per-call limit is stated the checker aggregates a WARN listing distinct `(line, timeout)` pairs; the reviewer confirms the task genuinely has no per-call budget. Timeout values inside an `except subprocess.TimeoutExpired:` handler are ignored.

## Trajectory share threshold

- **I7-7 Trajectory weight share bounded:** compute the positive weight of criteria that grade the agent's work ("The agent ...") divided by `bundle.judge_positive_total`. A share at or above 0.35 is FAIL, a share between 0.20 and 0.35 is WARN, and the WARN is noted even when the corpus contains a `PROCESS_DISCLOSURE` phrase so the reviewer still confirms each trajectory criterion in Gate 07's earlier checks. The threshold formalises CL-13's intent: when a large share of the judge is paid for route demonstrations, an outcome-only compliant run drops well below 1.0 even if every single trajectory criterion looks reasonable on its own. Client case `a710b00e` shipped `judge.toml` R12-R15 at weight 3 each, so 12 of 31 positive judge points (~39%) graded trajectory demonstrations and capped the attainable outcome-only reward around 0.61.

## Checklist

- [ ] I7-1 Every positive criterion on the agent's work resolves to an instruction quote with `observable = "process"`, or to a disclosed route sentence confirmed in context.
- [ ] I7-2 No positive criterion grades a work log, notes file or narrative without an instruction quote that demands one.
- [ ] I7-3 Recomputed reward cap for a compliant outcome-only solution equals 1.0.
- [ ] I7-4 `reward.toml` weights are test_output 0.9 and judge 0.1 (weighted mean, adding to 1.0) and each paid channel has positive weight.
- [ ] I7-5 TRUTH.md claims, `reward.toml` comments and instruction outcome-only language agree with the shipped totals and rubric.
- [ ] I7-6 Every elapsed threshold and subprocess timeout is backed by a stated per-call limit, or carries a reviewer-confirmed WARN when no such limit exists.
- [ ] I7-7 Positive trajectory weight share stays below 0.35 of the positive judge total; shares between 0.20 and 0.35 carry a reviewer-confirmed WARN with the trajectory rationale, even when a `PROCESS_DISCLOSURE` phrase is present in the instruction.

Report established mismatches as defects and missing evidence as unverified or blocking. Use the [Final_checklist.md](Final_checklist.md) verdict model. Do not downgrade a route-grounding failure because its criterion resembles the instruction: CL-13 requires an explicit quote, and the 4ee38691 and 3def42a3 defects both arose from resemblance without such a quote.
