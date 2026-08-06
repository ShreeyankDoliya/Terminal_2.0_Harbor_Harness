# QTM Container Format — Interface Control Document

**Document:** ICD-QTM-0041
**Revision:** 1.2-DRAFT
**Status:** INCOMPLETE — sections marked `[REDACTED]` were held back by Legal
pending the patent filing and were never restored before the group was
dissolved. The reference encoder was lost with the build server.

---

## 1. Scope

QTM ("Quantised Telemetry Message") is the on-disk container written by the
DL-7 series datalogger. A QTM file holds one contiguous *capture*: a fixed
number of **frames**, each frame carrying one integer sample for each of the
declared **channels**.

All multi-byte integer fields in the header are **little-endian**. All sample
values are signed integers. Values are stored unscaled; the physical quantity
is `value * 10^scale_exp` in the unit identified by `unit_code`. Consumers are
expected to carry the raw integers and apply scaling at the presentation layer,
so this document does not specify unit codes.

---

## 2. File header

The header is exactly **20 bytes** and always present.

| Offset | Size | Type   | Field         | Notes                                        |
| -----: | ---: | ------ | ------------- | -------------------------------------------- |
|      0 |    4 | bytes  | `magic`       | Exactly `51 54 4D 01` (ASCII `QTM` + `0x01`) |
|      4 |    1 | u8     | `flags`       | See §2.1                                     |
|      5 |    1 | u8     | `channel_count` | 1–8 inclusive                              |
|      6 |    2 | u16 LE | `frame_count` | Number of frames in the capture              |
|      8 |    4 | u32 LE | `base_time`   | Capture start, seconds since the Unix epoch  |
|     12 |    4 | u32 LE | `interval_us` | Nominal frame interval, microseconds         |
|     16 |    4 | u32 LE | `payload_crc` | See §5                                       |

The **payload** is every byte from offset 20 to end-of-file.

### 2.1 Flags

| Bit | Mask   | Name                | Meaning                                                  |
| --: | ------ | ------------------- | -------------------------------------------------------- |
|   0 | `0x01` | `PACKED`            | Selects the payload layout mode. See §4.1.               |
|   1 | `0x02` | `VARIABLE_TIMEBASE` | An explicit per-frame timing stream is present. See §4.6.|
| 2–7 | `0xFC` | reserved            | Written as zero. Readers shall ignore.                   |

---

## 3. Channel descriptor table

The payload opens with `channel_count` descriptors, back to back, in channel
order. Each descriptor is variable length:

| Size       | Type  | Field       | Notes                                   |
| ---------: | ----- | ----------- | --------------------------------------- |
|          1 | u8    | `unit_code` | Opaque unit identifier                  |
|          1 | i8    | `scale_exp` | **Signed**, two's complement, −6 … +6   |
|          1 | u8    | `name_len`  | Length of `name` in bytes               |
| `name_len` | bytes | `name`      | ASCII, not NUL-terminated               |

Sample data begins immediately after the last descriptor.

---

## 4. Payload

### 4.1 Layout modes

> `[REDACTED]`
>
> Two layouts exist, selected by the `PACKED` flag (§2.1). One is an
> uncompressed fixed-width form intended for direct memory mapping; the other is
> the compressed form that gives the format its name.

### 4.2 Variable-length integers

> `[REDACTED]`
>
> The compressed layout stores integers in a byte-oriented base-128 scheme.

### 4.3 Signed value mapping

> `[REDACTED]`
>
> Signed quantities are folded into unsigned ones before §4.2 encoding, so that
> small-magnitude negatives stay short.

### 4.4 Predictive coding

> `[REDACTED]`
>
> The compressed layout does not store sample values. It stores the residual
> between each sample and a prediction formed from that channel's own recent
> history.

### 4.5 Keyframe restarts

> `[REDACTED]`
>
> Predictor state is reset at a fixed frame stride so that a reader can begin
> decoding a channel partway through the capture without replaying it from the
> start. At a restart point the sample is stored directly rather than as a
> residual.

### 4.6 Timestamp stream

> `[REDACTED]`
>
> When `VARIABLE_TIMEBASE` is clear, frame *i* occurs at exactly
> `i * interval_us` microseconds after `base_time` and no timing data is stored.
>
> When it is set, a timing stream follows the last channel's sample data and
> occupies the remainder of the payload. It is residual-coded against the
> nominal `interval_us` using the §4.2 and §4.3 primitives.

---

## 5. Integrity

`payload_crc` is **CRC-32** over the payload bytes only (offset 20 to
end-of-file); the header itself is not covered.

The parameters are the standard IEEE 802.3 / zlib ones:

- polynomial `0x04C11DB7`, reflected form `0xEDB88320`
- initial value `0xFFFFFFFF`
- input and output reflected
- final XOR `0xFFFFFFFF`

This is bit-for-bit the value returned by `zlib.crc32` in the Python standard
library.

---

## 6. Error handling

A conforming reader shall reject a file, without attempting to interpret its
payload, under exactly two conditions:

1. **Bad magic** — the first four bytes are not exactly `51 54 4D 01`.
2. **Payload CRC mismatch** — the computed CRC-32 of the payload does not equal
   `payload_crc`.

The magic check is performed first. A file that fails either check carries no
usable telemetry and shall not be partially decoded.

---

## Appendix A — Revision history

| Rev | Date       | Note                                                        |
| --- | ---------- | ----------------------------------------------------------- |
| 1.0 | 2019-03-11 | Initial issue. Uncompressed layout only.                    |
| 1.1 | 2020-07-02 | Added compressed layout, §4.2–§4.5.                         |
| 1.2 | 2021-01-18 | Added `VARIABLE_TIMEBASE`. **Draft — §4 redacted by Legal.** |
