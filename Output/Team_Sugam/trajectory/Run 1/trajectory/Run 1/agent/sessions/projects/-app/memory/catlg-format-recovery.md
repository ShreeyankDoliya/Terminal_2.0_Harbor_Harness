---
name: catlg-format-recovery
description: "CATLG page-directory codec — recovered params, packed grammar, and the still-uncracked key keystream"
metadata: 
  node_type: memory
  type: project
  originSessionId: f941ff8c-a571-4fe0-a995-15b05e9cdbaf
  modified: 2026-08-07T17:09:42.977Z
---

Built `/app/decode.py` + `/app/encode.py` for the CATLG page-directory format from the DRAFT spec + snapshots under `/app/data`. Byte-exact `encode(decode(bytes))` is the primary requirement.

Non-obvious recovered facts (not in the spec, which redacts §4):
- **Trailer CRC**: reflected table-free CRC-32, `poly=0x8c0f1e9b`, `init=0xa5a5a5a5`, `xorout=0`, stored 4-byte LE over header..pre-trailer. Verified on all sample+field trailers.
- **Plain entry** (§3): `key_len(u16) key kind(u8) value(i32) [label_len(u16) label]`; label only for kind==ref when HAS_LABEL(0x04).
- **Packed entry** (§4, PACKED=0x02): field order is **value(i32) kind(u8) key_len(u16) key [label_len label]** — value-first, labels are **plaintext**, only the **key bytes are obfuscated**.
- **stride** (header byte 7): plain always 1; packed varies (2,3,5,6,7) and is **not derivable** from epoch/entry_count. Kept out of the JSON schema, so decode emits `"stride"` ONLY for packed pages to make the round-trip exact; encode defaults to 1 when absent.

Implementation choice: keys stored as `latin-1` of raw key bytes (round-trips all 256 values). For **packed** pages this means keys are ciphertext — semantically wrong but byte-exact. Plain path is fully semantically correct and matches all 12 `sample_*.json` exactly.

**UNCRACKED**: the packed key-byte keystream. Ruled out at ~chance across running-CRC (all taps/inits), RC4, Mersenne, glibc random, xorshift/splitmix/LCG families, all hashlib CTR/CFB/OFB variants, matrix-power symbolic OFB (clocks 1-48), full-state block emission. Berlekamp-Massey → LFSR len ~32 (no short LFSR). Mask depends on epoch AND position/value; high-entropy. Analysis scripts in `/tmp` (cribs.py, search3/4.py, lfsr*.py, running.py). Do NOT look this up online (task rule). If revisited, the crib set is field_001/002/003/005/006 with known key structure (category-by-length, '/' at klen-5, trailing 4 digits).

Validation: 18/18 valid pages round-trip byte-exact, 12/12 sample JSON match, error cases (bad_magic → unsupported_version+version → trailer_crc_mismatch) and empty container all pass.
