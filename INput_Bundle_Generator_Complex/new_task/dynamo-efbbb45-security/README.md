# dynamo/osprey-key-recovery

Recover a 256-bit master key from a noisy cold-boot NVRAM capture in which the
key is stored through a bespoke redundancy stage, by exactly decoding the analog
read-back against the redundancy structure.

Osprey stores each device's long-lived master key in NVRAM behind a small
in-house redundancy stage so ordinary bit rot can be tolerated on read-back. A
cold-boot capture, taken while the cells are still decaying, returns every stored
redundancy bit only as a noisy analog level. The forward stage walks the 256 key
bits through a 4-bit shift register seeded from the tail of the key (wrap-around)
and emits parity combinations — both parities on even steps, one on odd steps —
producing 384 stored bits at a two-thirds rate; each stored bit is read back as
the level `1 - 2*bit` plus Gaussian noise.

Recovery requires an exact tail-biting soft-decision maximum-likelihood decode:
the register start state is unknown but must equal the end state, so the decoder
enumerates all sixteen start states and reconciles the whole analog capture
against the redundancy structure. Two natural shortcuts — assuming a zero start
state, or slicing the analog samples to hard bits — silently return a wrong key
on the shipped instance, and there is no partial credit.

- `task/instruction.md` — the task as presented to the agent.
- `task/environment/` — image and the public capture under `data/`
  (`spec.md`, `params.json`, `capture.json`).
- `task/solution/` — deterministic generator and the pure-Python reference solver.
- `task/tests/` — verifier (64 lowercase hex, byte-exact) and ground-truth key.

Verification is a byte-exact match of `/app/flag.txt` (64 lowercase hex + one
newline) against the ground-truth key, which lives only under `tests/` and is
overlaid by Harbor at verify time.
