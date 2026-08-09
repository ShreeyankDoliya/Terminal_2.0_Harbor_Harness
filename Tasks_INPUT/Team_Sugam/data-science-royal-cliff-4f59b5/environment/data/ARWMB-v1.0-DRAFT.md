# PARQM Reduction Descriptor, v1.0 (DRAFT)

A PARQM descriptor is not a container. It states a list of float32 values and
a reduction to perform over them, and the answer is the exact bit pattern of
the result. Our numerics team wrote this draft while the reducer was being
ported; the parts they never finished are marked *(not documented in this
draft)*.

Files are ASCII, one field per line, LF terminated.

## 1. File shape

```
PARQM 5
fanout 3
mode plain
count 9
0x3f800000
0xbe4ccccd
...
```

Line 1 is the header token and the format version. The token must be `PARQM`
and the version must be `5`; anything else is `bad_magic` or
`unsupported_version` (section 5).

`fanout` is the arity of the reduction tree and is one of 2, 3, 4 or 5.
Anything else is `unsupported_fanout` (section 5).

`mode` is either `plain` or `compensated:K` for a level index `K`.

`count` is how many value lines follow. If the file carries a different number
of value lines, that is `count_mismatch` (section 5).

Every value line is the IEEE 754 binary32 bit pattern of one input, written as
`0x` followed by exactly eight hex digits. A line that does not parse is
`bad_value` (section 5).

## 2. The reduction

The reduction is a tree, not a running total. Level 0 is the input list. Each
level is formed by taking the previous level in order, cutting it into
consecutive groups of `fanout` values, and reducing each group to one value.
The last group of a level may be short. Levels repeat until one value remains,
and that value is the result.

Everything in the reduction happens in float32. Where exactly the rounding back
to float32 occurs inside a group is *(not documented in this draft)*, and it is
the difference between an implementation that agrees with the reference and one
that agrees with it only on small integers.

## 3. Compensated levels

When `mode` is `compensated:K`, the groups at level index `K` are reduced with
a compensated summation that tracks the error term lost to rounding, and the
correction is folded in once per group. Every other level uses the ordinary
reduction. Which compensation scheme, at what precision the error term is kept,
and whether the correction is applied per element or per group are *(not
documented in this draft)*. No labelled descriptor uses a compensated mode.

## 4. Output

```json
{"fanout": 3, "mode": "plain", "count": 9, "level_sizes": [9, 3, 1],
 "level1": ["0x41100000", "0xc1200000", "0x40800000"], "result": "0x40a00000"}
```

`level_sizes` lists the length of every level including level 0 and the final
level. `level1` lists the values of level 1 as bit patterns, in order. When the
input holds a single value, level 1 is that same value. `result` is the bit
pattern of the final value.

## 5. Rejection paths

First match in this list wins:

1. `{"error": "bad_magic"}`
2. `{"error": "unsupported_version", "version": N}`
3. `{"error": "unsupported_fanout", "fanout": F}`
4. `{"error": "count_mismatch", "declared": D, "found": F}`
5. `{"error": "bad_value", "line": I}` — `I` is the zero-based index of the first value line that does not parse.

## 6. A note from the porting ticket

The labelled descriptors were captured from a regression suite that only ever
used small whole numbers. Two implementations that disagree elsewhere agree on
all of them, so passing the labelled set is not evidence that the reduction is
right.
