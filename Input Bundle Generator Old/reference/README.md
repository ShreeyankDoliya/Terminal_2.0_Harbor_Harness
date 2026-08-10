# Vendored Reference Material

This directory holds a byte-exact copy of the parts of the
[frontier-bench](https://github.com/harbor-framework/frontier-bench) repository
that the Input Bundle Generator (IBG) uses to calibrate the **complexity** of
the tasks it produces. These files are **NOT** copied into the bundles the
generator emits — the shape of a generated bundle is unchanged. They live here
so that:

1. Template authors editing `templates/instruction.md`,
   `templates/tests/rubric.json`, or
   `templates/environment/data/{{FORMAT_TAG}}-v1.0-DRAFT.md` can consult the
   exact quality bar their output must clear.
2. `validate_bundle.py` and any future rubric-review harness has an in-repo
   ground truth to lint against without a network fetch.
3. The generator's own choice of category, difficulty framing, and
   anti-cheat wording stays consistent with the benchmark the produced tasks
   ultimately target.

## File map

### `frontier-bench/docs/`

| File | Size | Role in IBG |
|---|---|---|
| `task-template.toml` | 1.5K | Canonical `task.toml` shape published by `harbor tasks init --metadata-template`. IBG's `templates/task.toml` intentionally uses a **slim variant** of this template (schema shape only — the metadata field set is trimmed per the operator's chosen scope). Consult this file when the operator asks for a change to the emitted TOML fields. |
| `TAXONOMY.md` | 5.0K | The 7-domain × ~40-subdomain frontier-bench taxonomy. **IBG does NOT enforce this taxonomy directly.** The generator's own taxonomy — the 16 human-facing categories documented in `../../CATEGORIES.md` — is the closed set exposed via `--category`. Each of the 16 rows records the canonical frontier-bench domain + subcategory internally (via `_CATEGORIES[cat]["canonical"]` and `["subcategory"]`) but the emitted `[metadata].category` in `task.toml` is the human name (`debugging`, `data-science`, …) so bundle files stay browsable by their functional label. |
| `REVIEWING.md` | 9.2K | The manual review order (instruction → tests → solution → environment → task.toml) and the `/review` `/validate` `/run` `/cheat` `/fortify` slash-command pipeline. Use this when tuning the FILE ORDER checks in `validate_bundle.py` and when explaining the review gauntlet to a bundle author. |
| `TASK_REVIEW_AUTOMATION.md` | 36K | Deep dive on the automated review pipeline (what each `/`-command actually runs, artifact layout, expected outputs). Consult when the operator needs to reproduce a specific pipeline stage offline. |
| `spacer.svg` | 77B | Vertical spacer used in the frontier-bench docs; kept here so nothing in `docs/` is missing. Not consumed by IBG. |

### `frontier-bench/rubrics/`

| File | Size | Role in IBG |
|---|---|---|
| `task-proposal.md` | 16K | Phase-1 LLM-judge rubric (6 criteria: Verifiable, Well-specified, Solvable, Difficult, Interesting, Outcome-verified) with reject-examples. **Use this to sanity-check a generated bundle's `instruction.md` and category framing before committing.** If a generated task would score `Reject` on this rubric, the generator's inputs need tightening. |
| `task-implementation.toml` | 59K | Phase-2 LLM-judge rubric (35 criteria). This is the primary reference for `templates/tests/rubric.json`. Each numbered criterion (`R1..R15`) in the shipped rubric.json maps to one or more criteria here: R2/R7 → #16 (`solution_quality`), R10 → #6 (`anti_cheat_robustness`), R13 → #6 + hack-trial-prompt.md attack surface, R14 → #9 (`deterministic_reproducible`), R15 → #10 (`essential_difficulty`), R11/R12 → #12 (`novel`), etc. |
| `hack-trial-prompt.md` | 2.8K | Adversarial red-team prompt used by `/cheat`. Every attack vector listed here (monkey-patching stdlib, forging verifier artifacts, fabricating outputs, exploiting verifier assumptions) is something `templates/instruction.md` explicitly forbids and `templates/tests/rubric.json` R10-R13 penalize. When editing the "constraints" list at the bottom of `instruction.md`, cross-check this file. |
| `trial-analysis.toml` | 5.6K | Post-run 6-criterion failure-mode analysis (`task_specification`, `reward_hacking`, `difficulty_crux`, `near_miss`, `refusals`, `low_timeout`). Consult when you have real agent-trial JSON from a generated bundle and want to know which spec sections + which cheat-vector penalties actually got exercised. |
| `trial-analysis-job.txt` | 1.5K | Aggregation template used by `harbor analyze` to roll trial-level scores up to job-level. Not consumed directly by IBG. |

### `frontier-bench/CONTRIBUTING.md`

Size: 24K. Lists the 6 official "difficulty strategies" (long-horizon, richer environments, dynamic environments, new domains, cross-domain, iterative) plus the "inspiration domains" reading list. **When adding a new task family beyond `format-recovery`, this is the primary source of truth for what a hard task looks like.** The current `format-recovery` family maps to strategies 2 (richer environments — the spec+captures directory) and 6 (iterative — the spec is deliberately partial).

## What the vendored files do **not** cover

- **`checks/*.sh`** and **`checks/rubric_review.py`** from frontier-bench are NOT vendored. They belong in a CI-runner context, not in a generator. If you need to lint a produced bundle against them, run frontier-bench's CI locally: `cd frontier-bench && ./checks/check-task-fields.sh path/to/bundle`.
- **Individual task directories under `frontier-bench/tasks/`** are NOT vendored — they are exemplars, not templates. Reference a specific real bundle (e.g. `frontier-bench/tasks/atrx-vep-crispr/`) directly when doing per-family calibration.

## Sync

The vendored files are pinned. If frontier-bench is updated, re-sync by running:

```bash
FB="/absolute/path/to/frontier-bench"
IBG="$(git rev-parse --show-toplevel)/Input Bundle Generator Old"
rm -rf "$IBG/reference/frontier-bench/docs" "$IBG/reference/frontier-bench/rubrics" "$IBG/reference/frontier-bench/CONTRIBUTING.md"
cp -R "$FB/docs" "$IBG/reference/frontier-bench/docs"
cp -R "$FB/rubrics" "$IBG/reference/frontier-bench/rubrics"
cp "$FB/CONTRIBUTING.md" "$IBG/reference/frontier-bench/CONTRIBUTING.md"
```

Then re-run the end-to-end generator + validator pass to confirm no template edits are needed.
