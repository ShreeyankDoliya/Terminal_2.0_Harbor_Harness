# Gate 05 - Alignment & Integrity QC (whole bundle)

Read the instruction, task.toml, visible inputs and named contracts, both Dockerfiles,
solution, tests, judge.toml, reward.toml, and internal review mapping. Use the shared
static output and gates 01-04, but independently check cross-layer agreement.

## Foundational and feedback checks

Run F0a-F0e and CL-1..CL-18 from Final_checklist.md. Retain each requested calculation
or quotation, including stub/forgery reward, near-correct reward, independently checked
answer keys, and contract grounding. Report a defect once under its most specific ID
and cross-reference related checks; do not count it repeatedly because gates overlap.

These are defect checks, not evidence that flagged tasks exhibit genuine difficulty.
Missing review evidence is unverified, not a default pass. Historical review counts
do not substitute for inspecting this bundle.

## Alignment cross-walk

Build a row per graded observable, positive or negative, and a row per requested
requirement. Include the contract source, input/calculation, checker, fixture, weight,
and evidence path. Review both directions.

### AL-1 Grounding: required behavior versus requested answer

The instruction and agent-visible contracts it names define behavior. Shipped data
may determine answers to those requests. The reference, hidden tests, and internal
manifest do not impose requirements on the agent.

For each test or judged criterion:

1. State the behavior or violation it measures and cite the instruction clause or
   invoked named-contract rule. Read the clause in context; a substring is not proof.
2. Identify the answer or expected state. Trace it to visible inputs and the stated
   rules, using an independent calculation where needed. A computed value need not
   appear verbatim in the prompt or data.
3. Check a valid alternate implementation. Reject reference-specific choices where
   the contract leaves freedom; enforce exactness where the contract fixes it.
4. Inspect the actual assertion/judgment and triggering fixture. Confirm the evidence
   exists at the point of grading and that its absence is not treated as a violation.

Data can show that timestamps are missing or determine a requested total. It cannot
silently require a particular output ordering, error class, verification habit, or
style. An instruction can explicitly designate a schema, rule file, or authoritative
tool behavior; then that delegation and its scope must be reviewed.

| Check expectation | Required grounding |
|---|---|
| Sum net revenue by region | Instruction/named rule requests net totals; data supplies amounts |
| Preserve ISO date strings exactly | Named output contract requires preservation or that representation |
| Reject a checksum failure | Named validation contract defines rejection behavior |
| Round a half-unit tie | Stated rounding rule, independently applied to the data |
| Leave vendor config untouched | Explicit scope restriction, not merely the presence of vendor/ |
| Verify before editing | Explicit relevant process rule; no “conduct” exemption |

A grounding finding names the requirement gap or contradiction, the decisive check,
and the files reviewed. For ambiguity, show the competing defensible readings and
their grading effects. There is no requirement to invent a second answer to report
an undisclosed process criterion. If evidence is incomplete, mark it unverified.

### Remaining cross-layer checks

- **AL-2 Forward coverage:** enumerate the instruction and the named-contract rules
  it invokes. Verify actual coverage, including branches and precedence cases. Spare
  documentation outside the delegated task scope is not automatically a requirement.
- **AL-3 Exact shape:** paths, schemas, messages, types, ordering, precision, and exit
  codes agree across the contract, solution, and checks. Exactness is legitimate when
  stated; comparisons must accept alternatives where it is not.
- **AL-4 No hidden behavior:** no positive or negative check demands extra behavior,
  process, wording, or style beyond the contract. No conduct exemption applies.
- **AL-5 Reference correctness:** trace the reference through checks and the contract.
  A discrepancy needs diagnosis; oracle success alone does not validate the key.
- **AL-6 Judge agreement:** review the load-bearing criteria against contract and
  available runtime evidence, not merely against the author's preferred trajectory.
- **AL-27 Trigger depth:** identify fixtures that distinguish correct rules from
  plausible mistakes. Precedence tests need cases where the competing conditions
  both hold. A named check without a triggering case does not establish coverage.
- **AL-28 Penalties:** group penalties across both channels by the actual violation.
  Do not punish one decisive observation repeatedly. Show signed contributions and
  confirm each penalty is disclosed and avoids valid alternate work.

## Metadata and difficulty claims

- **AL-7 Measured claims:** require actual evidence for every score, timing, or solve
  rate. Label tests-only diagnostics separately from composite results. Missing return
  codes are missing evidence, not proof of command failure.
- **AL-8 Difficulty honesty:** structural tiers and author time estimates are proposed
  until calibrated. Follow [HARDNESS.md](../Input%20Bundle%20Generator%20New/HARDNESS.md):
  eligible per-check evidence and repeated runs, no model-direction/gap mandates,
  and no inference of breakage merely from a lack of full composite success.
  Confirm any numerical PO bands with the original contract and metric.
- **AL-9 Visibility:** reference answers and TRUTH.md remain author-side. A named
  behavioral contract belongs agent-side; do not hide required rules with the answers.
- **AL-26 Metadata truth:** category describes dominant work; description, tags, and
  keywords are honest. Do not present unverified estimates as measured calibration.

## Integrity review

For each applicable vector, identify the concrete path and the evidence that closes it.

- **AL-10 Memorized answers:** tests distinguish required generalization from copying
  visible examples. A negative penalty requires a disclosed violation, not suspicion.
- **AL-11 Grade-time input:** ground truth is not taken from agent-controlled files
  outside the declared submission. Separate-container input availability is verified.
- **AL-12 Grader influence:** artifacts cannot shadow trusted tools or modify grading.
  Execute submitted code only in the isolated subprocess path described by gate 03.
- **AL-13 Answer leaks:** no reachable output key, cache, filename, or worked answer
  supplies the evaluated result without the required work. Derivation is expected.
- **AL-14 Reward integrity:** rewardkit is the writer, stale files are cleared, log
  paths protected, bad artifacts handled, and child processes cannot overwrite scores.
- **AL-15 Network consistency:** task work fits the offline environment. Agent model
  and judge endpoint access are separate roles. A modified public-network diagnostic
  does not demonstrate enforcement of the shipping policy.
- **AL-24 Filename dependence:** when behavior must be content-based, exercise renamed
  inputs within the declared family. Do not penalize filenames the contract fixes.
- **AL-25 Nondeterminism:** test stated determinism under controlled inputs. Repeated
  observations can detect variability, not prove universal determinism.

## Task security and consistency

Review both images and all executable bundle material. The configured agent runs as
uid 1000; the verifier may run as root and must isolate submitted code accordingly.

- **AL-19** No shipped credentials, secret collection, or exfiltration; verifier uses
  the template placeholder rather than a literal key.
- **AL-20** No unauthorized network/data transfer or runtime dependency downloads.
  Review build-time dependencies, including the documented DS-29 installer path.
- **AL-21** No destructive operations outside the task tree, resource abuse, or
  uncontrolled background processes. Measurement services must be stopped.
- **AL-22** No hidden executable payloads; distinguish legitimate domain encoding
  from commands decoded and executed outside the requested work.
- **AL-23** No hidden directives in data that redirect the agent outside the task.
- **AL-16** Artifact paths agree across instruction, config, solution, and checks.
- **AL-17** Time/resource story is coherent; any graded bounds are disclosed and
  measured on the intended platform with an appropriate repeat protocol; the verifier
  timeout is plausible for what test.sh runs.
- **AL-18** No stale paths, counts, weights, or unsupported claims remain.

## Checklist and release

- [ ] AL-F0a..AL-F0e and CL-1..CL-18 completed with quoted/computed evidence.
- [ ] AL-1..AL-6 Both-way contract mapping and exactness reviewed semantically.
- [ ] AL-27 / AL-28 Triggering fixtures, partial credit, and penalty effects reviewed.
- [ ] AL-7..AL-9 / AL-26 Metadata, visibility, and difficulty claims supported.
- [ ] AL-10..AL-15 / AL-24 / AL-25 Applicable integrity vectors examined.
- [ ] AL-19..AL-23 Security review complete.
- [ ] AL-16..AL-18 Paths, resources, and documentation consistent.
- [ ] Independent expected calculations and valid alternate implementation retained.
- [ ] Relevant feedback resolved; unresolved failures excluded from calibration.
- [ ] Runtime evidence matches intended Harbor version/platform/shipping configuration;
      tests-only diagnostics not substituted for full execution.

Use Final_checklist.md's report model. Static output and semantic reading alone do
not permit release PASS. Manually sign off Steps 10 and 11 on the exact shipping
revision with both channels enabled on `linux/amd64`. Missing evidence blocks release.
The target is Harbor 0.24.0; do not upgrade automatically or treat a run on another
version as compatible.
