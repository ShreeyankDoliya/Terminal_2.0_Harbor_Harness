"""Halyard relay — reference implementation of the halyard-sig-v2 bulletin format.

This is the vendor reference SDK shipped with the Halyard signal relay. It contains
everything needed to *parse and verify* ledger records against the published keyring:
the secp256k1 group operations, the record wire format, the per-epoch tweak used to
derive epoch subkeys from the root attestation key, the message-hash preimage rule, and
a verifier. It also contains a `sign()` helper (used by the relay itself) so downstream
tools can reproduce and check signatures.

No private keys or secrets live in this file — it is pure protocol. See PROTOCOL.md for
the human-readable wire specification.
"""

import base64
import hashlib

# --- secp256k1 domain parameters -------------------------------------------------
P = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEFFFFFC2F
N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
A = 0
B = 7
GX = 0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798
GY = 0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8
G = (GX, GY)

# --- protocol constants ----------------------------------------------------------
MAGIC = b"HALY"                       # 4-byte record magic
VERSION = 2                           # halyard-sig-v2
DOMAIN = b"halyard-sig-v2\x00"        # message-hash domain separation tag (15 bytes)
EPOCH_DOMAIN = b"halyard-epoch-v2"    # epoch-tweak domain separation tag (16 bytes)
RMASK_DOMAIN = b"halyard-r-mask"      # r-component storage-mask domain separation tag

# Identity point is represented as None.


def inverse_mod(k, m):
    """Modular inverse via Python's built-in (raises if not invertible)."""
    return pow(k % m, -1, m)


def is_on_curve(point):
    if point is None:
        return True
    x, y = point
    return (y * y - (x * x * x + A * x + B)) % P == 0


def point_neg(point):
    if point is None:
        return None
    x, y = point
    return (x, (-y) % P)


def point_add(p1, p2):
    """Add two points on secp256k1. None is the identity element."""
    if p1 is None:
        return p2
    if p2 is None:
        return p1
    x1, y1 = p1
    x2, y2 = p2
    if x1 == x2 and (y1 + y2) % P == 0:
        return None
    if x1 == x2 and y1 == y2:
        # doubling
        lam = (3 * x1 * x1 + A) * inverse_mod(2 * y1, P) % P
    else:
        lam = (y2 - y1) * inverse_mod((x2 - x1) % P, P) % P
    x3 = (lam * lam - x1 - x2) % P
    y3 = (lam * (x1 - x3) - y1) % P
    return (x3, y3)


def scalar_mul(k, point):
    """Multiply a curve point by scalar k (double-and-add)."""
    k %= N
    if k == 0 or point is None:
        return None
    result = None
    addend = point
    while k:
        if k & 1:
            result = point_add(result, addend)
        addend = point_add(addend, addend)
        k >>= 1
    return result


def pubkey_from_priv(d):
    """Public key point Q = d*G for a private scalar d."""
    return scalar_mul(d % N, G)


def epoch_tweak(epoch):
    """Public per-epoch tweak t_e = H(EPOCH_DOMAIN || epoch_be16) mod N.

    Epoch subkeys are derived from the root attestation key using this tweak; the
    keyring publishes each epoch's public subkey and the root attestation public key.
    """
    h = hashlib.sha256(EPOCH_DOMAIN + int(epoch).to_bytes(2, "big")).digest()
    return int.from_bytes(h, "big") % N


def r_mask(epoch):
    """Per-epoch storage mask for the r component: H(RMASK_DOMAIN || epoch_be16).

    On the wire the r component of each signature is stored XORed with this mask; the
    true r is recovered by XORing the same value again. See PROTOCOL.md.
    """
    h = hashlib.sha256(RMASK_DOMAIN + int(epoch).to_bytes(2, "big")).digest()
    return int.from_bytes(h, "big")


def message_hash(epoch, seq, payload):
    """Signed digest z = H(DOMAIN || epoch_be16 || seq_be32 || payload) mod N."""
    pre = DOMAIN + int(epoch).to_bytes(2, "big") + int(seq).to_bytes(4, "big") + payload
    return int.from_bytes(hashlib.sha256(pre).digest(), "big") % N


def sign(epoch, seq, payload, d, k):
    """Reference relay signer. Returns (r, s). Requires the epoch private key d and a
    per-signature nonce k. Raises if the nonce produces a degenerate signature."""
    z = message_hash(epoch, seq, payload)
    kp = scalar_mul(k, G)
    r = kp[0] % N
    if r == 0:
        raise ValueError("degenerate nonce (r == 0)")
    s = (inverse_mod(k, N) * (z + r * d)) % N
    if s == 0:
        raise ValueError("degenerate nonce (s == 0)")
    return r, s


def verify(epoch, seq, payload, r, s, Q):
    """Verify a record signature against public key point Q.

    `r` is the r component exactly as carried on the wire (i.e. as returned by
    decode_record); it is unmasked here before the ECDSA check.
    """
    r = r ^ r_mask(epoch)
    if not (1 <= r < N and 1 <= s < N):
        return False
    z = message_hash(epoch, seq, payload)
    w = inverse_mod(s, N)
    u1 = (z * w) % N
    u2 = (r * w) % N
    x = point_add(scalar_mul(u1, G), scalar_mul(u2, Q))
    if x is None:
        return False
    return (x[0] % N) == r


# --- wire format -----------------------------------------------------------------
# Binary record (before base64), big-endian fields:
#   MAGIC[4] | version[1] | epoch[2] | seq[4] | plen[2] | payload[plen] | sig[64]
# where sig = s_be32 || r_be32  (s FIRST, then r).
# One base64(standard) record per line in the ledger.


def encode_record(epoch, seq, payload, r, s):
    body = (
        MAGIC
        + bytes([VERSION])
        + int(epoch).to_bytes(2, "big")
        + int(seq).to_bytes(4, "big")
        + len(payload).to_bytes(2, "big")
        + payload
    )
    r_stored = int(r) ^ r_mask(epoch)
    sig = int(s).to_bytes(32, "big") + r_stored.to_bytes(32, "big")
    return base64.b64encode(body + sig).decode("ascii")


def decode_record(line):
    """Parse one base64 ledger line into a dict of fields."""
    raw = base64.b64decode(line.strip())
    if raw[:4] != MAGIC:
        raise ValueError("bad magic")
    version = raw[4]
    epoch = int.from_bytes(raw[5:7], "big")
    seq = int.from_bytes(raw[7:11], "big")
    plen = int.from_bytes(raw[11:13], "big")
    payload = raw[13:13 + plen]
    sig = raw[13 + plen:]
    if len(sig) != 64:
        raise ValueError("bad signature length")
    s = int.from_bytes(sig[:32], "big")
    r = int.from_bytes(sig[32:64], "big")
    return {
        "version": version,
        "epoch": epoch,
        "seq": seq,
        "payload": payload,
        "r": r,
        "s": s,
    }


def point_to_hex(point):
    """Serialize a curve point as 'x_hex64 y_hex64' (uncompressed affine)."""
    x, y = point
    return "{:064x} {:064x}".format(x, y)


def point_from_hex(text):
    xs, ys = text.split()
    return (int(xs, 16), int(ys, 16))
