# Difficulty

## Reference cohort

The named reference model for calibration is Claude Opus 4.8, run against the pinned harness.

## Calibration procedure as the pod guide states it

Run the task eight times against the reference model on the pinned harness, record the outcome, and bin the task by its observed solve rate.

## Tier bands

| Tier | Observed pass at 8 | Action |
|---|---|---|
| Trivial | 87.5 to 100 percent | Discard, or keep only as a smoke test |
| Easy | 50 to 87.5 percent | Keep |
| Medium | 37.5 to 50 percent | Keep |
| Hard | 25 to 37.5 percent | Keep |
| Expert | 0 to 25 percent | A second human must blind-solve the task before it ships |

## Drivers that raise difficulty

Multi-tool chains, background daemons, randomised checker inputs, and tight time budgets.

## Published reference point

Terminal-Bench 2.0 carries 89 curated hard tasks across software engineering, machine learning, security, and data science, and frontier models score below 65 percent on it. This is a published third-party figure and not a measurement of this project.

## Open conflict with the trinity contracts

The pod guide and the trinity contracts disagree on how a difficulty claim becomes evidence. Both positions are recorded here because a human owes a decision, and a scribe may not resolve it.

The pod guide assigns a tier from an observed solve rate over eight attempts, run by the same party that authored the task.

The trinity contracts hold that difficulty is measured and never claimed. They require an externally signed pilot over frozen task bytes against a frozen solver registry, they require a binomial upper confidence bound rather than an observed rate, they require the statistical rule to be fixed before any rollout runs, and they treat a self-run local pass as carrying no evidential weight at all. Eight attempts without a predeclared rule would be recorded as an underpowered pilot.

The practical consequence is that a tier assigned by the pod guide procedure is a working label rather than evidence. Under the trinity contracts such a task caps below release until an external signed pilot measures it.

A human must decide which standard governs this project, and whether an external signing authority is in scope. `[INFERRED - confirm]` Until that decision is recorded here, instruments should treat pod-guide tiers as declared labels and not as measured difficulty.
