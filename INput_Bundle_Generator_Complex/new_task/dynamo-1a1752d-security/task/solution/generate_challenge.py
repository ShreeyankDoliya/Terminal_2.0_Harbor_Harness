#!/usr/bin/env python3
"""Authoring-time instance generator for the Halyard key-recovery task.

Run once at authoring time to produce the agent-facing challenge artifacts and the
ground-truth flag. It is NOT part of the agent's environment and NOT called by
solve.sh — it lives in solution/ only for reviewer transparency and reproducibility.

    python3 generate_challenge.py <datadir> <testsdir>

Writes:
    <datadir>/halyard_ledger.txt     signed bulletin ledger (base64 records, one per line)
    <datadir>/halyard_pubkeys.txt    keyring: root + per-epoch public keys and tweaks
    <testsdir>/expected_root.txt     ground-truth root attestation key (64 hex + newline)

The instance is deterministic given SEED, so the committed artifacts are reproducible.

Flaw planted: the relay's nonce generator for exactly one epoch loses entropy in its
low bits, so every bulletin signed in that epoch uses a nonce k with k mod 2^BIAS_L == 0.
Every other epoch uses full-entropy nonces. The biased epoch is not the only large
epoch, so its size does not single it out. The bottom BIAS_L bits of the nonce being
fixed is a hidden-number-problem instance whose lattice reduction recovers the epoch
subkey, from which the published tweak peels the root attestation key.
"""
import os
import sys
import random

SEED = 0x48414C59415244  # "HALYARD"
NUM_EPOCHS = 12
BIAS_L = 12              # number of fixed (known) low bits of the biased nonces
BIAS_C = 0              # the fixed low-bit value: k mod 2^BIAS_L == BIAS_C
NUM_LARGE_EPOCHS = 4    # epochs with many records (one of them is the biased one)
LARGE_MIN, LARGE_MAX = 46, 58
SMALL_MIN, SMALL_MAX = 8, 15


def main():
    if len(sys.argv) != 3:
        sys.exit("usage: generate_challenge.py <datadir> <testsdir>")
    datadir = os.path.abspath(sys.argv[1])
    testsdir = os.path.abspath(sys.argv[2])
    sys.path.insert(0, os.path.join(datadir, "halyard_spec"))
    import halyard_ref as H

    rng = random.Random(SEED)

    # Root attestation key and per-epoch subkeys d_e = (d_root + tweak(e)) mod N.
    d_root = rng.randrange(1, H.N)
    Q_root = H.pubkey_from_priv(d_root)
    epoch_priv = {}
    epoch_pub = {}
    for e in range(NUM_EPOCHS):
        d_e = (d_root + H.epoch_tweak(e)) % H.N
        epoch_priv[e] = d_e
        epoch_pub[e] = H.pubkey_from_priv(d_e)

    # Choose which epochs are "large" and which single large epoch is biased.
    large_epochs = rng.sample(range(NUM_EPOCHS), NUM_LARGE_EPOCHS)
    biased_epoch = rng.choice(large_epochs)

    epoch_size = {}
    for e in range(NUM_EPOCHS):
        if e in large_epochs:
            epoch_size[e] = rng.randrange(LARGE_MIN, LARGE_MAX + 1)
        else:
            epoch_size[e] = rng.randrange(SMALL_MIN, SMALL_MAX + 1)

    signals = ["ALFA", "BRAVO", "CHARLIE", "DELTA", "ECHO", "FOXTROT", "GOLF",
               "HOTEL", "INDIA", "JULIETT", "KILO", "LIMA", "MIKE", "NOVEMBER",
               "OSCAR", "PAPA", "QUEBEC", "ROMEO", "SIERRA", "TANGO"]
    actions = ["HOIST", "LOWER", "CLOSE-UP", "DIP", "HALF-MAST"]
    urgencies = ["routine", "priority", "drill"]

    def make_payload():
        return "{} pennant {} over station {:02d} :: watch {} :: {}".format(
            rng.choice(actions), rng.choice(signals), rng.randrange(1, 41),
            rng.randrange(0, 4), rng.choice(urgencies)).encode("ascii")

    # Build records epoch by epoch, with a globally increasing seq and unique nonces.
    records = []
    seq = 41000
    used_k = set()
    two_l = 1 << BIAS_L
    for e in range(NUM_EPOCHS):
        for _ in range(epoch_size[e]):
            payload = make_payload()
            if e == biased_epoch:
                while True:
                    w = rng.randrange(1, H.N >> BIAS_L)
                    k = two_l * w + BIAS_C
                    if k not in used_k:
                        break
            else:
                while True:
                    k = rng.randrange(1, H.N)
                    if k not in used_k:
                        break
            used_k.add(k)
            records.append({"epoch": e, "seq": seq, "payload": payload, "k": k})
            seq += rng.randrange(1, 7)

    # Sign every record with its epoch subkey and nonce; r is stored masked by encode.
    lines = []
    for rec in records:
        d_e = epoch_priv[rec["epoch"]]
        r, s = H.sign(rec["epoch"], rec["seq"], rec["payload"], d_e, rec["k"])
        rec["r"], rec["s"] = r, s
        lines.append(H.encode_record(rec["epoch"], rec["seq"], rec["payload"], r, s))

    # Self-checks. Every biased-epoch nonce has the fixed low bits; every signature
    # round-trips through the wire format and verifies under its epoch subkey.
    for rec in records:
        if rec["epoch"] == biased_epoch:
            assert rec["k"] % two_l == BIAS_C, "biased nonce lost its low-bit structure"
    for line in lines:
        dec = H.decode_record(line)
        assert H.verify(dec["epoch"], dec["seq"], dec["payload"], dec["r"], dec["s"],
                        epoch_pub[dec["epoch"]]), "reference signature failed to verify"

    # Shuffle record order so epochs are interleaved, then write the ledger.
    order = list(range(len(lines)))
    rng.shuffle(order)
    os.makedirs(datadir, exist_ok=True)
    with open(os.path.join(datadir, "halyard_ledger.txt"), "w") as f:
        for idx in order:
            f.write(lines[idx] + "\n")

    # Write the keyring: root attestation key, then each epoch's public subkey + tweak.
    with open(os.path.join(datadir, "halyard_pubkeys.txt"), "w") as f:
        f.write("# Halyard keyring (halyard-sig-v2)\n")
        f.write("# columns: <label> <pub_x_hex> <pub_y_hex> [tweak_hex]\n")
        f.write("root {}\n".format(H.point_to_hex(Q_root)))
        for e in range(NUM_EPOCHS):
            f.write("epoch{:d} {} {:064x}\n".format(
                e, H.point_to_hex(epoch_pub[e]), H.epoch_tweak(e)))

    # Write ground truth for the verifier (kept in tests/, never in the agent image).
    os.makedirs(testsdir, exist_ok=True)
    with open(os.path.join(testsdir, "expected_root.txt"), "w") as f:
        f.write("{:064x}\n".format(d_root))

    print("root d_root   = {:064x}".format(d_root))
    print("Q_root        = {}".format(H.point_to_hex(Q_root)))
    print("biased epoch  = {} ({} records, k mod 2^{} == {})".format(
        biased_epoch, epoch_size[biased_epoch], BIAS_L, BIAS_C))
    print("large epochs  = {} sizes {}".format(
        sorted(large_epochs), {e: epoch_size[e] for e in sorted(large_epochs)}))
    print("total records = {}  epochs = {}".format(len(records), NUM_EPOCHS))


if __name__ == "__main__":
    main()
