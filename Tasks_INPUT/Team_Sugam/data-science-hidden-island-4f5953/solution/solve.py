"""Reference PARQM decoder.  Delivered to /app/decode.py by solve.sh.

Reads one page, prints one JSON object, exits zero.  Standard library only,
no access to /app/data at run time, no state carried between invocations."""
from __future__ import annotations

import json
import struct
import sys

MAGIC = b"PARQM"
VERSION = 4
HEADER_SIZE = 12
CHECK_SIZE = 4
FLAG_RESERVED_MASK = 0xFFFF
TYPE_I32 = 0
TYPE_BOOL = 1
TYPE_STR = 2
TYPE_NAMES = {TYPE_I32: "i32", TYPE_BOOL: "bool", TYPE_STR: "str"}
ENC_PLAIN = 0
ENC_RLE = 1
ENC_DICT = 2
VALID_COMBOS = {
    TYPE_I32: (ENC_PLAIN, ENC_RLE, ENC_DICT),
    TYPE_BOOL: (ENC_PLAIN,),
    TYPE_STR: (ENC_DICT,),
}
FLAG_NULLABLE = 0x01
CHECK_MOD = 65519
CHECK_INIT_A = 0x2B
CHECK_INIT_B = 0x71
_COLUMN_STEMS = ("split", "fold", "run", "eval", "probe", "batch", "trial", "sweep")
_COLUMN_LEAVES = ("id", "score_q", "label", "passed", "bucket", "tag", "seed")
_STRING_POOL = ("alpha", "bravo", "charlie", "delta", "echo", "foxtrot",
                "golf", "hotel", "india", "juliet")
SAMPLE_SPECS = [
    {"page_index": 0, "rows": 4, "columns": [{"type": 0, "encoding": 0}]},
    {"page_index": 0, "rows": 1, "columns": [{"type": 0, "encoding": 0}]},
    {"page_index": 1, "rows": 9, "columns": [{"type": 1, "encoding": 0}]},
    {"page_index": 2, "rows": 20, "columns": [{"type": 0, "encoding": 0, "nulls": 35}]},
    {"page_index": 0, "rows": 12, "columns": [{"type": 0, "encoding": 0}]},
    {"page_index": 3, "rows": 16, "columns": [{"type": 1, "encoding": 0, "nulls": 25}]},
]
CHALLENGE_SPECS = [
    {"page_index": 0, "rows": 40, "columns": [{"type": 0, "encoding": 0},
                                              {"type": 1, "encoding": 0}]},
    {"page_index": 1, "rows": 64, "columns": [{"type": 0, "encoding": 1, "run": 7}]},
    {"page_index": 2, "rows": 50, "columns": [{"type": 2, "encoding": 2, "cardinality": 6},
                                              {"type": 0, "encoding": 2, "cardinality": 3}]},
    {"page_index": 3, "rows": 33, "columns": [{"type": 1, "encoding": 0, "nulls": 40},
                                              {"type": 2, "encoding": 2, "cardinality": 10, "nulls": 25},
                                              {"type": 0, "encoding": 0}]},
    {"page_index": 0, "rows": 200, "columns": [{"type": 0, "encoding": 1, "run": 20, "nulls": 15},
                                               {"type": 0, "encoding": 0}]},
]
EVAL_SPECS = [
    {"page_index": 0, "rows": 5, "columns": [{"type": 0, "encoding": 0}]},
    {"page_index": 1, "rows": 48, "columns": [{"type": 0, "encoding": 0, "nulls": 35}]},
    {"page_index": 2, "rows": 60, "columns": [{"type": 0, "encoding": 1, "run": 6}]},
    {"page_index": 3, "rows": 45, "columns": [{"type": 2, "encoding": 2, "cardinality": 5}]},
    {"page_index": 0, "rows": 30, "columns": [{"type": 0, "encoding": 2, "cardinality": 2}]},
    {"page_index": 1, "rows": 17, "columns": [{"type": 1, "encoding": 0},
                                              {"type": 0, "encoding": 0}]},
    {"page_index": 2, "rows": 1, "columns": [{"type": 0, "encoding": 0},
                                             {"type": 2, "encoding": 2, "cardinality": 1}]},
    {"page_index": 4, "rows": 24, "columns": [{"type": 0, "encoding": 0, "nulls": "all"}]},
    {"page_index": 5, "rows": 100, "columns": [{"type": 1, "encoding": 0, "nulls": 20},
                                               {"type": 0, "encoding": 1, "run": 9, "nulls": 30},
                                               {"type": 2, "encoding": 2, "cardinality": 8},
                                               {"type": 0, "encoding": 2, "cardinality": 6, "nulls": 10}]},
    {"page_index": 6, "rows": 300, "columns": [{"type": 0, "encoding": 1, "run": 25},
                                               {"type": 2, "encoding": 2, "cardinality": 9, "nulls": 45}]},
]


def page_check(data: bytes) -> int:
    a = CHECK_INIT_A
    b = CHECK_INIT_B
    for byte in data:
        a = (a + byte) % CHECK_MOD
        b = (b + a) % CHECK_MOD
    return ((b << 16) | a) & 0xFFFFFFFF


def varint_decode(data: bytes, off: int):
    value = 0
    shift = 0
    while True:
        byte = data[off]
        off += 1
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return value, off
        shift += 7


def svarint_decode(data: bytes, off: int):
    raw, off = varint_decode(data, off)
    magnitude = raw >> 1
    return (-magnitude if raw & 1 else magnitude), off


def unpack_msb(payload: bytes, width: int, count: int):
    mask = (1 << width) - 1
    acc = 0
    nbits = 0
    pos = 0
    out = []
    for _ in range(count):
        while nbits < width:
            acc = (acc << 8) | payload[pos]
            pos += 1
            nbits += 8
        out.append((acc >> (nbits - width)) & mask)
        nbits -= width
        acc &= (1 << nbits) - 1
    return out


def index_width(dict_count: int) -> int:
    """One more code point than the entry count is addressable, so a two-entry
    dictionary needs two bits, not one."""
    width = 1
    while (1 << width) < dict_count + 1:
        width += 1
    return width


def bitmap_len(rows: int) -> int:
    return (rows + 7) // 8


def _parse_block(block: bytes, type_code: int, encoding: int, nullable: bool, row_count: int):
    off = 0
    mask = None
    if nullable:
        size = bitmap_len(row_count)
        bitmap = block[:size]
        off = size
        mask = [((bitmap[i // 8] >> (7 - (i % 8))) & 1) == 0 for i in range(row_count)]
    present_count = row_count if mask is None else sum(1 for flag in mask if flag)

    if type_code == TYPE_BOOL:
        size = bitmap_len(present_count)
        present = [bit == 1 for bit in unpack_msb(block[off:off + size], 1, present_count)]
        off += size
    elif type_code == TYPE_STR:
        (dict_count,) = struct.unpack("<H", block[off:off + 2])
        off += 2
        dictionary = []
        for _ in range(dict_count):
            length = block[off]
            off += 1
            dictionary.append(block[off:off + length].decode("ascii"))
            off += length
        width = index_width(dict_count)
        size = (present_count * width + 7) // 8
        present = [dictionary[i] for i in unpack_msb(block[off:off + size], width, present_count)]
        off += size
    elif encoding == ENC_PLAIN:
        present = [struct.unpack("<i", block[off + i * 4:off + i * 4 + 4])[0] for i in range(present_count)]
        off += 4 * present_count
    elif encoding == ENC_RLE:
        present = []
        while len(present) < present_count:
            length, off = varint_decode(block, off)
            value, off = svarint_decode(block, off)
            present.extend([value] * (length + 1))
    else:
        (dict_count,) = struct.unpack("<H", block[off:off + 2])
        off += 2
        dictionary = [struct.unpack("<i", block[off + i * 4:off + i * 4 + 4])[0] for i in range(dict_count)]
        off += 4 * dict_count
        width = index_width(dict_count)
        size = (present_count * width + 7) // 8
        present = [dictionary[i] for i in unpack_msb(block[off:off + size], width, present_count)]
        off += size

    if mask is None:
        values = list(present)
    else:
        values = []
        cursor = 0
        for flag in mask:
            if flag:
                values.append(present[cursor])
                cursor += 1
            else:
                values.append(None)
    return values, off


def decode(data: bytes) -> dict:
    if len(data) < 5 or data[:5] != MAGIC:
        return {"error": "bad_magic"}
    if len(data) < 6 or data[5] != VERSION:
        return {"error": "unsupported_version", "version": data[5] if len(data) >= 6 else 0}
    if len(data) < 8:
        return {"error": "trailer_check_mismatch"}
    (flags,) = struct.unpack("<H", data[6:8])
    if flags & FLAG_RESERVED_MASK:
        return {"error": "reserved_flags_set", "flags": flags}
    if len(data) < HEADER_SIZE + CHECK_SIZE:
        return {"error": "trailer_check_mismatch"}
    prefix = data[:-CHECK_SIZE]
    (given,) = struct.unpack("<I", data[-CHECK_SIZE:])
    if page_check(prefix) != given:
        return {"error": "trailer_check_mismatch"}

    column_count = data[8]
    page_index = data[9]
    (row_count,) = struct.unpack("<H", data[10:12])

    off = HEADER_SIZE
    descriptors = []
    for _ in range(column_count):
        name_len = data[off]
        off += 1
        name = data[off:off + name_len].decode("ascii")
        off += name_len
        type_code = data[off]
        encoding = data[off + 1]
        col_flags = data[off + 2]
        (data_len,) = struct.unpack("<I", data[off + 3:off + 7])
        off += 7
        descriptors.append((name, type_code, encoding, col_flags, data_len))

    for index, (_, type_code, encoding, _, _) in enumerate(descriptors):
        if type_code not in VALID_COMBOS or encoding not in VALID_COMBOS[type_code]:
            return {"error": "unsupported_encoding", "column": index,
                    "type": type_code, "encoding": encoding}

    blocks = {}
    for index in reversed(range(column_count)):
        data_len = descriptors[index][4]
        blocks[index] = data[off:off + data_len]
        off += data_len

    columns = []
    for index, (name, type_code, encoding, col_flags, data_len) in enumerate(descriptors):
        values, consumed = _parse_block(blocks[index], type_code, encoding,
                                        bool(col_flags & FLAG_NULLABLE), row_count)
        if consumed != data_len:
            return {"error": "column_length_mismatch", "column": index}
        columns.append({"name": name, "type": TYPE_NAMES[type_code], "values": values})

    return {"version": VERSION, "page_index": page_index,
            "row_count": row_count, "columns": columns}


def main() -> int:
    with open(sys.argv[1], "rb") as fh:
        result = decode(fh.read())
    sys.stdout.write(json.dumps(result))
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
