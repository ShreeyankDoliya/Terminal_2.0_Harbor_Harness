# Requirements

This directory states what this project must contain and what it is for. It is the first thing every trinity instrument reads on every invocation, and it is human-write-only. No agent may author or edit it.

## Status

DRAFT. Every statement here was transcribed from `Pod_Guide_Terminal_Tasks.docx` by an agent acting as scribe. A human owner must review, correct, and adopt it before any instrument treats it as authoritative. Statements not found in the source guide are marked `[INFERRED - confirm]` and carry no authority until a human confirms or strikes them.

## Source

The governing source document is the pod guide, "How to Build a Terminal-Tasks RL Environment", covering category, batch target, reference stack, task anatomy, the eight-step build pipeline, the adversarial bypass suite, difficulty calibration, and the shipping definition of done.

The reference paper is Terminal-Bench, Merrill, Shaw, Carlini et al., ICLR 2026, arXiv 2601.11868, held in the shared corpus as a `.pdf` and `.md` pair.

## Files in reading order

| File | Owns |
|---|---|
| `SCOPE.md` | What the project is, the batch target, the stack, and what is out of scope |
| `TASK-STANDARD.md` | What one shippable task must contain, including the adversarial bypass suite and the immutable-asset rule |
| `DIFFICULTY.md` | The reference model cohort, the calibration procedure, and the tier bands |

## Open conflicts

The pod guide and the trinity contracts disagree on how difficulty becomes evidence. `DIFFICULTY.md` records both positions and names the decision a human still owes. Nothing in this directory resolves that conflict, because resolving it is a human decision and not a scribe's.
