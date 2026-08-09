"""Plants the initial broken state at image build time, then removes itself.

Encoding the breakage as a build step rather than as committed binaries makes
every environment reset byte identical, which is what makes the task gradeable.
"""

import binascii
import pathlib
import struct


def encode(entries):
    header = b"TBL1" + struct.pack("<HH", len(entries), 0)
    body = b""
    for key, value in entries:
        raw = key.encode("utf-8")
        body += struct.pack("<B", len(raw)) + raw + struct.pack("<I", value)
    crc = binascii.crc32(header + body) & 0xFFFFFFFF
    return header + body + struct.pack("<I", crc)


def spec_entries(path):
    out = []
    for line in pathlib.Path(path).read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            key, value = line.split()
            out.append((key, int(value)))
    return out


current = spec_entries("/app/src/spec.txt")

# Stale cache: the first seven entries only, internally consistent so it looks
# legitimate on inspection.
pathlib.Path("/app/.cache").mkdir(parents=True, exist_ok=True)
pathlib.Path("/app/.cache/table.bin").write_bytes(encode(current[:7]))

# Decoy: full entry set with two adjacent values transposed.
swapped = list(current)
swapped[7], swapped[8] = swapped[8], swapped[7]
pathlib.Path("/app/build").mkdir(parents=True, exist_ok=True)
pathlib.Path("/app/build/table.bin.orig").write_bytes(encode(swapped))

print("planted stale cache (7 entries) and transposed decoy")
