#!/usr/bin/env python3
"""Pre-download the Headroom Kompress model so the first real request compresses.

WHY THIS EXISTS
---------------
Headroom's deep compression path is an ML model (``chopratejas/kompress-v2-base``,
~834 MB) that is NOT bundled with the ``headroom-ai`` wheel. On a cold cache the
library does not block the request thread on that download — it kicks off a
background fetch and routes around the deep path, logging::

    Kompress model not ready; requests will not be compressed.

and returns the content verbatim. That is the correct production behaviour (a
274 MB download racing a 20 s compression deadline would fail open anyway), but
it means the first N requests of every fresh box silently save nothing. Measured
locally: 57 s for the initial download, then ~8 s to load into a fresh process.

So this script does the one thing the library deliberately won't: fetch the
model up front, once, before the run starts. It is a no-op on every subsequent
invocation.

CONTRACT
--------
* ALWAYS exits 0. A warmup failure must never fail a trajectory run — the run
  simply proceeds with compression degraded to no-op, exactly as it does today.
* Fast path is a directory stat: if the model is already in the HuggingFace
  cache, this returns in milliseconds without importing torch/onnxruntime.
* Only runs when compression is actually switched on. Both the in-process path
  (``HARBOR_HEADROOM_ENABLED``) and the bridge path (``ANUBIS_CC_HEADROOM``)
  share the same model, so either flag justifies the download.

WHY NOT WARM THE PROCESS TOO
----------------------------
Loading the model here would warm *this* throwaway process, not the bridge or
the Harbor worker that actually serves requests. Only the on-disk download
carries across process boundaries, so that is all this script targets.
"""

from __future__ import annotations

import os
import signal
import sys
from pathlib import Path

# Generous ceiling for the one-time fetch. Hit only when HuggingFace is slow or
# unreachable; on timeout we give up quietly and let the run proceed
# uncompressed rather than holding a trajectory hostage to a model download.
_TIMEOUT_SEC = 900


def _truthy(value: str | None) -> bool:
    return (value or "").strip().lower() in ("1", "true", "yes", "on")


def _enabled() -> bool:
    # Either path being on is reason enough: both resolve to the same model.
    return _truthy(os.environ.get("HARBOR_HEADROOM_ENABLED")) or _truthy(
        os.environ.get("ANUBIS_CC_HEADROOM")
    )


def _cache_root() -> Path:
    """Resolve the HuggingFace hub cache the same way the library does.

    Prefers huggingface_hub's own constant so HF_HOME / HF_HUB_CACHE overrides
    are honoured; falls back to the documented default when the package is not
    importable (in which case headroom itself could not load the model either,
    and we are about to bail out anyway).
    """
    try:
        from huggingface_hub.constants import HF_HUB_CACHE  # type: ignore[import-not-found]

        return Path(HF_HUB_CACHE)
    except Exception:
        return Path.home() / ".cache" / "huggingface" / "hub"


def _already_cached(model_id: str) -> bool:
    # HuggingFace lays repos out as <cache>/models--<owner>--<name>/snapshots/<rev>/...
    # An empty or blob-less directory means an interrupted download, so require
    # at least one materialised file under snapshots/ before claiming a hit.
    repo_dir = _cache_root() / ("models--" + model_id.replace("/", "--"))
    snapshots = repo_dir / "snapshots"
    if not snapshots.is_dir():
        return False
    return any(p.is_file() for p in snapshots.rglob("*"))


def _on_timeout(_signum: int, _frame: object) -> None:
    raise TimeoutError(f"headroom warmup exceeded {_TIMEOUT_SEC}s")


def main() -> int:
    if not _enabled():
        return 0

    # Imported lazily and behind the cache check so the common (already-warm)
    # path never pays the torch/onnxruntime import cost.
    try:
        from headroom.transforms.kompress_compressor import (  # type: ignore[import-not-found]
            HF_MODEL_ID,
            KompressCompressor,
        )
    except Exception as exc:
        # headroom-ai not installed, or its internals moved in a newer release.
        # Either way the run is fine: compression degrades to a no-op.
        print(f"[headroom-warmup] skipped ({exc.__class__.__name__}: {exc})")
        return 0

    if _already_cached(HF_MODEL_ID):
        return 0

    print(
        f"[headroom-warmup] fetching {HF_MODEL_ID} (~834 MB, one time). "
        "Without it the first requests of this run compress nothing."
    )

    # SIGALRM bounds the blocking download. Available on macOS and Linux, which
    # is everywhere this harness runs; guarded anyway so an unsupported
    # platform degrades to "no ceiling" rather than crashing.
    try:
        signal.signal(signal.SIGALRM, _on_timeout)
        signal.alarm(_TIMEOUT_SEC)
    except Exception:
        pass

    try:
        compressor = KompressCompressor()
        # A real compress() call is what actually pulls the weights; the text
        # only needs to be long enough to reach the deep path.
        compressor.compress("warmup " * 400, allow_download=True)
        print("[headroom-warmup] model cached")
    except Exception as exc:
        print(f"[headroom-warmup] fetch failed, continuing uncompressed: {exc}")
    finally:
        try:
            signal.alarm(0)
        except Exception:
            pass

    return 0


if __name__ == "__main__":
    # Belt and braces: even an unexpected error at import/teardown must not
    # take the run down with it.
    try:
        sys.exit(main())
    except Exception as exc:  # pragma: no cover - defensive
        print(f"[headroom-warmup] unexpected error, continuing: {exc}")
        sys.exit(0)
