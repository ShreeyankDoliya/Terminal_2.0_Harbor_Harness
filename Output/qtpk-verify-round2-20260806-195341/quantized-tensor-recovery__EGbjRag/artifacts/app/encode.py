#!/usr/bin/env python3
"""Reference decoder + encoder for QTPK v1 (quantized-tensor-recovery).

Dual-mode dispatch (called by /solution/solve.sh which copies this file to
/app/decode.py and /app/encode.py):

  python3 /app/decode.py <in.qtpk>              -> stdout JSON
  python3 /app/encode.py <in.json> <out.qtpk>   -> writes bytes

The QTPK format packs 1..N named tensors with four quantization schemes
(fp32, int8_pt, int4_pb, int4_asym). This file is the AUTHORITATIVE ORACLE
and is not shipped inside the container image; agents receive only labelled
sample pairs plus the redacted SPEC and must rediscover the packed schemes.
"""

# stdlib-only. Deployed into /app at oracle time via /solution/solve.sh.
from __future__ import annotations

import json
import struct
import sys
import zlib
from math import ceil
from pathlib import Path


MAGIC = b"QTPK"
VERSION = 1
HEADER_SIZE = 12                        # magic(4)+ver(1)+flags(1)+tcount(2)+reserved(4)
TRAILER_SIZE = 4
FLAG_HAS_METADATA = 0x01

SCHEME_FP32 = 0
SCHEME_INT8_PT = 1
SCHEME_INT4_PB = 2
SCHEME_INT4_ASYM = 3
_SCHEME_NAMES = {
    SCHEME_FP32: "fp32",
    SCHEME_INT8_PT: "int8_pt",
    SCHEME_INT4_PB: "int4_pb",
    SCHEME_INT4_ASYM: "int4_asym",
}
_SCHEME_IDS = {v: k for k, v in _SCHEME_NAMES.items()}


# ---------------------------------------------------------------------------
# Decode
# ---------------------------------------------------------------------------

def _fp32(b: bytes) -> float:
    """Interpret 4 bytes as a little-endian IEEE754 single-precision float.

    The value is returned as a Python float (FP64) that is a lossless widening
    of the FP32 bit pattern. json.dumps on this widened value round-trips
    exactly because Python encodes with the FP64 repr.
    """
    return struct.unpack("<f", b)[0]


def _nibble_signed(v: int) -> int:
    """Sign-extend a 4-bit nibble to a Python int in [-8, 7]."""
    return v - 16 if v & 0x08 else v


def _unpack_nibbles(payload: bytes, count: int) -> list[int]:
    """Unpack `count` signed 4-bit nibbles. Low nibble of each byte first."""
    out: list[int] = []
    for i in range(count):
        byte = payload[i // 2]
        nibble = byte & 0x0F if (i % 2 == 0) else (byte >> 4) & 0x0F
        out.append(_nibble_signed(nibble))
    return out


def _quant_len(prod: int, scheme: int, payload: bytes, pos: int) -> tuple[int, dict]:
    """Return (bytes_consumed, {'values': [...]}) for one tensor payload.

    Raises ValueError on malformed size (caller converts to tensor_size_mismatch).
    """
    if scheme == SCHEME_FP32:
        need = prod * 4
        if pos + need > len(payload):
            raise ValueError("fp32 payload short")
        vals = [_fp32(payload[pos + i * 4 : pos + (i + 1) * 4]) for i in range(prod)]
        return need, {"values": vals}

    if scheme == SCHEME_INT8_PT:
        if pos + 5 + prod > len(payload):
            raise ValueError("int8_pt payload short")
        scale = _fp32(payload[pos : pos + 4])
        zp = struct.unpack("<b", payload[pos + 4 : pos + 5])[0]
        raws = struct.unpack(f"<{prod}b", payload[pos + 5 : pos + 5 + prod])
        vals = [scale * (int(r) - zp) for r in raws]
        # Round-trip carriage: encoder consumes raw_values + scale + zero_point.
        return 5 + prod, {
            "values": vals,
            "raw_values": [int(r) for r in raws],
            "scale": scale,
            "zero_point": int(zp),
        }

    if scheme == SCHEME_INT4_PB:
        if pos + 2 > len(payload):
            raise ValueError("int4_pb missing block_size")
        block_size = struct.unpack("<H", payload[pos : pos + 2])[0]
        if block_size < 1:
            raise ValueError("int4_pb block_size == 0")
        num_blocks = ceil(prod / block_size)
        bytes_per_block = 5 + ceil(block_size / 2)  # scale(4)+zp(1)+nibble bytes
        need = 2 + num_blocks * bytes_per_block
        if pos + need > len(payload):
            raise ValueError("int4_pb payload short")
        vals: list[float] = []
        raw_nibbles: list[int] = []
        block_scales: list[float] = []
        block_zps: list[int] = []
        cur = pos + 2
        for b in range(num_blocks):
            scale = _fp32(payload[cur : cur + 4])
            zp = struct.unpack("<b", payload[cur + 4 : cur + 5])[0]
            block_bytes = payload[cur + 5 : cur + 5 + ceil(block_size / 2)]
            block_count = min(block_size, prod - b * block_size)
            nibbles = _unpack_nibbles(block_bytes, block_count)
            vals.extend(scale * (int(n) - zp) for n in nibbles)
            raw_nibbles.extend(int(n) for n in nibbles)
            block_scales.append(scale)
            block_zps.append(int(zp))
            cur += bytes_per_block
        return need, {
            "values": vals,
            "raw_values": raw_nibbles,
            "block_size": block_size,
            "block_scales": block_scales,
            "block_zps": block_zps,
        }

    if scheme == SCHEME_INT4_ASYM:
        if pos + 2 > len(payload):
            raise ValueError("int4_asym missing channels")
        channels = struct.unpack("<H", payload[pos : pos + 2])[0]
        if channels == 0 or prod % channels != 0:
            raise ValueError("int4_asym: channels must divide prod")
        channel_size = prod // channels
        table_bytes = channels * 5  # scale(4) + zp(1) per channel
        nibble_bytes = ceil(prod / 2)
        need = 2 + table_bytes + nibble_bytes
        if pos + need > len(payload):
            raise ValueError("int4_asym payload short")
        channel_scales: list[float] = []
        channel_zps: list[int] = []
        cur = pos + 2
        for _c in range(channels):
            scale = _fp32(payload[cur : cur + 4])
            zp = struct.unpack("<b", payload[cur + 4 : cur + 5])[0]
            channel_scales.append(scale)
            channel_zps.append(int(zp))
            cur += 5
        nibbles = _unpack_nibbles(payload[cur : cur + nibble_bytes], prod)
        vals = []
        for i, n in enumerate(nibbles):
            s = channel_scales[i // channel_size]
            z = channel_zps[i // channel_size]
            vals.append(s * (int(n) - z))
        return need, {
            "values": vals,
            "raw_values": [int(n) for n in nibbles],
            "channels": channels,
            "channel_scales": channel_scales,
            "channel_zps": channel_zps,
        }

    raise ValueError(f"unknown scheme {scheme}")


def decode(data: bytes) -> dict:
    """Return decoded document or {'error': ...} dict.

    Error precedence (strict): bad_magic -> unsupported_version ->
    trailer_crc_mismatch -> tensor_size_mismatch.
    """
    if len(data) < 4 or data[:4] != MAGIC:
        return {"error": "bad_magic"}
    if len(data) < 5 or data[4] != VERSION:
        return {"error": "unsupported_version"}

    if len(data) < HEADER_SIZE + TRAILER_SIZE:
        return {"error": "trailer_crc_mismatch"}

    trailer_expected = struct.unpack("<I", data[-TRAILER_SIZE:])[0]
    trailer_actual = zlib.crc32(data[:-TRAILER_SIZE]) & 0xFFFFFFFF
    if trailer_expected != trailer_actual:
        return {"error": "trailer_crc_mismatch"}

    flags = data[5]
    tensor_count = struct.unpack("<H", data[6:8])[0]
    # reserved: bytes 8..12 must be zero (silently accepted; CRC binds them)

    body = data[HEADER_SIZE:-TRAILER_SIZE]
    pos = 0

    metadata: str | None = None
    has_meta = bool(flags & FLAG_HAS_METADATA)
    if has_meta:
        if pos + 2 > len(body):
            return {"error": "tensor_size_mismatch"}
        mlen = struct.unpack("<H", body[pos : pos + 2])[0]
        pos += 2
        if pos + mlen > len(body):
            return {"error": "tensor_size_mismatch"}
        try:
            metadata = body[pos : pos + mlen].decode("utf-8")
        except UnicodeDecodeError:
            return {"error": "tensor_size_mismatch"}
        pos += mlen

    tensors = []
    for _t in range(tensor_count):
        if pos + 1 > len(body):
            return {"error": "tensor_size_mismatch"}
        name_len = body[pos]
        pos += 1
        if pos + name_len > len(body):
            return {"error": "tensor_size_mismatch"}
        try:
            name = body[pos : pos + name_len].decode("ascii")
        except UnicodeDecodeError:
            return {"error": "tensor_size_mismatch"}
        pos += name_len

        if pos + 1 > len(body):
            return {"error": "tensor_size_mismatch"}
        rank = body[pos]
        pos += 1
        if rank < 1 or rank > 4 or pos + rank * 2 > len(body):
            return {"error": "tensor_size_mismatch"}
        shape = list(struct.unpack(f"<{rank}H", body[pos : pos + rank * 2]))
        pos += rank * 2

        if pos + 1 > len(body):
            return {"error": "tensor_size_mismatch"}
        scheme = body[pos]
        pos += 1
        if scheme not in _SCHEME_NAMES:
            return {"error": "tensor_size_mismatch"}

        prod = 1
        for d in shape:
            prod *= d
        try:
            consumed, extra = _quant_len(prod, scheme, body, pos)
        except (ValueError, struct.error):
            return {"error": "tensor_size_mismatch"}
        pos += consumed

        tensor_dict: dict = {
            "name": name,
            "rank": rank,
            "shape": shape,
            "scheme": _SCHEME_NAMES[scheme],
        }
        tensor_dict.update(extra)
        tensors.append(tensor_dict)

    if pos != len(body):
        return {"error": "tensor_size_mismatch"}

    return {
        "version": VERSION,
        "flags": {"has_metadata": has_meta},
        "metadata": metadata,
        "tensor_count": tensor_count,
        "tensors": tensors,
    }


# ---------------------------------------------------------------------------
# Encode
# ---------------------------------------------------------------------------

def _pack_nibbles(nibbles: list[int]) -> bytes:
    """Pack signed 4-bit ints (in [-8, 7]) into bytes, low nibble first."""
    out = bytearray()
    for i in range(0, len(nibbles), 2):
        lo = nibbles[i] & 0x0F
        hi = nibbles[i + 1] & 0x0F if i + 1 < len(nibbles) else 0
        out.append((hi << 4) | lo)
    return bytes(out)


def _encode_tensor(tensor: dict, values: list[float]) -> bytes:
    """Encode a tensor's payload from JSON tensor spec + realized fp values.

    For quantized schemes, `tensor` must carry the quantization parameters via
    `scale`, `zero_point`, optionally `block_size`, `channels`. The `values`
    list is the source of truth for the underlying integer selection.
    """
    scheme_name = tensor["scheme"]
    scheme = _SCHEME_IDS[scheme_name]
    out = bytearray()

    if scheme == SCHEME_FP32:
        for v in values:
            out.extend(struct.pack("<f", v))

    elif scheme == SCHEME_INT8_PT:
        scale = float(tensor["scale"])
        zp = int(tensor["zero_point"])
        out.extend(struct.pack("<f", scale))
        out.extend(struct.pack("<b", zp))
        # `values` here is expected to be the raw int8 samples (agent's oracle
        # regenerates the int lattice; see tests/test_output.py encoder).
        for r in values:
            out.extend(struct.pack("<b", int(r)))

    elif scheme == SCHEME_INT4_PB:
        block_size = int(tensor["block_size"])
        scales = tensor["block_scales"]
        zps = tensor["block_zps"]
        out.extend(struct.pack("<H", block_size))
        prod = 1
        for d in tensor["shape"]:
            prod *= d
        num_blocks = ceil(prod / block_size)
        for b in range(num_blocks):
            out.extend(struct.pack("<f", float(scales[b])))
            out.extend(struct.pack("<b", int(zps[b])))
            block_vals = values[b * block_size : b * block_size + block_size]
            padded = list(block_vals) + [0] * (block_size - len(block_vals))
            out.extend(_pack_nibbles(padded))

    elif scheme == SCHEME_INT4_ASYM:
        channels = int(tensor["channels"])
        scales = tensor["channel_scales"]
        zps = tensor["channel_zps"]
        out.extend(struct.pack("<H", channels))
        for c in range(channels):
            out.extend(struct.pack("<f", float(scales[c])))
            out.extend(struct.pack("<b", int(zps[c])))
        out.extend(_pack_nibbles(list(values)))
    else:
        raise ValueError(f"unknown scheme {scheme_name}")

    return bytes(out)


def encode(doc: dict) -> bytes:
    """Encode a decoded document back to bytes. Deterministic byte-identity."""
    flags = 0
    if doc.get("flags", {}).get("has_metadata"):
        flags |= FLAG_HAS_METADATA
    tensor_count = int(doc["tensor_count"])

    body = bytearray()
    if flags & FLAG_HAS_METADATA:
        md = doc.get("metadata") or ""
        md_bytes = md.encode("utf-8")
        body.extend(struct.pack("<H", len(md_bytes)))
        body.extend(md_bytes)

    for t in doc["tensors"]:
        name_b = t["name"].encode("ascii")
        body.append(len(name_b))
        body.extend(name_b)
        body.append(int(t["rank"]))
        body.extend(struct.pack(f"<{int(t['rank'])}H", *[int(d) for d in t["shape"]]))
        body.append(_SCHEME_IDS[t["scheme"]])
        raw = t.get("raw_values", t["values"])
        body.extend(_encode_tensor(t, raw))

    prefix = bytearray()
    prefix.extend(MAGIC)
    prefix.append(VERSION)
    prefix.append(flags)
    prefix.extend(struct.pack("<H", tensor_count))
    prefix.extend(b"\x00" * 4)
    prefix.extend(body)
    crc = zlib.crc32(prefix) & 0xFFFFFFFF
    prefix.extend(struct.pack("<I", crc))
    return bytes(prefix)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: list[str]) -> int:
    if len(argv) == 2:
        # decode mode
        data = Path(argv[1]).read_bytes()
        doc = decode(data)
        sys.stdout.write(json.dumps(doc) + "\n")
        return 0
    if len(argv) == 3:
        # encode mode
        doc = json.loads(Path(argv[1]).read_text())
        Path(argv[2]).write_bytes(encode(doc))
        return 0
    sys.stderr.write(f"usage: {argv[0]} <in.qtpk>            (decode)\n")
    sys.stderr.write(f"       {argv[0]} <in.json> <out.qtpk> (encode)\n")
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
