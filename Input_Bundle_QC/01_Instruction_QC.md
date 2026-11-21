# Gate 01 - Instruction QC (`instruction.md`)

Read the instruction, task.toml, agent Dockerfile, visible inputs and named contracts,
tests, and judged criteria. Findings here concern the prompt; route defects in other
files to their owning gates. Ask for the bundle path if it is missing.

Use the `instruction_qc.py` result from the shared `run_qc.py` invocation. For focused
diagnosis: `python3 instruction_qc.py /path/to/bundle`. Recheck script findings in
context; static searches do not settle meaning or completeness.

## Governing principle

The instruction and agent-visible contracts it names define required behavior.
Data may determine the requested answers through real work. It cannot silently add
an output convention, process rule, style preference, or penalty. Apply the same
grounding rule to deterministic and judged checks, regardless of weight sign.
See gate 05 AL-1 for the behavior/answer distinction.

## Content rules

- **IN-1 Time budget:** state the available seconds and match `[agent] timeout_sec`.
- **IN-2 Acceptance, not grading machinery:** state required outcomes, exactness,
  interfaces, and constraints directly or through named contracts. Do not expose
  hidden test/solution files, criterion names, weights, reward files, or judge prompts.
- **IN-3 Reward isolation:** never ask the agent to write reward files or touch logs
  owned by the verifier.
- **IN-4 Task framing:** no benchmark self-references or unrelated identifiers.
- **IN-5 Inputs:** any named input path must exist at the stage it is needed. Inputs
  may require exploration; authoritative behavioral contracts must be identified by
  the instruction. An unrelated file's presence does not make it a binding contract.
- **IN-6 Deliverables:** every declared artifact has one unambiguous destination, and
  every requested collected artifact is declared. Check against task.toml.
- **IN-7 Tools:** required tools/libraries must be available in the agent image.
- **IN-8 Complete acceptance surface:** map every graded behavior, including penalty
  grounds, to an instruction clause or invoked named-contract rule. Expected answers
  may be computed from the data; the prompt need not contain their numeric values.
  There is no exemption for “conduct,” verification habits, or ordinary good practice.
- **IN-9 No answer leak:** do not supply evaluated answers or a reference solution.
  Stating a necessary rule, formula, schema, or distinct worked example is not a leak
  merely because it makes implementation possible. If inference is the task, state
  that objective and provide enough evidence to distinguish valid conclusions.
- **IN-10 Online-lookup sentence:** its presence or absence alone is not a finding;
  any graded prohibition still needs contract grounding and observable evidence.
- **IN-11 Offline feasibility:** requested task work must be possible under the pinned
  offline environment policy. Model/judge endpoint access is separate harness wiring.
- **IN-12 Metadata:** category names the dominant work; description, keywords, tags,
  and time estimates are truthful. Author estimates are not measured difficulty.
- **IN-13 Consistency:** requirements must be jointly satisfiable. Quote both sides
  of any contradiction and explain the effect on a compliant solution.
- **IN-14 Outcomes and necessary constraints:** leave implementation choices open
  unless the task genuinely requires a stated constraint. Do not add arbitrary steps
  to manufacture difficulty or meet a process quota. A clear specification is not
  an improper solution recipe just because a competent solver can implement it.
- **IN-15 Process and penalties:** every graded tool, scope, ordering, verification,
  reporting, or style requirement must be explicit in the instruction or a named
  contract. “A competent agent would do this” is insufficient. Confirm the rule is
  relevant and allows valid alternate routes wherever the contract leaves them open.
- **IN-16 Ambiguity:** where two defensible readings produce different graded results,
  identify both readings, the decisive assertion, and the unresolved contract choice.
  A permitted alternate must be accepted; unrelated sample conventions do not resolve
  a missing output rule. Record missing evidence as unverified rather than guessing.
- **IN-17 Discovery versus disclosure:** leave actual diagnosis to the solver where
  appropriate, but never remove acceptance requirements to make the prompt harder.
  A hint about a discoverable input fact may warrant author review. Required rounding,
  schemas, error behavior, and named sources of authority are not dispensable hints.

## Local language and format checks

Use natural, clear workplace English; avoid inflated stock phrases, grammar errors,
and unresolved placeholders. Headings, lists, tables, and code blocks are allowed.
The local bundle convention uses hyphen-minus instead of em/en dashes. These are
authoring conventions, not criteria to impose on agent outputs without a requirement.

Script references IN-S1..IN-S7 cover punctuation, phrasing, timeout matching, hidden
machinery references, reward wording, and literal paths. Inspect false positives in
domain terminology and natural path descriptions. A script pass does not establish
that the full acceptance surface is disclosed.

## Checklist

- [ ] IN-0 Shared static output retained; instruction findings checked in context.
- [ ] IN-S1..IN-S7 Local mechanical checks addressed with evidence.
- [ ] IN-F1 Local punctuation convention met.
- [ ] IN-L1..IN-L3 Clear register, grammar, spelling, and task-focused prose.
- [ ] IN-1 Time budget matches task.toml.
- [ ] IN-2 Required behavior disclosed without hidden grading machinery.
- [ ] IN-3 No request to write rewards or verifier logs.
- [ ] IN-4 Task framing free of benchmark references and unrelated identifiers.
- [ ] IN-5 Named inputs exist; authoritative contracts are identified.
- [ ] IN-6 Artifact destinations agree in both directions.
- [ ] IN-7 Required tools are available.
- [ ] IN-8 All graded behavior and penalty grounds mapped to requirements.
- [ ] IN-9 No evaluated-answer leak; necessary specifications retained.
- [ ] IN-10 No standalone finding on online-lookup wording.
- [ ] IN-11 Task feasible offline.
- [ ] IN-12 Metadata truthful; estimates not presented as calibration.
- [ ] IN-13 Requirements jointly satisfiable.
- [ ] IN-14 No arbitrary process constraints or quota-driven requirements.
- [ ] IN-15 Every graded process/style/boundary rule stated and relevant.
- [ ] IN-16 Graded ambiguities resolved or valid alternatives accepted.
- [ ] IN-17 Acceptance requirements preserved while diagnosis remains meaningful.

## Verdict

Undisclosed grading, conflicting requirements, unreachable inputs, or answer leaks
are defects. Missing evidence is unverified and blocks release until resolved.
Minor prose issues can be recorded separately. Any tasker waiver of an IN-17 hint
finding concerns that hint only; it cannot waive fairness or missing release evidence.
Use the report format in Final_checklist.md.
