#!/usr/bin/env python3
"""Scaffold a new Harbor input bundle from templates/.

v2.0 changes over v1:

    * ``--category`` picks one of 16 human categories (see CATEGORIES.md).
      Each category maps to a canonical frontier-bench ``[metadata].category``
      + subcategory pair and to a per-category adjective/noun/MAGIC-byte pool
      that drives randomization.
    * ``--seed INT`` is optional.  Without it, the generator draws 64 random
      bits from ``secrets`` and prints the chosen seed so the run is
      reproducible.  With it, generation is byte-deterministic.
    * ``--random`` picks a random category too.  When ``--random`` is set,
      every other identifying argument (``--name``, ``--title``,
      ``--format-tag``, ``--format-ext``, ``--description``, ``--keywords``)
      becomes optional and is auto-generated.  A single required argument
      remains: ``--out``.
    * When any of the identifying arguments is omitted (with or without
      ``--random``), the generator synthesizes a coherent value from the
      seed + category so ``generate_bundle.py --out /tmp/x --category
      security`` is a valid one-liner.
    * Templates now carry additional placeholders that are derived from the
      seed rather than the CLI: ``{{SAMPLE_SEED}}``, ``{{CHALLENGE_SEED}}``,
      ``{{EVAL_SEED}}``, ``{{MAGIC_ASCII}}``, ``{{VERSION_NUM}}``,
      ``{{CATEGORY_CANONICAL}}``, ``{{SUBCATEGORY}}``,
      ``{{CATEGORY_HUMAN}}``, ``{{SEED_HEX}}``.

The generator remains dependency-free (stdlib only) and never touches paths
outside ``<out>/<name>/``.  It preserves executable bits on
``solution/solve.sh`` and ``tests/test.sh``.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import secrets
import shutil
import stat
import sys
from pathlib import Path
from typing import Iterable

_REPO_ROOT = Path(__file__).resolve().parent
_TEMPLATE_ROOT = _REPO_ROOT / "templates"

_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,63}$")
_TAG_RE = re.compile(r"^[A-Z][A-Z0-9]{2,7}$")
_EXT_RE = re.compile(r"^\.[a-z0-9]{2,8}$")

_SKIP_DIRS = {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"}
_SKIP_FILE_SUFFIXES = (".pyc", ".pyo")

_TEXT_SUFFIXES = {
    ".md", ".py", ".sh", ".toml", ".json", ".txt", ".yaml", ".yml",
    ".cfg", ".ini", ".dockerfile",
}


# ---------------------------------------------------------------------------
# Category taxonomy.  See CATEGORIES.md for the human-readable table.
# Each entry declares:
#   canonical    -- the frontier-bench [metadata].category (7 domains)
#   subcategory  -- an open-list [metadata].subcategory string
#   magic_pool   -- 5-byte ASCII magic candidates for the invented format
#   tag_prefix_pool -- short uppercase prefixes for --format-tag synthesis
#   ext_pool     -- lowercase file extensions (WITHOUT the leading dot)
#   noun_pool    -- narrative nouns used in the auto-description
#   verb_pool    -- narrative verbs used in the auto-description
#   producer_pool -- fictional systems that emit the format, used to open
#                    instruction.md with a concrete in-world backstory
#   keyword_pool -- keyword candidates for the [task].keywords array
# ---------------------------------------------------------------------------
_CATEGORIES: dict[str, dict] = {
    "software-engineering": {
        "canonical": "Software",
        "subcategory": "Systems",
        "family": "format-recovery",
        "notes": "closest match to the reference bundle",
        "magic_pool": [b"MICRO", b"HEXBF", b"ROLLP", b"BYTEA", b"CODEC"],
        "tag_prefix_pool": ["MICRO", "HEXBF", "ROLLP", "BYTEC"],
        "ext_pool": ["mbin", "hbin", "rbin", "bcod"],
        "noun_pool": ["container", "envelope", "packet", "blob", "record"],
        "verb_pool": ["decoded", "parsed", "reversed", "recovered"],
        "producer_pool": ["Halyard release bus", "BUILD-7 artifact pipeline", "Meridian packaging service", "Coreline build farm"],
        "keyword_pool": [
            "binary", "reverse-engineering", "python", "container",
            "format-recovery", "stdlib", "bytes", "protocol",
        ],
    },
    "system-admin": {
        "canonical": "Software",
        "subcategory": "Systems",
        "family": "format-recovery",
        "notes": "ops-style narrative",
        "magic_pool": [b"LOGRC", b"PROCT", b"NETST", b"MOUNT", b"CRONT"],
        "tag_prefix_pool": ["LOGRC", "PROCT", "NETST", "MOUNT"],
        "ext_pool": ["lrec", "psnp", "nstat", "mtab"],
        "noun_pool": ["log dump", "process snapshot", "mount table", "cron manifest"],
        "verb_pool": ["parsed", "diffed", "audited", "reconstructed"],
        "producer_pool": ["Nodewatch fleet agent", "OPS-3 host collector", "Sentinel inventory daemon", "Rampart config sweeper"],
        "keyword_pool": [
            "sysadmin", "ops", "log-parsing", "snapshot", "monitoring",
            "stdlib", "python", "binary",
        ],
    },
    "data-science": {
        "canonical": "ML",
        "subcategory": "Evaluation",
        "family": "format-recovery",
        "notes": "tabular flavor",
        "magic_pool": [b"CSVDX", b"PARQM", b"ARWMB", b"COLPK", b"DFRAM"],
        "tag_prefix_pool": ["CSVDX", "PARQM", "ARWMB", "COLPK"],
        "ext_pool": ["cdx", "pqm", "arw", "cpk"],
        "noun_pool": ["dataframe shard", "column-packed page", "tabular capture", "sample archive"],
        "verb_pool": ["loaded", "reconstructed", "sliced", "materialised"],
        "producer_pool": ["Quarry feature store", "PANEL-2 extract service", "Lattice sampling grid", "Ferrite dataset packer"],
        "keyword_pool": [
            "data-science", "tabular", "columnar", "packed",
            "evaluation", "python", "stdlib", "binary",
        ],
    },
    "security": {
        "canonical": "Security",
        "subcategory": "Reverse engineering",
        "family": "format-recovery",
        "notes": "packet/blob narrative",
        "magic_pool": [b"NONCE", b"VAULT", b"SEALB", b"CIPHR", b"KEYVL"],
        "tag_prefix_pool": ["NONCE", "VAULT", "SEALB", "CIPHR"],
        "ext_pool": ["nnc", "vlt", "slb", "cphr"],
        "noun_pool": ["sealed blob", "vault entry", "ciphered record", "opaque token"],
        "verb_pool": ["unsealed", "recovered", "decoded", "verified"],
        "producer_pool": ["Ironvault sealing service", "KMS-9 envelope daemon", "Bastion transit proxy", "Nightlock key courier"],
        "keyword_pool": [
            "security", "reverse-engineering", "binary", "vault",
            "container", "stdlib", "python", "auth",
        ],
    },
    "scientific-computing": {
        "canonical": "Science",
        "subcategory": "Physics",
        "family": "format-recovery",
        "notes": "numeric samples",
        "magic_pool": [b"WAVEF", b"SAMPF", b"TENSR", b"FIELD", b"GRIDX"],
        "tag_prefix_pool": ["WAVEF", "SAMPF", "TENSR", "FIELD"],
        "ext_pool": ["wvf", "smpf", "tsr", "fld"],
        "noun_pool": ["wave packet", "sample stream", "field snapshot", "grid dump"],
        "verb_pool": ["reconstructed", "sampled", "integrated", "recovered"],
        "producer_pool": ["Helios telemetry array", "RIG-5 acquisition frontend", "Kelvin instrument bus", "Solstice detector farm"],
        "keyword_pool": [
            "science", "numerical", "physics", "sampling",
            "binary", "stdlib", "python", "format-recovery",
        ],
    },
    "file-operations": {
        "canonical": "Software",
        "subcategory": "Systems",
        "family": "format-recovery",
        "notes": "archive/index narrative",
        "magic_pool": [b"FIDX1", b"ARCHV", b"MANFT", b"CATLG", b"TARIX"],
        "tag_prefix_pool": ["FIDX1", "ARCHV", "MANFT", "CATLG"],
        "ext_pool": ["fidx", "arv", "mft", "ctl"],
        "noun_pool": ["file index", "archive manifest", "catalog page", "directory snapshot"],
        "verb_pool": ["indexed", "cataloged", "manifested", "reconstructed"],
        "producer_pool": ["Cartogram archive indexer", "FS-6 catalog builder", "Ledgerbox backup appliance", "Strongroom vault packer"],
        "keyword_pool": [
            "file-operations", "archive", "index", "catalog",
            "manifest", "stdlib", "python", "binary",
        ],
    },
    "debugging": {
        "canonical": "Software",
        "subcategory": "Systems",
        "family": "format-recovery",
        "notes": "crash-dump narrative",
        "magic_pool": [b"CRSHD", b"COREZ", b"MDUMP", b"TRACE", b"BACKT"],
        "tag_prefix_pool": ["CRSHD", "COREZ", "MDUMP", "TRACE"],
        "ext_pool": ["crd", "cor", "mdz", "trc"],
        "noun_pool": ["crash dump", "memory core", "stack trace", "diagnostic capture"],
        "verb_pool": ["parsed", "reconstructed", "diagnosed", "recovered"],
        "producer_pool": ["Blackbox crash collector", "DBG-4 postmortem daemon", "Coredrop capture agent", "Faultline trace shipper"],
        "keyword_pool": [
            "debugging", "crash-dump", "core", "stack-trace",
            "diagnostics", "binary", "stdlib", "python",
        ],
    },
    "data-processing": {
        "canonical": "Software",
        "subcategory": "Data engineering",
        "family": "format-recovery",
        "notes": "ETL container flavor",
        "magic_pool": [b"ETLBK", b"BATCH", b"STGE1", b"PIPE1", b"MERGE"],
        "tag_prefix_pool": ["ETLBK", "BATCH", "STGE1", "PIPE1"],
        "ext_pool": ["etl", "bat", "stg", "pip"],
        "noun_pool": ["ETL batch", "staging page", "pipeline shard", "merge record"],
        "verb_pool": ["ingested", "batched", "staged", "recovered"],
        "producer_pool": ["Millrace ETL runner", "PIPE-8 staging service", "Confluence merge engine", "Sluicegate batch loader"],
        "keyword_pool": [
            "data-engineering", "etl", "pipeline", "batch",
            "staging", "python", "stdlib", "binary",
        ],
    },
    "model-training": {
        "canonical": "ML",
        "subcategory": "Training",
        "family": "format-recovery",
        "notes": "checkpoint blob flavor",
        "magic_pool": [b"CKPT1", b"WGHT1", b"OPTST", b"SHARD", b"EPCH1"],
        "tag_prefix_pool": ["CKPT1", "WGHT1", "OPTST", "SHARD"],
        "ext_pool": ["ckpt", "wgh", "opt", "shd"],
        "noun_pool": ["checkpoint shard", "weight page", "optimiser state", "training snapshot"],
        "verb_pool": ["loaded", "resumed", "reconstructed", "recovered"],
        "producer_pool": ["Anvil checkpoint writer", "TRN-2 trainer harness", "Foundry weight shipper", "Kilnworks state saver"],
        "keyword_pool": [
            "ml", "training", "checkpoint", "weights",
            "optimiser", "python", "stdlib", "binary",
        ],
    },
    "mathematics": {
        "canonical": "Science",
        "subcategory": "Math",
        "family": "format-recovery",
        "notes": "symbolic ordering",
        "magic_pool": [b"POLYP", b"MATRX", b"VECTM", b"FIELM", b"NUMPK"],
        "tag_prefix_pool": ["POLYP", "MATRX", "VECTM", "FIELM"],
        "ext_pool": ["pol", "mtx", "vcm", "flm"],
        "noun_pool": ["polynomial vector", "matrix page", "field element", "coefficient set"],
        "verb_pool": ["evaluated", "reconstructed", "solved", "recovered"],
        "producer_pool": ["Abacus solver farm", "SYM-3 algebra service", "Quadrature evaluation grid", "Numerary coefficient store"],
        "keyword_pool": [
            "math", "polynomial", "matrix", "field",
            "numerical", "python", "stdlib", "binary",
        ],
    },
    "machine-learning": {
        "canonical": "ML",
        "subcategory": "Inference",
        "family": "format-recovery",
        "notes": "tensor packet flavor",
        "magic_pool": [b"TENSF", b"VECTF", b"INFR1", b"BATIN", b"PREDX"],
        "tag_prefix_pool": ["TENSF", "VECTF", "INFR1", "BATIN"],
        "ext_pool": ["tsf", "vcf", "inf", "prd"],
        "noun_pool": ["tensor packet", "inference batch", "prediction record", "vector dump"],
        "verb_pool": ["decoded", "batched", "inferred", "recovered"],
        "producer_pool": ["Relay inference gateway", "INF-6 batch server", "Tensorport serving mesh", "Predictbox scoring node"],
        "keyword_pool": [
            "ml", "inference", "tensor", "prediction",
            "batch", "python", "stdlib", "binary",
        ],
    },
    "games": {
        "canonical": "Software",
        "subcategory": "Algorithms",
        "family": "format-recovery",
        "notes": "save-file / replay flavor",
        "magic_pool": [b"SAVEG", b"REPLY", b"MOVE1", b"BOARD", b"TURNS"],
        "tag_prefix_pool": ["SAVEG", "REPLY", "MOVE1", "BOARD"],
        "ext_pool": ["svg", "rpl", "mvs", "brd"],
        "noun_pool": ["save state", "replay tape", "move list", "board snapshot"],
        "verb_pool": ["restored", "replayed", "reconstructed", "recovered"],
        "producer_pool": ["Replayvault match recorder", "SAV-5 state serialiser", "Arcade session store", "Checkpointer save daemon"],
        "keyword_pool": [
            "games", "save-file", "replay", "state",
            "algorithms", "python", "stdlib", "binary",
        ],
    },
    "video-processing": {
        "canonical": "Media",
        "subcategory": "Design",
        "family": "format-recovery",
        "notes": "frame-packet flavor",
        "magic_pool": [b"FRMPK", b"GOP1X", b"MBLKK", b"KEYFR", b"CHNKV"],
        "tag_prefix_pool": ["FRMPK", "GOP1X", "MBLKK", "KEYFR"],
        "ext_pool": ["fpk", "gop", "mbk", "kfr"],
        "noun_pool": ["frame packet", "GOP chunk", "macroblock page", "keyframe capture"],
        "verb_pool": ["decoded", "reassembled", "reconstructed", "recovered"],
        "producer_pool": ["Reelworks transcode farm", "VID-9 packetiser", "Framebus capture card", "Cineport mux service"],
        "keyword_pool": [
            "media", "video", "frame", "codec",
            "keyframe", "python", "stdlib", "binary",
        ],
    },
    "data-querying": {
        "canonical": "Software",
        "subcategory": "Databases",
        "family": "format-recovery",
        "notes": "index / catalog flavor",
        "magic_pool": [b"IDXQR", b"BTRE1", b"PAGE1", b"HEAP1", b"CATQR"],
        "tag_prefix_pool": ["IDXQR", "BTRE1", "PAGE1", "HEAP1"],
        "ext_pool": ["idx", "bt1", "pg1", "hp1"],
        "noun_pool": ["index page", "btree node", "heap page", "catalog snapshot"],
        "verb_pool": ["indexed", "queried", "walked", "recovered"],
        "producer_pool": ["Indexwright storage engine", "QRY-4 page manager", "Catalogue btree writer", "Heapline table store"],
        "keyword_pool": [
            "databases", "index", "btree", "heap",
            "catalog", "python", "stdlib", "binary",
        ],
    },
    "optimization": {
        "canonical": "Software",
        "subcategory": "Algorithms",
        "family": "format-recovery",
        "notes": "schedule blob flavor",
        "magic_pool": [b"SCHDL", b"PLANN", b"ALLOC", b"TASK1", b"SLOT1"],
        "tag_prefix_pool": ["SCHDL", "PLANN", "ALLOC", "TASK1"],
        "ext_pool": ["sch", "pln", "alc", "tsk"],
        "noun_pool": ["schedule blob", "plan capture", "allocation record", "task page"],
        "verb_pool": ["scheduled", "planned", "allocated", "recovered"],
        "producer_pool": ["Dispatcher planning service", "OPT-7 allocator", "Schedulehouse solver", "Routemark planner daemon"],
        "keyword_pool": [
            "optimization", "scheduling", "planning", "allocation",
            "algorithms", "python", "stdlib", "binary",
        ],
    },
    "personal-assistant": {
        "canonical": "Operations",
        "subcategory": "Marketing",
        "family": "format-recovery",
        "notes": "reminder store flavor",
        "magic_pool": [b"RMNDR", b"NOTEX", b"TODO1", b"CALDX", b"ALRTX"],
        "tag_prefix_pool": ["RMNDR", "NOTEX", "TODO1", "CALDX"],
        "ext_pool": ["rmd", "ntx", "tdo", "cdx"],
        "noun_pool": ["reminder blob", "note capture", "todo list", "calendar page"],
        "verb_pool": ["decoded", "restored", "reconstructed", "recovered"],
        "producer_pool": ["Daybook reminder store", "PA-3 sync service", "Notekeeper journal daemon", "Agenda calendar packer"],
        "keyword_pool": [
            "ops", "reminder", "todo", "calendar",
            "assistant", "python", "stdlib", "binary",
        ],
    },
}


# Adjective + noun word pools for auto-name synthesis.  Kept small and
# stdlib-only.  Combined with the seed hex prefix these yield >1e8 unique
# names.
_ADJECTIVES = [
    "amber", "arctic", "azure", "bold", "brave", "brisk", "calm", "clever",
    "coral", "crisp", "dapper", "deft", "eager", "empty", "faint", "fancy",
    "fluent", "fresh", "gentle", "gilded", "glossy", "hazy", "hidden", "humble",
    "icy", "inky", "jaunty", "jolly", "keen", "lively", "lucid", "merry",
    "misty", "nimble", "olive", "opal", "pale", "petite", "plush", "polar",
    "quaint", "quiet", "rapid", "royal", "russet", "sable", "scarlet", "silent",
    "slate", "snowy", "solid", "somber", "spry", "stately", "sturdy", "sunny",
    "svelte", "swift", "tacit", "teal", "terse", "tidy", "tranquil", "urban",
    "valid", "vast", "vivid", "warm", "witty", "woven", "young", "zesty",
]
_NOUNS = [
    "acorn", "atlas", "beacon", "bloom", "brook", "canyon", "cedar", "cliff",
    "comet", "compass", "cove", "crest", "delta", "dune", "eagle", "echo",
    "ember", "falcon", "fern", "fjord", "forge", "gale", "geode", "glade",
    "grove", "harbor", "haven", "helix", "horizon", "island", "kestrel", "lagoon",
    "lantern", "ledger", "loft", "lumen", "meadow", "mesa", "moth", "nebula",
    "nectar", "notch", "oak", "ocean", "orbit", "orchid", "pebble", "pine",
    "pinion", "plateau", "prairie", "prism", "quartz", "quill", "ravine", "reef",
    "ridge", "river", "sage", "saffron", "seed", "shore", "silo", "slate",
    "sparrow", "spire", "spring", "spruce", "steppe", "summit", "swan", "thicket",
    "tide", "torch", "tundra", "vista", "willow", "zephyr",
]


# ---------------------------------------------------------------------------
# Argument validation helpers.  Raises ``_die`` with exit code 2 on failure.
# ---------------------------------------------------------------------------
def _die(msg: str, code: int = 2) -> "NoReturn":  # type: ignore[name-defined]
    print(f"[generate_bundle] ERROR: {msg}", file=sys.stderr)
    sys.exit(code)


def _pick_seed() -> int:
    """Return a non-deterministic 63-bit seed drawn from ``secrets``.

    We stay under 2**63 so seed representations fit int64 sinks (Rust,
    Java, Go) if a downstream family recipe ever needs to persist them.
    """
    return secrets.randbits(63)


def _seeded_random(seed: int) -> random.Random:
    """Return an isolated ``random.Random`` primed with ``seed``.

    Using a private ``Random`` instance means our generation is completely
    isolated from any process-global RNG state, which is what makes runs
    with the same ``--seed`` byte-deterministic.
    """
    return random.Random(seed)


def _auto_name(rng: random.Random, category: str, seed: int) -> str:
    """Synthesize a unique bundle directory name.

    Format: ``<category-slug>-<adjective>-<noun>-<seed_hex>``.

    * category-slug is the CLI category (already valid dir chars).
    * adjective + noun come from the module-level pools.
    * seed_hex is 6 lowercase hex chars derived from ``seed``.

    The resulting name is guaranteed to match ``_NAME_RE`` because every
    component is [a-z0-9-]+ and the seed hex distinguishes runs.
    """
    adj = rng.choice(_ADJECTIVES)
    noun = rng.choice(_NOUNS)
    seed_hex = f"{seed & 0xFFFFFF:06x}"
    return f"{category}-{adj}-{noun}-{seed_hex}"


def _auto_title(name: str) -> str:
    """Convert 'security-swift-comet-1a2b3c' to 'Security Swift Comet 1a2b3c'."""
    return " ".join(part.capitalize() for part in name.split("-"))


def _auto_format_tag(rng: random.Random, category: str) -> str:
    """Pick a valid --format-tag from the category's tag_prefix_pool.

    We simply pick one of the pre-vetted prefixes; every entry in every
    pool already satisfies ``_TAG_RE``.
    """
    return rng.choice(_CATEGORIES[category]["tag_prefix_pool"])


def _auto_format_ext(rng: random.Random, category: str) -> str:
    """Pick a valid --format-ext with leading dot from the category's ext_pool."""
    return "." + rng.choice(_CATEGORIES[category]["ext_pool"])


def _auto_description(rng: random.Random, category: str, tag: str, ext: str) -> str:
    verb = rng.choice(_CATEGORIES[category]["verb_pool"])
    noun = rng.choice(_CATEGORIES[category]["noun_pool"])
    return (
        f"Recover the decoder for {tag}, an invented {noun} format used as "
        f"a proof-of-concept task; every {ext.lstrip('.')} file must be "
        f"{verb} into a JSON document."
    )


def _auto_keywords(rng: random.Random, category: str) -> str:
    pool = list(_CATEGORIES[category]["keyword_pool"])
    rng.shuffle(pool)
    return ",".join(pool[:5])


def _auto_magic(rng: random.Random, category: str) -> bytes:
    return rng.choice(_CATEGORIES[category]["magic_pool"])


def _auto_container_noun(rng: random.Random, category: str) -> str:
    return rng.choice(_CATEGORIES[category]["noun_pool"])


def _auto_producer(rng: random.Random, category: str) -> str:
    return rng.choice(_CATEGORIES[category]["producer_pool"])


def _auto_version(rng: random.Random) -> int:
    """VERSION 1..5 chosen from seed.  Kept small so u8 slot is always fine."""
    return rng.randint(1, 5)


def _derive_seed(root: int, tag: str) -> int:
    """Derive a stable child seed from a root seed and a string tag.

    Uses BLAKE2b so the derivation is deterministic without depending on
    Python's hash randomization.  We keep 63 bits so downstream int-typed
    consumers see a non-negative value.
    """
    digest = hashlib.blake2b(
        f"{root}:{tag}".encode("utf-8"), digest_size=8
    ).digest()
    return int.from_bytes(digest, "big") & ((1 << 63) - 1)


def _derive_guid(root: int) -> str:
    """Derive a stable UUID-shaped harbor-canary GUID from the root seed."""
    digest = hashlib.blake2b(
        f"{root}:harbor-canary".encode("utf-8"), digest_size=16
    ).hexdigest()
    return f"{digest[:8]}-{digest[8:12]}-{digest[12:16]}-{digest[16:20]}-{digest[20:32]}"


# ---------------------------------------------------------------------------
# Substitution table.  Built once per invocation from the fully-resolved
# arguments (either user-supplied or auto-generated).
# ---------------------------------------------------------------------------
def _keywords_toml_array(raw: str) -> str:
    tokens = [tok.strip() for tok in raw.split(",") if tok.strip()]
    return "[" + ", ".join(json.dumps(tok) for tok in tokens) + "]"


def _format_number(value: float | int) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if float(value).is_integer():
        return f"{value:.1f}"
    return repr(float(value))


def _magic_ascii_literal(magic: bytes) -> str:
    """Render 5-byte ASCII MAGIC as a Python-source b"..." literal.

    All pool entries are pure ASCII so json.dumps yields a bytes-safe
    string; we just prefix with ``b`` and swap ``"`` escaping to make the
    output valid inside Python source.
    """
    txt = magic.decode("ascii")
    escaped = txt.replace("\\", "\\\\").replace('"', '\\"')
    return f'b"{escaped}"'


def _magic_hex_bytes(magic: bytes) -> str:
    """Render 5-byte MAGIC as space-separated lowercase hex for docs."""
    return " ".join(f"{b:02x}" for b in magic)


def _build_substitutions(args: argparse.Namespace) -> dict[str, str]:
    ext_bare = args.format_ext.lstrip(".")
    cat = _CATEGORIES[args.category]
    keywords_toml = _keywords_toml_array(args.keywords)
    tags_toml = _keywords_toml_array(args.tags) if args.tags else keywords_toml
    return {
        # v1 placeholders (preserved for backward compatibility with instruction.md,
        # solve.py, and the environment/data/ template files).
        "{{BUNDLE_NAME}}": args.name,
        "{{BUNDLE_TITLE}}": args.title,
        "{{FORMAT_TAG}}": args.format_tag,
        "{{FORMAT_EXT}}": ext_bare,
        "{{TASK_DESCRIPTION}}": args.description,
        "{{TASK_KEYWORDS}}": keywords_toml,
        # v2 placeholders retained for docs/README that still reference the
        # human-vs-canonical taxonomy split.
        "{{CATEGORY_CANONICAL}}": cat["canonical"],
        "{{SUBCATEGORY}}": cat["subcategory"],
        "{{CATEGORY_HUMAN}}": args.category,
        "{{SEED_HEX}}": f"{args.seed:016x}",
        "{{SAMPLE_SEED}}": str(_derive_seed(args.seed, "sample")),
        "{{CHALLENGE_SEED}}": str(_derive_seed(args.seed, "challenge")),
        "{{EVAL_SEED}}": str(_derive_seed(args.seed, "eval")),
        "{{MAGIC_ASCII}}": _magic_ascii_literal(args.magic),
        "{{MAGIC_HEX}}": _magic_hex_bytes(args.magic),
        "{{VERSION_NUM}}": str(args.version),
        "{{VERSION_NUM_HEX}}": f"{args.version:02x}",
        "{{HARBOR_CANARY_GUID}}": _derive_guid(args.seed),
        "{{CONTAINER_NOUN}}": args.container_noun,
        "{{PRODUCER_SYSTEM}}": args.producer_system,
        "{{ARTIFACTS}}": args.artifacts_toml,
        "{{DIFFICULTY}}": args.difficulty,
        "{{CATEGORY}}": args.category,
        "{{TASK_TAGS}}": tags_toml,
        "{{ESTIMATED_DURATION_SEC}}": _format_number(args.estimated_duration_sec),
        "{{EXPERT_TIME_MIN}}": _format_number(args.expert_time_estimate_min),
        "{{EXPERT_TIME_HR}}": f"{args.expert_time_estimate_min / 60:g}",
        "{{JUNIOR_TIME_MIN}}": _format_number(args.junior_time_estimate_min),
        "{{JUNIOR_TIME_HR}}": f"{args.junior_time_estimate_min / 60:g}",
        "{{VERIFIER_TIMEOUT_SEC}}": _format_number(args.verifier_timeout_sec),
        "{{AGENT_TIMEOUT_SEC}}": _format_number(args.agent_timeout_sec),
        "{{AGENT_TIMEOUT_SEC_INT}}": str(int(args.agent_timeout_sec)),
        "{{AGENT_TIMEOUT_HR}}": f"{args.agent_timeout_sec / 3600:g}",
        "{{BUILD_TIMEOUT_SEC}}": _format_number(args.build_timeout_sec),
        "{{DOCKER_IMAGE}}": args.docker_image,
        "{{CPUS}}": str(args.cpus),
        "{{MEMORY_MB}}": str(args.memory_mb),
        "{{STORAGE_MB}}": str(args.storage_mb),
        "{{GPUS}}": str(args.gpus),
        "{{ALLOW_INTERNET}}": "true" if args.allow_internet else "false",
        "{{MCP_SERVERS}}": args.mcp_servers_toml,
    }


# ---------------------------------------------------------------------------
# File walking + rewriting.
# ---------------------------------------------------------------------------
def _is_text_file(path: Path) -> bool:
    if path.name == "Dockerfile":
        return True
    if path.suffix == "":
        return False
    return path.suffix.lower() in _TEXT_SUFFIXES


def _apply_substitutions(text: str, subs: dict[str, str]) -> str:
    for placeholder, value in subs.items():
        text = text.replace(placeholder, value)
    return text


def _rewrite_path(rel_path: Path, subs: dict[str, str]) -> Path:
    parts = []
    for segment in rel_path.parts:
        new = segment
        for placeholder, value in subs.items():
            new = new.replace(placeholder, value)
        parts.append(new)
    return Path(*parts) if parts else rel_path


def _walk_templates(root: Path) -> Iterable[Path]:
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
        for fname in filenames:
            if any(fname.endswith(suf) for suf in _SKIP_FILE_SUFFIXES):
                continue
            yield Path(dirpath, fname)


def _ensure_exec(path: Path) -> None:
    if not path.exists():
        return
    st = path.stat()
    path.chmod(st.st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _preserve_exec(src: Path, dst: Path) -> None:
    src_st = src.stat()
    if src_st.st_mode & (stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH):
        _ensure_exec(dst)


# ---------------------------------------------------------------------------
# Argument resolution: fills in every auto-generatable arg from the seed
# and category before validation and substitution.
# ---------------------------------------------------------------------------
def _resolve_args(args: argparse.Namespace) -> argparse.Namespace:
    # 1. Seed.  If unset, draw a fresh one and print it so runs are
    #    reproducible.
    if args.seed is None:
        args.seed = _pick_seed()
        print(f"[generate_bundle] seed={args.seed} (auto)")
    rng = _seeded_random(args.seed)

    # 2. Category.  If --random is set, pick one; else default to
    #    software-engineering.
    if args.random or args.category is None:
        args.category = rng.choice(sorted(_CATEGORIES.keys()))
    if args.category not in _CATEGORIES:
        _die(
            f"--category '{args.category}' not in {sorted(_CATEGORIES)}"
        )

    # 3. Every other identifying arg is auto-generated if missing.
    #    Order matters: --format-tag, --format-ext, --name, --title,
    #    --description, --keywords all consume from the RNG so the same
    #    seed always produces the same output.
    if args.format_tag is None:
        args.format_tag = _auto_format_tag(rng, args.category)
    if args.format_ext is None:
        args.format_ext = _auto_format_ext(rng, args.category)
    if args.name is None:
        args.name = _auto_name(rng, args.category, args.seed)
    if args.title is None:
        args.title = _auto_title(args.name)
    if args.description is None:
        args.description = _auto_description(
            rng, args.category, args.format_tag, args.format_ext
        )
    if args.keywords is None:
        args.keywords = _auto_keywords(rng, args.category)

    # 4. Derived format parameters (never CLI-visible).
    args.magic = _auto_magic(rng, args.category)
    args.version = _auto_version(rng)
    args.container_noun = _auto_container_noun(rng, args.category)
    args.producer_system = _auto_producer(rng, args.category)

    # 5. Slim task.toml defaults.  These match the format-recovery bundles
    #    the generator ships; per-task overrides come in through CLI flags.
    if args.difficulty is None:
        args.difficulty = "hard"
    if args.docker_image is None:
        args.docker_image = f"terminal-bench/{args.name}:latest"
    if args.tags is None:
        args.tags = args.keywords
    args.artifacts_toml = '["/app/decode.py", "/app/encode.py"]'
    args.mcp_servers_toml = "[]"
    if args.estimated_duration_sec is None:
        args.estimated_duration_sec = 7200.0
    if args.expert_time_estimate_min is None:
        args.expert_time_estimate_min = 480.0
    if args.junior_time_estimate_min is None:
        args.junior_time_estimate_min = 1440.0
    if args.verifier_timeout_sec is None:
        args.verifier_timeout_sec = 2700.0
    if args.agent_timeout_sec is None:
        args.agent_timeout_sec = 7200.0
    if args.build_timeout_sec is None:
        args.build_timeout_sec = 900.0
    args.cpus = 2
    args.memory_mb = 2048
    args.storage_mb = 10240
    args.gpus = 0
    args.allow_internet = False

    return args


def _validate_args(args: argparse.Namespace) -> None:
    if not _NAME_RE.match(args.name):
        _die(f"--name '{args.name}' violates {_NAME_RE.pattern}")
    if not _TAG_RE.match(args.format_tag):
        _die(f"--format-tag '{args.format_tag}' violates {_TAG_RE.pattern}")
    if not _EXT_RE.match(args.format_ext):
        _die(f"--format-ext '{args.format_ext}' violates {_EXT_RE.pattern}")
    if not args.title.strip():
        _die("--title cannot be blank")
    if not args.description.strip():
        _die("--description cannot be blank")
    if not args.keywords.strip():
        _die("--keywords cannot be blank")
    if len(args.magic) != 5:
        _die(f"MAGIC bytes must be length 5, got {len(args.magic)}")


# ---------------------------------------------------------------------------
# Main scaffold path.  Kept small so callers can import scaffold_bundle().
# ---------------------------------------------------------------------------
def scaffold_bundle(args: argparse.Namespace) -> Path:
    args = _resolve_args(args)
    _validate_args(args)

    if not _TEMPLATE_ROOT.is_dir():
        _die(f"templates/ directory missing: {_TEMPLATE_ROOT}")

    subs = _build_substitutions(args)

    out_root = Path(args.out).expanduser().resolve()
    if not out_root.is_dir():
        _die(f"--out '{out_root}' is not an existing directory")

    target = out_root / args.name
    if target.exists():
        if not args.force:
            _die(
                f"target '{target}' already exists; use --force to overwrite",
                code=1,
            )
        shutil.rmtree(target)

    target.mkdir(parents=True)

    for src in _walk_templates(_TEMPLATE_ROOT):
        rel = src.relative_to(_TEMPLATE_ROOT)
        rel_out = _rewrite_path(rel, subs)
        dst = target / rel_out
        dst.parent.mkdir(parents=True, exist_ok=True)

        if _is_text_file(src):
            text = src.read_text(encoding="utf-8")
            # newline="\n" is load-bearing: write_text() defaults to
            # newline=None, which translates "\n" to os.linesep (CRLF on
            # Windows).  CRLF in tests/test.sh breaks bash, and the bundle
            # then scores nothing regardless of agent quality.
            dst.write_text(
                _apply_substitutions(text, subs), encoding="utf-8", newline="\n"
            )
        else:
            shutil.copy2(src, dst)

        _preserve_exec(src, dst)

    _ensure_exec(target / "solution" / "solve.sh")
    _ensure_exec(target / "tests" / "test.sh")

    return target


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="generate_bundle.py",
        description=(
            "Scaffold a Harbor input bundle from templates/. "
            "In v2 every identifying argument except --out is optional; the "
            "generator will auto-synthesize a unique random task if omitted."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument(
        "--out",
        required=True,
        help="Directory to scaffold into.  The bundle is created at "
        "<out>/<name>/.  Typically points at harness/Tasks_INPUT/.",
    )
    p.add_argument(
        "--category",
        choices=sorted(_CATEGORIES.keys()),
        default=None,
        help=(
            "One of the 16 human categories.  See CATEGORIES.md.  "
            "Defaults to 'software-engineering' when --random is not set."
        ),
    )
    p.add_argument(
        "--seed",
        type=int,
        default=None,
        help="Deterministic seed for randomization.  Omit for a fresh "
        "random seed (which is printed).",
    )
    p.add_argument(
        "--random",
        action="store_true",
        help="Pick a random category too, on top of the random seed.",
    )
    p.add_argument(
        "--name",
        default=None,
        help="Bundle directory name.  Auto-synthesized when omitted.  "
        "Regex: %s" % _NAME_RE.pattern,
    )
    p.add_argument(
        "--title",
        default=None,
        help="Human-readable task title (defaults to Title-Cased --name).",
    )
    p.add_argument(
        "--format-tag",
        default=None,
        help="Short uppercase tag identifying the invented format "
        "(auto-picked from the category pool when omitted).  "
        "Regex: %s" % _TAG_RE.pattern,
    )
    p.add_argument(
        "--format-ext",
        default=None,
        help="Lowercase file extension for the invented format including "
        "the leading dot (auto-picked when omitted).  Regex: %s" % _EXT_RE.pattern,
    )
    p.add_argument(
        "--description",
        default=None,
        help="One-sentence task description (auto-synthesized when omitted).",
    )
    p.add_argument(
        "--keywords",
        default=None,
        help="Comma-separated keyword list for task.toml (auto-synthesized when omitted).",
    )
    p.add_argument(
        "--tags",
        default=None,
        help="Comma-separated tag list for [metadata].tags (defaults to --keywords).",
    )
    p.add_argument(
        "--difficulty",
        choices=("easy", "medium", "hard"),
        default=None,
        help="Task difficulty written to [metadata].difficulty (default: hard).",
    )
    p.add_argument(
        "--docker-image",
        default=None,
        help=(
            "Docker image tag written to [environment].docker_image "
            "(default: terminal-bench/<name>:latest)."
        ),
    )
    p.add_argument(
        "--estimated-duration-sec",
        type=float,
        default=None,
        help="[metadata].estimated_duration_sec (default: 7200.0).",
    )
    p.add_argument(
        "--expert-time-min",
        dest="expert_time_estimate_min",
        type=float,
        default=None,
        help="[metadata].expert_time_estimate_min (default: 480.0).",
    )
    p.add_argument(
        "--junior-time-min",
        dest="junior_time_estimate_min",
        type=float,
        default=None,
        help="[metadata].junior_time_estimate_min (default: 1440.0).",
    )
    p.add_argument(
        "--verifier-timeout-sec",
        type=float,
        default=None,
        help="[verifier].timeout_sec (default: 2700.0).",
    )
    p.add_argument(
        "--agent-timeout-sec",
        type=float,
        default=None,
        help="[agent].timeout_sec (default: 7200.0).",
    )
    p.add_argument(
        "--build-timeout-sec",
        type=float,
        default=None,
        help="[environment].build_timeout_sec (default: 900.0).",
    )
    p.add_argument(
        "--force",
        action="store_true",
        help="Overwrite an existing <out>/<name>/ tree.",
    )
    return p


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    target = scaffold_bundle(args)

    print(f"[generate_bundle] scaffolded: {target}")
    print(f"[generate_bundle] category: {args.category}")
    print(f"[generate_bundle] name:     {args.name}")
    print(f"[generate_bundle] tag:      {args.format_tag}  ext: {args.format_ext}")
    print(f"[generate_bundle] magic:    {args.magic!r}  version: {args.version}")
    print(f"[generate_bundle] seed:     {args.seed}")
    print("[generate_bundle] next steps:")
    print("  1. Edit environment/data/*-v1.0-DRAFT.md if you want to alter the format.")
    print("  2. python3 tests/test_output.py environment  # regenerate corpus")
    print(
        "  3. python3 '{parent}/validate_bundle.py' '{target}'".format(
            parent=_REPO_ROOT, target=target
        )
    )
    print("  4. harbor run --path <bundle> --agent oracle   # expect reward 1.000")
    print("  5. harbor run --path <bundle> --agent nop      # expect reward < 1.000")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
