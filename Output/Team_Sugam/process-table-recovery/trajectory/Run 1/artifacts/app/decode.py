#!/usr/bin/env python3
"""PROCT (.psnp) snapshot decoder. Prints one JSON object + newline, exits 0."""
import sys
import json
import zlib

MAGIC = b"PROCT"
STATE_CODES = "RSDZTI"


def _out(obj):
    sys.stdout.write(json.dumps(obj, indent=2) + "\n")
    sys.exit(0)


def _uleb(b, i):
    r = s = 0
    while True:
        x = b[i]
        i += 1
        r |= (x & 0x7F) << s
        s += 7
        if not x & 0x80:
            break
    return r, i


def _zz(b, i):
    # zigzag-encoded signed LEB128
    u, i = _uleb(b, i)
    return (u >> 1) ^ -(u & 1), i


def main():
    if len(sys.argv) != 2:
        sys.stderr.write("usage: decode.py <input.psnp>\n")
        sys.exit(2)
    data = open(sys.argv[1], "rb").read()

    # 1. magic
    if data[0:5] != MAGIC:
        _out({"error": "bad_magic"})
    # A truncated header cannot carry a valid CRC; report it as such (exit 0).
    if len(data) < 20:
        if len(data) >= 6 and data[5] not in (1, 2):
            _out({"error": "unsupported_version", "version": data[5]})
        _out({"error": "header_crc_mismatch"})
    # 2. version
    version = data[5]
    if version not in (1, 2):
        _out({"error": "unsupported_version", "version": version})
    # 3. header crc / reserved
    flags = data[6]
    header_crc = int.from_bytes(data[16:20], "little")
    if header_crc != zlib.crc32(data[0:16]):
        _out({"error": "header_crc_mismatch"})
    if flags & 0b11111000:  # bits 3..7 reserved MUST be 0
        _out({"error": "header_crc_mismatch"})
    if data[13:16] != b"\x00\x00\x00":
        _out({"error": "header_crc_mismatch"})
    # 4. trailer crc
    if int.from_bytes(data[-4:], "little") != zlib.crc32(data[:-4]):
        _out({"error": "trailer_crc_mismatch"})

    proc_count = int.from_bytes(data[7:9], "little")
    boot_time = int.from_bytes(data[9:13], "little")

    delta_pid = bool(flags & 0x01)
    lcp_cmd = bool(flags & 0x02)
    has_tid = bool(flags & 0x04)

    b = data[20:-4]
    i = 0
    prev_pid = 0
    prev_cmd = b""
    procs = []
    for _ in range(proc_count):
        if delta_pid:
            d, i = _zz(b, i)
            prev_pid += d
            pid = prev_pid
        else:
            pid = int.from_bytes(b[i:i + 4], "little")
            i += 4
        ppid = int.from_bytes(b[i:i + 4], "little")
        i += 4
        st = b[i]
        i += 1
        start_off, i = _zz(b, i)
        rss_pages, i = _uleb(b, i)
        if lcp_cmd:
            plen, i = _uleb(b, i)
            slen, i = _uleb(b, i)
            cmd = prev_cmd[:plen] + b[i:i + slen]
            i += slen
        else:
            clen, i = _uleb(b, i)
            cmd = b[i:i + clen]
            i += clen
        prev_cmd = cmd
        tid = None
        if has_tid:
            tid = int.from_bytes(b[i:i + 4], "little")
            i += 4
        nice = None
        if version == 2:
            nice = b[i] - 256 if b[i] >= 128 else b[i]
            i += 1
        procs.append({
            "pid": pid,
            "ppid": ppid,
            "state": STATE_CODES[st & 0x0F],
            "kernel_thread": bool(st & 0x10),
            "session_leader": bool(st & 0x20),
            "traced": bool(st & 0x40),
            "start": boot_time + start_off,
            "rss_bytes": rss_pages * 4096,
            "cmd": cmd.decode("ascii"),
            "tid": tid,
            "nice": nice,
        })

    _out({
        "version": version,
        "flags": {
            "delta_pid": delta_pid,
            "lcp_cmd": lcp_cmd,
            "has_tid": has_tid,
            "xor_ppid": bool(flags & 0x08),
            "rss_delta": bool(flags & 0x10),
            "cmd_xor": bool(flags & 0x20),
        },
        "proc_count": proc_count,
        "boot_time": boot_time,
        "processes": procs,
    })


if __name__ == "__main__":
    main()
