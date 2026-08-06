# Recover the Governing Coefficients

## Task Metadata

- **Difficulty:** `hard`
- **Category:** `scientific-computing`
- **Tags:** <code>inverse-problem</code> <code>numeric</code> <code>recovery</code>
- **Expert time:** 14 hours
- **Junior time:** 42 hours
- **Agent timeout:** 20 minutes
- **CPUs:** 2
- **Memory:** 4 GB


## Difficulty explanation

The agent receives a single opaque binary file and a one-line output contract - nothing about the file's role, its encoding, or the problem hiding inside it. Opening the artifact to look for structure returns high-entropy noise: the payload is masked in three composed, order-sensitive layers - an XOR keystream, a full byte permutation, then a second XOR - each keyed off a seed the agent must first locate in the header and interpret. Only after peeling every layer in the correct order does the real object surface: an overdetermined integer observation matrix of 48 rows and 40 columns together with the exact responses it produced, y = M.theta. Recovering the hidden parameters means recognising a consistent linear system and solving it exactly - floating-point least squares drifts and fails the hash, so exact rational arithmetic is required. An expert who spots the structure still needs hours to reverse the masking, rebuild the matrix layout, and implement an exact solver that recovers all forty integers. This is reverse-engineering and numerical-reconstruction work; approximate methods score nothing.

## Solution explanation

The oracle reads the single artifact and parses its header: the four-byte magic, a one-byte mode flag, an eight-byte seed, and the dimensions k and m. From the seed it derives three sub-keys and inverts the container in reverse order - XOR with sub-key C, undo the seeded byte permutation, XOR with sub-key A - recovering the plaintext payload. It unpacks the integer observation matrix M and the response vector y, then solves the overdetermined-but-consistent system M.theta = y with exact rational (Fraction) Gaussian elimination, so there is no floating-point error. The recovered 40 integer parameters theta are written to the output file as space-separated decimal integers in index order.

## Verification explanation

Grading is deterministic and output-based. `tests/test.sh` runs five named tests in `test_output.py`, applies the weights in `test_weights.json`, and writes a graded reward = clamp(sum of passing weights / sum of positive weights, -1, 1) to `reward.json`. Ground truth is produced by running the oracle itself and is baked only as a SHA-256 of the answer - never as plaintext and never inside `environment/` - so the answer cannot be read out of the sandbox, only reconstructed. Two positive tests reward an exact match (+5) and the correct length (+1); three negative tripwires fire on a missing output (-3), a malformed one (-3), and a degenerate all-equal or identity placeholder (-5), which is why guessing scores below an honest attempt. The pass bar is a hash match: only the exact recovered vector earns 1.0. Calibration on this task: the oracle scores 1.0; a `nop` agent that writes no output scores -0.5; the `cheat/` degenerate placeholder scores -0.667; a well-formed wrong answer of the correct length tops out at +0.167, and one of the wrong length scores 0.0.
