#!/usr/bin/env python3
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

TRANSFORM = r'''#!/usr/bin/env python3
from __future__ import annotations

import csv
import json
import os
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path


def cents(value) -> int:
    if isinstance(value, int):
        return value
    text = str(value).strip()
    if text == "":
        raise ValueError("empty amount")
    return int((Decimal(text) * Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def clean(value: str) -> str:
    return str(value).strip().lower()


def normalise(row: dict, source: str) -> dict:
    event_id = str(row.get("event_id", row.get("id", ""))).strip()
    region = clean(row.get("region", ""))
    kind = clean(row.get("kind", row.get("type", "")))
    if not event_id or not region or not kind:
        raise ValueError("missing required field")
    amount = row["cents"] if "cents" in row and str(row["cents"]).strip() else row.get("amount", "")
    amount_cents = int(amount) if "cents" in row and str(row.get("cents", "")).strip() else cents(amount)
    return {"event_id": event_id, "region": region, "kind": kind, "amount_cents": amount_cents, "source": source}


def iter_rows(path: Path):
    suffix = path.suffix.lower()
    if suffix == ".csv":
        with path.open(encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh):
                yield row
    elif suffix == ".jsonl":
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                try:
                    yield json.loads(line)
                except Exception:
                    yield {}
    elif suffix == ".txt":
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip() or line.startswith("#"):
                continue
            try:
                event_id, region, kind, amount = [part.strip() for part in line.split("|", 3)]
                yield {"event_id": event_id, "region": region, "kind": kind, "amount": amount}
            except Exception:
                yield {}


def run(input_dir: Path, output_dir: Path) -> None:
    records = []
    skipped = 0
    by_region: dict[str, int] = {}
    by_kind: dict[str, int] = {}
    for path in sorted(input_dir.iterdir()):
        if path.name == "schema.md" or not path.is_file() or path.suffix.lower() not in {".csv", ".jsonl", ".txt"}:
            continue
        for row in iter_rows(path):
            try:
                rec = normalise(dict(row), path.name)
            except Exception:
                skipped += 1
                continue
            records.append(rec)
            by_region[rec["region"]] = by_region.get(rec["region"], 0) + rec["amount_cents"]
            by_kind[rec["kind"]] = by_kind.get(rec["kind"], 0) + rec["amount_cents"]
    records.sort(key=lambda item: item["event_id"])
    output_dir.mkdir(parents=True, exist_ok=True)
    with (output_dir / "normalized.jsonl").open("w", encoding="utf-8", newline="\n") as fh:
        for rec in records:
            fh.write(json.dumps(rec, sort_keys=True, separators=(",", ":")) + "\n")
    summary = {
        "record_count": len(records),
        "skipped_count": skipped,
        "total_amount_cents": sum(r["amount_cents"] for r in records),
        "by_region": {k: by_region[k] for k in sorted(by_region)},
        "by_kind": {k: by_kind[k] for k in sorted(by_kind)},
    }
    (output_dir / "summary.json").write_text(json.dumps(summary, sort_keys=True, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    run(Path(os.environ.get("INPUT_DIR", "/app/data")), Path(os.environ.get("OUTPUT_DIR", "/app/out")))
'''


def main() -> None:
    app_root = Path(os.environ.get("APP_ROOT", "/app"))
    out = app_root / "out"
    out.mkdir(parents=True, exist_ok=True)
    script = out / "transform.py"
    script.write_text(TRANSFORM, encoding="utf-8", newline="\n")
    script.chmod(0o755)
    env = os.environ.copy()
    env["INPUT_DIR"] = str(app_root / "data")
    env["OUTPUT_DIR"] = str(app_root / "out")
    subprocess.run([sys.executable, str(script)], env=env, check=True)


if __name__ == "__main__":
    main()
