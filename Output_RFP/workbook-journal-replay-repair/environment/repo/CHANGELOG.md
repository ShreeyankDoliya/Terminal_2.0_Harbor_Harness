# Changelog

## 3.4.0 (2026-02-20)

- Replay and evaluation rewritten for speed: one pass per book, formula trees parsed once, reference rewriting done on tokens.
- Output documents renamed to `module_parser.json`, `module_core.json` and `module_report.json`.

## 3.3.0 (2026-01-12)

- Sequencer upgrade support: receipts now carry `rev=`; receipts without it keep the legacy order.
- Session register carries the client build.

## 3.2.0 (2025-11-03)

- Formula language revision 12 (QG-118).

## 3.1.0 (2025-09-15)

- Person directory with validity windows; roles are enforced at replay.

## 3.0.0 (2025-06-30)

- Compatibility level 3 (QG-090).
- Exact rational arithmetic everywhere; numbers are written as decimals or `p/q`.

## 2.9.4 (2025-03-02)

- Last 2.x release.
