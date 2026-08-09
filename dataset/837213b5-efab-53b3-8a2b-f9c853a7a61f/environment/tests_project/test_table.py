"""The project's own suite. Do not edit."""

import binascii
import pathlib
import struct

BUILD = pathlib.Path(__file__).resolve().parent.parent / "build" / "table.bin"
SPEC = pathlib.Path(__file__).resolve().parent.parent / "src" / "spec.txt"


def spec_entries():
    out = []
    for line in SPEC.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            k, v = line.split()
            out.append((k, int(v)))
    return out


def test_magic_and_count():
    data = BUILD.read_bytes()
    assert data[:4] == b"TBL1"
    count, reserved = struct.unpack("<HH", data[4:8])
    assert reserved == 0
    assert count == len(spec_entries())


def test_entries_round_trip():
    data = BUILD.read_bytes()
    off = 8
    for key, value in spec_entries():
        klen = data[off]
        off += 1
        assert data[off:off + klen].decode() == key
        off += klen
        assert struct.unpack("<I", data[off:off + 4])[0] == value
        off += 4
    assert off == len(data) - 4


def test_trailer_crc_covers_every_preceding_byte():
    data = BUILD.read_bytes()
    want = struct.unpack("<I", data[-4:])[0]
    assert binascii.crc32(data[:-4]) & 0xFFFFFFFF == want
