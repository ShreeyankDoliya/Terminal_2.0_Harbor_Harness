#!/usr/bin/env python3
"""PROCT (.psnp) encoder. Reads decoder-shaped JSON, writes byte-identical .psnp."""
import sys
import json
import zlib

MAGIC = b"PROCT"
STATE_CODES = "RSDZTI"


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


def _zz(n):
    return _uleb((n << 1) ^ (n >> 63) if -(1 << 63) <= n < (1 << 63)
                 else ((n << 1) if n >= 0 else (((-n) << 1) - 1)))


def main():
    if len(sys.argv) != 3:
        sys.stderr.write("usage: encode.py <doc.json> <output.psnp>\n")
        sys.exit(2)
    doc = json.load(open(sys.argv[1]))

    version = doc["version"]
    fl = doc["flags"]
    flags = ((1 if fl["delta_pid"] else 0)
             | (2 if fl["lcp_cmd"] else 0)
             | (4 if fl["has_tid"] else 0)
             | (8 if fl.get("xor_ppid") else 0)
             | (16 if fl.get("rss_delta") else 0)
             | (32 if fl.get("cmd_xor") else 0))
    delta_pid = bool(fl["delta_pid"])
    lcp_cmd = bool(fl["lcp_cmd"])
    has_tid = bool(fl["has_tid"])
    proc_count = doc["proc_count"]
    boot_time = doc["boot_time"]

    header = bytearray()
    header += MAGIC
    header.append(version & 0xFF)
    header.append(flags & 0xFF)
    header += proc_count.to_bytes(2, "little")
    header += boot_time.to_bytes(4, "little")
    header += b"\x00\x00\x00"
    header += zlib.crc32(bytes(header[:16])).to_bytes(4, "little")

    body = bytearray()
    prev_pid = 0
    prev_cmd = b""
    for p in doc["processes"]:
        pid = p["pid"]
        if delta_pid:
            body += _zz(pid - prev_pid)
            prev_pid = pid
        else:
            body += pid.to_bytes(4, "little")
        body += p["ppid"].to_bytes(4, "little")
        st = (STATE_CODES.index(p["state"])
              | (0x10 if p["kernel_thread"] else 0)
              | (0x20 if p["session_leader"] else 0)
              | (0x40 if p["traced"] else 0))
        body.append(st)
        body += _zz(p["start"] - boot_time)
        body += _uleb(p["rss_bytes"] // 4096)
        cmd = p["cmd"].encode("ascii")
        if lcp_cmd:
            m = 0
            lim = min(len(prev_cmd), len(cmd))
            while m < lim and prev_cmd[m] == cmd[m]:
                m += 1
            body += _uleb(m)
            body += _uleb(len(cmd) - m)
            body += cmd[m:]
        else:
            body += _uleb(len(cmd))
            body += cmd
        prev_cmd = cmd
        if has_tid:
            body += p["tid"].to_bytes(4, "little")
        if version == 2:
            body.append(p["nice"] & 0xFF)

    out = bytes(header) + bytes(body)
    out += zlib.crc32(out).to_bytes(4, "little")
    open(sys.argv[2], "wb").write(out)


if __name__ == "__main__":
    main()
