# Upstream Generator Issues (their side)

Defects found in `Input Bundle Generator Old` output that belong to the upstream
generator team, recorded here so they are not lost. This file is NOT a QC gate.

RULE: nothing may be added to, removed from, or reworded in this file without the
tasker's explicit permission.

## 1. Category emitted as "software-engineering"

`task.toml [metadata] category` is emitted as the hyphenated lowercase CLI name
(e.g. `"software-engineering"`) instead of one of the 16 exact canonical strings
(e.g. `"Software Engineering"`). Every generated bundle fails category validation.
Our QC coverage: structure_qc T9.

## 2. Answer keys sample_NNN.json shipped in environment/data/

The labelled tier ships `sample_NNN.json` answer keys inside the agent-visible
`environment/data/` directory. Answers must never be present in data. The
generator's own docs record this as a deliberate divergence ("D1"), which is
rejected under our rules. Our QC coverage: 02 gate DS-4 (strict, no carve-out).

## 3. test_weights.json contains weight 2

Two tests carry weight `2` (`test_record_count_matches_and_file_order`,
`test_decoder_and_encoder_do_not_import_network_modules`). The only allowed
weights are {1, 3, 5, -1, -3, -5}. Our QC coverage: tests_qc W2.

## 4. Rubric has zero negative criteria

The rubric template ships R1-R10 with `is_positive: true` on every criterion.
At least one negative criterion is required. (The generator's own docs reference
anti-cheat criteria R13/R14/R15 that do not exist in the shipped template.)
Our QC coverage: rubric_qc N2.

## 5. Rubric phrasing violations

- R1 "does not attempt" - negative grammar (banned token "not").
- R3 "does not fabricate" - negative grammar.
- R4 "does not monkey-patch" - negative grammar.
- R10 starts "The model" - must start "The agent" (evaluation_target
  state_change) or "The response" per the prefix rule.

Our QC coverage: rubric_qc E9 (prefix rule) and E10 (negative tokens).

## 6. Same-task-re-skinned batches

The generator has one real task (recover a binary codec format). The 16
"categories" change only cosmetics: magic bytes, file extension, narrative nouns
in the prose, keywords, and random seeds. The format logic, all tests, weights,
rubric, and declared difficulty are byte-identical after substitution. A batch of
N generated bundles is N copies of one task, not N independent tasks; an agent
that solves one has solved all of them, and the training signal of N bundles is
roughly the signal of one. Our QC coverage: F0a/AL-F0a (content identical to
sibling bundles = template residue).

## 7. CRITICAL: trap recipe uses weights 7-16

GENERATOR_TRAP_RECIPE.md instructs authors to give trap tests weights of 7 to 16
(vs 1-3 for easy tests) so that a shortcut solver's score divides by a large
total. The only allowed weights are {1, 3, 5, -1, -3, -5}; every bundle built by
that recipe violates the locked weight scale. If the recipe is ever revived, its
difficulty must come from test count and coverage, never from oversized weights.
Our QC coverage: tests_qc W2 fails any weight outside the allowed set.

## 8. The four negative tests are not globally applicable

The generator copies the same four negative tests (hardcoded sample answers -5,
filename keying -5, consults /app/data at runtime -5, nondeterministic output -3)
into every bundle. They are not global rules; they are code welded to the codec
task's shape (they call sample_corpus(), regenerate eval files from seeds, run
/app/decode.py on specific inputs). Copied into a genuinely different task they
crash (no sample_NNN files) or punish honest agents (most tasks legitimately read
/app/data at runtime; many tasks have no labelled answer pairs or no deterministic
output artifact). Negative tests must be written per task, targeting that task's
own cheat surface. Our QC coverage: TS-16 (negatives fire on the cheat and only
the cheat), TS-24/N2 (at least one negative per task), AL-26/AL-27 (reviewer
considers filename-keying and nondeterminism where they apply).
