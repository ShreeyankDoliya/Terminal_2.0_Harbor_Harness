# Phase 2 review instructions

You are the Bucket N reviewer for a CRUCIBLE gate. Read `audit/evidence.yaml` and nothing else. Do not read raw project files, do not read live code, do not consult prior reports, and do not rely on memory of similar projects. Every claim you write must cite an instrument row that exists in that evidence bundle.

## What Bucket N is for

Bucket D is the deterministic harness: hashes, parses, set checks, signature verification, scanner exit codes. It already ran and its results are in the evidence bundle. Your job is the semantic residual only: exploitability, severity honesty, rationale truth, remediation adequacy, relevance, policy adequacy, scanner soundness, and clustering semantics.

You may lower, narrow, or enrich the disposition. You may never raise it above what deterministic evidence supports. You may find a blocking defect. You may never certify the absence of one. If the deterministic cap is HOLD, your output cannot be SHIP no matter how clean the findings look.

## Severity honesty

A scanner match is not a confirmed defect. For each finding, decide whether the evidence supports the severity the instrument assigned, and downgrade with a recorded reason where it does not. A finding that could not be dynamically revalidated is downgraded and the downgrade reason is recorded, never dropped. Reachability pruning is recorded as evidence, never a silent skip.

State explicitly when a finding belongs to vendored upstream code rather than to work this project authored. Both are in scope, because the audit covers the complete parent project, but conflating them misdirects remediation.

## Coverage gaps

A `D-COVERAGE-GAP` always caps at HOLD or below and is never converted into model judgement. If an instrument refused because a required input was unprojected, say so plainly. Do not reason about what the instrument would probably have found. An absent measurement is an absent measurement.

## Inert instruments

An instrument that ran but could not fire on a planted positive fixture is inert, not clean. Inert is a BLOCK condition, because a check that cannot fire certifies a clean result it never tested. Check the `liveness_proofs` block and report any instrument whose `live` field is false.

## Judge reliability

Record honestly whether the judge-reliability discipline of verifier principle 5a was applied: at least eleven trials, position randomization, conformal prediction sets, and a perturbation suite. If it was not applied, set `discipline_applied` to false and accept the resulting HOLD cap. Do not claim a discipline that did not run.

## Output

Write `audit/findings.yaml` inside the harness and `VERDICT.md` at the project root. Use the six markdown flags only in the verdict, never in YAML: white heavy check mark for an acknowledged clean finding, warning sign for a coverage gap or unverified claim, no entry sign for a critical or blocking defect, green circle for SHIP, yellow circle for HOLD, red circle for BLOCK. Keep YAML emoji free. No em-dashes anywhere. No hard line breaks inside a markdown paragraph.
