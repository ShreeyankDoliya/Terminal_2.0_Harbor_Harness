"""Reference decoder + encoder for the PACCT v5 process-accounting snapshot format.

Dispatches on argument count:
  * two args  (decode.py <capture>)          -> decode, print one JSON object + newline
  * three args (encode.py <doc.json> <out>)  -> encode a decoded document back to bytes

Stdlib only. The same file is installed as both /app/decode.py and /app/encode.py.
"""

from __future__ import annotations

import json
import struct
import sys
import zlib

MAGIC = b"LOGRC"
VERSION = 5
HEADER_SIZE = 24
TRAILER_SIZE = 4

FLAG_HAS_CMDLINES = 0x01
FLAG_DELTA_PIDS = 0x02
FLAG_SCALED_RSS = 0x04

STATE_NAMES = {0: "running", 1: "sleeping", 2: "stopped", 3: "zombie"}
STATE_CODES = {v: k for k, v in STATE_NAMES.items()}

NIB_STATE = 0x03
NIB_CMD = 0x04
NIB_RSS_WIDE = 0x08


def _zigzag_encode(n: int) -> int:
    return (n << 1) ^ (n >> 63)


def _zigzag_decode(u: int) -> int:
    return (u >> 1) ^ -(u & 1)


def _write_varint(buf: bytearray, u: int) -> None:
    if u < 0:
        raise ValueError("varint requires a non-negative value")
    while True:
        byte = u & 0x7F
        u >>= 7
        if u:
            buf.append(byte | 0x80)
        else:
            buf.append(byte)
            return


def _read_varint(data: bytes, off: int) -> tuple[int, int]:
    result = 0
    shift = 0
    while True:
        byte = data[off]
        off += 1
        result |= (byte & 0x7F) << shift
        if not (byte & 0x80):
            return result, off
        shift += 7
        if shift > 63:
            raise ValueError("varint too long")


# --------------------------------------------------------------------------- #
# Unpacked entry codec (DELTA_PIDS clear) -- fully documented in the spec.
# --------------------------------------------------------------------------- #
def _decode_unpacked(body: bytes, off: int, count: int, has_cmdlines: bool) -> tuple[list, int]:
    entries = []
    for _ in range(count):
        (pid,) = struct.unpack("<I", body[off : off + 4])
        off += 4
        (ppid,) = struct.unpack("<I", body[off : off + 4])
        off += 4
        state_code = body[off]
        off += 1
        state = STATE_NAMES[state_code]
        (raw_rss,) = struct.unpack("<H", body[off : off + 2])
        off += 2
        (start_off,) = struct.unpack("<i", body[off : off + 4])
        off += 4
        name_len = body[off]
        off += 1
        name = body[off : off + name_len].decode("ascii")
        off += name_len
        if has_cmdlines and state != "zombie":
            cmd_len = body[off]
            off += 1
            cmdline = body[off : off + cmd_len].decode("ascii")
            off += cmd_len
        else:
            cmdline = None
        entries.append(
            {
                "pid": pid,
                "ppid": ppid,
                "state": state,
                "_raw_rss": raw_rss,
                "start_off": start_off,
                "name": name,
                "cmdline": cmdline,
            }
        )
    return entries, off


def _encode_unpacked(body: bytearray, entries: list, has_cmdlines: bool) -> None:
    for e in entries:
        body.extend(struct.pack("<I", e["pid"] & 0xFFFFFFFF))
        body.extend(struct.pack("<I", e["ppid"] & 0xFFFFFFFF))
        body.append(STATE_CODES[e["state"]])
        body.extend(struct.pack("<H", e["_raw_rss"]))
        body.extend(struct.pack("<i", e["start_off"]))
        name = e["name"].encode("ascii")
        body.append(len(name))
        body.extend(name)
        if has_cmdlines and e["state"] != "zombie":
            cmd = e["cmdline"].encode("ascii")
            body.append(len(cmd))
            body.extend(cmd)


# --------------------------------------------------------------------------- #
# Packed entry codec (DELTA_PIDS set) -- column-oriented; the redacted section.
#
# Body columns, in this order:
#   1. pid     : count zigzag-varints, SECOND-order delta (delta-of-delta).
#   2. ppid    : count zigzag-varints, ppid[i]-pid[i] (needs full pid column).
#   3. flags   : ceil(count/2) bytes, two entries per byte. entry 2i -> low
#                nibble, entry 2i+1 -> high nibble. nibble bits:
#                  b0..1 state, b2 per-entry cmd, b3 rss_wide (1=u16, 0=u8).
#   4. tails   : per entry: rss (u8 if rss_wide==0 else u16LE), start_off i32LE,
#                then name as shared-prefix (shared u8 + suffix_len u8 + suffix).
#                name[i] = name[i-1][:shared] + suffix; entry 0 has shared==0.
#   5. cmdline : per entry whose (cmd bit AND state!=zombie), in entry order:
#                cmd_len u8 + cmdline bytes.
# --------------------------------------------------------------------------- #
def _decode_packed(body: bytes, off: int, count: int, base_pid: int) -> tuple[list, int]:
    # Column 1: pid via delta-of-delta.
    pids = []
    prev_pid = base_pid
    prev_delta = 0
    for i in range(count):
        s, off = _read_varint(body, off)
        dd = _zigzag_decode(s)
        delta = dd if i == 0 else prev_delta + dd
        pid = prev_pid + delta
        pids.append(pid)
        prev_pid = pid
        prev_delta = delta

    # Column 2: ppid = pid[i] + zigzag(delta).
    ppids = []
    for i in range(count):
        z, off = _read_varint(body, off)
        ppids.append(pids[i] + _zigzag_decode(z))

    # Column 3: nibble-packed flags, two entries per byte.
    states = []
    cmd_bits = []
    rss_wide = []
    nbytes = (count + 1) // 2
    flag_bytes = body[off : off + nbytes]
    off += nbytes
    for i in range(count):
        byte = flag_bytes[i // 2]
        nib = (byte & 0x0F) if (i % 2 == 0) else (byte >> 4)
        states.append(STATE_NAMES[nib & NIB_STATE])
        cmd_bits.append(bool(nib & NIB_CMD))
        rss_wide.append(bool(nib & NIB_RSS_WIDE))

    # Column 4: tails.
    raw_rss = []
    start_offs = []
    names = []
    prev_name = ""
    for i in range(count):
        if rss_wide[i]:
            (rss,) = struct.unpack("<H", body[off : off + 2])
            off += 2
        else:
            rss = body[off]
            off += 1
        raw_rss.append(rss)
        (so,) = struct.unpack("<i", body[off : off + 4])
        off += 4
        start_offs.append(so)
        shared = body[off]
        off += 1
        suffix_len = body[off]
        off += 1
        suffix = body[off : off + suffix_len].decode("ascii")
        off += suffix_len
        name = prev_name[:shared] + suffix
        names.append(name)
        prev_name = name

    # Column 5: cmdlines, only for entries whose bit is set and state != zombie.
    cmdlines = []
    for i in range(count):
        if cmd_bits[i] and states[i] != "zombie":
            cmd_len = body[off]
            off += 1
            cmdlines.append(body[off : off + cmd_len].decode("ascii"))
            off += cmd_len
        else:
            cmdlines.append(None)

    entries = []
    for i in range(count):
        entries.append(
            {
                "pid": pids[i],
                "ppid": ppids[i],
                "state": states[i],
                "_raw_rss": raw_rss[i],
                "start_off": start_offs[i],
                "name": names[i],
                "cmdline": cmdlines[i],
            }
        )
    return entries, off


def _encode_packed(body: bytearray, entries: list, base_pid: int) -> None:
    count = len(entries)

    # Column 1: pid delta-of-delta.
    prev_pid = base_pid
    prev_delta = 0
    for i, e in enumerate(entries):
        pid = e["pid"]
        delta = pid - prev_pid
        dd = delta if i == 0 else delta - prev_delta
        _write_varint(body, _zigzag_encode(dd))
        prev_pid = pid
        prev_delta = delta

    # Column 2: ppid delta from pid.
    for e in entries:
        _write_varint(body, _zigzag_encode(e["ppid"] - e["pid"]))

    # Column 3: nibble flags.
    nibbles = []
    for e in entries:
        nib = STATE_CODES[e["state"]] & NIB_STATE
        if e["cmdline"] is not None and e["state"] != "zombie":
            nib |= NIB_CMD
        if e["_raw_rss"] > 0xFF:
            nib |= NIB_RSS_WIDE
        nibbles.append(nib)
    for i in range(0, count, 2):
        low = nibbles[i]
        high = nibbles[i + 1] if i + 1 < count else 0
        body.append((high << 4) | low)

    # Column 4: tails with shared-prefix names.
    prev_name = ""
    for e in entries:
        rss = e["_raw_rss"]
        if rss > 0xFF:
            body.extend(struct.pack("<H", rss))
        else:
            body.append(rss)
        body.extend(struct.pack("<i", e["start_off"]))
        name = e["name"]
        shared = 0
        limit = min(len(prev_name), len(name), 255)
        while shared < limit and prev_name[shared] == name[shared]:
            shared += 1
        suffix = name[shared:].encode("ascii")
        body.append(shared)
        body.append(len(suffix))
        body.extend(suffix)
        prev_name = name

    # Column 5: cmdlines.
    for e in entries:
        if e["cmdline"] is not None and e["state"] != "zombie":
            cmd = e["cmdline"].encode("ascii")
            body.append(len(cmd))
            body.extend(cmd)


def decode(data: bytes) -> dict:
    if len(data) < len(MAGIC) or data[: len(MAGIC)] != MAGIC:
        return {"error": "bad_magic"}
    if len(data) < 6 or data[5] != VERSION:
        return {"error": "unsupported_version", "version": (data[5] if len(data) >= 6 else 0)}
    if len(data) < HEADER_SIZE + TRAILER_SIZE:
        return {"error": "trailer_crc_mismatch"}
    body = data[:-TRAILER_SIZE]
    (given_crc,) = struct.unpack("<I", data[-TRAILER_SIZE:])
    if zlib.crc32(body) & 0xFFFFFFFF != given_crc:
        return {"error": "trailer_crc_mismatch"}

    flag_byte = data[6]
    has_cmdlines = bool(flag_byte & FLAG_HAS_CMDLINES)
    delta_pids = bool(flag_byte & FLAG_DELTA_PIDS)
    scaled_rss = bool(flag_byte & FLAG_SCALED_RSS)
    page_kb = data[7]
    (entry_count,) = struct.unpack("<H", data[8:10])
    (base_pid,) = struct.unpack("<I", data[10:14])
    (boot_time,) = struct.unpack("<Q", data[14:22])

    off = HEADER_SIZE
    try:
        if delta_pids:
            raw_entries, off = _decode_packed(body, off, entry_count, base_pid)
        else:
            raw_entries, off = _decode_unpacked(body, off, entry_count, has_cmdlines)
    except Exception:
        return {"error": "trailer_crc_mismatch"}

    entries = []
    for e in raw_entries:
        rss_kb = e["_raw_rss"] * page_kb if scaled_rss else e["_raw_rss"]
        entries.append(
            {
                "pid": e["pid"],
                "ppid": e["ppid"],
                "state": e["state"],
                "rss_kb": rss_kb,
                "start_time": boot_time + e["start_off"],
                "name": e["name"],
                "cmdline": e["cmdline"],
            }
        )

    return {
        "version": VERSION,
        "flags": {
            "has_cmdlines": has_cmdlines,
            "delta_pids": delta_pids,
            "scaled_rss": scaled_rss,
        },
        "page_kb": page_kb,
        "entry_count": entry_count,
        "base_pid": base_pid,
        "boot_time": boot_time,
        "entries": entries,
    }


def encode(doc: dict) -> bytes:
    entries = doc["entries"]
    if doc["entry_count"] != len(entries):
        raise ValueError("entry_count does not match entries")

    flags = doc["flags"]
    has_cmdlines = bool(flags["has_cmdlines"])
    delta_pids = bool(flags["delta_pids"])
    scaled_rss = bool(flags["scaled_rss"])
    page_kb = int(doc["page_kb"])
    if not (1 <= page_kb <= 255):
        raise ValueError("page_kb out of u8 range")
    base_pid = int(doc["base_pid"])
    boot_time = int(doc["boot_time"])

    flag_byte = 0
    if has_cmdlines:
        flag_byte |= FLAG_HAS_CMDLINES
    if delta_pids:
        flag_byte |= FLAG_DELTA_PIDS
    if scaled_rss:
        flag_byte |= FLAG_SCALED_RSS

    # Normalise each entry into internal raw fields (raw rss + signed start_off).
    norm = []
    for entry in entries:
        rss_kb = int(entry["rss_kb"])
        raw_rss = rss_kb // page_kb if scaled_rss else rss_kb
        if raw_rss * (page_kb if scaled_rss else 1) != rss_kb:
            raise ValueError("rss_kb not divisible by page_kb")
        if not (0 <= raw_rss <= 0xFFFF):
            raise ValueError("rss out of u16 range")
        start_off = int(entry["start_time"]) - boot_time
        if not (-(1 << 31) <= start_off < (1 << 31)):
            raise ValueError("start offset out of i32 range")
        name = entry["name"].encode("ascii")
        if len(name) > 255:
            raise ValueError("name too long")
        norm.append(
            {
                "pid": int(entry["pid"]),
                "ppid": int(entry["ppid"]),
                "state": entry["state"],
                "_raw_rss": raw_rss,
                "start_off": start_off,
                "name": entry["name"],
                "cmdline": entry["cmdline"],
            }
        )

    body = bytearray()
    body.extend(MAGIC)
    body.append(VERSION)
    body.append(flag_byte)
    body.append(page_kb)
    body.extend(struct.pack("<H", len(entries)))
    body.extend(struct.pack("<I", base_pid & 0xFFFFFFFF))
    body.extend(struct.pack("<Q", boot_time & 0xFFFFFFFFFFFFFFFF))
    body.extend(b"\x00\x00")

    if delta_pids:
        _encode_packed(body, norm, base_pid)
    else:
        _encode_unpacked(body, norm, has_cmdlines)

    body.extend(struct.pack("<I", zlib.crc32(bytes(body)) & 0xFFFFFFFF))
    return bytes(body)


def main() -> int:
    argv = sys.argv
    if len(argv) == 2:
        with open(argv[1], "rb") as fh:
            result = decode(fh.read())
        sys.stdout.write(json.dumps(result))
        sys.stdout.write("\n")
        return 0
    if len(argv) == 3:
        with open(argv[1], "r", encoding="utf-8") as fh:
            doc = json.load(fh)
        with open(argv[2], "wb") as fh:
            fh.write(encode(doc))
        return 0
    sys.stderr.write("usage: decode.py <capture> | encode.py <doc.json> <out>\n")
    return 2


if __name__ == "__main__":
    sys.exit(main())
