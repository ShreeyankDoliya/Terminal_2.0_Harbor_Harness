# Gate 03 - Task mismatch QC

Open `instruction.md`, `task.toml`, `tests/test_output.py`, `tests/judge.toml`, the environment `Dockerfile` and any shipped corpus. This gate closes CL-12 (tests must implement this task, not a different revision) and the backward-coverage half of CL-18 (checks must map to the task the agent is given). Use the per-check IDs from [Final_checklist.md](Final_checklist.md) and the automated leads from `run_qc.py item3_qc.py` as review starting points. Static matching cannot establish that a path or identifier belongs to this task; open the citation in context and confirm it names something the instruction, task.toml, or shipped image actually describes.

## Grounding rule

The instruction and the named agent-visible contracts define what the agent is building. Every graded path, filename, flag, and identifier in `tests/test_output.py` or `tests/judge.toml` must trace back to that surface: a path reachable in the shipped image or named in instruction.md, an artifact declared in `task.toml`, a convention set out in a contract. A test that reads `/app/other/thing.bin` when the instruction only talks about `/app/out/report.csv` is grading a different task even when the comparison is syntactically correct. Both scoring channels are in scope: positive checks and negative penalties must both land on this task's surface.

The defect this gate catches is structural rather than semantic: paths, basenames, UUIDs, and flags that appear in the grader but never appear in the task surface. A legitimate check may still fail if its target is renamed between revisions; the reviewer's job is to report every path or identifier the checker cannot ground and let the author either land it in the instruction or fix the test. Residue from an earlier bundle, a copy from another task, or a foreign UUID in a shipped prompt is a defect even when the comparison is correct about a different task.

## Instruction-grounded paths

- **I3-1 Graded /app paths resolve:** every `/app/...` path in test string constants and in positive judge-criterion descriptions must be grounded. A path is grounded when its normalised form appears in the corpus, when it is equal to or a parent or child of a declared `task.artifacts` path, when `ShippedImage.contains` returns True for it, or when its basename is in the corpus with a grounded parent directory. Paths with glob metacharacters (`*`, `?`, `[`, `{`) are skipped. File-like paths (with a suffix) that remain ungrounded are reported as FAIL under I3-1; directory-like paths are reported as WARN so the reviewer can confirm that the instruction asks the agent to work there. A FAIL means the checker is grading a path the agent was never told about.

## Artifacts in the instruction

- **I3-2 Artifacts named in instruction:** every path in `task.artifacts` must appear in `instruction.md` either as the full path or as its basename, measured against the normalised instruction. An artifact that is declared but never mentioned is either dead configuration or a check target the agent was never pointed at. A bundle without declared artifacts passes this check with an informational line; the reviewer still has to confirm that the tests do not depend on files the agent is not told to create.

## Residue from other work

- **I3-3 Foreign UUIDs:** canonical 8-4-4-4-12 UUIDs in the test source or in judge-criterion descriptions must either equal the bundle's own UUID (the directory name or the `task.toml` task name) or appear in the corpus. Foreign UUIDs that satisfy neither trigger a WARN. The usual cause is a copy from an earlier bundle whose prompt or path references survived into this one. Each warning calls for a quick check: either the identifier belongs to this task's shipped material (confirm from the corpus) or it is residue to delete.
- **I3-4 Unknown command flags:** string constants matching `^--[a-z][a-z0-9-]+$` that are not in the corpus trigger a WARN. The flag might be a valid option of a tool shipped in the agent image, or it might be a convention from another task that no longer applies. The reviewer confirms that the flag belongs to a command the agent is asked to run or removes the check.

## Checklist

- [ ] I3-1 - every `/app/...` path in tests and positive judge criteria is grounded in the corpus, declared as an artifact, or present in the shipped image.
- [ ] I3-2 - every `task.artifacts` entry is named in `instruction.md` (path or basename); no declared artifact is dead configuration.
- [ ] I3-3 - every UUID in tests or judge descriptions equals this bundle's UUID or appears in the corpus.
- [ ] I3-4 - every `--flag` string constant appears in the corpus or belongs to a documented command.

Report established mismatches as defects and missing evidence as unverified or blocking. Use the [Final_checklist.md](Final_checklist.md) verdict model. A path or identifier that the checker cannot ground is a candidate for either deletion or addition to the instruction; do not accept "the agent will figure it out" as a resolution, because that is exactly what CL-18 forbids.
