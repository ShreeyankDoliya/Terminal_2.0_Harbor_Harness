Osprey is a key-provisioning daemon. It does not store a device's long-lived
256-bit master key as plain bytes: before the key is written to NVRAM it is
expanded through a small redundancy stage so that ordinary bit rot can be
tolerated on read-back. You have obtained a cold-boot memory capture of a
powered-down Osprey device, taken while the NVRAM cells were still decaying, so
every stored redundancy bit is recovered only as a noisy analog level rather
than a clean zero or one.

You are given:

- `/app/spec.md` — the recovered specification: the exact forward redundancy
  stage (how the 256 key bits are expanded into the stored bits) and how the
  stored bits map to analog levels on read-back.
- `/app/params.json` — the machine-readable parameters of the redundancy stage.
- `/app/capture.json` — the analog levels read from NVRAM, in storage order, one
  float per stored redundancy bit.

Reconstruct the exact 256-bit master key and write it to `/app/flag.txt` as
exactly 64 lowercase hexadecimal characters — the 256-bit key, most-significant
bit first within each byte — followed by a single newline, and nothing else.

The read-back is noisy: the stored bits are entangled by the redundancy stage,
so thresholding each analog sample to its nearest bit and inverting the stage
does not recover the key. The samples must be reconciled against the redundancy
structure as a whole. There is no tolerance and no partial credit — the key you
write either matches the device master key exactly or it does not.
