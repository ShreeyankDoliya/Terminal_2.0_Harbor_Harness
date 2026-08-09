"""Generate build/table.bin from src/spec.txt. See src/FORMAT.md."""

import binascii
import pathlib
import struct
import sys


def parse_spec(text):
    entries = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, value = line.split()
        entries.append((key, int(value)))
    return entries


def build(entries):
    header = b"TBL1" + struct.pack("<HH", len(entries), 0)
    body = b""
    for key, value in entries:
        raw = key.encode("utf-8")
        body += struct.pack("<B", len(raw)) + raw + struct.pack("<I", value)
    crc = binascii.crc32(body) & 0xFFFFFFFF
    return header + body + struct.pack("<I", crc)


def main(argv):
    src = pathlib.Path(argv[1])
    dst = pathlib.Path(argv[2])
    entries = parse_spec(src.read_text())
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(build(entries))
    print(f"wrote {dst} ({len(entries)} entries)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
