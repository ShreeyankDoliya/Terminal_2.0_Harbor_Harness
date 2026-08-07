"""Reference decoder + encoder for the MICRO v1 bytecode container format.

This single file installs itself at both ``/app/decode.py`` and
``/app/encode.py`` (see ``solve.sh``). It dispatches on argument count:

    python3 solve.py <capture.mbin>            -> decode  (JSON to stdout, exit 0)
    python3 solve.py <doc.json> <output.mbin>  -> encode  (bytes to file, exit 0)

The runtime environment is Python 3.12 with only the standard library,
matching the constraint stated in the agent's instruction.md. The agent's
version of the file will have no access to /app/data or /tests/ at run
time; this reference implementation obeys the same constraint.
"""

from __future__ import annotations

import json
import struct
import sys
import zlib

MAGIC = b"MICRO"
VERSION = 1
HEADER_SIZE = 16
TRAILER_SIZE = 4
FLAG_HAS_LABELS = 0x01
FLAG_PACKED = 0x02

OPCODE_NAMES = {0: "NOP", 1: "LOAD", 2: "STORE", 3: "CALL", 4: "RET", 5: "JUMP", 6: "BRANCH"}
OPCODE_CODES = {v: k for k, v in OPCODE_NAMES.items()}

KIND_NAMES = {0: "IMM", 1: "REG", 2: "MEM", 3: "LABEL_REF"}
KIND_CODES = {v: k for k, v in KIND_NAMES.items()}


class _StructuralError(Exception):
    """Raised anywhere in parsing to signal the CRC-slot recovery path (§5)."""


def _zigzag_encode(x: int) -> int:
    x = x & 0xFFFFFFFF
    if x & 0x80000000:
        x -= 0x100000000
    return ((x << 1) ^ (x >> 31)) & 0xFFFFFFFF


def _zigzag_decode(u: int) -> int:
    return (u >> 1) ^ -(u & 1)


def _leb128_encode(u: int) -> bytes:
    out = bytearray()
    while True:
        byte = u & 0x7F
        u >>= 7
        if u == 0:
            out.append(byte)
            return bytes(out)
        out.append(byte | 0x80)


def _leb128_decode(data: bytes, off: int) -> tuple[int, int]:
    result = 0
    shift = 0
    start = off
    while True:
        if off >= len(data):
            raise _StructuralError("leb128 truncated")
        if off - start > 5:
            raise _StructuralError("leb128 too long for u32")
        b = data[off]
        off += 1
        result |= (b & 0x7F) << shift
        if not (b & 0x80):
            return result & 0xFFFFFFFF, off
        shift += 7


def _varint_encode_signed(x: int) -> bytes:
    return _leb128_encode(_zigzag_encode(x))


def _varint_decode_signed(data: bytes, off: int) -> tuple[int, int]:
    u, off = _leb128_decode(data, off)
    return _zigzag_decode(u), off


def _read_operand_unpacked(data: bytes, off: int) -> tuple[dict, int]:
    if off + 5 > len(data):
        raise _StructuralError("operand truncated")
    kind_code = data[off]
    if kind_code not in KIND_NAMES:
        raise _StructuralError(f"invalid operand kind {kind_code}")
    (value,) = struct.unpack("<i", data[off + 1 : off + 5])
    return {"kind": KIND_NAMES[kind_code], "value": value}, off + 5


def _read_operand_packed(data: bytes, off: int) -> tuple[dict, int]:
    if off >= len(data):
        raise _StructuralError("operand kind truncated")
    kind_code = data[off]
    off += 1
    if kind_code not in KIND_NAMES:
        raise _StructuralError(f"invalid operand kind {kind_code}")
    value, off = _varint_decode_signed(data, off)
    return {"kind": KIND_NAMES[kind_code], "value": value}, off


def _decode_body_unpacked(data: bytes, off: int, count: int, has_labels: bool) -> list[dict]:
    instructions: list[dict] = []
    for _ in range(count):
        if off >= len(data):
            raise _StructuralError("opcode truncated")
        opcode_code = data[off]
        off += 1
        if opcode_code not in OPCODE_NAMES:
            raise _StructuralError(f"invalid opcode {opcode_code}")
        if off + 4 > len(data):
            raise _StructuralError("addr_off truncated")
        (addr_off,) = struct.unpack("<i", data[off : off + 4])
        off += 4
        if off >= len(data):
            raise _StructuralError("operand_count truncated")
        operand_count = data[off]
        off += 1
        if operand_count > 4:
            raise _StructuralError(f"operand_count {operand_count} > 4")
        operands: list[dict] = []
        for _ in range(operand_count):
            op, off = _read_operand_unpacked(data, off)
            operands.append(op)
        label = None
        if has_labels:
            if off >= len(data):
                raise _StructuralError("label_len truncated")
            label_len = data[off]
            off += 1
            if off + label_len > len(data):
                raise _StructuralError("label truncated")
            try:
                label = data[off : off + label_len].decode("ascii")
            except UnicodeDecodeError as exc:
                raise _StructuralError(f"non-ascii label: {exc}")
            off += label_len
        instructions.append({
            "opcode": OPCODE_NAMES[opcode_code],
            "addr_off": addr_off,
            "operands": operands,
            "label": label,
        })
    if off != len(data):
        raise _StructuralError(f"trailing bytes after last instruction: {len(data) - off}")
    return instructions


def _decode_body_packed(data: bytes, off: int, count: int, has_labels: bool) -> list[dict]:
    instructions: list[dict] = []
    prev_opcode_code: int | None = None
    prev_label = b""
    for i in range(count):
        if off >= len(data):
            raise _StructuralError("control byte truncated")
        control = data[off]
        off += 1
        if control == 0x80:
            if i == 0 or prev_opcode_code is None:
                raise _StructuralError("0x80 control byte on first instruction has no previous opcode")
            opcode_code = prev_opcode_code
        elif control == 0x00:
            if off >= len(data):
                raise _StructuralError("opcode truncated after 0x00 control")
            opcode_code = data[off]
            off += 1
            if opcode_code not in OPCODE_NAMES:
                raise _StructuralError(f"invalid opcode {opcode_code}")
        else:
            raise _StructuralError(f"invalid control byte {control:#x}")
        addr_off, off = _varint_decode_signed(data, off)
        if off >= len(data):
            raise _StructuralError("operand_count truncated")
        operand_count = data[off]
        off += 1
        if operand_count > 4:
            raise _StructuralError(f"operand_count {operand_count} > 4")
        operands: list[dict] = []
        for _ in range(operand_count):
            op, off = _read_operand_packed(data, off)
            operands.append(op)
        label = None
        if has_labels:
            if off + 2 > len(data):
                raise _StructuralError("packed label header truncated")
            shared = data[off]
            suffix_len = data[off + 1]
            off += 2
            if i == 0 and shared != 0:
                raise _StructuralError("packed label shared>0 on first instruction")
            if shared > len(prev_label):
                raise _StructuralError(f"packed label shared {shared} exceeds prev {len(prev_label)}")
            if off + suffix_len > len(data):
                raise _StructuralError("packed label suffix truncated")
            suffix = data[off : off + suffix_len]
            off += suffix_len
            full = prev_label[:shared] + suffix
            try:
                label = full.decode("ascii")
            except UnicodeDecodeError as exc:
                raise _StructuralError(f"non-ascii label: {exc}")
            prev_label = full
        instructions.append({
            "opcode": OPCODE_NAMES[opcode_code],
            "addr_off": addr_off,
            "operands": operands,
            "label": label,
        })
        prev_opcode_code = opcode_code
    if off != len(data):
        raise _StructuralError(f"trailing bytes after last instruction: {len(data) - off}")
    return instructions


def decode(data: bytes) -> dict:
    if len(data) < 5 or data[:5] != MAGIC:
        return {"error": "bad_magic"}
    if len(data) < 6 or data[5] != VERSION:
        return {"error": "unsupported_version", "version": (data[5] if len(data) >= 6 else 0)}
    if len(data) < HEADER_SIZE + TRAILER_SIZE:
        return {"error": "trailer_crc_mismatch"}
    body, tail = data[:-TRAILER_SIZE], data[-TRAILER_SIZE:]
    (given_crc,) = struct.unpack("<I", tail)
    if zlib.crc32(body) & 0xFFFFFFFF != given_crc:
        return {"error": "trailer_crc_mismatch"}

    flags = data[6]
    instr_count = struct.unpack("<H", data[7:9])[0]
    base_addr = struct.unpack("<I", data[9:13])[0]
    has_labels = bool(flags & FLAG_HAS_LABELS)
    packed = bool(flags & FLAG_PACKED)

    try:
        if packed:
            instructions = _decode_body_packed(body, HEADER_SIZE, instr_count, has_labels)
        else:
            instructions = _decode_body_unpacked(body, HEADER_SIZE, instr_count, has_labels)
    except _StructuralError:
        return {"error": "trailer_crc_mismatch"}

    for entry in instructions:
        entry["abs_addr"] = (base_addr + entry["addr_off"]) & 0xFFFFFFFF

    ordered = []
    for entry in instructions:
        ordered.append({
            "opcode": entry["opcode"],
            "addr_off": entry["addr_off"],
            "abs_addr": entry["abs_addr"],
            "operands": entry["operands"],
            "label": entry["label"],
        })

    return {
        "version": VERSION,
        "flags": {"has_labels": has_labels, "packed": packed},
        "instr_count": instr_count,
        "base_addr": base_addr,
        "instructions": ordered,
    }


def _lcp_len(a: bytes, b: bytes) -> int:
    limit = min(len(a), len(b), 255)
    i = 0
    while i < limit and a[i] == b[i]:
        i += 1
    return i


def encode(doc: dict) -> bytes:
    flags = 0
    if doc["flags"]["has_labels"]:
        flags |= FLAG_HAS_LABELS
    if doc["flags"]["packed"]:
        flags |= FLAG_PACKED
    instructions = doc["instructions"]
    if doc["instr_count"] != len(instructions):
        raise ValueError(f"instr_count {doc['instr_count']} does not match len(instructions) {len(instructions)}")
    base_addr = int(doc["base_addr"]) & 0xFFFFFFFF

    body = bytearray()
    body.extend(MAGIC)
    body.append(VERSION)
    body.append(flags)
    body.extend(struct.pack("<H", len(instructions)))
    body.extend(struct.pack("<I", base_addr))
    body.extend(b"\x00\x00\x00")

    has_labels = bool(flags & FLAG_HAS_LABELS)
    packed = bool(flags & FLAG_PACKED)

    prev_opcode_code: int | None = None
    prev_label = b""

    for i, entry in enumerate(instructions):
        opcode_code = OPCODE_CODES[entry["opcode"]]
        addr_off = int(entry["addr_off"])
        operands = entry["operands"]
        if len(operands) > 4:
            raise ValueError(f"instruction {i} has operand_count {len(operands)} > 4")

        if packed:
            if i > 0 and opcode_code == prev_opcode_code:
                body.append(0x80)
            else:
                body.append(0x00)
                body.append(opcode_code)
            body.extend(_varint_encode_signed(addr_off))
        else:
            body.append(opcode_code)
            body.extend(struct.pack("<i", addr_off))

        body.append(len(operands))

        for op in operands:
            kind_code = KIND_CODES[op["kind"]]
            value = int(op["value"])
            if packed:
                body.append(kind_code)
                body.extend(_varint_encode_signed(value))
            else:
                body.append(kind_code)
                body.extend(struct.pack("<i", value))

        if has_labels:
            label = (entry.get("label") or "").encode("ascii")
            if len(label) > 255:
                raise ValueError(f"instruction {i} label longer than 255 bytes")
            if packed:
                shared = _lcp_len(prev_label, label) if i > 0 else 0
                suffix = label[shared:]
                body.append(shared)
                body.append(len(suffix))
                body.extend(suffix)
                prev_label = label
            else:
                body.append(len(label))
                body.extend(label)

        prev_opcode_code = opcode_code

    trailer = zlib.crc32(bytes(body)) & 0xFFFFFFFF
    body.extend(struct.pack("<I", trailer))
    return bytes(body)


def main() -> int:
    if len(sys.argv) == 2:
        with open(sys.argv[1], "rb") as fh:
            data = fh.read()
        sys.stdout.write(json.dumps(decode(data)))
        sys.stdout.write("\n")
        return 0
    if len(sys.argv) == 3:
        with open(sys.argv[1], "r") as fh:
            doc = json.load(fh)
        with open(sys.argv[2], "wb") as fh:
            fh.write(encode(doc))
        return 0
    sys.stderr.write("usage: solve.py <capture.mbin>  |  solve.py <doc.json> <output.mbin>\n")
    return 2


if __name__ == "__main__":
    sys.exit(main())
