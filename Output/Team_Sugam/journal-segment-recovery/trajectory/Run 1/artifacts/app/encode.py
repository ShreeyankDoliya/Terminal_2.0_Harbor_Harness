#!/usr/bin/env python3
"""JRNSEG (.jseg) segment encoder. Byte-exact inverse of decode.py."""
import sys
import json
import zlib

MAGIC = b"JRNSG"
WINDOW = 6  # reachable interning region (moving window of table entries)


def _xor_base(base_time, block_index):
    return ((base_time >> 5) + block_index) & 31


def _uleb(n):
    out = bytearray()
    while True:
        x = n & 0x7F
        n >>= 7
        if n:
            out.append(x | 0x80)
        else:
            out.append(x)
            return bytes(out)


def _zz_enc(n):
    return (n << 1) if n >= 0 else (((-n) << 1) - 1)


def _split_blocks(records, block_count):
    # Records are distributed across blocks as evenly as possible, in order.
    n = len(records)
    if block_count <= 0:
        return []
    base = n // block_count
    rem = n % block_count
    sizes = [base + 1] * rem + [base] * (block_count - rem)
    out = []
    i = 0
    for s in sizes:
        out.append(records[i:i + s])
        i += s
    return out


class _Interner:
    """Segment-wide append-all table with a moving reachable window."""

    def __init__(self, active):
        self.active = active
        self.table = []

    def emit(self, s):
        if not self.active:
            data = s.encode("ascii")
            return _uleb(len(data)) + data
        n = len(self.table)
        lo = max(0, n - WINDOW)
        # farthest (oldest) occurrence within the reachable window
        chosen = None
        for j in range(lo, n):
            if self.table[j] == s:
                chosen = j
                break
        if chosen is not None:
            out = _uleb(n - chosen)
        else:
            data = s.encode("ascii")
            out = _uleb(0) + _uleb(len(data)) + data
        self.table.append(s)
        return out


def encode(doc):
    version = doc["version"]
    flags_obj = doc["flags"]
    interned = bool(flags_obj.get("interned"))
    dod_time = bool(flags_obj.get("dod_time"))
    xor_fac = bool(flags_obj.get("xor_fac"))
    obf = bool(flags_obj.get("obf"))
    base_time = doc["base_time"]
    block_count = doc["block_count"]
    records = doc["records"]

    flags = (0x01 if interned else 0) | (0x02 if dod_time else 0) \
        | (0x04 if xor_fac else 0) | (0x08 if obf else 0)

    interner = _Interner(interned)
    blocks = _split_blocks(records, block_count)

    body = bytearray()
    for bi, brecs in enumerate(blocks):
        payload = bytearray()
        payload += _uleb(len(brecs))
        prev_delta = 0
        prev_ts = base_time
        mask = _xor_base(base_time, bi)
        for r in brecs:
            severity = r["severity"]
            facility = r["facility"]
            if xor_fac:
                fac_raw = facility ^ mask
                mask = (mask + severity) & 31
            else:
                fac_raw = facility
            payload.append((severity & 0x07) | ((fac_raw & 0x1F) << 3))
            ts = r["timestamp"]
            if dod_time:
                delta = ts - prev_ts
                off = delta - prev_delta
                prev_delta = delta
                prev_ts = ts
            else:
                off = ts - base_time
            payload += _uleb(_zz_enc(off))
            payload += interner.emit(r["source"])
            msg = r["message"].encode("ascii")
            payload += _uleb(len(msg)) + msg
            if version == 2:
                attrs = r["attrs"] or {}
                payload += _uleb(len(attrs) + 1)
                for k, v in attrs.items():
                    payload += interner.emit(k)
                    payload += interner.emit(v)
        block = bytearray()
        block += len(payload).to_bytes(2, "little")
        block += payload
        crc = zlib.crc32(bytes(block))
        block += crc.to_bytes(4, "big")
        body += block

    header = bytearray()
    header += MAGIC
    header.append(version)
    header.append(flags)
    header += block_count.to_bytes(2, "little")
    header += base_time.to_bytes(4, "little")
    header += b"\x00\x00\x00"
    header += zlib.crc32(bytes(header)).to_bytes(4, "little")

    out = bytearray()
    out += header
    out += body
    out += zlib.crc32(bytes(out)).to_bytes(4, "little")
    return bytes(out)


def main():
    if len(sys.argv) != 3:
        sys.stderr.write("usage: encode.py <doc.json> <output.jseg>\n")
        return 2
    with open(sys.argv[1], "r") as f:
        doc = json.load(f)
    data = encode(doc)
    with open(sys.argv[2], "wb") as f:
        f.write(data)
    return 0


if __name__ == "__main__":
    sys.exit(main())
