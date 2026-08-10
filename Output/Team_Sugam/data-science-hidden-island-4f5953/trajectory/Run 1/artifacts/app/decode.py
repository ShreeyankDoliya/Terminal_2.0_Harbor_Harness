import sys
import json
import struct

MAGIC = b"PARQM"
VERSION = 4
CK_MOD = 65519
CK_A0 = 43
CK_B0 = 113


class LengthMismatch(Exception):
    def __init__(self, column):
        self.column = column


def reject(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.exit(0)


def read_uvarint(buf, i):
    shift = 0
    res = 0
    while True:
        c = buf[i]
        i += 1
        res |= (c & 0x7F) << shift
        if not (c & 0x80):
            break
        shift += 7
    return res, i


def read_svarint(buf, i):
    # signed LEB128 (not zig-zag)
    shift = 0
    res = 0
    while True:
        c = buf[i]
        i += 1
        res |= (c & 0x7F) << shift
        shift += 7
        if not (c & 0x80):
            if c & 0x40:
                res |= -1 << shift
            break
    return res, i


class BitReader:
    """MSB-first bit reader over a byte string."""

    def __init__(self, data):
        self.data = data
        self.pos = 0  # bit position

    def read(self, width):
        v = 0
        for _ in range(width):
            byte = self.data[self.pos >> 3]
            bit = (byte >> (7 - (self.pos & 7))) & 1
            v = (v << 1) | bit
            self.pos += 1
        return v


def present_flags(bitmap, row_count):
    # MSB-first bit order; bit value 0 means present.
    flags = []
    for r in range(row_count):
        byte = bitmap[r >> 3]
        bit = (byte >> (7 - (r & 7))) & 1
        flags.append(bit == 0)
    return flags


def decode_bool_bits(data, n):
    # MSB-first, bit set means true
    vals = []
    for k in range(n):
        byte = data[k >> 3]
        bit = (byte >> (7 - (k & 7))) & 1
        vals.append(bit == 1)
    return vals


def decode_int_plain(block, off, n, dlen, col):
    need = n * 4
    if off + need != dlen:
        raise LengthMismatch(col)
    vals = []
    for k in range(n):
        vals.append(struct.unpack_from("<i", block, off + k * 4)[0])
    return vals


def decode_int_rle(block, off, n, dlen, col):
    vals = []
    i = off
    end = dlen
    try:
        while len(vals) < n:
            if i >= end:
                raise LengthMismatch(col)
            run, i = read_uvarint(block, i)
            val, i = read_svarint(block, i)
            length = run + 1
            vals.extend([val] * length)
    except IndexError:
        raise LengthMismatch(col)
    if len(vals) != n or i != end:
        raise LengthMismatch(col)
    return vals


def decode_dict(block, off, n, dlen, col, typ):
    i = off
    try:
        count = struct.unpack_from("<H", block, i)[0]
        i += 2
        entries = []
        if typ == 0:
            for _ in range(count):
                entries.append(struct.unpack_from("<i", block, i)[0])
                i += 4
        else:
            for _ in range(count):
                ln = block[i]
                i += 1
                entries.append(block[i:i + ln].decode("latin1"))
                i += ln
    except (IndexError, struct.error):
        raise LengthMismatch(col)
    width = count.bit_length()
    leftover = dlen - i
    if leftover < 0:
        raise LengthMismatch(col)
    if (n * width + 7) // 8 != leftover:
        raise LengthMismatch(col)
    br = BitReader(block[i:dlen])
    vals = []
    for _ in range(n):
        idx = br.read(width)
        if idx >= count:
            raise LengthMismatch(col)
        vals.append(entries[idx])
    return vals


def decode_bool_plain(block, off, n, dlen, col):
    need = (n + 7) // 8
    if off + need != dlen:
        raise LengthMismatch(col)
    return decode_bool_bits(block[off:], n)


def scatter(values, present):
    # place stored values into present positions, None elsewhere
    out = []
    it = iter(values)
    for p in present:
        out.append(next(it) if p else None)
    return out


TYPE_NAMES = {0: "i32", 1: "bool", 2: "str"}
VALID = {0: (0, 1, 2), 1: (0,), 2: (2,)}


def main():
    if len(sys.argv) < 2:
        sys.exit(1)
    with open(sys.argv[1], "rb") as f:
        d = f.read()

    # 1. magic
    if len(d) < 5 or d[0:5] != MAGIC:
        reject({"error": "bad_magic"})
    # 2. version
    version = d[5]
    if version != VERSION:
        reject({"error": "unsupported_version", "version": version})
    # 3. flags
    flags = struct.unpack_from("<H", d, 6)[0]
    if flags != 0:
        reject({"error": "reserved_flags_set", "flags": flags})
    # 4. trailer check
    if len(d) < 4:
        reject({"error": "trailer_check_mismatch"})
    a = CK_A0
    b = CK_B0
    for byte in d[:-4]:
        a += byte
        if a >= CK_MOD:
            a -= CK_MOD
        b += a
        if b >= CK_MOD:
            b -= CK_MOD
    stored = struct.unpack_from("<I", d, len(d) - 4)[0]
    if ((b << 16) | a) != stored:
        reject({"error": "trailer_check_mismatch"})

    try:
        return _decode_body(d)
    except SystemExit:
        raise
    except Exception:
        # Any structural corruption in a trailer-valid page: exit 0 gracefully.
        reject({"error": "column_length_mismatch", "column": 0})


def _decode_body(d):
    version = d[5]
    column_count = d[8]
    page_index = d[9]
    row_count = struct.unpack_from("<H", d, 10)[0]

    # parse descriptors
    i = 12
    cols = []
    for c in range(column_count):
        name_len = d[i]
        i += 1
        name = d[i:i + name_len].decode("latin1")
        i += name_len
        typ = d[i]
        enc = d[i + 1]
        cflags = d[i + 2]
        data_len = struct.unpack_from("<I", d, i + 3)[0]
        i += 7
        cols.append({"name": name, "type": typ, "enc": enc,
                     "cflags": cflags, "data_len": data_len})
    desc_end = i
    trailer_off = len(d) - 4

    # 5. unsupported_encoding (over every descriptor, before reading blocks)
    for c, col in enumerate(cols):
        allowed = VALID.get(col["type"])
        if allowed is None or col["enc"] not in allowed:
            reject({"error": "unsupported_encoding", "column": c,
                    "type": col["type"], "encoding": col["enc"]})

    # assign block offsets in reverse descriptor order
    offsets = {}
    off = desc_end
    for c in reversed(range(column_count)):
        offsets[c] = off
        off += cols[c]["data_len"]

    # 6. column_length_mismatch: decode each column, verify exact consumption.
    # blocks must tile the region exactly.
    if off != trailer_off:
        # find the offending column (first whose block exceeds region)
        for c in range(column_count):
            if offsets[c] + cols[c]["data_len"] > trailer_off:
                reject({"error": "column_length_mismatch", "column": c})
        reject({"error": "column_length_mismatch", "column": column_count - 1})

    out_cols = [None] * column_count
    try:
        for c in range(column_count):
            col = cols[c]
            start = offsets[c]
            dlen = col["data_len"]
            block = d[start:start + dlen]
            if len(block) != dlen:
                raise LengthMismatch(c)
            typ = col["type"]
            enc = col["enc"]
            nullable = bool(col["cflags"] & 1)
            j = 0
            present = None
            if nullable:
                bm = (row_count + 7) // 8
                if bm > dlen:
                    raise LengthMismatch(c)
                present = present_flags(block[:bm], row_count)
                n = sum(present)
                j = bm
            else:
                n = row_count

            if typ == 0 and enc == 0:
                stored_vals = decode_int_plain(block, j, n, dlen, c)
            elif typ == 0 and enc == 1:
                stored_vals = decode_int_rle(block, j, n, dlen, c)
            elif typ == 0 and enc == 2:
                stored_vals = decode_dict(block, j, n, dlen, c, 0)
            elif typ == 1 and enc == 0:
                stored_vals = decode_bool_plain(block, j, n, dlen, c)
            elif typ == 2 and enc == 2:
                stored_vals = decode_dict(block, j, n, dlen, c, 2)
            else:
                raise LengthMismatch(c)

            if nullable:
                values = scatter(stored_vals, present)
            else:
                values = list(stored_vals)

            out_cols[c] = {
                "name": col["name"],
                "type": TYPE_NAMES[typ],
                "values": values,
            }
    except LengthMismatch as e:
        reject({"error": "column_length_mismatch", "column": e.column})

    result = {
        "version": version,
        "page_index": page_index,
        "row_count": row_count,
        "columns": out_cols,
    }
    sys.stdout.write(json.dumps(result) + "\n")
    sys.exit(0)


if __name__ == "__main__":
    main()
