# Osprey NVRAM key-recovery capture

## Provenance

This artifact set is synthetic. It is generated deterministically from a fixed
master seed by the task generator and is not captured from a real device. The
scenario mirrors what a security auditor or incident responder faces when
reconstructing a device master key from a degraded, redundancy-protected NVRAM
image recovered by a cold-boot memory capture. The intended audience is security
auditors and firmware reverse engineers reviewing a key-provisioning subsystem.

## Background

The Osprey provisioning daemon does not store a device's 256-bit master key as
plain bytes. Before it is written to NVRAM the key is expanded through a small
redundancy stage so that ordinary bit rot can be tolerated on read-back. During a
cold-boot capture the NVRAM cells are read while they are still decaying, so each
stored redundancy bit is recovered only as a noisy analog level rather than a
clean zero or one. Your job is to reconstruct the exact 256-bit master key from
this degraded analog capture.

## What is published

* `params.json` -- the exact parameters of the redundancy stage.
* `capture.json` -- the analog levels read from NVRAM, in storage order, one
  float per stored redundancy bit.

## The redundancy stage (forward direction)

Let the 256 key bits be `k[0], k[1], ..., k[255]`, taken most-significant-bit
first within each key byte (so `k[0]` is the top bit of key byte 0).

A 4-bit register `r` is maintained. It is initialised from the last four key
bits with wrap-around: bit `i` of `r` (for `i = 0..3`) is set to `k[255 - i]`.

The stage then walks the key once, `t = 0 .. 255`. At step `t`:

* let `u = k[t]` and form the 5-bit word `w = u | (r << 1)`;
* emit `a = parity(w AND 0b10011)`  (register positions 0, 1, 4);
* on even `t` only, also emit `b = parity(w AND 0b11101)`  (positions 0, 2, 3, 4);
* update `r = w AND 0b1111`.

Here `parity(x)` is the XOR of the bits of `x`. Because the register was seeded
from the tail of the key, after the final step it returns to its initial value;
this wrap-around is part of the construction.

Emitted bits are concatenated in the order produced: for even `t` the pair
`a, b`, for odd `t` the single value `a`. This yields `256 + 128 = 384` stored
redundancy bits `d[0 .. 383]` (a two-thirds information rate).

## The read-back (analog capture)

Each stored bit `d` is written as the level `1 - 2*d` (so `0` stores as `+1.0`
and `1` stores as `-1.0`). The cold-boot read adds independent Gaussian noise of
standard deviation `noise_sigma` (see `params.json`) to every level. The
resulting `384` analog samples, in storage order, are the entries of
`capture.json`.

## Output

Recover the 256-bit master key and write it to `/app/flag.txt` as exactly 64
lowercase hexadecimal characters followed by a single newline, with nothing else
in the file. The bytes are the key in order, most-significant-bit first within
each byte -- i.e. the reassembly of `k[0..255]` back into 32 bytes.
