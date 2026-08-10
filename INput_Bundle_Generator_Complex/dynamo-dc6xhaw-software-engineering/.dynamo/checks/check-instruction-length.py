#!/usr/bin/env python3
"""Fail if instruction.md is longer than the token budget.

TB2 keeps prompts realistic/concise: instructions must be <= 1500 tokens. Counted
with the GPT-5.4-family tokenizer (tiktoken o200k_base) so the count matches what
the agent's model actually consumes. Falls back to a rough approximation only if
tiktoken is unavailable (and says so).

Usage: check-instruction-length.py <task-dir>   (reads <task-dir>/instruction.md)
"""
import sys

MAX_TOKENS = 1500


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: check-instruction-length.py <task-dir>", file=sys.stderr)
        return 2
    path = f"{sys.argv[1].rstrip('/')}/instruction.md"
    try:
        text = open(path, encoding="utf-8").read()
    except FileNotFoundError:
        print(f"FAIL {path}: file not found")
        return 1

    approx = False
    try:
        import tiktoken
        n = len(tiktoken.get_encoding("o200k_base").encode(text))
    except Exception:
        # crude fallback so the check still runs offline / without tiktoken
        n = max(len(text) // 4, len(text.split()))
        approx = True

    tag = " (approx — tiktoken unavailable)" if approx else ""
    if n > MAX_TOKENS:
        print(f"FAIL {path}: instruction is {n} tokens{tag}; max {MAX_TOKENS}. "
              "Keep it concise — state the goal and required outputs, drop backstory/filler.")
        return 1
    print(f"OK {path}: {n} tokens{tag} (<= {MAX_TOKENS})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
