"""Command line: ``python -m gridjournal EXPORT_DIR OUT_DIR``."""
from __future__ import annotations

import sys

from .report import write


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: python -m gridjournal EXPORT_DIR OUT_DIR", file=sys.stderr)
        return 2
    write(argv[0], argv[1])
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
