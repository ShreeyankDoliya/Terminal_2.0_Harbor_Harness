# Category Taxonomy

The generator supports 16 human-facing task categories (as requested by the
user) and maps each one to a Harbor / frontier-bench canonical `category`
value from the 7-domain taxonomy documented in
[frontier-bench/docs/TAXONOMY.md](https://github.com/harbor-framework/frontier-bench/blob/main/docs/TAXONOMY.md).

## Table: user categories → canonical `[metadata].category` + subcategory

| # | User category (--category)       | canonical    | subcategory       | family                 | notes |
|---|----------------------------------|--------------|-------------------|------------------------|-------|
| 1 | software-engineering             | Software     | Systems           | format-recovery        | closest match to the reference bundle |
| 2 | system-admin                     | Software     | Systems           | format-recovery        | ops-style narrative |
| 3 | data-science                     | ML           | Evaluation        | format-recovery        | tabular flavor |
| 4 | security                         | Security     | Reverse engineering | format-recovery      | packet/blob narrative |
| 5 | scientific-computing             | Science      | Physics           | format-recovery        | numeric samples |
| 6 | file-operations                  | Software     | Systems           | format-recovery        | archive/index narrative |
| 7 | debugging                        | Software     | Systems           | format-recovery        | crash-dump narrative |
| 8 | data-processing                  | Software     | Data engineering  | format-recovery        | ETL container flavor |
| 9 | model-training                   | ML           | Training          | format-recovery        | checkpoint blob flavor |
| 10 | mathematics                     | Science      | Math              | format-recovery        | symbolic ordering |
| 11 | machine-learning                | ML           | Inference         | format-recovery        | tensor packet flavor |
| 12 | games                           | Software     | Algorithms        | format-recovery        | save-file / replay flavor |
| 13 | video-processing                | Media        | Design            | format-recovery        | frame-packet flavor |
| 14 | data-querying                   | Software     | Databases         | format-recovery        | index / catalog flavor |
| 15 | optimization                    | Software     | Algorithms        | format-recovery        | schedule blob flavor |
| 16 | personal-assistant              | Operations   | Marketing         | format-recovery        | reminder store flavor |

## Notes

* The 7 canonical top-level domains that frontier-bench CI accepts are:
  `Science`, `Software`, `ML`, `Operations`, `Security`, `Hardware`, `Media`.
  `validate_bundle.py` §3 accepts any of those seven.
* Subcategory is an open-list in frontier-bench's CI, but this file pins the
  subcategory that best fits each user-facing category so the taxonomy stays
  browsable.
* The `family` column names the recipe module the generator invokes to
  produce the actual bundle. v2.0 ships one family (`format-recovery`) with
  16 flavors; each flavor customizes:
    * the invented format's `MAGIC` bytes (from a per-category pool),
    * the narrative framing of `instruction.md`,
    * the `[metadata].tags` list,
    * the `[task].description` and `[task].keywords`,
    * the corpus scale (labelled + challenge sample counts).
* Randomness is deterministic: given the same `--seed`, the generator
  produces byte-identical output.  Without `--seed`, it draws from
  `secrets.randbits(64)` and prints the chosen seed so an operator can
  reproduce the run.

## How to add a new category

1. Add a new row to the table above.
2. In `generate_bundle.py` add an entry to `_CATEGORIES` with:
   * `canonical` — one of the 7 frontier-bench domains,
   * `subcategory` — a short human string,
   * `magic_pool` — 4-8 candidate `MAGIC` byte-string pools (5 ASCII bytes each),
   * `descriptions` — 3+ one-sentence description templates using `{tag}` and `{ext}` placeholders,
   * `keyword_pool` — 8+ keyword tokens that get sampled per generation,
   * `tag_prefixes` — 3+ ASCII short prefixes used to synthesize the `--format-tag`.
3. Add the category name to the `--category choices` set.
4. Re-run the end-to-end verification (`generate_bundle.py --random --seed N` for N in a small set) and confirm each produces a bundle that passes `validate_bundle.py` and (`test.sh` → `reward == 1.0` when the reference `solve.py` is installed).
