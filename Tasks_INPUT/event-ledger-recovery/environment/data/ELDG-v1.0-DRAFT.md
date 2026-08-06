# ELDG v1.0 (DRAFT)

Private research format for compact append-only event ledgers. Little-endian
everywhere. All variable-length integers are LEB128 unsigned (continuation bit
7, 7 payload bits per byte, no zigzag).

This draft is incomplete. Section 5 has been redacted pending vendor review.
Implementers are expected to derive the missing behaviour from the shipped
labelled captures and the challenge tier.

## 1. File layout

```
+------------+-----------------+----------------+---------+-------------+
|   header   |    metadata     |    tables      | events  |   trailer   |
|  16 bytes  |   0..N bytes    |   0..N bytes   | 0..N B  |   4 bytes   |
+------------+-----------------+----------------+---------+-------------+
```

The four blocks are consecutive with no padding. Fixed-width fields are
little-endian.

## 2. Header (16 bytes)

| Offset | Size | Field           | Notes                                    |
|-------:|-----:|:----------------|:-----------------------------------------|
|   0    |  4   | `magic`         | ASCII bytes `45 4c 44 47` (`"ELDG"`).    |
|   4    |  1   | `version`       | `0x01` for this draft.                   |
|   5    |  1   | `flags`         | Bit 0 = HAS_METADATA. Bit 1 is defined in §5. Bits 2..7 reserved (must be 0). |
|   6    |  2   | `event_count`   | u16 LE. Number of event records.         |
|   8    |  8   | `base_time_ns`  | u64 LE. Nanoseconds since epoch.         |

## 3. Metadata block

Present iff `flags & 0x01`. When present, encoded as:

```
metadata_len   : uvarint
metadata_bytes : metadata_len bytes of UTF-8
```

When absent the block occupies zero bytes.

## 4. Tables block

Two tables in order: the actor table and the extra-category table. Each table
is encoded as:

```
count       : uvarint
for i in 0..count-1:
    name_len : uvarint
    name     : name_len bytes of UTF-8
```

The actor table lists actor names; event records index it via `actor_index`.
The extra-category table lists names for user-defined categories; how event
records index it and what happens to the low indices is described in §5.

## 5. *(redacted pending vendor review — subsections 5.1 through 5.4)*

- ### 5.1 *(redacted)*
- ### 5.2 *(redacted)*
- ### 5.3 *(redacted)*
- ### 5.4 *(redacted)*

## 6. Event records

Each event, in order:

```
delta_ns       : uvarint       # nanoseconds since the previous event
                              #   (or since base_time_ns for the first event)
actor_index    : uvarint       # index into the actor table
category_index : uvarint       # see §5
seq            : u16 LE        # monotone counter maintained by the emitter;
                              #   may wrap 65535 -> 0 without any special encoding
kind           : u8            # 0 = login, 1 = logout, 2 = access,
                              #   3 = modify, 4 = alert
payload_len    : uvarint
payload        : payload_len bytes of UTF-8
```

## 7. Trailer (4 bytes)

`u32 LE` = `zlib.crc32(everything preceding the trailer)`.

## 8. Error reporting

Decoders must return exactly one of these three JSON objects on damage, in
strict precedence order:

| Precedence | Trigger                                     | Emit                                    |
|-----------:|:--------------------------------------------|:----------------------------------------|
| 1          | bytes 0..3 are not `45 4c 44 47`            | `{"error": "bad_magic"}`                |
| 2          | byte 4 is not `0x01`                        | `{"error": "unsupported_version"}`      |
| 3          | trailer CRC-32 does not match the prefix    | `{"error": "trailer_crc_mismatch"}`     |

## 9. Reference: empty ledger

An empty ledger with no metadata, one actor `alice`, zero extra categories,
zero events, and `base_time_ns = 0` occupies exactly 27 bytes. You can
regenerate the reference bytes with:

```
python3 -c '
import struct, zlib
h = b"ELDG" + bytes([1, 0, 0, 0]) + struct.pack("<Q", 0)  # 16 bytes
tables = bytes([1, 5]) + b"alice" + bytes([0])            # 1 actor, 0 extras
body = h + tables
print((body + struct.pack("<I", zlib.crc32(body))).hex(" "))
'
```
