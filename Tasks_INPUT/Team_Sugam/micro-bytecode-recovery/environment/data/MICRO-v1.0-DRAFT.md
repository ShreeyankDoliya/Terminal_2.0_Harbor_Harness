# MICRO Bytecode Container Format, v1.0 (DRAFT)

Internal specification of the MICRO bytecode container written by the MICRO-3
embedded controller toolchain. This draft was prepared for the MicroSys Inc.
handover and never finalised; §4 in particular was replaced with placeholder
headings before release.

All integers are little-endian and unsigned unless a line explicitly says
otherwise. Offsets are byte offsets from the start of the enclosing structure.

## §1. File layout

A MICRO container is exactly the concatenation of:

```
+-----------+-----------------+---------+
|  header   |  instructions   | trailer |
| (16 bytes)|   (variable)    |(4 bytes)|
+-----------+-----------------+---------+
```

The header describes how many instructions follow. Every instruction is either
UNPACKED (§3) or PACKED (§4, redacted); which one is chosen for the whole
file is signalled by the header's `flags` byte. The trailer authenticates the
file with a CRC-32/ISO-HDLC checksum computed over every byte preceding it.

## §2. Header (16 bytes)

| offset | width       | field       | notes                                                                            |
|--------|-------------|-------------|----------------------------------------------------------------------------------|
| 0..4   | 5 bytes     | magic       | ASCII bytes `M`, `I`, `C`, `R`, `O`. Any other value is `bad_magic` (§5).        |
| 5      | u8          | version     | Must be `1`. Any other value is `unsupported_version` (§5).                      |
| 6      | u8          | flags       | Bit 0 = `HAS_LABELS`. Bit 1 = `PACKED`. Bits 2..7 are reserved and MUST be `0`.  |
| 7..8   | u16 LE      | instr_count | Number of instructions. May be `0` (an empty container is legal).                |
| 9..12  | u32 LE      | base_addr   | Absolute base address for the program. Every instruction's `addr_off` is stored as a signed offset from this. |
| 13..15 | 3 bytes     | reserved    | Zero bytes. Decoders MAY check; encoders MUST write zeros here.                  |

Decoded output includes `base_addr` verbatim. The per-instruction `abs_addr`
field is computed as `(base_addr + addr_off) mod 2**32`, i.e. u32
wrap-around addition. `addr_off` itself is emitted signed.

## §3. Instructions — UNPACKED layout (flags.PACKED = 0)

Emitted back-to-back, `instr_count` of them, in file order. Each instruction:

| width         | field         | notes                                                                                     |
|---------------|---------------|-------------------------------------------------------------------------------------------|
| u8            | opcode        | See §3.1. Any value not enumerated there triggers `trailer_crc_mismatch` (§5).            |
| i32 LE        | addr_off      | Signed offset from `base_addr`, in bytes.                                                 |
| u8            | operand_count | Number of operands. `0..4`. Any value `>4` triggers `trailer_crc_mismatch` (§5).          |
| per operand   | operand       | See §3.2. `operand_count` operands, back-to-back.                                          |
| u8            | label_len     | *Only present when `flags.HAS_LABELS = 1`.* `0..255`.                                     |
| label_len × u8| label         | *Only present when `flags.HAS_LABELS = 1`.* ASCII bytes.                                  |

When `flags.HAS_LABELS = 0`, `label_len` and `label` are omitted for every
instruction and the decoded document reports `label = null` for each
instruction.

### §3.1. Opcode enumeration

| value | mnemonic |
|-------|----------|
| `0`   | `NOP`    |
| `1`   | `LOAD`   |
| `2`   | `STORE`  |
| `3`   | `CALL`   |
| `4`   | `RET`    |
| `5`   | `JUMP`   |
| `6`   | `BRANCH` |

Any other byte value at the opcode slot MUST cause the decoder to report
`{"error": "trailer_crc_mismatch"}` (§5). The MICRO-3 controller silently
raises the same recovery path for both cases and MicroSys carried that habit
into the container format.

### §3.2. Operand layout

Each operand is:

| width         | field  | notes                                                                    |
|---------------|--------|--------------------------------------------------------------------------|
| u8            | kind   | `0 = IMM`, `1 = REG`, `2 = MEM`, `3 = LABEL_REF`. Any other value triggers `trailer_crc_mismatch` (§5). |
| i32 LE        | value  | Signed 32-bit value.                                                     |

The `kind` byte enumeration and the operand `value` slot are identical in
UNPACKED and PACKED layouts — that is, §4 does not renumber the kind byte or
change its width, though it does change how the `value` slot is stored.

## §4. Instructions — PACKED layout (flags.PACKED = 1)

<!-- REDACTED before release; §4 is being finalised for v1.1 and this
     placeholder will be replaced then. The four subsection headings below
     stand in for the missing prose. -->

### §4.1. Overview

*(redacted)*

### §4.2. Per-instruction opcode-elision control byte

*(redacted)*

### §4.3. Signed-value varint encoding for `addr_off` and per-operand `value`

*(redacted)*

### §4.4. Interaction with `flags.HAS_LABELS` and boundary conditions (`instr_count == 1`; empty labels)

*(redacted)*

## §5. Error paths

A decoder that cannot parse the file MUST report one of these three errors
as a single-key JSON object on stdout and exit zero:

- `{"error": "bad_magic"}` — the first five bytes are not exactly `MICRO`.
- `{"error": "unsupported_version", "version": N}` — the magic is correct
  but the version byte is not `1`. `N` is the integer value of the version
  byte.
- `{"error": "trailer_crc_mismatch"}` — the magic and version are correct
  but the trailer CRC does not match the CRC-32/ISO-HDLC of the preceding
  bytes, OR the decoder encountered a structural anomaly during parsing
  (out-of-range opcode, out-of-range operand kind, unexpected end of file,
  operand_count > 4, etc.). MICRO-3's original loader reused the CRC error
  slot for these structural rejections; the container format keeps that
  behaviour so error-handling code stays uniform across UNPACKED and
  PACKED capture streams.

If more than one condition applies to a file, the decoder reports whichever
comes first in the list above.

## §6. Trailer (4 bytes)

| offset | width  | field       | notes                                                     |
|--------|--------|-------------|-----------------------------------------------------------|
| 0..3   | u32 LE | trailer_crc | CRC-32/ISO-HDLC of every byte preceding the trailer.      |

The polynomial is `0xEDB88320` (little-endian), the standard used by `zlib`,
`gzip`, and `PNG`. Initial value `0xFFFFFFFF`, final XOR `0xFFFFFFFF`. Python's
`zlib.crc32(data) & 0xFFFFFFFF` returns exactly this quantity.

## §7. Reference values for interoperability

An empty container with `flags = 0` and `base_addr = 0` is exactly:

```
4d 49 43 52 4f 01 00 00 00 00 00 00 00 00 00 00 b5 34 71 a0
```

(header `MICRO\x01\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00` followed by
trailer `0xa07134b5` little-endian). Decoders that fail to parse this file
are almost certainly getting the header or trailer wrong.

---

*End of v1.0 DRAFT. §4 will be finalised in v1.1.*
