# QC Starter - complete input-bundle review

Review one supplied bundle and report defects. Do not modify it unless asked.
Ask for its absolute path if none was supplied. Read
[Final_checklist.md](Final_checklist.md) for the full format and release requirements.

## Review discipline

- Read the full relevant contracts, implementation, checks, and criteria. Search can
  locate evidence but cannot establish semantic validity by itself.
- Quote or compute evidence for each verdict. Recheck failures in context. Mark
  missing evidence as unverified, never as a pass or an assumed execution failure.
- The instruction and named agent-visible contracts define required behavior. Data
  can determine requested answers; arbitrary process, wording, and style cannot.
- Ground negative penalties as well as positive checks. Exactness is legitimate when
  stated. Accept valid alternate implementations and avoid duplicated observations.
- `requirements.toml` is an internal audit aid, not a Harbor requirement. A substring
  match cannot prove semantic coverage, and a script cannot override the contract.
- No process/outcome quota establishes fairness. Do not add requirements to satisfy
  a percentage. Use [HARDNESS.md](../Input%20Bundle%20Generator%20New/HARDNESS.md)
  for evidence eligibility and proposed, uncalibrated complexity candidates.

## 1. Shared static runner

From `Terminal_2.0_Harbor_Harness`, replace `BUNDLE` with the bundle path and run:

```bash
python Input_Bundle_QC/run_qc.py BUNDLE
```

Capture the complete output and exit status. This is the entry point for static
approval only. Individual scripts and generator lint can help diagnose findings,
but aren't substitutes. If the runner is unavailable, record static QC as not run
and block release. Static success verifies neither runtime behavior nor semantics.
Use `python3` if Python 3 is installed under that name only. The runner invokes
the structure, instruction, tests, judge, and traceability checkers.

Confirm reported defects in the actual files. Record checker disagreements for
resolution against the contract rather than declaring that the script wins.
If a checker still enforces a process or outcome quota, record the discrepancy.
Don't add filler criteria to clear it or report a failed static run as approved.
Continue independent semantic work even when static checks find problems.

## 2. Six semantic gates

| Gate | Subject | Required evidence |
|---|---|---|
| [01](01_Instruction_QC.md) | Instruction | Named contracts, visible inputs, output/check requirements |
| [02](02_Data_Solution_QC.md) | Data, environment, solution | Visible-only derivation, independent expectations, reference |
| [03](03_Tests_QC.md) | Deterministic checks | Contract, fixtures, signed weights, valid alternate implementation |
| [04](04_Judge_QC.md) | Judged criteria | Contract, actual judging surface, test-channel cross-check |
| [05](05_Alignment_Integrity_QC.md) | Whole bundle | Both-way coverage, partial credit, integrity, feedback checks |
| [06](06_Specificity_QC.md) | Traceability and specificity | Mapping semantics, penalty grounds, expected-result review |

Run each gate as a complete pass. Read all evidence files it needs. In gate 02,
form the solvability assessment from agent-visible material before reading TRUTH.md;
use the author's account to check your derivation, not to supply missing rules.

For each check, record verified, defect, inapplicable with reasons, or could not
verify. Independent expected calculations and a valid alternate implementation are
necessary evidence for claims that failures reflect genuine task complexity.
Resolve known relevant feedback before treating observations as clean calibration.

## 3. Runtime evidence (Final checklist Step 10)

Confirm the intended Harbor version, `linux/amd64`, and shipping configuration explicitly.
The reported client target is 0.23 while local documentation describes 0.24. Do not
automatically upgrade, assume newer is compatible, or count an unconfirmed local
version as target evidence.

Run and retain tests-only diagnostics as described in Final_checklist.md. They may
remove the judge and change networks/runtime setup; label them diagnostic. Also
collect shipping-configuration evidence with both channels and valid judge-visible
trajectory evidence. An exception is not a score. Missing return codes are missing
evidence, not proof of command failure.

If target execution cannot be completed, report the exact preflight/runtime blocker.
Other review can continue, but the release verdict is BLOCKED, never PASS.

## 4. Final coverage review (Final checklist Step 11)

Derive both-way coverage again from the instruction, named contracts, data, tests,
and judged criteria. Include positive checks and penalties. Name the observable each
measures and detect duplicate payment. Show how near-correct work and a correct
alternate implementation score. Save this semantic review outside the bundle.

## 5. Manual release sign-off

Record the manual Step 10 runtime and Step 11 alignment results outside the bundle.
Bind both to the exact shipping revision using a content digest or equivalent identity
that includes uncommitted changes. Missing, mismatched, or unresolved evidence blocks
release. Recheck affected evidence after edits.

## Final report

Use Final_checklist.md's format: release verdict first, static result separately,
per-gate summary, evidence-backed findings, Coverage and Overlap, consolidated sign-off.
Record reviewer, date, final bundle identity, target configuration, and evidence paths.
PASS requires static approval and completed manual runtime and alignment sign-off.
No “PASS but not cleared to ship” verdict is permitted.
