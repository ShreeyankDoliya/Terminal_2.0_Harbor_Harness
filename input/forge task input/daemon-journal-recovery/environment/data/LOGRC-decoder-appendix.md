# LOGRC decoder appendix

This appendix restates the decoder-facing invariants from the container format
specification without adding any corpus answers.

- Decode the 16-byte header before reading records. The magic is
  `4c 4f 47 52 43`; the supported version is `2`.
- The generated header field order is part of this bundle's grammar and must be
  followed exactly as listed in the main format specification.
- Record selectors carry both mode bits and flags. The generated selector layout
  is summarized by `{"crc_coverage": "prefix", "delta_encoding": "zigzag_uvarint", "dictionary": {"direction": "forward", "source": "payload_values"}, "header_order": ["flags", "base_value", "reserved", "version", "record_count"], "selector": {"long_key_bit": 3, "mode_bits": [5, 7], "mode_ids": {"delta": 0, "dict": 1, "raw": 2}, "wide_bit": 6}}`.
- `value` is the resolved signed integer after applying raw, delta, or
  dictionary semantics. Retain the pre-resolution payload (`raw_value`,
  `delta_raw`, or `dict_index`) so encoding can be byte-exact.
- Rejection precedence is fixed: bad magic first, then unsupported version, then
  trailer CRC mismatch, then malformed/truncated record data.

This file is reference material only. It does not contain sample, field, or eval
capture answers.
