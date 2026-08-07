# {{BUNDLE_TITLE}}

## Task Metadata

- **Difficulty:** `hard`
- **Category:** `{{CATEGORY_CANONICAL}}` (user-facing: `{{CATEGORY_HUMAN}}`)
- **Subcategory:** `{{SUBCATEGORY}}`
- **Tags:** {{TASK_KEYWORDS}}
- **Expert time:** 4 hours
- **Junior time:** 12 hours
- **Agent timeout:** 2 hours
- **CPUs:** 2
- **Memory:** 2 GB
- **Generator seed:** `{{SEED_HEX}}`

## Difficulty explanation

TODO: Explain why {{FORMAT_TAG}} requires careful reverse engineering and generalisation beyond the labelled samples.

## Solution explanation

TODO: Explain the intended decoder design. The starter template implements TINYFMT with stdlib Python and CRC checking.

## Verification explanation

TODO: Explain the positive tests, negative cheat tests, and separate verifier corpus for this bundle.

## Measured scores

oracle: 1.000
nop: 0.000

## Additional Notes

The scaffolded bundle is intentionally minimal and works out of the box for TINYFMT. After replacing TINYFMT with a real format, regenerate `environment/data/` with `python3 tests/test_output.py environment`, re-run oracle and nop, and update this README.
