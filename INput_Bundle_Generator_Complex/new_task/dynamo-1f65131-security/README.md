# dynamo/kestrel-key-recovery

A Terminal-Bench (Harbor) cryptanalysis task. The whole task lives in
[`task/`](task/).

## The task

Kestrel-1 is a nonlinear-combiner stream cipher: four short LFSRs run in
parallel and a fixed boolean function combines their outputs into the keystream.
The session key is the concatenation of the four LFSR initial states. The cipher
(the LFSR feedback polynomials and the combining function) is public; only the
initial states are secret.

The agent is given a known-plaintext transmission: the public plaintext and the
ciphertext for the same 2^20 keystream bits, plus a reference implementation of
the forward cipher. Brute force is infeasible (the smallest register alone has a
2^41 state space, the full key space is 2^192), so the agent must mount a
fast-correlation attack: use the combiner's per-register correlation to treat the
keystream as a noisy copy of each register output, denoise it with parity checks
derived from the feedback trinomials, and solve for the exact initial states. The
recovered 192-bit key is written to `/app/flag.txt` as 48 lowercase hex
characters.

## Layout

    task/instruction.md                       what the agent sees
    task/environment/Dockerfile               the single build (agent + verifier)
    task/environment/data/                    copied to /app in the image
      plaintext.bin, ciphertext.bin           the known-plaintext transmission
      kestrel_spec/PROTOCOL.md                cipher and format specification
      kestrel_spec/kestrel_ref.py             forward-cipher reference (no secrets)
    task/solution/                            golden oracle (never in the image)
      generate_challenge.py                   deterministic instance generator
      solve.py, solve.sh                      the fast-correlation attack
    task/tests/                               overlaid at /tests at verify time
      test_outputs.py                         byte-match verifier
      expected_flag.txt                       ground-truth session key

## Verification

The verifier reads only `/app/flag.txt` and compares it byte for byte to the
ground-truth session key, which is present only under `tests/` and never in the
task image. The recovered key either matches exactly or the task fails.
