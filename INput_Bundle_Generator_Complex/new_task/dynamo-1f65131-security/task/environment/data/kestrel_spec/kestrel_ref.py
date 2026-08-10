"""Kestrel-1 keystream generator: reference implementation.

Kestrel-1 is a nonlinear-combiner stream cipher. Four Fibonacci LFSRs run in
parallel; at each clock their output bits are combined by a fixed boolean
function f to produce one keystream bit. The session key is the concatenation
of the four LFSR initial states. This module implements the forward direction
only (key -> keystream) and the wire helpers. It contains no secrets.

Everything here is public and fixed for the cipher. Only the initial states
(the session key) are secret in any given transmission.
"""

import numpy as np

# Each LFSR is defined by a primitive feedback trinomial x^L + x^k + 1,
# given as the pair (L, k). The four lengths are pairwise coprime.
LFSRS = [(41, 3), (47, 5), (49, 9), (55, 24)]

# Total key length in bits: 41 + 47 + 49 + 55 = 192 bits = 24 bytes.
KEY_BITS = sum(L for L, _ in LFSRS)

# Number of keystream bits produced per transmission.
STREAM_BITS = 1 << 20

# Combiner truth table for f(x1, x2, x3, x4). The index is formed as
# idx = x1 | (x2 << 1) | (x3 << 2) | (x4 << 3), and f = COMBINER[idx].
# x1..x4 are the current output bits of LFSR 0..3 respectively.
COMBINER = [1, 1, 1, 1, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 1]


def lfsr_stream(state_bits, L, k, n):
    """Return the first n output bits of the LFSR x^L + x^k + 1.

    state_bits is a length-L sequence a_0..a_{L-1} (the initial state).
    The recurrence is a_i = a_{i-L} XOR a_{i-L+k} for i >= L. The output at
    clock i is a_i. Returned as a uint8 numpy array of length n.
    """
    a = np.zeros(n, dtype=np.uint8)
    a[:L] = np.asarray(state_bits, dtype=np.uint8)
    block = L - k
    i = L
    while i < n:
        b = min(block, n - i)
        a[i:i + b] = a[i - L:i - L + b] ^ a[i - L + k:i - L + k + b]
        i += b
    return a


def keystream(states, n=STREAM_BITS):
    """Generate n keystream bits from the four initial states.

    states is a list of four sequences, states[j] having length LFSRS[j][0].
    Returns a uint8 numpy array of n keystream bits.
    """
    streams = [lfsr_stream(states[j], LFSRS[j][0], LFSRS[j][1], n)
               for j in range(4)]
    idx = (streams[0].astype(np.int64)
           | (streams[1].astype(np.int64) << 1)
           | (streams[2].astype(np.int64) << 2)
           | (streams[3].astype(np.int64) << 3))
    return np.asarray(COMBINER, dtype=np.uint8)[idx]


def pack_bits(bits):
    """Pack a bit sequence into bytes, LSB first within each byte.

    Bit i of the sequence becomes bit (i mod 8) of byte (i // 8). The length
    must be a multiple of 8. Returns a bytes object.
    """
    bits = np.asarray(bits, dtype=np.uint8)
    if len(bits) % 8 != 0:
        raise ValueError("bit length must be a multiple of 8")
    return np.packbits(bits, bitorder="little").tobytes()


def unpack_bits(data, n):
    """Inverse of pack_bits: unpack n bits from data, LSB first within each byte."""
    arr = np.frombuffer(data, dtype=np.uint8)
    bits = np.unpackbits(arr, bitorder="little")
    return bits[:n].astype(np.uint8)


def encode_key(states):
    """Encode the four initial states as the 48-character lowercase-hex session key.

    The 192 key bits are laid out as LFSR 0 (41 bits a_0..a_40), then LFSR 1
    (47 bits), then LFSR 2 (49 bits), then LFSR 3 (55 bits). Those 192 bits are
    packed LSB first into 24 bytes and hex-encoded.
    """
    bits = np.concatenate([np.asarray(states[j], dtype=np.uint8)
                           for j in range(4)])
    if len(bits) != KEY_BITS:
        raise ValueError("expected %d key bits" % KEY_BITS)
    return pack_bits(bits).hex()


def decode_key(hexstr):
    """Inverse of encode_key: return the four initial-state bit arrays."""
    data = bytes.fromhex(hexstr.strip())
    bits = unpack_bits(data, KEY_BITS)
    states = []
    off = 0
    for L, _ in LFSRS:
        states.append(bits[off:off + L].copy())
        off += L
    return states
