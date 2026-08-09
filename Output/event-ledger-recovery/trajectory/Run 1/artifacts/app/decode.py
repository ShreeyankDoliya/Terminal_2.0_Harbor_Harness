"""Reference decoder and encoder for the ELDG event-ledger format.

Deployed at oracle time as both /app/decode.py and /app/encode.py (same file, two
symlinks/copies). Dispatch by argv length: 2 args = decode a .eldg to JSON on
stdout, 3 args = encode a JSON document back to a .eldg file. Stdlib only.

Round-trip invariant (load-bearing): decode(bytes) must emit every field that
encode() needs to rebuild the same bytes. Public JSON therefore carries the
full actor list, the full explicit-extras category list, the base_time_ns, and
each event's absolute time_ns (not the wire delta). Encode reverses the
projection back into LEB128 varints + per-actor seq + trailer CRC.
"""

from __future__ import annotations

import json
import struct
import sys
import zlib
from typing import Any


# ---------------------------------------------------------------------------
# Format constants (documented in environment/data/ELDG-v1.0-DRAFT.md).
# ---------------------------------------------------------------------------

MAGIC = b"ELDG"
VERSION = 1
HEADER_SIZE = 16     # magic(4) + version(1) + flags(1) + event_count(2) + base_time_ns(8)
TRAILER_SIZE = 4     # zlib.crc32 over everything preceding it, LE

FLAG_HAS_METADATA = 0x01
FLAG_INCREMENTAL_TABLES = 0x02  # extras arrive in first-use order (spec §5, redacted)

# Kind byte in each event → human-readable label.
KIND_NAMES = {
    0: "login",
    1: "logout",
    2: "access",
    3: "modify",
    4: "alert",
}
KIND_IDS = {v: k for k, v in KIND_NAMES.items()}

# Built-in categories.  Indices 0..2 always resolve to these names; extras start
# at index 3.  This is spec §5 and is REDACTED in the shipped DRAFT.md — an
# honest agent has to infer it from the field/eval captures.
BUILTIN_CATEGORIES = ("auth", "data", "system")


# ---------------------------------------------------------------------------
# LEB128 unsigned varint (little-endian, continuation bit = high bit).
# ---------------------------------------------------------------------------

def _read_uvarint(buf: bytes, pos: int) -> tuple[int, int]:
    """Read one unsigned LEB128 varint starting at buf[pos].

    Returns (value, new_pos). Raises ValueError on truncation or overlong
    encoding (>10 continuation bytes = > 64-bit value).
    """
    value = 0
    shift = 0
    start = pos
    while True:
        if pos >= len(buf):
            raise ValueError("truncated varint")
        byte = buf[pos]
        pos += 1
        value |= (byte & 0x7F) << shift
        if (byte & 0x80) == 0:
            return value, pos
        shift += 7
        if shift >= 70:
            raise ValueError("varint overflow")


def _write_uvarint(value: int) -> bytes:
    """Emit one unsigned LEB128 varint. Value must be >= 0."""
    if value < 0:
        raise ValueError("uvarint requires non-negative value")
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


# ---------------------------------------------------------------------------
# Decode
# ---------------------------------------------------------------------------

def decode(data: bytes) -> dict[str, Any]:
    """Decode ELDG bytes into a public JSON document or an error dict.

    Error precedence (fixed):
      1. bad_magic              — first 4 bytes ≠ b"ELDG"
      2. unsupported_version    — version byte ≠ 1
      3. trailer_crc_mismatch   — u32 LE trailer ≠ zlib.crc32(prefix)
      4. truncated_ledger       — any read past end-of-buffer inside the body
    """
    if len(data) < HEADER_SIZE + TRAILER_SIZE:
        # Even a header-only ledger has 20 bytes; anything shorter cannot
        # be inspected safely.  Classify as bad_magic if the first bytes
        # don't match, else truncated.
        if len(data) < 4 or data[:4] != MAGIC:
            return {"error": "bad_magic"}
        return {"error": "truncated_ledger"}

    if data[:4] != MAGIC:
        return {"error": "bad_magic"}
    if data[4] != VERSION:
        return {"error": "unsupported_version"}

    trailer = int.from_bytes(data[-TRAILER_SIZE:], "little", signed=False)
    expected = zlib.crc32(data[:-TRAILER_SIZE])
    if trailer != expected:
        return {"error": "trailer_crc_mismatch"}

    flags_byte = data[5]
    has_metadata = bool(flags_byte & FLAG_HAS_METADATA)
    incremental = bool(flags_byte & FLAG_INCREMENTAL_TABLES)
    event_count = int.from_bytes(data[6:8], "little", signed=False)
    base_time_ns = int.from_bytes(data[8:16], "little", signed=False)

    try:
        pos = HEADER_SIZE

        # Optional metadata block.
        metadata: str | None = None
        if has_metadata:
            length, pos = _read_uvarint(data, pos)
            _bounds(pos + length, len(data) - TRAILER_SIZE)
            metadata = data[pos:pos + length].decode("utf-8")
            pos += length

        # Actor table.
        actor_count, pos = _read_uvarint(data, pos)
        actors: list[str] = []
        for _ in range(actor_count):
            name_len, pos = _read_uvarint(data, pos)
            _bounds(pos + name_len, len(data) - TRAILER_SIZE)
            actors.append(data[pos:pos + name_len].decode("utf-8"))
            pos += name_len

        # Category table (extras only; built-ins are implicit).
        extra_count, pos = _read_uvarint(data, pos)
        extra_categories: list[str] = []
        for _ in range(extra_count):
            name_len, pos = _read_uvarint(data, pos)
            _bounds(pos + name_len, len(data) - TRAILER_SIZE)
            extra_categories.append(data[pos:pos + name_len].decode("utf-8"))
            pos += name_len

        full_categories = list(BUILTIN_CATEGORIES) + list(extra_categories)

        # Events.
        events: list[dict[str, Any]] = []
        cumulative_delta = 0
        for _ in range(event_count):
            delta, pos = _read_uvarint(data, pos)
            cumulative_delta += delta

            actor_index, pos = _read_uvarint(data, pos)
            if actor_index >= len(actors):
                return {"error": "truncated_ledger"}

            category_index, pos = _read_uvarint(data, pos)
            if category_index >= len(full_categories):
                return {"error": "truncated_ledger"}

            _bounds(pos + 3, len(data) - TRAILER_SIZE)
            seq = int.from_bytes(data[pos:pos + 2], "little", signed=False)
            pos += 2
            kind_id = data[pos]
            pos += 1
            if kind_id not in KIND_NAMES:
                return {"error": "truncated_ledger"}

            payload_len, pos = _read_uvarint(data, pos)
            _bounds(pos + payload_len, len(data) - TRAILER_SIZE)
            payload = data[pos:pos + payload_len].decode("utf-8")
            pos += payload_len

            events.append({
                "time_ns": base_time_ns + cumulative_delta,
                "actor": actors[actor_index],
                "actor_index": actor_index,
                "category": full_categories[category_index],
                "category_index": category_index,
                "seq": seq,
                "kind": KIND_NAMES[kind_id],
                "payload": payload,
            })

        if pos != len(data) - TRAILER_SIZE:
            # Extra trailing bytes before the trailer indicate a malformed body.
            return {"error": "truncated_ledger"}

    except (ValueError, UnicodeDecodeError, IndexError):
        return {"error": "truncated_ledger"}

    return {
        "version": VERSION,
        "flags": {"has_metadata": has_metadata, "incremental_tables": incremental},
        "metadata": metadata,
        "base_time_ns": base_time_ns,
        "event_count": event_count,
        "actors": actors,
        "extra_categories": extra_categories,
        "events": events,
    }


def _bounds(need: int, limit: int) -> None:
    """Raise if `need` reaches beyond `limit` (used as a guard inside decode)."""
    if need > limit:
        raise ValueError("truncated section")


# ---------------------------------------------------------------------------
# Encode
# ---------------------------------------------------------------------------

def encode(doc: dict[str, Any]) -> bytes:
    """Serialize a public JSON document (as emitted by decode) back to ELDG.

    Byte-exact inverse of decode() for any well-formed document produced by
    decode().  Consumes doc['base_time_ns'] and reconstructs the per-event
    time_delta_ns as time_ns - previous_time.
    """
    flags = doc.get("flags", {})
    has_metadata = bool(flags.get("has_metadata", False))
    incremental = bool(flags.get("incremental_tables", False))
    flags_byte = 0
    if has_metadata:
        flags_byte |= FLAG_HAS_METADATA
    if incremental:
        flags_byte |= FLAG_INCREMENTAL_TABLES

    actors = list(doc.get("actors", []))
    extras = list(doc.get("extra_categories", []))
    events = list(doc.get("events", []))
    base_time_ns = int(doc["base_time_ns"])

    body = bytearray()

    if has_metadata:
        payload = doc.get("metadata", "") or ""
        raw = payload.encode("utf-8")
        body += _write_uvarint(len(raw))
        body += raw

    body += _write_uvarint(len(actors))
    for name in actors:
        raw = name.encode("utf-8")
        body += _write_uvarint(len(raw))
        body += raw

    body += _write_uvarint(len(extras))
    for name in extras:
        raw = name.encode("utf-8")
        body += _write_uvarint(len(raw))
        body += raw

    previous_time = base_time_ns
    for event in events:
        absolute = int(event["time_ns"])
        delta = absolute - previous_time
        if delta < 0:
            raise ValueError("events must be monotonic non-decreasing in time_ns")
        previous_time = absolute
        body += _write_uvarint(delta)
        body += _write_uvarint(int(event["actor_index"]))
        body += _write_uvarint(int(event["category_index"]))
        body += int(event["seq"]).to_bytes(2, "little", signed=False)
        body += bytes([KIND_IDS[event["kind"]]])
        payload = event["payload"].encode("utf-8")
        body += _write_uvarint(len(payload))
        body += payload

    header = bytearray()
    header += MAGIC
    header += bytes([VERSION, flags_byte])
    header += len(events).to_bytes(2, "little", signed=False)
    header += base_time_ns.to_bytes(8, "little", signed=False)

    prefix = bytes(header) + bytes(body)
    crc = zlib.crc32(prefix).to_bytes(4, "little", signed=False)
    return prefix + crc


# ---------------------------------------------------------------------------
# CLI dispatch (harbor invokes /app/decode.py or /app/encode.py).
# ---------------------------------------------------------------------------

def _usage() -> None:
    sys.stderr.write(
        "usage:\n"
        "  decode: python3 decode.py <path.eldg>\n"
        "  encode: python3 encode.py <path.eldg> <output.eldg>\n"
    )


def main(argv: list[str]) -> int:
    if len(argv) == 2:
        # Decode mode.
        try:
            data = open(argv[1], "rb").read()
        except OSError as exc:
            sys.stderr.write(f"cannot read {argv[1]}: {exc}\n")
            return 2
        doc = decode(data)
        sys.stdout.write(json.dumps(doc))
        sys.stdout.write("\n")
        return 0
    if len(argv) == 3:
        # Encode mode: read a JSON doc from argv[1], write bytes to argv[2].
        try:
            with open(argv[1], "r", encoding="utf-8") as fh:
                doc = json.load(fh)
        except OSError as exc:
            sys.stderr.write(f"cannot read {argv[1]}: {exc}\n")
            return 2
        try:
            data = encode(doc)
        except (KeyError, ValueError) as exc:
            sys.stderr.write(f"encode error: {exc}\n")
            return 2
        with open(argv[2], "wb") as fh:
            fh.write(data)
        return 0
    _usage()
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
