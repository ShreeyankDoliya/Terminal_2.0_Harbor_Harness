# TABLE format

A table file is a binary encoding of the entries listed in `spec.txt`.

## Header

| Offset | Size | Field |
|---|---|---|
| 0 | 4 | magic, ASCII `TBL1` |
| 4 | 2 | entry count, unsigned 16-bit little endian |
| 6 | 2 | reserved, always zero |

## Entries

Entries follow the header in the order they appear in `spec.txt`. Each entry is:

| Size | Field |
|---|---|
| 1 | key length in bytes |
| n | key, UTF-8 |
| 4 | value, unsigned 32-bit little endian |

## Trailer

The file ends with a 4-byte CRC32 of every preceding byte, unsigned 32-bit little endian.
