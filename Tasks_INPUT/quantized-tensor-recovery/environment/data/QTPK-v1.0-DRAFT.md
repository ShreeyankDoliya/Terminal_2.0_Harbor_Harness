# QTPK v1.0 draft specification

> Status: **DRAFT (partial)**. §4 on packed-int4 quantization schemes was
> lost when the reference implementation team disbanded. Recover the packed
> schemes from the challenge captures shipped alongside this document.

## §1 File layout

A QTPK v1 capture is a byte string with the shape:

```
[ header : 12 bytes ]
[ optional metadata block ]
[ N × tensor record ]
[ trailer : 4 bytes ]
```

The trailer holds a `zlib.crc32` checksum over every prior byte in the
capture.

## §2 Header (12 bytes, little-endian throughout)

| offset | width | field         | notes                                                   |
| ------ | ----- | ------------- | ------------------------------------------------------- |
| 0      | 4     | magic         | ASCII `Q T P K` (`51 54 50 4b`)                         |
| 4      | 1     | version       | `0x01` for this spec                                    |
| 5      | 1     | flags         | bit 0 = `FLAG_HAS_METADATA`; other bits reserved (zero) |
| 6      | 2     | tensor_count  | `u16 LE`, 0..1024                                       |
| 8      | 4     | reserved      | four zero bytes; content is CRC-bound                   |

If `FLAG_HAS_METADATA` is set, immediately after the header:

| offset  | width         | field           | notes                                 |
| ------- | ------------- | --------------- | ------------------------------------- |
| 12      | 2             | metadata_bytes  | `u16 LE`, count of UTF-8 bytes to follow |
| 14      | metadata_bytes | metadata payload | opaque UTF-8 string; do not parse further |

## §3 Tensor record (unpacked schemes)

Every tensor record begins with the header:

| width         | field       | notes                                    |
| ------------- | ----------- | ---------------------------------------- |
| 1             | name_len    | `u8`, 1..64                              |
| name_len      | name        | ASCII                                    |
| 1             | rank        | `u8`, 1..4                               |
| 2 × rank      | shape       | `u16 LE` per dimension, each 1..1024     |
| 1             | scheme      | `u8`, one of `0x00..0x03`                |
| variable      | payload     | scheme-specific                          |

Where `prod = product(shape)`. Payloads for the two unpacked schemes:

* Scheme `0x00` — `fp32`: `prod × 4` bytes, each a little-endian IEEE 754
  single-precision float. The decoded value at flat index `i` is
  `struct.unpack("<f", payload[i*4 : (i+1)*4])[0]`.
* Scheme `0x01` — `int8_pt`: 4 bytes `scale` (FP32 LE) + 1 byte
  `zero_point` (signed `i8`) + `prod` bytes of signed `i8` samples. The
  decoded value at flat index `i` is `scale * (int8_val[i] - zero_point)`.

## §4 Tensor record (packed schemes)

*(REDACTED — recover from the challenge captures shipped in this directory.
Two packed schemes exist with `scheme` byte `0x02` and `0x03`. Both use
4-bit quantized samples with per-region scale/zp tables. Sample sizes and
scale/zp table sizes are recoverable from the header + shape + trailer CRC.)*

### §4.1 (redacted)
### §4.2 (redacted)
### §4.3 (redacted)
### §4.4 (redacted)

## §5 Error paths

Damaged captures must be reported with a single JSON error dict, evaluated
in this precedence order:

| priority | dict                                     | condition                                                     |
| -------- | ---------------------------------------- | ------------------------------------------------------------- |
| 1        | `{"error": "bad_magic"}`                 | first 4 bytes are not `51 54 50 4b`                           |
| 2        | `{"error": "unsupported_version"}`       | byte 4 is not `0x01`                                          |
| 3        | `{"error": "trailer_crc_mismatch"}`      | last 4 bytes (`u32 LE`) ≠ `zlib.crc32` of the preceding bytes |
| 4        | `{"error": "tensor_size_mismatch"}`      | any tensor record has a declared payload size that does not match the actual bytes consumed |

## §6 Trailer

Four bytes at the end of the capture, `u32 LE`, `zlib.crc32` computed over
every byte that precedes it (header + metadata + tensor records).

## §7 Reference bytes for an empty container

`tensor_count = 0`, `FLAG_HAS_METADATA = 0`, no reserved surprises, no
tensors. The full 16-byte capture is:

```
51 54 50 4b 01 00 00 00 00 00 00 00 <crc32 u32 LE>
```

Where `<crc32 u32 LE>` is `zlib.crc32(bytes.fromhex("515450 4b 01 00 00 00 00 00 00 00"))` rendered little-endian. Recompute
locally rather than trusting a copy of the number.
