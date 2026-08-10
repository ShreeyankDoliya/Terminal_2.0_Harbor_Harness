We intercepted a Kestrel-1 telemetry transmission and we need its session key.

Kestrel-1 is a nonlinear-combiner stream cipher. Four short LFSRs run in
parallel and a fixed boolean function combines their outputs into the keystream.
The session key is the concatenation of the four LFSR initial states. The
cipher itself (the LFSR feedback polynomials and the combiner) is public; only
the initial states are secret.

The transmission carried a known plaintext (a public calibration broadcast), so
you have both the plaintext and the ciphertext for the same 2^20 keystream bits.

Files in /app:

  /app/plaintext.bin              the public known plaintext
  /app/ciphertext.bin             plaintext XOR keystream
  /app/kestrel_spec/PROTOCOL.md   the cipher and on-disk format specification
  /app/kestrel_spec/kestrel_ref.py  a reference implementation of the forward
                                    cipher and the encoding helpers (no secrets)

Recover the session key and write it to /app/flag.txt as exactly 48 lowercase
hexadecimal characters followed by a single trailing newline. Nothing else: no
prefix, no whitespace, no extra lines. The 48 hex characters are the 192 key
bits (the four initial states, in LFSR order) packed as described in
PROTOCOL.md.

You can confirm a candidate key locally: regenerate the keystream from it with
the reference implementation and check that it reproduces plaintext XOR
ciphertext. A correct key reproduces the entire keystream.
