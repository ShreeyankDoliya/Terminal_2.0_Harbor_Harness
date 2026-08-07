# VECTF Embedding Store, v1.0 (DRAFT)

VECTF is the product-quantized embedding store our retrieval tier loads at
start-up. A record does not hold a vector; it holds one codebook index per
subquantizer, and the vector is assembled from the codebook segments those
indices select. This draft was reconstructed from a design review after the
writer was deleted. Parts that were never reviewed are marked *(not documented
in this draft)*.

Fixed-width integers are little-endian.

## 1. File layout

```
+-----------+-------------+-----------+---------+
|  header   |  codebooks  |  records  | trailer |
| (13 bytes)| (variable)  |(variable) |(4 bytes)|
+-----------+-------------+-----------+---------+
```

## 2. Header table

| offset | width | field         | notes |
|--------|-------|---------------|-------|
| 0..4   | 5 B   | magic         | ASCII bytes `56 45 43 54 46`. Any other value is `bad_magic` (section 6). |
| 5      | u8    | version       | Must be `3`. Any other value is `unsupported_version` (section 6). |
| 6..7   | u16   | flags         | Every bit is reserved and must be zero. Any bit set is `reserved_flags_set` (section 6). |
| 8      | u8    | subquantizers | Number of subquantizers, called `m` below. |
| 9      | u8    | sub_dim       | Dimensions each subquantizer covers. The full vector has `m * sub_dim` dimensions. |
| 10     | u8    | centroids     | Centroids per subquantizer, called `k` below. |
| 11..12 | u16   | record_count  | Number of records. |

## 3. Codebooks

The codebook region holds `m * k * sub_dim` int16 values, one per centroid
dimension. The order in which they are laid down is *(not documented in this
draft)*. Every labelled store has `sub_dim` equal to 1, where the question does
not arise, so the field stores are the only evidence.

## 4. Records

Each record is:

| width    | field          | notes |
|----------|----------------|-------|
| varint   | id             | Record identifier. |
| variable | codes          | `m` bit-packed indices, one per subquantizer, most significant bit first, leftover bits of the final byte zero. The index width in bits is the smallest that can address `k` centroids. An index at or above `k` is `code_out_of_range` (section 6). |
| u8       | residual_count | Number of residual corrections that follow. |
| repeated | residuals      | `residual_count` pairs of an unsigned varint dimension and a signed varint delta, applied in order to the assembled vector. A dimension at or above `m * sub_dim` is `residual_out_of_range` (section 6). |

Both variable-length encodings carry seven bits per byte with the continuation
flag in the high bit, least significant digit first. The signed one is **not**
zig-zag; how it carries the sign is *(not documented in this draft)*.

Every assembled dimension is an int16. What a residual does when it would take
a dimension outside that range is *(not documented in this draft)*, and no
labelled store carries a residual at all.

## 5. Trailer

Four bytes, little-endian, holding a 32-bit check over every preceding byte:
for each byte the register takes the byte added in, is multiplied by a fixed
odd constant modulo 2 to the 32, and is then XORed with itself shifted right
fifteen. The initial register and the multiplier are *(not documented in this
draft)*.

## 6. Decoded shape and rejection paths

A decoded store reports `version`, `subquantizers`, `sub_dim`, `centroids`,
`record_count`, and one entry per record carrying its `id` and its fully
assembled `vector` of `m * sub_dim` integers.

A decoder that rejects a store prints exactly one of these and exits zero,
first match in this list winning:

1. `{"error": "bad_magic"}`
2. `{"error": "unsupported_version", "version": N}`
3. `{"error": "reserved_flags_set", "flags": F}`
4. `{"error": "trailer_check_mismatch"}`
5. `{"error": "code_out_of_range", "record": I, "code": C}`
6. `{"error": "residual_out_of_range", "record": I, "position": P}`
