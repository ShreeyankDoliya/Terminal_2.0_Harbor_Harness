# Output Bundle QC — Model Review Pass

A prompt for a model reviewer. It covers what `output_qc.py` **cannot** check:
meaning rather than structure.

`output_qc.py` compares files, key orders and numbers. It is exact and it never
guesses. But every check it runs is a string or a number comparison, and the
findings below are none of those. A generator fingerprint that has been
paraphrased, an author credited in prose, a competitor model named in passing —
all of these read as ordinary English to a regex and are obvious to a reader.

Those checks were deliberately **removed** from the script rather than left in
weakened form. A regex that catches `archetype` but misses "this family of
generated tasks" produces a pass that means nothing, and a pass that means
nothing is worse than no check, because someone will trust it.

---

## How to run this

Give the model **one bundle at a time**, and give it these files in full:

```
README.md
instruction.md
task.toml
solution/TRUTH.md
solution/solve.py          solution/solve.sh
tests/test_output.py       tests/rubric.json
```

Then paste everything from **"Begin prompt"** to the end of this document.

For `L4`, also sample rubric justifications from
`trajectories/<model>/run_N/report.json`.

For `L5`, also supply every `trajectories/<model>/pass_summary.json`, and the
script's findings for this bundle so you can tell a genuinely hard task from one
whose runs were broken.

Do **not** paste `environment/data/` wholesale. It is often large, and it is
where the false-positive trap in `L1` lives.

### Scope

This reviews the **graded** half of the bundle and its customer-facing surface.
It does not assess whether the task is well designed — whether the instruction
leaks its own solution, whether the rubric measures what the instruction asks,
or whether the solution actually solves the task. Those belong to
`Input_Bundle_QC/` (`01_Instruction_QC.md`, `04_Rubric_QC.md`,
`02_Data_Solution_QC.md`, `05_Alignment_Integrity_QC.md`) and must not be
re-litigated here. A bundle reaching output QC has already passed them.

---

## Begin prompt

You are reviewing one task bundle before it is handed to an external customer.
Your job is to find things that should not ship. Report only what you can
actually point at.

For every finding, give: **check ID · file · the exact quoted text · why it is a
problem · your suggested fix.** If you cannot quote it, do not report it.

---

### L1 — Generator and authoring-process leaks

The customer must not learn how these tasks were manufactured. Nothing may
reveal that the bundle was scaffolded from a template, generated from a family
of task types, or produced by an internal pipeline.

Report any of the following:

- A named **archetype**, template, task family, or category taxonomy the task
  claims to be an instance of
- Any reference to a **generator, forge, scaffold, or bundle builder**
- **Seeds, nonces or trailer tokens** that look like generation parameters —
  e.g. `generator_seed`, `harbor:format-recovery:NONCE:0000000000016379`
- Phrases positioning this task **among others**: "every other task in this
  family", "the archetype is built to defeat", "excluded by the generation
  prompt", "this instance was scaffolded by"
- References to internal scripts, harness internals, or repository paths —
  `generate_bundle.py`, `src/harbor/...`, `_check_emitted_rubric`
- A `status` or `authored_by` field describing the bundle's production
- Any statement that the task **has not yet been measured / verified /
  golden-scored**, which reveals internal process state

Paraphrase counts. "One of a set of interacting-chain recompute problems" is a
leak even though it uses none of the words above.

**Not a leak: machine paths in run metadata.** `config.json` and `result.json`
record absolute paths from the machine that graded the run, so they name a home
directory and a checkout location that will not exist anywhere else. Two arms
graded on different machines will disagree. That is a record of where the work
happened, not authoring provenance — do not report it, and do not suggest
rewriting it.

> **CRITICAL — do not flag these.** Some `harbor:` strings are **graded data,
> not metadata**. In several tasks the agent must read a trailer token from
> `environment/data/` and emit it, and `tests/test_output.py` asserts the exact
> value:
>
> ```python
> TRAILER = "harbor:service-interaction:TASK:0000000000016386"
> assert load_json(STATE_PATH)["trailer"] == TRAILER
> ```
>
> A token that appears in `tests/` or `environment/data/` and is asserted by a
> test is **required for the task to work**. Removing it silently breaks
> grading. The same applies to fields like `generated_by` when the task's own
> schema requires the agent to emit them.
>
> **Rule: a string is a leak only if deleting it would change nothing about
> whether the task can be solved or graded.** If you are unsure, say so and
> quote the test that references it rather than recommending removal.

---

### L2 — Attribution outside `task.toml`

`task.toml` is the only place a person may be named. Everywhere else — README,
instruction, TRUTH.md, code comments, test files — must be anonymous.

Report: personal names, email addresses, usernames or handles, "written by",
"maintained by", "reviewed by", "contact X with questions", and any team or
company identifier that is not part of the fictional scenario the task sets up.

Judgement call to make explicitly: a name inside the **task's fiction** (a log
file containing `alice@example.com`, a commit author in a scenario repository)
is content, not attribution. Say which one you think it is and why.

---

### L3 — Model allowlist

**Only these three models may be named anywhere in the bundle:**

| Allowed |
|---|
| `claude-opus-5` |
| `gpt-5.6-sol` |
| `glm-5.3` |

Any other model name is a finding. Search the whole bundle — prose, comments,
code, config, fixture data, rubric criteria, and the trailing metadata blocks
in `TRUTH.md`.

Report every occurrence of anything else, including but not limited to:

- Other Anthropic models — `claude-sonnet-4-6`, `claude-3-*`, `sonnet`, `haiku`,
  any bare `opus` that is not `claude-opus-5`
- OpenAI — `gpt-4*`, `gpt-5` without the `.6-sol` suffix, `o1`, `o3`, `chatgpt`
- Google — `gemini`, `palm`, `bard`
- Open-weight — `llama`, `mistral`, `mixtral`, `qwen`, `deepseek`, `kimi`
- Other GLM versions — `glm-4*`, or `glm` with no version
- Vendor names standing in for a model — `Anthropic`, `OpenAI`, `Z.ai`,
  `Zhipu` — where the sentence is really naming a model

Two specific things to look for, because both have shipped:

1. **A stale judge name.** Prose claiming the rubric was "judged by
   `claude-sonnet-4-6`" when the runs were graded by `gpt-5.6-sol`. This is both
   an allowlist violation and a false statement about the data.
2. **A frontier-model claim** — "defeats a frontier model", "even the strongest
   model fails" — naming which one.

For each hit say whether it is a **factual claim about how this bundle was
graded** (must be corrected to the truth) or an **incidental mention** (should
simply be removed).

---

### L4 — Rubric justifications are real reasoning

Sample at least five failed rubric items from
`trajectories/<model>/run_N/report.json`. Note that justifications are present
**only on failed items** — an empty justification on a passed item is correct and
must not be reported.

Report justifications that are fluent but empty: text that restates the criterion
without citing anything the agent actually did, that cites no file, command,
output or turn, or that would read identically against a completely different
trajectory.

The script catches a judge that announced its own failure — `"Judge hung"`,
`"(SKIPPED)"`. It cannot catch a judge that produced confident, well-formed,
substanceless prose. That is what you are for.

---

### L5 — Declared difficulty matches observed difficulty

A task is assigned a difficulty when it is written, before anyone has seen a
model attempt it. The trajectories are the first real evidence. This check asks
whether that original guess survived contact with the results.

**The script already does the arithmetic.** `A9` compares `task.toml`'s declared
difficulty against the band the pooled score falls in:

| Band | Pooled score |
|---|---|
| `easy` | 50 – 87.5 |
| `medium` | 37.5 – 50 |
| `hard` | 25 – 37.5 |
| `expert` | 0 – 25 |

Do not recompute that. Read `A9`'s finding and cover the two things it cannot
reach: whether the **other two declarations** agree with `task.toml`, and whether
the **prose argument** for the difficulty survives the numbers.

**Step 1 — collect what the bundle declares.** Difficulty is stated in up to
three places, and they must agree with each other:

| Where | Form |
|---|---|
| `task.toml` | `[metadata]` → `difficulty = "hard"` |
| `README.md` | a `- **Difficulty:** \`hard\`` bullet, and usually a `## Difficulty explanation` section |
| `solution/TRUTH.md` | prose claims about how hard the task is, where present |

Vocabulary is `easy` · `medium` · `hard` · `expert`.

Two declarations disagreeing with each other is a finding on its own, regardless
of the scores.

**Step 2 — take the observed number from the script.** `A9` reports the pooled
score and the band it falls in. Use that figure rather than recomputing it, so
the two passes cannot disagree with each other. Worth quoting the per-arm means
alongside it — a wide split between `claude-opus-5` and `glm-5.3` is itself
informative, and the script does not comment on it.

**Step 3 — check the reading is trustworthy before using it.** Run the script
first. If it reported `B4` (runs zeroed by infrastructure), `B5` (degenerate
scores) or `B7` (truncated judge) on this bundle, **the mean does not measure
difficulty** — it measures a network outage or a broken judge. Say so and stop,
rather than concluding the task is harder than declared.

**Step 4 — check the prose argument against the number.**

`A9` has already decided whether the label matches the band, and blocks if it
does not. Do not re-derive that verdict and do not soften it — the bands are
fixed.

What is left for you is the writing around the label:

- a `## Difficulty explanation` that argues for a level the results contradict.
  Quote the sentence and the pooled score side by side. This is the most common
  finding, because the explanation was written from intent and never revisited
  after the runs came back.
- an explanation that argues for a level **other than the one `task.toml`
  declares** — the prose and the metadata disagreeing with each other, before
  the scores are even considered.
- `README.md` or `TRUTH.md` describing the task as routine, straightforward or
  similar when models scored near zero, or as near-impossible when they solved
  it comfortably.

**The fix direction is fixed.** The score is the evidence; the label follows it.
When `A9` blocks, the remedy is to restate the difficulty as the observed band in
**all three places** — `task.toml`, the `README.md` bullet, and any claim in
`solution/TRUTH.md` — and to rewrite the `## Difficulty explanation` so its
argument matches the new level. Do not argue the number down to protect the
label.

Your job is the part a find-and-replace cannot do: the explanation is prose that
reasons about *why* the task is hard. Relabelling `expert` to `medium` while
leaving a paragraph arguing that the task defeats frontier models produces a
bundle that contradicts itself in writing. Quote the sentences that no longer
hold and say what they need to become.

The one case where the number is not the evidence: if the script reported `B4`,
`B5` or `B7` on this bundle, the score reflects an outage or a broken judge.
Fix that first — relabelling to match a broken score would make the label
permanently wrong.

---

## Output format

Finish with a table, then a verdict.

```
| ID | File | Quote | Problem | Fix |
|----|------|-------|---------|-----|
```

Then one of:

- **BLOCK** — something ships that must not. Any `L1`, `L2` or `L3` finding you
  are confident about is a block.
- **REVIEW** — findings that need a human decision: an `L4` justification you
  suspect is filler, an `L5` difficulty that looks wrong, or an `L1` you could
  not separate from graded data.
- **PASS** — nothing found. State which checks you ran and what you had to read
  to clear them, so the pass is auditable.

If a file you needed was not provided, say which one and treat that check as
**not run**. Never mark a check passed on the basis of a file you did not see.
