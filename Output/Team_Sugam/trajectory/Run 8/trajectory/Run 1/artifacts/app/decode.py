#!/usr/bin/env python3
import sys, json, zlib

OPCODES = ["NOP", "LOAD", "STORE", "CALL", "RET", "JUMP", "BRANCH"]
KINDS = ["IMM", "REG", "MEM", "LABEL_REF"]


class StructError(Exception):
    pass


class Reader:
    def __init__(self, data, pos=0):
        self.data = data
        self.pos = pos

    def u8(self):
        if self.pos + 1 > len(self.data):
            raise StructError("eof")
        v = self.data[self.pos]
        self.pos += 1
        return v

    def i32(self):
        if self.pos + 4 > len(self.data):
            raise StructError("eof")
        v = int.from_bytes(self.data[self.pos:self.pos + 4], "little", signed=True)
        self.pos += 4
        return v

    def take(self, n):
        if self.pos + n > len(self.data):
            raise StructError("eof")
        b = self.data[self.pos:self.pos + n]
        self.pos += n
        return b

    def varint(self):
        # Unsigned LEB128 over the u32 two's-complement bit pattern,
        # reinterpreted as a signed 32-bit value.
        shift = 0
        result = 0
        while True:
            c = self.u8()
            result |= (c & 0x7F) << shift
            if not (c & 0x80):
                break
            shift += 7
            if shift > 35:
                raise StructError("varint_too_long")
        result &= 0xFFFFFFFF
        if result >= 0x80000000:
            result -= 0x100000000
        return result


def parse_unpacked(r, n, has_labels):
    instrs = []
    for _ in range(n):
        op = r.u8()
        if op >= len(OPCODES):
            raise StructError("opcode")
        addr_off = r.i32()
        oc = r.u8()
        if oc > 4:
            raise StructError("operand_count")
        operands = []
        for _ in range(oc):
            k = r.u8()
            if k >= len(KINDS):
                raise StructError("kind")
            val = r.i32()
            operands.append({"kind": KINDS[k], "value": val})
        label = None
        if has_labels:
            ll = r.u8()
            lb = r.take(ll)
            label = lb.decode("latin-1")
        instrs.append({
            "opcode": OPCODES[op],
            "addr_off": addr_off,
            "operands": operands,
            "label": label,
        })
    return instrs


def decode(data):
    # magic
    if len(data) < 5 or data[:5] != b"MICRO":
        return {"error": "bad_magic"}
    if len(data) < 6:
        # magic ok (5 bytes exactly), no version byte -> structural
        return {"error": "trailer_crc_mismatch"}
    version = data[5]
    if version != 1:
        return {"error": "unsupported_version", "version": version}
    # Need full header + trailer
    if len(data) < 16 + 4:
        return {"error": "trailer_crc_mismatch"}
    # CRC check over all bytes preceding trailer
    body = data[:-4]
    trailer = int.from_bytes(data[-4:], "little")
    if (zlib.crc32(body) & 0xFFFFFFFF) != trailer:
        return {"error": "trailer_crc_mismatch"}

    flags = data[6]
    if flags & 0xFC:
        return {"error": "trailer_crc_mismatch"}
    has_labels = bool(flags & 1)
    packed = bool(flags & 2)
    instr_count = int.from_bytes(data[7:9], "little")
    base_addr = int.from_bytes(data[9:13], "little")

    r = Reader(body, 16)
    try:
        if packed:
            instrs = parse_packed(r, instr_count, has_labels)
        else:
            instrs = parse_unpacked(r, instr_count, has_labels)
        # After parsing all instructions, must be exactly at end of body
        if r.pos != len(body):
            raise StructError("trailing")
    except StructError:
        return {"error": "trailer_crc_mismatch"}

    for ins in instrs:
        ins["abs_addr"] = (base_addr + ins["addr_off"]) & 0xFFFFFFFF
        # reorder keys to match example
    out_instrs = []
    for ins in instrs:
        out_instrs.append({
            "opcode": ins["opcode"],
            "addr_off": ins["addr_off"],
            "abs_addr": ins["abs_addr"],
            "operands": ins["operands"],
            "label": ins["label"],
        })
    return {
        "version": version,
        "flags": {"has_labels": has_labels, "packed": packed},
        "instr_count": instr_count,
        "base_addr": base_addr,
        "instructions": out_instrs,
    }


def parse_packed(r, n, has_labels):
    instrs = []
    prev_op = 0
    prev_full = ""
    for _ in range(n):
        flag = r.u8()
        if flag == 0x80:
            op = prev_op
        elif flag == 0x00:
            op = r.u8()
            if op >= len(OPCODES):
                raise StructError("opcode")
        else:
            raise StructError("flag")
        prev_op = op
        addr_off = r.varint()
        oc = r.u8()
        if oc > 4:
            raise StructError("operand_count")
        operands = []
        for _ in range(oc):
            k = r.u8()
            if k >= len(KINDS):
                raise StructError("kind")
            val = r.varint()
            operands.append({"kind": KINDS[k], "value": val})
        label = None
        if has_labels:
            tr = r.u8()
            ll = r.u8()
            suffix = r.take(ll).decode("latin-1")
            if tr > len(prev_full):
                raise StructError("frontcode")
            full = prev_full[:tr] + suffix
            prev_full = full
            label = full
        instrs.append({
            "opcode": OPCODES[op],
            "addr_off": addr_off,
            "operands": operands,
            "label": label,
        })
    return instrs


def main():
    if len(sys.argv) != 2:
        print(json.dumps({"error": "trailer_crc_mismatch"}))
        return
    try:
        with open(sys.argv[1], "rb") as f:
            data = f.read()
    except Exception:
        print(json.dumps({"error": "bad_magic"}))
        return
    try:
        result = decode(data)
    except Exception:
        result = {"error": "trailer_crc_mismatch"}
    sys.stdout.write(json.dumps(result) + "\n")


if __name__ == "__main__":
    main()
