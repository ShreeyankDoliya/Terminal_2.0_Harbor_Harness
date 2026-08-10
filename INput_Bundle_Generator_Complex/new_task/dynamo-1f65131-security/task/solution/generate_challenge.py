"""Authoring-only generator for the Kestrel-1 challenge instance.

Deterministic given SEED. Picks the four secret LFSR initial states, produces
the keystream, and writes the public known plaintext and the ciphertext to the
data directory, plus the ground-truth session key to the tests directory.

This script is never copied into the task image and is never run by the
verifier. Run it once at authoring time:

    python3 generate_challenge.py <datadir> <testsdir>
"""

import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__),
                                "..", "environment", "data", "kestrel_spec"))
import kestrel_ref as K  # noqa: E402

SEED = 0x4B455354524C31  # "KESTRL1"

# Public known-plaintext: a fixed operator banner repeated to fill the stream.
BANNER = (
    b"KESTREL-1 TELEMETRY LINK / STATION GRID / FRAME SYNC 0xA5 / "
    b"PUBLIC CALIBRATION BROADCAST / DO NOT ENCRYPT SENSITIVE PAYLOAD / "
)


def build_plaintext(nbytes):
    reps = (nbytes // len(BANNER)) + 1
    return (BANNER * reps)[:nbytes]


def main():
    datadir = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.path.dirname(__file__), "..", "environment", "data")
    testsdir = sys.argv[2] if len(sys.argv) > 2 else os.path.join(
        os.path.dirname(__file__), "..", "tests")

    rng = np.random.default_rng(SEED)
    states = []
    for L, _ in K.LFSRS:
        st = rng.integers(0, 2, size=L, dtype=np.uint8)
        if not st.any():
            st[0] = 1
        states.append(st)

    ks_bits = K.keystream(states, K.STREAM_BITS)
    ks_bytes = K.pack_bits(ks_bits)

    nbytes = K.STREAM_BITS // 8
    plaintext = build_plaintext(nbytes)
    ciphertext = bytes(p ^ c for p, c in zip(plaintext, ks_bytes))

    with open(os.path.join(datadir, "plaintext.bin"), "wb") as fh:
        fh.write(plaintext)
    with open(os.path.join(datadir, "ciphertext.bin"), "wb") as fh:
        fh.write(ciphertext)

    key_hex = K.encode_key(states)
    with open(os.path.join(testsdir, "expected_flag.txt"), "w") as fh:
        fh.write(key_hex + "\n")

    # sanity: decode_key round-trips
    back = K.decode_key(key_hex)
    assert all(np.array_equal(back[j], states[j]) for j in range(4))

    print("session key (flag):", key_hex)
    print("wrote plaintext.bin, ciphertext.bin (%d bytes each)" % nbytes)
    print("wrote tests/expected_flag.txt")


if __name__ == "__main__":
    main()
