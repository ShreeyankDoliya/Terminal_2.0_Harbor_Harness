# Kestrel-1 keystream cipher

Kestrel-1 is a nonlinear-combiner stream cipher used on a telemetry link. This
note specifies the cipher and the on-disk formats. The reference implementation
of the forward direction is in `kestrel_ref.py` (it has no secrets).

## Keystream generation

Four Fibonacci LFSRs run in parallel. LFSR `j` has a primitive feedback
trinomial `x^L + x^k + 1`, given by the pair `(L, k)`:

    LFSR 0: (41, 3)
    LFSR 1: (47, 5)
    LFSR 2: (49, 9)
    LFSR 3: (55, 24)

The four lengths are pairwise coprime. LFSR `j` has an initial state of `L`
bits, `a_0 .. a_{L-1}`, and clocks by the recurrence

    a_i = a_{i-L} XOR a_{i-L+k}   for i >= L.

Its output at clock `i` is `a_i`.

At each clock `i`, the four current output bits `x1, x2, x3, x4` (from LFSR 0..3)
are combined by a fixed boolean function `f` to give one keystream bit:

    z_i = f(x1, x2, x3, x4).

`f` is given by a 16-entry truth table. The lookup index is

    idx = x1 | (x2 << 1) | (x3 << 2) | (x4 << 3),

and `f = COMBINER[idx]` with

    COMBINER = [1,1,1,1,1,0,0,0,1,0,0,0,1,0,0,1].

A transmission uses the first `2^20` keystream bits.

## Session key

The session key is the concatenation of the four LFSR initial states, in LFSR
order: LFSR 0 (41 bits), LFSR 1 (47 bits), LFSR 2 (49 bits), LFSR 3 (55 bits),
for 192 bits total. Those 192 bits are packed into 24 bytes, least significant
bit first within each byte (bit `p` of the sequence goes to bit `p mod 8` of
byte `p div 8`), and hex-encoded to 48 lowercase hex characters.

`kestrel_ref.encode_key` / `decode_key` implement this exactly.

## On-disk files

    plaintext.bin    the public known plaintext (131072 bytes)
    ciphertext.bin   plaintext XOR keystream (131072 bytes)

The ciphertext is the byte-wise XOR of the plaintext with the packed keystream.
The keystream is packed into bytes with the same LSB-first convention as
`pack_bits`. So the packed keystream equals `plaintext XOR ciphertext`, and the
keystream bits are recovered with `unpack_bits`.

All of the above (the LFSR polynomials, the combiner, the formats) are public
and fixed. Only the four initial states, that is, the session key, differ from
one transmission to the next.
