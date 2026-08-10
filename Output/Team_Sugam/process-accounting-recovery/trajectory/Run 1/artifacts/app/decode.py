#!/usr/bin/env python3
"""PACCT v5 decoder. Usage: python3 decode.py <input.pacct>

Prints exactly one JSON object followed by a newline to stdout and exits 0,
for both valid and damaged inputs.
"""
import sys
import json
import struct
import zlib

MAGIC = b"LOGRC"
STATES = ("running", "sleeping", "stopped", "zombie")


def read_varint(buf, o):
    shift = 0
    val = 0
    while True:
        x = buf[o]
        o += 1
        val |= (x & 0x7F) << shift
        if not (x & 0x80):
            break
        shift += 7
    return val, o


def decode(data):
    # §6 error precedence: bad_magic, unsupported_version, trailer_crc_mismatch.
    if len(data) < 5 or data[:5] != MAGIC:
        return {"error": "bad_magic"}
    if len(data) < 6 or data[5] != 5:
        return {"error": "unsupported_version", "version": data[5] if len(data) >= 6 else 0}
    if len(data) < 4 or zlib.crc32(data[:-4]) != struct.unpack("<I", data[-4:])[0]:
        return {"error": "trailer_crc_mismatch"}

    flags = data[6]
    has_cmdlines = bool(flags & 0x01)
    delta_pids = bool(flags & 0x02)
    scaled_rss = bool(flags & 0x04)
    page_kb = data[7]
    entry_count = struct.unpack("<H", data[8:10])[0]
    base_pid = struct.unpack("<I", data[10:14])[0]
    boot_time = struct.unpack("<Q", data[14:22])[0]

    body = data[24:-4]
    entries = []

    if not delta_pids:
        # §3 unpacked layout.
        o = 0
        for _ in range(entry_count):
            pid = struct.unpack("<I", body[o:o + 4])[0]; o += 4
            ppid = struct.unpack("<I", body[o:o + 4])[0]; o += 4
            state = body[o]; o += 1
            raw_rss = struct.unpack("<H", body[o:o + 2])[0]; o += 2
            soff = struct.unpack("<i", body[o:o + 4])[0]; o += 4
            nl = body[o]; o += 1
            name = body[o:o + nl].decode("latin1"); o += nl
            cmdline = None
            if has_cmdlines and state != 3:
                cl = body[o]; o += 1
                cmdline = body[o:o + cl].decode("latin1"); o += cl
            entries.append({
                "pid": pid, "ppid": ppid, "state": STATES[state],
                "rss_kb": raw_rss * page_kb if scaled_rss else raw_rss,
                "start_time": boot_time + soff, "name": name, "cmdline": cmdline,
            })
    else:
        # §4 packed (columnar) layout.
        o = 0
        pids = []
        for _ in range(entry_count):
            v, o = read_varint(body, o)
            pids.append(base_pid + v)
        ppids = []
        for _ in range(entry_count):
            v, o = read_varint(body, o)
            ppids.append(base_pid + v)
        nbytes = (entry_count + 1) // 2
        region = body[o:o + nbytes]; o += nbytes
        nibs = []
        for byte in region:
            nibs.append(byte & 0xF)
            nibs.append(byte >> 4)
        recs = []
        prev = ""
        for i in range(entry_count):
            n = nibs[i]
            w = 2 if (n & 0x8) else 1
            state = n & 0x3
            has_cmd = bool(n & 0x4)
            if w == 1:
                raw_rss = body[o]; o += 1
            else:
                raw_rss = struct.unpack("<H", body[o:o + 2])[0]; o += 2
            soff = struct.unpack("<i", body[o:o + 4])[0]; o += 4
            shared = body[o]; o += 1
            nl = body[o]; o += 1
            suffix = body[o:o + nl].decode("latin1"); o += nl
            name = prev[:shared] + suffix
            prev = name
            recs.append((pids[i], ppids[i], state, raw_rss, soff, name, has_cmd))
        for pid, ppid, state, raw_rss, soff, name, has_cmd in recs:
            cmdline = None
            if has_cmd:
                cl = body[o]; o += 1
                cmdline = body[o:o + cl].decode("latin1"); o += cl
            entries.append({
                "pid": pid, "ppid": ppid, "state": STATES[state],
                "rss_kb": raw_rss * page_kb if scaled_rss else raw_rss,
                "start_time": boot_time + soff, "name": name, "cmdline": cmdline,
            })

    return {
        "version": 5,
        "flags": {"has_cmdlines": has_cmdlines, "delta_pids": delta_pids, "scaled_rss": scaled_rss},
        "page_kb": page_kb,
        "entry_count": entry_count,
        "base_pid": base_pid,
        "boot_time": boot_time,
        "entries": entries,
    }


def main():
    with open(sys.argv[1], "rb") as f:
        data = f.read()
    try:
        doc = decode(data)
    except Exception:
        doc = {"error": "trailer_crc_mismatch"}
    sys.stdout.write(json.dumps(doc) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
