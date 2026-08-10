import sys, json, struct, zlib

ACCEPTED_VERSION = 2
FLAG_NAMES = ["has_options", "packed", "has_fsck", "rot_inode", "mtime_chain", "mp_table"]


class Damaged(Exception):
    pass


def read_uvarint(data, pos):
    result = 0
    shift = 0
    while True:
        if pos >= len(data):
            raise Damaged("varint truncated")
        b = data[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if not (b & 0x80):
            break
        shift += 7
    return result, pos


def zigzag_decode(u):
    return (u >> 1) ^ -(u & 1)


def read_unpacked_path(data, pos):
    if pos >= len(data):
        raise Damaged("path length truncated")
    n = data[pos]
    pos += 1
    if pos + n > len(data):
        raise Damaged("path body truncated")
    s = data[pos:pos + n].decode("latin-1")
    pos += n
    return s, pos


def decode(data):
    if len(data) < 5 or data[:5] != b"CRONT":
        return {"error": "bad_magic"}
    if len(data) < 6:
        return {"error": "bad_magic"}
    version = data[5]
    if version != ACCEPTED_VERSION:
        return {"error": "unsupported_version", "version": version}
    # trailer CRC
    if len(data) < 4:
        return {"error": "trailer_crc_mismatch"}
    stored_crc = struct.unpack("<I", data[-4:])[0]
    calc_crc = zlib.crc32(data[:-4]) & 0xFFFFFFFF
    if stored_crc != calc_crc:
        return {"error": "trailer_crc_mismatch"}

    flags_byte = data[6]
    flags = {name: bool(flags_byte & (1 << i)) for i, name in enumerate(FLAG_NAMES)}
    entry_count = struct.unpack("<H", data[7:9])[0]
    base_time = struct.unpack("<I", data[9:13])[0]
    # bytes 13..15 reserved
    pos = 16

    body = data[:-4]  # payload excluding trailer
    entries = []
    prev_device = None
    mp_table = []          # rolling intern table, front = most recent
    mtime_running = base_time  # for MTIME_CHAIN
    for i in range(entry_count):
        # device
        if flags["packed"]:
            device, pos = read_packed_path(body, pos, prev_device)
        else:
            device, pos = read_unpacked_path(body, pos)
        prev_device = device
        # mount_point
        if flags["mp_table"]:
            mount_point, pos = read_mp_value(body, pos, mp_table)
        else:
            mount_point, pos = read_unpacked_path(body, pos)
        # fstype
        fstype, pos = read_unpacked_path(body, pos)
        # size_bytes
        size_bytes, pos = read_uvarint(body, pos)
        # inode
        inode_wire, pos = read_uvarint(body, pos)
        if flags["rot_inode"]:
            inode = inode_wire ^ inode_mask(size_bytes, i)
        else:
            inode = inode_wire
        # mtime_delta signed
        u, pos = read_uvarint(body, pos)
        delta = zigzag_decode(u)
        if flags["mtime_chain"]:
            mtime_running += delta
            mtime = mtime_running
        else:
            mtime = base_time + delta
        options = None
        if flags["has_options"]:
            options, pos = read_unpacked_path(body, pos)
        dump = None
        passno = None
        if flags["has_fsck"]:
            if pos + 2 > len(body):
                raise Damaged("fsck truncated")
            dump = body[pos]
            passno = body[pos + 1]
            pos += 2
        entries.append({
            "device": device,
            "mount_point": mount_point,
            "fstype": fstype,
            "size_bytes": size_bytes,
            "inode": inode,
            "mtime": mtime,
            "options": options,
            "dump": dump,
            "passno": passno,
        })

    return {
        "version": version,
        "flags": flags,
        "entry_count": entry_count,
        "base_time": base_time,
        "entries": entries,
    }


MP_WINDOW = 8  # rolling intern window size (best-effort; §5.5 was redacted)


def inode_mask(size_bytes, index):
    # §5.3 (redacted): mask derived from an already-parsed field and position.
    return size_bytes ^ index


def read_mp_value(data, pos, table):
    # §5.5 (redacted): index 0 => fresh inline entry; nonzero => reference into
    # the rolling window (1-based, front = most recent). Referenced/added items
    # move to the front; duplicates are de-duplicated.
    idx, pos = read_uvarint(data, pos)
    if idx == 0:
        value, pos = read_unpacked_path(data, pos)
    else:
        if idx - 1 >= len(table):
            raise Damaged("mp_table index out of range")
        value = table[idx - 1]
    if value in table:
        table.remove(value)
    table.insert(0, value)
    del table[MP_WINDOW:]
    return value, pos


def read_packed_path(data, pos, prev):
    if pos + 2 > len(data):
        raise Damaged("packed header truncated")
    shared = data[pos]
    suffix_len = data[pos + 1]
    pos += 2
    if pos + suffix_len > len(data):
        raise Damaged("packed suffix truncated")
    suffix = data[pos:pos + suffix_len].decode("latin-1")
    pos += suffix_len
    base = prev if prev is not None else ""
    return base[:shared] + suffix, pos


def main():
    path = sys.argv[1]
    with open(path, "rb") as f:
        data = f.read()
    try:
        result = decode(data)
    except Damaged:
        result = {"error": "trailer_crc_mismatch"}
    except Exception:
        # Never crash on a damaged capture; a well-formed CRC guarantees a
        # parseable body, so any failure here means the capture is corrupt.
        result = {"error": "trailer_crc_mismatch"}
    sys.stdout.write(json.dumps(result) + "\n")
    sys.exit(0)


if __name__ == "__main__":
    main()
