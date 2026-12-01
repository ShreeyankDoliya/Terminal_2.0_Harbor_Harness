# Gate 04 - Rubric payment QC

Open `instruction.md`, `tests/judge.toml`, `solution/requirements.toml` (if shipped) and the named contracts cited by the judge. This gate closes CL-13 (no unrequested process, wording, verification habit, or extra work is graded). Use the per-check IDs from [Final_checklist.md](Final_checklist.md) and the automated rulings from `run_qc.py item4_qc.py` as review leads. Static grounding cannot establish that a criterion asks for only what the instruction and its named contracts require; open each positive criterion in context and confirm the instruction imposes the behaviour the rubric pays for.

## Grounding rule

A judged criterion is legitimate only when the instruction or a named agent-visible contract requires the exact behaviour the criterion grades. The reviewer traces every positive criterion back to that surface: an explicit sentence in `instruction.md`, a line in a named contract file, or a `requirements.toml` entry whose quote stands in that surface. A criterion that pays for a verification habit, a code-style preference, a reference wording, or a specific final-message phrasing without that grounding is grading the reference's conduct rather than the task; a compliant solution is held below 1.0 for choices the agent was never told about. Both scoring channels are in scope, but this gate addresses only the judge; the test-output grader is covered under Gate 06.

The defect is not that a criterion is wrong in isolation; a judged criterion may be reasonable in a specific authorship style while still unsupported by the instruction. The gate's question is whether the instruction asks for the behaviour the criterion grades. When `rubric_audit.rulings` returns a ruling for a positive criterion, the reviewer confirms the grounding from the quoted sentence or the best-matching instruction sentence; STATED rulings pass silently, RESEMBLES rulings become WARN pending reviewer confirmation, and UNSTATED rulings become FAIL. The client observed this pattern on 0024bce9, 3def42a3, f348165e, 5b088c82, e08c051f, 88ee425d, and b28ebc90; each lost reward to a judged criterion that graded work the instruction never requested.

## Verification and extra work

- **I4-1 Verification and extra work:** positive criteria whose description matches the VERIFY pattern (re-run, independently, self/sanity/spot/cross/double-check, compares, diffs, verifies, validates, confirms, by hand, edge/corner cases, test extracts, own tests, additional batch, copy of input/corpus, unmodified copy, renamed, different directory) and whose evaluation_target is `trajectory` pay for verification habits. The automated checker emits `I4-1` findings through `finding_for` on Concern.VERIFY rulings: STATED rulings are silent, RESEMBLES rulings become WARN, UNSTATED rulings become FAIL. Client-confirmed cases include 0024bce9 R14-R22 (0.186 lost: 38 of 38 output tests but 19 of 35 judge for independent verification steps nobody requested, reward 0.7714) and 3def42a3 R1/R2 (145 of 145 test points but reward 0.55 because judge paid for re-running the transform on an unmodified copy and changing a single profile row before rerunning).

## Code style and structure

- **I4-2 Code style and structure:** positive criteria whose description matches the STYLE pattern (its own named function, focused/separate/helper/named functions, descriptive/domain-specific/meaningful names, naming conventions, avoid duplication, dead code, magic numbers, reviewer would accept, readable code, idiomatic, pythonic, clean code, well-structured, modular, docstrings, type hints, code comments, coding style, pep 8, linter) pay for the reference's authorship style. `finding_for` on Concern.STYLE rulings produces `I4-2` lines with the same STATED/RESEMBLES/UNSTATED mapping. The instruction defines the output, not the reference's authorship habits; a compliant alternate implementation with its own naming and structure must earn the same reward. Client evidence: f348165e R1-R9 (0.287 lost) and 5b088c82 R14-R19 (30 of 43 judge points for self-built verification extracts and style preferences, 0.349 lost).

## Quoted wording and tokens

- **I4-3 Quoted wording and tokens:** criterion descriptions carry quoted spans and call-like names (`"..."` >=12 chars, curly quotes >=12 chars, backtick spans >=4 chars, single-quoted spans >=12 chars not adjacent to letters, bare `name()` call-like tokens >=5 chars). Spans that do not appear in the corpus (instruction plus shipped image texts) trigger Concern.WORDING, and `finding_for` emits `I4-3` findings. All WORDING rulings are UNSTATED, so they surface as FAIL. The defect mechanism is that the judge compares the response or the trajectory against the reference's exact phrasing, so a compliant answer using different words is scored down. Ship wording in the instruction or in a named contract or drop it from the rubric; a span that lives only in the judge criterion is unavailable to the agent.

## Final-message content

- **I4-4 Final-message content:** positive criteria whose evaluation_target is `final_answer` or `user_facing_message` grade what the agent's reply must say. `finding_for` on Concern.MESSAGE rulings emits `I4-4` lines; STATED rulings require the instruction to include a FINAL_MESSAGE phrase (final response, report back, reply with, tell the user, in your final answer) and a best-sentence overlap with the criterion, RESEMBLES rulings become WARN when the sentence is found but the overlap is partial, and UNSTATED rulings become FAIL. The client cited 88ee425d, b28ebc90, and e08c051f as cases where the response grading referenced phrasing or content that the instruction never asked for. A reply grade must point at content the instruction requests the agent to provide.

## Rubric arithmetic

- **I4-5 Rubric arithmetic:** an informational pass line reports the positive judge weight total and the share that goes to trajectory criteria, computed as `sum(c.weight for c in bundle.judge.criteria if c.positive and c.target == 'trajectory') / bundle.judge_positive_total`. A high trajectory share is not a defect by itself; it becomes one only when Gate 07 cannot ground those criteria. I4-5 is a diagnostic hand-off: the reviewer records the share for alignment review and expects Gate 07 to confirm whether the trajectory criteria are disclosed and attainable.

## Checklist

- [ ] I4-1 - every positive VERIFY-pattern criterion is STATED (grounded in a requirement.toml quote or in the instruction); RESEMBLES becomes WARN, UNSTATED becomes FAIL.
- [ ] I4-2 - every positive STYLE-pattern criterion is STATED; the instruction asks for the authorship behaviour the criterion grades.
- [ ] I4-3 - every quoted span and call-like token in a positive criterion appears in the corpus; no judge-only wording.
- [ ] I4-4 - every positive `final_answer` or `user_facing_message` criterion is grounded in a FINAL_MESSAGE sentence of the instruction.
- [ ] I4-5 - positive judge total and trajectory share recorded; forward the trajectory share to Gate 07 for process-disclosure review.

Report established mismatches as defects and missing evidence as unverified or blocking. Use the [Final_checklist.md](Final_checklist.md) verdict model. A judged criterion that the reviewer cannot ground is a candidate for either deletion or an explicit instruction change; do not downgrade a RESEMBLES ruling to STATED on the strength of a shared keyword alone, because that is how 0024bce9 and 3def42a3 lost their reward.
