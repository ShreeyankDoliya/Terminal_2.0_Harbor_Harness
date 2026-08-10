#!/usr/bin/env python3
"""PACCT v5 encoder. Usage: python3 encode.py <doc.json> <out.pacct>

Reads a decoded document (as produced by decode.py) and writes the original
PACCT bytes such that encode(decode(x)) == x for every well-formed capture.
"""
import sys
import json
import struct
import zlib

MAGIC = b"LOGRC"
STATE_IDX = {"running": 0, "sleeping": 1, "stopped": 2, "zombie": 3}


def write_varint(val):
    out = bytearray()
    while True:
        b = val & 0x7F
        val >>= 7
        if val:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def encode(doc):
    flags = doc["flags"]
    has_cmdlines = flags["has_cmdlines"]
    delta_pids = flags["delta_pids"]
    scaled_rss = flags["scaled_rss"]
    flags_byte = (0x01 if has_cmdlines else 0) | (0x02 if delta_pids else 0) | (0x04 if scaled_rss else 0)
    page_kb = doc["page_kb"]
    entry_count = doc["entry_count"]
    base_pid = doc["base_pid"]
    boot_time = doc["boot_time"]
    entries = doc["entries"]

    header = (
        MAGIC + bytes([5, flags_byte, page_kb])
        + struct.pack("<H", entry_count)
        + struct.pack("<I", base_pid)
        + struct.pack("<Q", boot_time)
        + b"\x00\x00"
    )

    def raw_rss_of(e):
        return e["rss_kb"] // page_kb if scaled_rss else e["rss_kb"]

    body = bytearray()

    if not delta_pids:
        # §3 unpacked layout.
        for e in entries:
            state = STATE_IDX[e["state"]]
            body += struct.pack("<I", e["pid"])
            body += struct.pack("<I", e["ppid"])
            body.append(state)
            body += struct.pack("<H", raw_rss_of(e))
            body += struct.pack("<i", e["start_time"] - boot_time)
            name = e["name"].encode("latin1")
            body.append(len(name))
            body += name
            if has_cmdlines and state != 3:
                cmd = e["cmdline"].encode("latin1")
                body.append(len(cmd))
                body += cmd
    else:
        # §4 packed (columnar) layout.
        for e in entries:
            body += write_varint(e["pid"] - base_pid)
        for e in entries:
            body += write_varint(e["ppid"] - base_pid)
        # Nibble region: bit3=rss width, bit2=has_cmdline, bits1-0=state.
        nibs = []
        for e in entries:
            state = STATE_IDX[e["state"]]
            width_bit = 0x8 if raw_rss_of(e) > 255 else 0
            cmd_bit = 0x4 if e["cmdline"] is not None else 0
            nibs.append(width_bit | cmd_bit | state)
        if len(nibs) % 2:
            nibs.append(0)
        for k in range(0, len(nibs), 2):
            body.append(nibs[k] | (nibs[k + 1] << 4))
        # Inline records with front-coded names.
        prev = ""
        for e in entries:
            raw = raw_rss_of(e)
            if raw > 255:
                body += struct.pack("<H", raw)
            else:
                body.append(raw)
            body += struct.pack("<i", e["start_time"] - boot_time)
            name = e["name"]
            shared = 0
            m = min(len(prev), len(name))
            while shared < m and prev[shared] == name[shared]:
                shared += 1
            suffix = name[shared:].encode("latin1")
            body.append(shared)
            body.append(len(suffix))
            body += suffix
            prev = name
        # Trailing command-line section, in entry order for entries that have one.
        for e in entries:
            if e["cmdline"] is not None:
                cmd = e["cmdline"].encode("latin1")
                body.append(len(cmd))
                body += cmd

    out = header + bytes(body)
    return out + struct.pack("<I", zlib.crc32(out))


def main():
    with open(sys.argv[1], "r") as f:
        doc = json.load(f)
    data = encode(doc)
    with open(sys.argv[2], "wb") as f:
        f.write(data)
    return 0


if __name__ == "__main__":
    sys.exit(main())
