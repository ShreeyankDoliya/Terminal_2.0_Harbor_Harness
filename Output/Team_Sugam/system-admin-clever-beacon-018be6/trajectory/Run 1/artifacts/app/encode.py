import sys, json, struct, zlib

ACCEPTED_VERSION = 2
FLAG_NAMES = ["has_options", "packed", "has_fsck", "rot_inode", "mtime_chain", "mp_table"]


def write_uvarint(out, value):
    if value < 0:
        raise ValueError("uvarint negative")
    while True:
        b = value & 0x7F
        value >>= 7
        if value:
            out.append(b | 0x80)
        else:
            out.append(b)
            break


def zigzag_encode(n):
    return (n << 1) if n >= 0 else (((-n) << 1) - 1)


def write_unpacked_path(out, s):
    b = s.encode("latin-1")
    if len(b) > 255:
        raise ValueError("path too long")
    out.append(len(b))
    out.extend(b)


MP_WINDOW = 8  # must match decode.py


def inode_mask(size_bytes, index):
    return size_bytes ^ index


def write_mp_value(out, value, table):
    if value in table:
        idx = table.index(value) + 1
        write_uvarint(out, idx)
    else:
        write_uvarint(out, 0)
        write_unpacked_path(out, value)
    if value in table:
        table.remove(value)
    table.insert(0, value)
    del table[MP_WINDOW:]


def write_packed_path(out, s, prev):
    base = prev if prev is not None else ""
    sb = s.encode("latin-1")
    pb = base.encode("latin-1")
    shared = 0
    maxs = min(len(sb), len(pb), 255)
    while shared < maxs and sb[shared] == pb[shared]:
        shared += 1
    suffix = sb[shared:]
    if len(suffix) > 255:
        # fall back: cannot happen for typical paths
        raise ValueError("packed suffix too long")
    out.append(shared)
    out.append(len(suffix))
    out.extend(suffix)


def encode(doc):
    flags = doc["flags"]
    flags_byte = 0
    for i, name in enumerate(FLAG_NAMES):
        if flags.get(name):
            flags_byte |= (1 << i)
    entry_count = doc["entry_count"]
    base_time = doc["base_time"]
    version = doc["version"]

    out = bytearray()
    out.extend(b"CRONT")
    out.append(version & 0xFF)
    out.append(flags_byte)
    out.extend(struct.pack("<H", entry_count))
    out.extend(struct.pack("<I", base_time))
    out.extend(b"\x00\x00\x00")

    prev_device = None
    mp_table = []
    prev_mtime = base_time
    for i, e in enumerate(doc["entries"]):
        if flags.get("packed"):
            write_packed_path(out, e["device"], prev_device)
        else:
            write_unpacked_path(out, e["device"])
        prev_device = e["device"]
        if flags.get("mp_table"):
            write_mp_value(out, e["mount_point"], mp_table)
        else:
            write_unpacked_path(out, e["mount_point"])
        write_unpacked_path(out, e["fstype"])
        write_uvarint(out, e["size_bytes"])
        if flags.get("rot_inode"):
            write_uvarint(out, e["inode"] ^ inode_mask(e["size_bytes"], i))
        else:
            write_uvarint(out, e["inode"])
        if flags.get("mtime_chain"):
            delta = e["mtime"] - prev_mtime
            prev_mtime = e["mtime"]
        else:
            delta = e["mtime"] - base_time
        write_uvarint(out, zigzag_encode(delta))
        if flags.get("has_options"):
            write_unpacked_path(out, e["options"])
        if flags.get("has_fsck"):
            out.append(e["dump"] & 0xFF)
            out.append(e["passno"] & 0xFF)

    crc = zlib.crc32(bytes(out)) & 0xFFFFFFFF
    out.extend(struct.pack("<I", crc))
    return bytes(out)


def main():
    doc_path = sys.argv[1]
    out_path = sys.argv[2]
    with open(doc_path) as f:
        doc = json.load(f)
    data = encode(doc)
    with open(out_path, "wb") as f:
        f.write(data)


if __name__ == "__main__":
    main()
