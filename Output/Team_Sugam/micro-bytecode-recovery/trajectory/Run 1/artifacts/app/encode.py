#!/usr/bin/env python3
import sys, json, zlib

OPCODES = ["NOP", "LOAD", "STORE", "CALL", "RET", "JUMP", "BRANCH"]
OP2I = {m: i for i, m in enumerate(OPCODES)}
KINDS = ["IMM", "REG", "MEM", "LABEL_REF"]
K2I = {m: i for i, m in enumerate(KINDS)}


def enc_unpacked(doc, has_labels):
    out = bytearray()
    for ins in doc["instructions"]:
        out.append(OP2I[ins["opcode"]])
        out += int(ins["addr_off"]).to_bytes(4, "little", signed=True)
        ops = ins["operands"]
        out.append(len(ops))
        for op in ops:
            out.append(K2I[op["kind"]])
            out += int(op["value"]).to_bytes(4, "little", signed=True)
        if has_labels:
            lb = ins["label"].encode("latin-1")
            out.append(len(lb))
            out += lb
    return bytes(out)


def encode(doc):
    version = doc["version"]
    flags = doc["flags"]
    has_labels = bool(flags["has_labels"])
    packed = bool(flags["packed"])
    instr_count = doc["instr_count"]
    base_addr = doc["base_addr"]

    flag_byte = (1 if has_labels else 0) | (2 if packed else 0)
    header = bytearray()
    header += b"MICRO"
    header.append(version & 0xFF)
    header.append(flag_byte)
    header += int(instr_count).to_bytes(2, "little")
    header += int(base_addr).to_bytes(4, "little")
    header += b"\x00\x00\x00"

    if packed:
        body = enc_packed(doc, has_labels)
    else:
        body = enc_unpacked(doc, has_labels)

    full = bytes(header) + body
    crc = zlib.crc32(full) & 0xFFFFFFFF
    return full + crc.to_bytes(4, "little")


def enc_varint(value):
    # Unsigned LEB128 over the u32 two's-complement bit pattern.
    v = int(value) & 0xFFFFFFFF
    out = bytearray()
    while True:
        b = v & 0x7F
        v >>= 7
        if v:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def common_prefix_len(a, b):
    n = 0
    for x, y in zip(a, b):
        if x == y:
            n += 1
        else:
            break
    return n


def enc_packed(doc, has_labels):
    out = bytearray()
    prev_op = None
    prev_full = ""
    for ins in doc["instructions"]:
        op = OP2I[ins["opcode"]]
        if op == prev_op:
            out.append(0x80)
        else:
            out.append(0x00)
            out.append(op)
        prev_op = op
        out += enc_varint(ins["addr_off"])
        ops = ins["operands"]
        out.append(len(ops))
        for o in ops:
            out.append(K2I[o["kind"]])
            out += enc_varint(o["value"])
        if has_labels:
            full = ins["label"]
            tr = common_prefix_len(prev_full, full)
            suffix = full[tr:].encode("latin-1")
            out.append(tr)
            out.append(len(suffix))
            out += suffix
            prev_full = full
    return bytes(out)


def main():
    if len(sys.argv) != 3:
        sys.exit(1)
    with open(sys.argv[1]) as f:
        doc = json.load(f)
    data = encode(doc)
    with open(sys.argv[2], "wb") as f:
        f.write(data)


if __name__ == "__main__":
    main()
