---
name: qtm-packed-codec
description: Reverse-engineered QTM (DL-7 datalogger) redacted §4 payload codec
metadata: 
  node_type: memory
  type: project
  originSessionId: d3ad5c7d-ff3f-4245-9922-c65ae85e91c2
  modified: 2026-08-09T15:42:34.357Z
---

QTM container's §4 payload was redacted. Reverse-engineered from /app/data captures.

Header 20B LE: magic "QTM\x01"(4), flags u8, channel_count u8, frame_count u16, base_time u32, interval_us u32, payload_crc u32 (=zlib.crc32 of payload = bytes[20:]). flags bit0=PACKED, bit1=VARIABLE_TIMEBASE.

Payload: cc channel descriptors (unit_code u8, scale_exp i8, desc u8 [low6=namelen, high2=reserved], name). Then sample data, then (if VTB) timestamp stream.

**Varint = LSB-continuation** (NOT LEB128): continuation bit = byte&1, payload = byte>>1, little-endian 7-bit groups. Discovered via field_009 having 63 identical 0x94 bytes (impossible in LEB128). **Signed = zigzag**: (n>>1)^-(n&1).

UNPACKED values: frame-interleaved, each value int32 LE signed (frame f: ch0,ch1,...).
PACKED values: column-major (per channel all frames). Per frame: LSB-varint→zigzag. If frame%64==0: ABSOLUTE (keyframe restart §4.5); else prev+delta. Verified: keyframe interval exactly 64, keyframe=absolute (slow channels continuous across boundary, extrap_dev=0).

Timestamps: non-VTB implicit ts[i]=i*interval_us. VTB: fc-1 LSB-varints; ts[0]=0, ts[i]=ts[i-1]+interval_us+zigzag(varint[i-1]).

field_004 & field_012 = damaged/robustness (valid CRC, garbage under zigzag). field_014=crc fail, field_015=bad magic. Only zigzag matches physical values (accel_z negative like capture_001) AND compactness (good files all 1-2 byte varints).
