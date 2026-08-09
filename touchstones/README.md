# Touchstones

This directory is the calibration library. It holds reference bundles labelled `SHIP`, `HOLD`, or `BLOCK` by a human researcher, so every instrument can check its own judgement against a known verdict. It is human-write-only, and no agent may author or relabel an entry.

## Status

DRAFT. The verdict column below carries proposed labels derived from measured local runs, transcribed by an agent acting as scribe. A human researcher must adopt or overturn each one. Until then no entry is a touchstone, because a label an agent assigned cannot calibrate the agent that assigned it.

## Verdict table

| Bundle | Runs | Agent | Test percent | Rubric percent | Combined | Proposed | Basis |
|---|---|---|---|---|---|---|---|
| `telemetry-codec-recovery` | 4 | claude-code | 40.73 | 96.74 | 68.74 | `SHIP` | Lands in the Medium band, oracle and no-op separate cleanly, four runs agree closely |
| `snapshot-index-recovery` | 1 | claude-code | 82.00 | 85.71 | 83.85 | `HOLD` | Sits in the Easy band on a single run, so the tier rests on one observation |
| `governing-coefficient-recovery` | 1 | claude-code | -23.08 | 37.50 | 7.21 | `HOLD` | Negative test score means penalty checks fired, which needs diagnosis before the tier means anything |
| `qtm-format-recovery` | 4 | claude-code | 100.00 | 100.00 | 100.00 | `BLOCK` | The reference model solves it cleanly four times out of four, which the pod guide bins as Trivial and the trinity stance treats as a defect of the instrument |
| `event-ledger-recovery` | 2 | oracle, nop | 45.00 | unmeasured | unmeasured | `HOLD` | No agent has attempted it, so nothing about its difficulty is measured |
| `quantized-tensor-recovery` | 3 | oracle, nop | 54.00 | unmeasured | unmeasured | `BLOCK` | An oracle run scored 62.00 rather than full reward, so the reference solution does not satisfy the bundle's own checkers |

## How to read the evidence

Every figure above is regenerated from `Output/<bundle>/pass_summary.json`, which aggregates the per-run reports. Test percent is the verifier reward expressed as a percentage. Rubric percent comes from the judge pass. Combined is their mean. A bundle whose runs carry no judge pass records rubric and combined as unmeasured rather than zero, because a score that was never taken is not a score of zero.

## What each label means here

`SHIP` marks a bundle whose behaviour an instrument should treat as correct. `HOLD` marks a bundle that is not yet disqualified but whose evidence does not support a verdict. `BLOCK` marks a bundle an instrument should reject, whether because it is too easy to discriminate between models or because its own controls fail.

## Standing caveats

Every figure rests on unsigned local runs. Under the trinity contracts none of it is difficulty evidence, so these labels calibrate instrument behaviour rather than establish hardness.

The two `BLOCK` proposals rest on different failures and should not be collapsed. One bundle is solved cleanly by the reference model. The other cannot grade its own reference solution. The first is a difficulty problem and the second is a validity problem.

Three bundles carry a single run or none. A verdict drawn from one observation is a working label and a human should say so explicitly when adopting it.
