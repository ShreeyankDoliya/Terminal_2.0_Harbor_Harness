# Repair API contract

The repaired repository must import as `{{PACKAGE_NAME}}` from `src/` and expose:

- `VERSION == "1.4.0"`
- `load_events(text: str) -> list[dict]` for JSON object/list payloads and CSV ledgers
- `tally_events(rows) -> dict[str, int]` with signed accumulation by account
- `build_report(text: str) -> dict` returning sorted `accounts`, `grand_total`, and `version`

No network clients, runtime monkeypatch hooks, or third-party dependencies are allowed.
