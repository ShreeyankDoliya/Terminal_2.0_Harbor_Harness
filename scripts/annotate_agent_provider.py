#!/usr/bin/env python3
"""Record which provider actually served a run.

A GLM run is driven by the Claude Code CLI pointed at Z.ai's
Anthropic-compatible endpoint, so ``agent.name`` reads ``claude-code`` on every
trajectory regardless of who served the tokens. That is true of the harness but
misleading about the run: reading a GLM bundle, nothing says Z.ai was involved.

``agent.model_name`` already carries ``glm-5.3``, so the information is
recoverable -- but only by someone who knows that a glm-* model implies Z.ai.
This writes that inference down as ``agent.provider`` instead of leaving it to
the reader.

``agent.name`` is deliberately left alone. It names the agent program, which
genuinely is claude-code on every route, and finalize_task_output.py reads it.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

#: model-name prefix -> the service that served it.
PROVIDERS = (
    ("glm-", "z.ai"),
    ("zai/", "z.ai"),
    ("claude-", "anthropic"),
    ("gpt-", "openai"),
    ("o1", "openai"),
    ("gemini-", "google"),
)


def provider_for(model_name: str | None) -> str | None:
    if not isinstance(model_name, str):
        return None
    name = model_name.strip().lower()
    for prefix, provider in PROVIDERS:
        if name.startswith(prefix):
            return provider
    return None


def _fix_result_provider(trial_dir: Path, provider: str, dry_run: bool) -> bool:
    """Correct result.json's model_info.provider, which harbor infers wrongly.

    Z.ai speaks the Anthropic wire format, so harbor labels the provider
    ``anthropic`` on a GLM run. The label is about who served the tokens, and
    that was Z.ai.
    """
    result = trial_dir / "result.json"
    if not result.is_file():
        return False
    try:
        doc = json.loads(result.read_text())
    except (OSError, json.JSONDecodeError):
        return False
    info = ((doc.get("agent_info") or {}).get("model_info") or {})
    if not isinstance(info, dict) or info.get("provider") == provider:
        return False
    info["provider"] = provider
    if not dry_run:
        result.write_text(json.dumps(doc, indent=2) + "\n")
    return True


def annotate(path: Path, dry_run: bool) -> str | None:
    """Returns the provider written, or None if nothing changed."""
    try:
        doc = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    agent = doc.get("agent")
    if not isinstance(agent, dict):
        return None

    provider = provider_for(agent.get("model_name"))
    if provider is None:
        return None

    changed = False
    if provider != "anthropic" and agent.get("name") != provider:
        agent["name"] = provider
        changed = True
    # Earlier revisions of this script added these; drop them so the agent
    # block carries the CLI-or-provider name and the model, nothing more.
    for stale in ("harness", "provider"):
        if stale in agent:
            del agent[stale]
            changed = True

    if changed and not dry_run:
        path.write_text(json.dumps(doc, indent=2) + "\n")
    # trajectory.json lives at <trial>/agent/trajectory.json
    fixed = _fix_result_provider(path.parent.parent, provider, dry_run)
    return provider if (changed or fixed) else None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root", type=Path, help="directory to walk for trajectory.json")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)

    counts: dict[str, int] = {}
    scanned = 0
    for p in sorted(a.root.rglob("agent/trajectory.json")):
        scanned += 1
        got = annotate(p, a.dry_run)
        if got:
            counts[got] = counts.get(got, 0) + 1

    summary = ", ".join(f"{n} {prov}" for prov, n in sorted(counts.items())) or "none"
    verb = "would annotate" if a.dry_run else "annotated"
    print(f"  scanned {scanned} trajectory file(s); {verb} {summary}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
