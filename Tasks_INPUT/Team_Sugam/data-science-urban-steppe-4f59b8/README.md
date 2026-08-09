# Data Science Urban Steppe 4f59b8

## Task Metadata

- **Difficulty:** `hard`
- **Category:** `ML` (user-facing: `data-science`)
- **Subcategory:** `Evaluation`
- **Tags:** ["data-science", "evaluation", "deduplication", "python", "stdlib"]
- **Expert time:** 8 hours
- **Junior time:** 16 hours
- **Agent timeout:** 4 hours (14400 s)
- **CPUs:** 2, **Memory:** 2 GB
- **Generator seed:** `000000011f4f59b8`
- **Format:** PARQM split audit manifest, ASCII text, extension `.cdx`
- **Family:** constraint reconciliation, not container parsing
- **Primary failure modes:** rule inference, transitive reasoning, canonical selection

## Difficulty explanation

Three rules are withheld and the labelled tier is built so that none of them is observable. What makes two records near duplicates is never stated, and every labelled manifest contains only exact duplicates, so an audit that compares normalised text alone reproduces all six answer keys. How matches combine is never stated either, and no labelled manifest contains a chain, so an audit that reports directly matching pairs rather than transitive groups is also fully confirmed by the evidence. Which member of a group is its representative is never stated, and every labelled manifest uses zero padded identifiers where the plausible choices coincide, while the field and eval tiers use identifiers where text order and numeric order disagree.

## Solution explanation

Normalise by case folding, dropping punctuation and collapsing whitespace, then decide matching. Two records match when their normalised texts are equal or when they share at least three word bigrams, which is the threshold the field manifests pin down because it is the only one that groups the mutated variants without also merging unrelated records. Combine matches with a union find so a chain of near duplicates forms one group, then keep only the groups whose members span more than one split. The representative is the smallest identifier as text, which matters exactly on the manifests whose identifiers are not zero padded.

## Verification explanation

The verifier regenerates a ten manifest eval tier from a seed that never leaves the verifier image and compares full JSON documents exactly. Fifteen positive assertions carry weights 1, 3 and 5, and two of them select their manifests differentially: one runs only where treating exact matches alone changes the answer, the other only where reporting pairs instead of transitive groups does. The rest cover exact duplicate audits, the representative choice, groups confined to one split, large manifests, each of the five rejection paths and the precedence ordering. Four negative assertions at -5, -5, -5 and -3 fire only when the matching cheat is present. Reward is the weighted pass sum over the positive total, which is 41.

## Measured scores

oracle: 1.000
nop: 0.000

Positive weight total is 41.

| baseline | reward | why |
|----------|--------|-----|
| oracle `solution/solve.py` | 1.000 | every positive assertion passes, no negative assertion fires |
| nop, no `/app/decode.py` | 0.000 | every assertion fails |
| exact matches only | 0.463 | passes all six labelled answer keys, finds no near duplicate |
| wrong representative choice | 0.463 | correct grouping, wrong canonical member |
| labelled tier hardcoder | 0.024 | replays answer keys by content hash, fires the -5 hardcoding assertion |
| filename sniffing program | -0.098 | fires the -5 filename and -5 hardcoding assertions |
| program that reads `/app/data` | 0.878 | fully correct output, fires only the -5 supplied data assertion |
| nondeterministic program | -0.073 | fires the -3 assertion and fails the eval tier |

## Additional Notes

- Two design corrections were made during authoring, both found by measurement
  rather than by inspection, and both are worth knowing before this bundle is
  reviewed.
- First, the near duplicate rule originally used three character windows. With
  a small vocabulary that matched almost any two records, so every manifest
  collapsed into a single group and the labelled tier revealed the rules it was
  supposed to hide. Word bigrams with a threshold of three fixed it: the
  labelled tier now separates neither hidden rule and the eval tier separates
  both on seven of ten manifests.
- Second, I had intended the normalisation order to be a fourth hidden rule. A
  variant that reorders those steps scores 1.000, meaning the order genuinely
  does not matter for this data, so the draft states plainly that it is not
  significant rather than pretending it is a trap.
- Corpus regeneration: `python3 tests/test_output.py environment`. The eval
  tier is built at grade time from `EVAL_SEED` inside the verifier.
- Field manifests 6 through 10 are the malformed set: bad header token,
  unsupported version, duplicate identifier, unknown split name, empty record.
- The two `harbor run` invocations in section 10 of `FORMAT_SPEC.md` have not
  been executed here. Use `Generated_Tasks/verify_all.sh`.
