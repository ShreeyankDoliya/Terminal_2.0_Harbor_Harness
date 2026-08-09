#!/usr/bin/env python3
"""JRNSEG (.jseg) segment decoder. Reads one segment, prints one JSON object."""
import sys
import json
import zlib

MAGIC = b"JRNSG"


def _xor_base(base_time, block_index):
    # Mask base derived from the segment header and the block's position.
    return ((base_time >> 5) + block_index) & 31


class _Reader:
    __slots__ = ("buf", "pos")

    def __init__(self, buf):
        self.buf = buf
        self.pos = 0

    def u8(self):
        x = self.buf[self.pos]
        self.pos += 1
        return x

    def uleb(self):
        r = 0
        s = 0
        while True:
            x = self.buf[self.pos]
            self.pos += 1
            r |= (x & 0x7F) << s
            if not (x & 0x80):
                break
            s += 7
        return r

    def sleb_zz(self):
        # ts_off: unsigned LEB128 payload interpreted via zigzag.
        u = self.uleb()
        return (u >> 1) ^ -(u & 1)

    def take(self, n):
        s = self.buf[self.pos:self.pos + n]
        self.pos += n
        return s


def decode(b):
    # 1. magic
    if len(b) < 5 or b[0:5] != MAGIC:
        return {"error": "bad_magic"}
    # 2. version
    if len(b) < 6:
        return {"error": "header_crc_mismatch"}
    version = b[5]
    if version not in (1, 2):
        return {"error": "unsupported_version", "version": version}
    # 3. header validity: reserved flag bits, reserved bytes, header CRC
    if len(b) < 20:
        return {"error": "header_crc_mismatch"}
    flags = b[6]
    if flags & 0xF8:
        return {"error": "header_crc_mismatch"}
    if b[13:16] != b"\x00\x00\x00":
        return {"error": "header_crc_mismatch"}
    if zlib.crc32(b[0:16]) != int.from_bytes(b[16:20], "little"):
        return {"error": "header_crc_mismatch"}

    interned = bool(flags & 0x01)
    dod_time = bool(flags & 0x02)
    xor_fac = bool(flags & 0x04)
    block_count = int.from_bytes(b[7:9], "little")
    base_time = int.from_bytes(b[9:13], "little")

    # 4. block framing + block CRCs (big-endian), earliest bad block wins
    i = 20
    payloads = []
    for bi in range(block_count):
        if i + 2 > len(b):
            return {"error": "block_crc_mismatch", "block": bi}
        blen = int.from_bytes(b[i:i + 2], "little")
        end = i + 2 + blen
        if end + 4 > len(b):
            return {"error": "block_crc_mismatch", "block": bi}
        if zlib.crc32(b[i:end]) != int.from_bytes(b[end:end + 4], "big"):
            return {"error": "block_crc_mismatch", "block": bi}
        payloads.append(b[i + 2:end])
        i = end + 4

    # 5. trailer CRC (little-endian, whole file minus last 4 bytes)
    if len(b) < 4 or zlib.crc32(b[:-4]) != int.from_bytes(b[-4:], "little"):
        return {"error": "trailer_crc_mismatch"}

    # decode records
    table = []  # segment-wide interning table (append-all)

    def read_str(r):
        if interned:
            mk = r.uleb()
            if mk == 0:
                ln = r.uleb()
                s = r.take(ln).decode("ascii")
            else:
                s = table[-mk]
            table.append(s)
            return s
        ln = r.uleb()
        return r.take(ln).decode("ascii")

    records = []
    for bi, payload in enumerate(payloads):
        r = _Reader(payload)
        rec_count = r.uleb()
        prev_delta = 0
        prev_ts = base_time
        mask = _xor_base(base_time, bi)
        for _ in range(rec_count):
            packed = r.u8()
            severity = packed & 0x07
            fac_raw = packed >> 3
            if xor_fac:
                facility = fac_raw ^ mask
                mask = (mask + severity) & 31
            else:
                facility = fac_raw
            off = r.sleb_zz()
            if dod_time:
                delta = prev_delta + off
                ts = prev_ts + delta
                prev_delta = delta
                prev_ts = ts
            else:
                ts = base_time + off
            source = read_str(r)
            mlen = r.uleb()
            message = r.take(mlen).decode("ascii")
            if version == 2:
                natt = r.uleb()
                npairs = natt - 1 if natt > 0 else 0
                attrs = {}
                for _ in range(npairs):
                    k = read_str(r)
                    v = read_str(r)
                    attrs[k] = v
            else:
                attrs = None
            records.append({
                "severity": severity,
                "facility": facility,
                "timestamp": ts,
                "source": source,
                "message": message,
                "attrs": attrs,
            })

    return {
        "version": version,
        "flags": {
            "interned": interned,
            "dod_time": dod_time,
            "obf": False,
            "xor_fac": xor_fac,
        },
        "block_count": block_count,
        "base_time": base_time,
        "records": records,
    }


def main():
    if len(sys.argv) != 2:
        sys.stderr.write("usage: decode.py <input.jseg>\n")
        return 2
    with open(sys.argv[1], "rb") as f:
        b = f.read()
    try:
        out = decode(b)
    except Exception:
        # Any structural surprise on a header-valid file surfaces as corruption.
        out = {"error": "block_crc_mismatch", "block": 0}
    sys.stdout.write(json.dumps(out, indent=2, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
