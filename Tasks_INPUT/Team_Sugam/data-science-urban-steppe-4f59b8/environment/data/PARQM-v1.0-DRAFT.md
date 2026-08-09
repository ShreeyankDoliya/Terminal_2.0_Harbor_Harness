# PARQM Split Audit Manifest, v1.0 (DRAFT)

A PARQM manifest lists dataset records and the split each belongs to. The audit
reports which records leak across splits once near duplicates are taken into
account. This draft was left half finished when the audit tool was retired;
the parts nobody wrote up are marked *(not documented in this draft)*.

Files are ASCII, LF terminated.

## 1. File shape

```
PARQM 5
records 4
train id0001 alpha bravo cargo delta
val id0002 ALPHA BRAVO CARGO DELTA.
test id0003 onyx pearl kelp lumen
train id0004 alpha bravo cargo maple
```

Line 1 is the header token and version. The token must be `PARQM` and the
version must be `5`. Each record line is a split name, an identifier and the
record text, separated by single spaces, with the text running to end of line.

The split name must be one of `train`, `val` or `test`. Identifiers must be
unique across the manifest and no record may have empty text.

## 2. Normalisation

Before any comparison, text is case folded, punctuation is removed and runs of
whitespace are collapsed to one space. Applying those three steps in any order
gives the same result, so the order is not significant here.

## 3. Matching

Two records match when their normalised text is identical, or when they are
near duplicates. What makes two records near duplicates is *(not documented in
this draft)*. It is a threshold over a shared feature of the two texts, and
both the feature and the threshold are missing from this draft.

How matches combine into groups is also *(not documented in this draft)*. In
particular, the draft never says what happens when A matches B and B matches C
but A does not match C.

Every labelled manifest contains only exact duplicates, so neither question is
settled by the answer keys.

## 4. Reporting

A group is a leak when its members do not all sit in the same split. A group
confined to one split is not reported at all, however many members it has.

Each reported leak carries a representative. Which member is chosen is *(not
documented in this draft)*. Every labelled manifest uses zero padded
identifiers, where several plausible choices coincide.

## 5. Output and rejection paths

```json
{"version": 5, "record_count": 4, "leak_count": 1,
 "leaks": [{"representative": "id0001", "splits": ["train", "val"], "ids": ["id0001", "id0002", "id0004"]}]}
```

`leaks` is ordered by representative. Inside a leak, `ids` and `splits` are
sorted ascending.

A rejected manifest prints exactly one of these, first match winning:

1. `{"error": "bad_magic"}`
2. `{"error": "unsupported_version", "version": N}`
3. `{"error": "duplicate_id", "id": I}`
4. `{"error": "unknown_split", "split": S}`
5. `{"error": "empty_record", "record": I}`
