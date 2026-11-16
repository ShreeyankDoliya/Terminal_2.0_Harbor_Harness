# gridjournal

Replays a Quillgrid workspace export (base snapshot, client feeds and ingest receipts) into the state of every book at the export's `as_of` instant, recalculates every formula exactly and writes the replay documents.

    PYTHONPATH=src python3 -m gridjournal EXPORT_DIR OUT_DIR
    PYTHONPATH=src python3 -m unittest discover -s tests -v

Standard library only. Python 3.11 or newer.

Layout:

- `src/gridjournal/parser.py`: export readers, principal matching and the formula tokenizer
- `src/gridjournal/core.py`: sequencing, moves through concurrent edits, replay and structural rewrites
- `src/gridjournal/calc.py`: exact evaluation and cycle detection
- `src/gridjournal/report.py`: the three output documents
- `tests/`: the visible suite and its fixture export
