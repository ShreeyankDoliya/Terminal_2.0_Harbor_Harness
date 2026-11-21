"""Shared masking primitives for final client delivery.

A delivered bundle must not name the task. The directory, the TOML, the oracle,
the verifier and the recorded trajectories all carry the authoring slug, and a
client who reads any of them can look the task up. This module replaces every
occurrence of that slug with one deterministic UUIDv5 and nothing else.

The UUID is derived, never random, so two operators on two machines masking the
same task produce the same identifier, and a task that is re-delivered after a
QC fix keeps the identifier it shipped with.

    MASK_NAMESPACE = uuid5(NAMESPACE_URL, "https://ethara.ai/anubis/final-delivery-masking")
    identifier     = uuid5(MASK_NAMESPACE, "<original bundle directory name>")

The namespace seed is a URL we own, so the namespace itself is reproducible
from this file alone; it is pinned below as a literal and asserted on import so
an accidental edit to the seed cannot silently renumber every delivered task.

Derivation takes the authoring slug, not the bundle bytes. Bundle bytes change
whenever QC fixes land, and an identifier that moved with the bytes would make
the same task arrive at the client twice under two names.
"""

from __future__ import annotations

import json
import re
import shutil
import uuid
from dataclasses import dataclass, field
from pathlib import Path

# The namespace seed and the namespace it produces. The assert is the guard:
# change the seed and the literal stops matching, so the mistake surfaces at
# import time instead of in a delivery.
NAMESPACE_SEED = "https://ethara.ai/anubis/final-delivery-masking"
MASK_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, NAMESPACE_SEED)
assert str(MASK_NAMESPACE) == "6ade1436-3d67-5d4f-b47a-0bd4590db73d", (
    "the masking namespace changed; every already-delivered identifier would move"
)

# Input_Bundle_QC/structure_qc.py applies this to the bundle directory name (S1)
# and derives [task] name from it (T13). A canonical dashed UUID satisfies it:
# it starts with a hex digit, holds only lowercase hex and hyphens, and 36
# characters sits inside the 3..64 window.
BUNDLE_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,63}$")
CANONICAL_UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
)

# The five entries structure_qc.py allows at a bundle root, plus the recorded
# runs directory it accepts by delivery policy.
REQUIRED_ROOT_ENTRIES = ("environment", "instruction.md", "solution", "task.toml", "tests")

# Review evidence that Harbor never reads and the client's accepted bundles do
# not carry. requirements.toml is the specificity manifest traceability_qc.py
# checks before delivery; it is dropped here so a delivered bundle keeps the
# same shape as the 21 the client accepted.
AUTHOR_SIDE_SOLUTION_ENTRIES = frozenset({"requirements.toml"})
TRAJECTORY_DIR = "trajectories"
ROOT_DELIVERY_ENTRIES = frozenset((*REQUIRED_ROOT_ENTRIES, TRAJECTORY_DIR))

TRAJECTORY_USAGE_NAME = "trajectory_usage.json"
REWARD_DETAILS_NAME = "reward-details.json"
REWARD_RAW_NAME = "reward_raw.json"

# Never copied into a delivery. structure_qc.py fails .DS_Store and __pycache__
# outright, and the rest is local tooling spill.
SKIP_NAMES = frozenset(
    {".DS_Store", "__pycache__", ".pytest_cache", ".git", ".gitignore", ".idea", ".vscode"}
)
SKIP_SUFFIXES = (".pyc", ".pyo", ".orig", ".rej", ".swp")

# Harbor builds a trial directory as f"{task_name[:32]}__{suffix}". A 36-char
# UUID is therefore truncated where a short slug was not, so a whole-slug
# substitution would write a name Harbor could never produce.
TRIAL_NAME_LIMIT = 32
TRIAL_SUFFIX_RE = r"(__[A-Za-z0-9_]{1,32})"

# Leak tripwires planted in other bundle lineages. Masking must leave them
# byte-identical: scripts/validate_adapter.py fails on the keyword appearing
# where it does not belong, and rewriting one would disarm the trap.
CANARY_MARKERS = ("canary GUID", "ENGRAM-CANARY-")

# Recorded trajectories quote the authoring machine's absolute paths, which name
# the operator's account and the private staging tree the task came from
# (".kiro-staged-tasks" alone discloses the tooling). Those paths are recorded
# provenance that nothing re-reads at grade time, so they are rewritten onto one
# neutral root rather than deleted.
# A named root is itself provenance: "/delivery" tells the reader which folder
# the packaging pipeline staged the task in. A delivered path is therefore the
# bundle identifier mounted at the filesystem root and nothing above it.
DELIVERY_PATH_ROOT = ""
LEGACY_DELIVERY_ROOT = "delivery"
HOST_PATH_RE = re.compile(
    r'(file://)?(/(?:Users|home|(?:private/)?var/folders)/[^/"\s,\\]+/[^"\s,\\]*)'
)

# Authoring paths hold spaces ("/Users/op/Documents/17 oct qc new/..."), and a
# space-tolerant pattern would swallow the prose after a path mentioned in a
# sentence. Inside a JSON string the closing quote is an unambiguous terminator,
# so the quoted form is matched separately and may contain spaces.
HOST_PATH_IN_JSON_RE = re.compile(
    r'"((?:file://)?/(?:Users|home|(?:private/)?var/folders)/[^"\\]*)"'
)
HOST_PATH_PREFIX_RE = re.compile(
    r"^(?:file://)?/(?:Users|home|(?:private/)?var/folders)/"
)

# Harbor records the run directory it happened to use, so a delivered path can
# still name a staging root and a run-local folder ("/delivery/<uuid>-pass1")
# even after the host prefix is gone. Any absolute path is a candidate here;
# canonical_delivery_path is what decides whether it names this bundle.
DELIVERY_PATH_RE = re.compile(r"^(file://)?/(?!Users/|home/)[^\"]*$")

# The trial directory Harbor creates inside the run root is named
# f"{task_name[:32]}__{suffix}", and it is the one child a delivered path may
# still name, so it survives the collapse while the run root does not.
DELIVERY_TRIAL_RE = re.compile(rf"^.{{1,{TRIAL_NAME_LIMIT}}}{TRIAL_SUFFIX_RE}$")

# rewardkit writes the CTRF tool block before it can learn pytest's version and
# leaves the literal "unknown" behind. A placeholder version is worse than no
# version: a consumer cannot tell it apart from a real one, so it is dropped.
PLACEHOLDER_TOOL_VERSIONS = frozenset({"", "unknown", "none", "null", "n/a"})

# Check weights are whole numbers by contract (+-1, +-3, +-5). json.dump writes
# a float that round-trips as 3.0, which reads as a fractional weight, so every
# integral value under these keys is written back as an int.
INTEGRAL_SCORE_KEYS = frozenset({"weight", "weighted_weight", "points"})

RUN_PATH_FILES = ("config.json", "result.json", TRAJECTORY_USAGE_NAME)
RUN_WEIGHT_FILES = ("report.json", Path("verifier") / "ctrf.json")
RUN_CTRF_FILE = Path("verifier") / "ctrf.json"
RUN_TRIAL_KEYS = frozenset({"trial_name", "trajectory_id"})
RUN_TASK_PATH_PARENTS = frozenset({"task", "task_id"})


def derive_uuid(slug: str, namespace: uuid.UUID = MASK_NAMESPACE) -> str:
    """Return the canonical dashed UUIDv5 that masks ``slug``."""
    normalized = slug.strip()
    if not normalized:
        raise ValueError("cannot derive an identifier from an empty slug")
    return str(uuid.uuid5(namespace, normalized))


def is_masked_name(name: str) -> bool:
    """True when ``name`` is already a canonical v5 UUID."""
    if not CANONICAL_UUID_RE.fullmatch(name):
        return False
    return uuid.UUID(name).version == 5


def is_bundle_root(path: Path) -> bool:
    """True when ``path`` holds the five entries every bundle must have."""
    return path.is_dir() and all((path / entry).exists() for entry in REQUIRED_ROOT_ENTRIES)


def find_bundles(root: Path) -> list[Path]:
    """Return every bundle root at or under ``root``, nearest first.

    A bundle never nests inside another bundle, so the walk stops descending as
    soon as it recognises one. That keeps ``environment/`` and ``solution/``
    subtrees from being mistaken for bundles of their own.
    """
    root = root.resolve()
    if is_bundle_root(root):
        return [root]
    found: list[Path] = []
    for child in sorted(root.iterdir()):
        if not child.is_dir() or child.name in SKIP_NAMES:
            continue
        found.extend(find_bundles(child))
    return found


def iter_payload_files(bundle: Path) -> list[Path]:
    """Every file that ships, in sorted order, skipping local tooling spill."""
    files: list[Path] = []
    for path in sorted(bundle.rglob("*")):
        if any(part in SKIP_NAMES for part in path.relative_to(bundle).parts):
            continue
        if path.suffix in SKIP_SUFFIXES:
            continue
        if path.is_file():
            files.append(path)
    return files


def read_text(path: Path) -> str | None:
    """Return decoded text, or None when the file is binary.

    A NUL byte is the practical divider: SQLite databases, XLSX and DOCX
    archives all carry one in the first kilobyte, and none of them survives a
    text rewrite because their internal offsets and checksums would no longer
    match.
    """
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    if b"\x00" in raw:
        return None
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return None


@dataclass(frozen=True)
class Variant:
    """One spelling of the task name, and what replaces it."""

    label: str
    pattern: re.Pattern[str]
    replacement: str


def build_variants(slug: str, identifier: str) -> list[Variant]:
    """Every spelling of ``slug`` that must disappear, longest match first.

    Order matters. The trial-name rule has to win before the bare slug rule,
    or a trajectory directory name would be rewritten to the full 36-char UUID
    and stop matching the 32-char form Harbor actually writes.
    """
    dashed = slug
    underscored = slug.replace("-", "_")
    spaced = slug.replace("-", " ")
    titled = spaced.title()
    truncated = slug[:TRIAL_NAME_LIMIT]

    variants: list[Variant] = [
        # Harbor trial and job names: "<task name truncated to 32>__<suffix>".
        Variant(
            "trial-name",
            re.compile(f"(?:{re.escape(dashed)}|{re.escape(truncated)}){TRIAL_SUFFIX_RE}"),
            identifier[:TRIAL_NAME_LIMIT] + r"\1",
        ),
        # The slug itself, which also covers "terminal-bench/<slug>".
        Variant("slug", re.compile(re.escape(dashed)), identifier),
    ]
    # An underscored spelling is usually a Python identifier or a filename
    # stem, so it gets an underscored identifier rather than a dashed one that
    # would not parse.
    if underscored != dashed:
        variants.append(
            Variant(
                "underscored",
                re.compile(re.escape(underscored)),
                identifier.replace("-", "_"),
            )
        )
    # Prose spellings in headings and sentences. Rare, but they name the task
    # just as plainly as the slug does.
    if titled != dashed:
        variants.append(Variant("title-case", re.compile(re.escape(titled)), identifier))
    if spaced != dashed:
        variants.append(Variant("spaced", re.compile(re.escape(spaced)), identifier))
    return variants


def search_variants(text: str, variants: list[Variant]) -> dict[str, int]:
    """Count the occurrences of each variant, applying them in order.

    Counting has to consume the text the same way rewriting does, otherwise the
    bare-slug count would double-report hits the trial-name rule already took.
    """
    counts: dict[str, int] = {}
    working = text
    for variant in variants:
        working, hits = variant.pattern.subn("\x00", working)
        if hits:
            counts[variant.label] = hits
    return counts


def apply_variants(text: str, variants: list[Variant]) -> tuple[str, dict[str, int]]:
    """Rewrite every variant in ``text``; return the result and the hit counts."""
    counts: dict[str, int] = {}
    for variant in variants:
        text, hits = variant.pattern.subn(variant.replacement, text)
        if hits:
            counts[variant.label] = hits
    return text, counts


def scrub_host_path_value(raw: str, identifier: str) -> str:
    """Collapse one absolute authoring-machine path onto the masked root."""
    scheme = "file://" if raw.startswith("file://") else ""
    path = raw[len(scheme):]
    parts = [part for part in path.split("/") if part]
    truncated = identifier[:TRIAL_NAME_LIMIT]
    anchor = next(
        (
            index
            for index, part in enumerate(parts)
            if identifier in part or truncated in part
        ),
        None,
    )
    tail = parts[anchor:] if anchor is not None else parts[-1:]
    return f"{scheme}{DELIVERY_PATH_ROOT}/" + "/".join(tail)


def scrub_host_paths(text: str, identifier: str) -> tuple[str, int, list[str]]:
    """Rewrite authoring-machine paths onto the masked bundle root.

    A path that already names the masked task is kept from that component
    onward, so ``.../.kiro-staged-tasks/<uuid>`` becomes ``/<uuid>``
    and the recorded structure still reads as a task directory. A path that
    names no task keeps only its final component, because every component above
    it is the authoring machine's private tree.

    Run this after the name substitution: anchoring on the identifier only works
    once the slug has already become the identifier.
    """
    samples: list[str] = []

    def rewrite(raw: str) -> str:
        rewritten = scrub_host_path_value(raw, identifier)
        if len(samples) < 8:
            samples.append(f"{raw} -> {rewritten}")
        return rewritten

    text, quoted_hits = HOST_PATH_IN_JSON_RE.subn(
        lambda match: f'"{rewrite(match.group(1))}"', text
    )
    text, bare_hits = HOST_PATH_RE.subn(lambda match: rewrite(match.group(0)), text)
    return text, quoted_hits + bare_hits, samples


def canary_lines(text: str) -> list[str]:
    """Return the canary lines in ``text`` so a caller can prove they survived."""
    return [
        line
        for line in text.splitlines()
        if any(marker in line for marker in CANARY_MARKERS)
    ]


_PROVENANCE_FIELDS = {
    "uuid": "identifier",
    "instance_id": "identifier",
    "task_name": "task_name",
}


def rewrite_provenance(text: str, identifier: str) -> tuple[str, dict[str, int]]:
    """Point the TRUTH.md provenance block at the masked identity.

    Slug substitution already fixes ``instance_id`` and ``task_name``, but
    ``uuid`` holds an unrelated internal identifier that still resolves to this
    task in our own records. ``solve_py_sha256`` and ``language`` are left
    alone: they describe the shipped oracle and carry no identity.
    """
    values = {"identifier": identifier, "task_name": f"terminal-bench/{identifier}"}
    counts: dict[str, int] = {}
    for key, kind in _PROVENANCE_FIELDS.items():
        pattern = re.compile(rf"^(\s*{key}:\s*)(.+?)\s*$", re.MULTILINE)

        def substitute(match: re.Match[str], _kind: str = kind) -> str:
            return f"{match.group(1)}{values[_kind]}"

        text, hits = pattern.subn(substitute, text)
        if hits:
            counts[key] = hits
    return text, counts


def strip_provenance(text: str) -> tuple[str, int]:
    """Remove the trailing fenced provenance block from TRUTH.md."""
    pattern = re.compile(
        r"\n#+\s*Provenance.*?\n```yaml\n.*?\n```\s*", re.DOTALL | re.IGNORECASE
    )
    text, hits = pattern.subn("\n", text)
    return text, hits


def canonical_delivery_path(value: str, identifier: str) -> str | None:
    """Return the canonical form of one recorded bundle path, or None if it is not one."""
    match = DELIVERY_PATH_RE.match(value)
    if match is None:
        return None
    scheme = match.group(1) or ""
    components = [part for part in value[len(scheme) :].split("/") if part]
    staged = bool(components) and components[0] == LEGACY_DELIVERY_ROOT
    if staged:
        components = components[1:]
    truncated = identifier[:TRIAL_NAME_LIMIT]
    anchor = next(
        (index for index, part in enumerate(components) if truncated in part), None
    )
    if anchor is None:
        if not staged:
            return None
        components = []
    else:
        components = components[anchor + 1 :]
    tail = [
        part
        for part in components
        if truncated not in part or DELIVERY_TRIAL_RE.match(part)
    ]
    return "/".join([f"{scheme}{DELIVERY_PATH_ROOT}", identifier, *tail])


def canonical_trial_name(value: str, identifier: str) -> str | None:
    """Replace a recorded trial alias with Harbor's UUID-derived trial name."""
    match = DELIVERY_TRIAL_RE.fullmatch(value)
    if match is None:
        return None
    return f"{identifier[:TRIAL_NAME_LIMIT]}{match.group(1)}"


def canonical_trial_uri(value: str, identifier: str) -> str | None:
    """Return the rootless file URI for a recorded Harbor trial."""
    if not value.startswith("file:///"):
        return None
    trial = canonical_trial_name(value.rsplit("/", 1)[-1], identifier)
    if trial is None:
        return None
    return f"file:///{identifier}/{trial}"


def canonicalize_host_paths(node: object, identifier: str) -> int:
    """Rewrite pure JSON host-path values without touching surrounding metadata."""
    hits = 0
    if isinstance(node, dict):
        for key, value in list(node.items()):
            if isinstance(value, str) and HOST_PATH_PREFIX_RE.match(value):
                node[key] = scrub_host_path_value(value, identifier)
                hits += 1
            else:
                hits += canonicalize_host_paths(value, identifier)
    elif isinstance(node, list):
        for index, value in enumerate(node):
            if isinstance(value, str) and HOST_PATH_PREFIX_RE.match(value):
                node[index] = scrub_host_path_value(value, identifier)
                hits += 1
            else:
                hits += canonicalize_host_paths(value, identifier)
    return hits


def canonicalize_run_identity(
    node: object,
    identifier: str,
    *,
    parent: str | None = None,
    scrub_paths: bool = True,
) -> int:
    """Canonicalize identity-bearing run fields even when a regrade used aliases."""
    hits = 0
    if isinstance(node, dict):
        for key, value in list(node.items()):
            if isinstance(value, str):
                canonical: str | None = None
                if key in RUN_TRIAL_KEYS:
                    canonical = canonical_trial_name(value, identifier)
                elif key == "trial_uri":
                    canonical = canonical_trial_uri(value, identifier)
                elif (
                    key == "trials_dir"
                    and value.startswith("/")
                    and (scrub_paths or HOST_PATH_PREFIX_RE.match(value) is None)
                ):
                    canonical = f"/{identifier}"
                elif (
                    key == "task_path"
                    and value.startswith("/")
                    and (scrub_paths or HOST_PATH_PREFIX_RE.match(value) is None)
                ):
                    canonical = f"/{identifier}"
                elif (
                    key == "path"
                    and parent in RUN_TASK_PATH_PARENTS
                    and value.startswith("/")
                    and (scrub_paths or HOST_PATH_PREFIX_RE.match(value) is None)
                ):
                    canonical = f"/{identifier}"
                if canonical is not None and canonical != value:
                    node[key] = canonical
                    hits += 1
            else:
                hits += canonicalize_run_identity(
                    value, identifier, parent=key, scrub_paths=scrub_paths
                )
    elif isinstance(node, list):
        for value in node:
            hits += canonicalize_run_identity(
                value, identifier, parent=parent, scrub_paths=scrub_paths
            )
    return hits


def canonicalize_delivery_paths(node: object, identifier: str) -> int:
    """Collapse every recorded bundle path onto the one absolute bundle path."""
    hits = 0
    if isinstance(node, dict):
        for key, value in list(node.items()):
            if isinstance(value, str):
                canonical = canonical_delivery_path(value, identifier)
                if canonical is not None and canonical != value:
                    node[key] = canonical
                    hits += 1
            else:
                hits += canonicalize_delivery_paths(value, identifier)
    elif isinstance(node, list):
        for index, value in enumerate(node):
            if isinstance(value, str):
                canonical = canonical_delivery_path(value, identifier)
                if canonical is not None and canonical != value:
                    node[index] = canonical
                    hits += 1
            else:
                hits += canonicalize_delivery_paths(value, identifier)
    return hits


def integralize_scores(node: object) -> int:
    """Write whole-number weights back as ints so they cannot read as fractions."""
    hits = 0
    if isinstance(node, dict):
        for key, value in node.items():
            if (
                key in INTEGRAL_SCORE_KEYS
                and isinstance(value, float)
                and value.is_integer()
            ):
                node[key] = int(value)
                hits += 1
            else:
                hits += integralize_scores(value)
    elif isinstance(node, list):
        for value in node:
            hits += integralize_scores(value)
    return hits


def drop_placeholder_tool_version(payload: object) -> int:
    """Delete the CTRF tool version when the runner never resolved one."""
    if not isinstance(payload, dict):
        return 0
    results = payload.get("results")
    tool = results.get("tool") if isinstance(results, dict) else None
    if not isinstance(tool, dict) or "version" not in tool:
        return 0
    version = tool["version"]
    if version is None or (
        isinstance(version, str) and version.strip().lower() in PLACEHOLDER_TOOL_VERSIONS
    ):
        del tool["version"]
        return 1
    return 0


def _json_indent(text: str) -> int:
    for line in text.splitlines()[1:]:
        stripped = line.lstrip(" ")
        if stripped and stripped != "}" and stripped != "]":
            return len(line) - len(stripped)
    return 2


def _rewrite_json(path: Path, mutate, *, apply: bool) -> int:
    text = read_text(path)
    if text is None:
        return 0
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return 0
    hits = mutate(payload)
    if hits and apply:
        indent = _json_indent(text)
        suffix = "\n" if text.endswith("\n") else ""
        path.write_text(
            json.dumps(payload, indent=indent, sort_keys=False) + suffix,
            encoding="utf-8",
        )
    return hits


def normalize_run_metadata(
    run: Path, identifier: str, *, apply: bool, scrub_paths: bool = True
) -> dict[str, int]:
    """Apply the delivery format rules to one trajectory run directory."""
    counts: dict[str, int] = {}

    def record(relative: Path | str, hits: int) -> None:
        if hits:
            counts[Path(relative).as_posix()] = counts.get(Path(relative).as_posix(), 0) + hits

    def normalize_paths(payload: object) -> int:
        hits = canonicalize_host_paths(payload, identifier) if scrub_paths else 0
        hits += canonicalize_run_identity(
            payload, identifier, scrub_paths=scrub_paths
        )
        return hits + canonicalize_delivery_paths(payload, identifier)

    for name in RUN_PATH_FILES:
        path = run / name
        if path.is_file():
            record(
                name,
                _rewrite_json(
                    path,
                    normalize_paths,
                    apply=apply,
                ),
            )

    for name in RUN_WEIGHT_FILES:
        path = run / name
        if path.is_file():
            record(name, _rewrite_json(path, integralize_scores, apply=apply))

    ctrf = run / RUN_CTRF_FILE
    if ctrf.is_file():
        record(
            RUN_CTRF_FILE, _rewrite_json(ctrf, drop_placeholder_tool_version, apply=apply)
        )

    return counts


def normalize_trajectory_metadata(
    bundle: Path,
    identifier: str,
    *,
    apply: bool,
    scrub_paths: bool = True,
) -> dict[str, int]:
    """Normalize every trajectory run in one bundle."""
    counts: dict[str, int] = {}
    for run in trajectory_runs(bundle):
        prefix = run.relative_to(bundle)
        for relative, hits in normalize_run_metadata(
            run, identifier, apply=apply, scrub_paths=scrub_paths
        ).items():
            counts[(prefix / relative).as_posix()] = hits
    return counts


@dataclass
class FileChange:
    """One rewritten file and why it was rewritten."""

    relative_path: str
    variant_counts: dict[str, int] = field(default_factory=dict)
    provenance_counts: dict[str, int] = field(default_factory=dict)
    provenance_stripped: int = 0
    host_paths: int = 0

    @property
    def total(self) -> int:
        return (
            sum(self.variant_counts.values())
            + sum(self.provenance_counts.values())
            + self.provenance_stripped
            + self.host_paths
        )


@dataclass
class BundleReport:
    """Everything one masking run did or would do to one bundle."""

    slug: str
    identifier: str
    source: str
    destination: str
    applied: bool
    changes: list[FileChange] = field(default_factory=list)
    binary_leaks: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    canaries: list[str] = field(default_factory=list)
    path_samples: list[str] = field(default_factory=list)
    supplements: list[str] = field(default_factory=list)
    normalizations: dict[str, int] = field(default_factory=dict)

    @property
    def rewritten_files(self) -> int:
        return len(self.changes)

    @property
    def replacements(self) -> int:
        return sum(change.total for change in self.changes)

    def to_dict(self) -> dict:
        return {
            "slug": self.slug,
            "identifier": self.identifier,
            "source": self.source,
            "destination": self.destination,
            "applied": self.applied,
            "rewritten_files": self.rewritten_files,
            "replacements": self.replacements,
            "binary_leaks": self.binary_leaks,
            "skipped": self.skipped,
            "canaries_preserved": len(self.canaries),
            "host_path_rewrites": self.path_samples,
            "trajectory_metadata": self.supplements,
            "metadata_normalizations": self.normalizations,
            "files": [
                {
                    "path": change.relative_path,
                    "variants": change.variant_counts,
                    "provenance": change.provenance_counts,
                    "provenance_stripped": change.provenance_stripped,
                    "host_paths": change.host_paths,
                }
                for change in self.changes
            ],
        }


def copy_bundle(source: Path, destination: Path) -> list[str]:
    """Copy ``source`` to ``destination``, dropping local spill.

    The destination is rebuilt rather than merged, so running the masker twice
    produces the same tree instead of leaving a stale file from an earlier run.
    """
    if destination.exists():
        shutil.rmtree(destination)
    skipped: list[str] = []

    def ignore(directory: str, names: list[str]) -> set[str]:
        dropped = {
            name
            for name in names
            if name in SKIP_NAMES or Path(name).suffix in SKIP_SUFFIXES
        }
        if Path(directory).resolve() == source.resolve():
            dropped.update(name for name in names if name not in ROOT_DELIVERY_ENTRIES)
        if Path(directory).resolve() == (source / "solution").resolve():
            dropped.update(name for name in names if name in AUTHOR_SIDE_SOLUTION_ENTRIES)
        for name in sorted(dropped):
            skipped.append(str(Path(directory, name).relative_to(source)))
        return dropped

    shutil.copytree(source, destination, ignore=ignore, symlinks=True)
    return skipped


def _json_object(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"cannot read required trajectory JSON {path}: {error}") from error
    if not isinstance(value, dict):
        raise ValueError(f"required trajectory JSON is not an object: {path}")
    return value


def trajectory_runs(bundle: Path) -> list[Path]:
    root = bundle / TRAJECTORY_DIR
    if not root.is_dir():
        return []
    return sorted(
        path
        for model in root.iterdir()
        if model.is_dir()
        for path in model.iterdir()
        if path.is_dir() and path.name.lower().startswith("run_")
    )


def _alternate_metadata(source: Path, run: Path, filename: str) -> Path | None:
    relative = run.relative_to(source)
    canonical = source / relative / filename
    if canonical.is_file():
        return canonical

    model = relative.parts[1]
    run_number = relative.parts[2].split("_", 1)[-1]
    output_model = source / "output" / "trajectory" / model
    if filename == TRAJECTORY_USAGE_NAME:
        direct = output_model / filename
        if direct.is_file():
            return direct
    output_run = output_model / f"Run {run_number}"
    direct = output_run / filename
    if direct.is_file():
        return direct
    verifier = output_run / "verifier" / filename
    if verifier.is_file():
        return verifier

    matches = sorted(source.rglob(filename))
    return matches[0] if matches else None


def _recorded_reward(run: Path) -> float:
    result = _json_object(run / "result.json")
    try:
        reward = result["verifier_result"]["rewards"]["reward"]
    except (KeyError, TypeError) as error:
        raise ValueError(f"result.json has no verifier reward: {run}") from error
    if not isinstance(reward, (int, float)) or isinstance(reward, bool):
        raise ValueError(f"result.json verifier reward is not numeric: {run}")
    return float(reward)


def _synthesized_reward_details(run: Path) -> dict:
    reward = _recorded_reward(run)
    return {
        "reward": {
            "kind": "recorded",
            "score": reward,
            "aggregation": "recorded-result",
            "components": [],
            "synthesized": True,
            "source_files": ["result.json"],
            "note": (
                "The original reward-details.json was absent. This record preserves "
                "the authoritative Harbor verifier reward without inventing criterion detail."
            ),
        }
    }


def _synthesized_trajectory_usage(run: Path, slug: str) -> list[dict]:
    result = _json_object(run / "result.json")
    config = _json_object(run / "config.json")
    trajectory = _json_object(run / "agent" / "trajectory.json")
    metrics = trajectory.get("final_metrics")
    if not isinstance(metrics, dict):
        metrics = {}
    agent_info = result.get("agent_info")
    if not isinstance(agent_info, dict):
        agent_info = {}
    model_info = agent_info.get("model_info")
    if not isinstance(model_info, dict):
        model_info = {}
    task_id = result.get("task_id")
    if not isinstance(task_id, dict):
        task_id = {}
    steps = trajectory.get("steps")
    return [
        {
            "_diagnostics": {
                "agent_name": agent_info.get("name"),
                "job_id": config.get("job_id"),
                "run_index": int(run.name.split("_", 1)[-1]),
                "run_label": f"Run {run.name.split('_', 1)[-1]}",
                "task_path": task_id.get("path"),
                "total_steps": len(steps) if isinstance(steps, list) else None,
                "trajectory_cache_creation_tokens": None,
                "synthesized": True,
                "source_files": ["result.json", "config.json", "agent/trajectory.json"],
            },
            "budget_type": None,
            "generated_at": result.get("started_at"),
            "is_phase_based": None,
            "judge_lines": [],
            "model_name": model_info.get("name"),
            "production_mode": None,
            "project_id": None,
            "project_type": None,
            "rfp_sub_type": None,
            "subscription_id": None,
            "task_id": slug,
            "team_type": None,
            "trajectory_cost_usd": metrics.get("total_cost_usd"),
            "trajectory_id": result.get("trial_name"),
            "trajectory_input_cache_tokens": metrics.get("total_cached_tokens"),
            "trajectory_input_tokens": metrics.get("total_prompt_tokens"),
            "trajectory_output_cache_tokens": None,
            "trajectory_output_tokens": metrics.get("total_completion_tokens"),
        }
    ]


def ensure_trajectory_metadata(source: Path, destination: Path, slug: str) -> list[str]:
    actions: list[str] = []
    source_runs = trajectory_runs(source)
    for source_run in source_runs:
        relative = source_run.relative_to(source)
        target_run = destination / relative
        target_run.mkdir(parents=True, exist_ok=True)

        targets = {
            TRAJECTORY_USAGE_NAME: target_run / TRAJECTORY_USAGE_NAME,
            REWARD_DETAILS_NAME: target_run / "verifier" / REWARD_DETAILS_NAME,
            REWARD_RAW_NAME: target_run / "verifier" / REWARD_RAW_NAME,
        }
        for filename, target in targets.items():
            if target.is_file():
                actions.append(f"kept {relative.as_posix()}/{target.relative_to(target_run)}")
                continue
            source_file = _alternate_metadata(source, source_run, filename)
            target.parent.mkdir(parents=True, exist_ok=True)
            if source_file is not None:
                shutil.copy2(source_file, target)
                actions.append(
                    f"copied {source_file.relative_to(source).as_posix()} -> "
                    f"{target.relative_to(destination).as_posix()}"
                )
                continue
            if filename == REWARD_RAW_NAME:
                payload: object = {"reward": _recorded_reward(source_run)}
            elif filename == REWARD_DETAILS_NAME:
                payload = _synthesized_reward_details(source_run)
            else:
                payload = _synthesized_trajectory_usage(source_run, slug)
            target.write_text(
                json.dumps(payload, indent=2, sort_keys=False) + "\n", encoding="utf-8"
            )
            actions.append(f"synthesized {target.relative_to(destination).as_posix()}")
    return actions


def plan_trajectory_metadata(source: Path) -> list[str]:
    actions: list[str] = []
    for run in trajectory_runs(source):
        relative = run.relative_to(source)
        locations = {
            TRAJECTORY_USAGE_NAME: relative / TRAJECTORY_USAGE_NAME,
            REWARD_DETAILS_NAME: relative / "verifier" / REWARD_DETAILS_NAME,
            REWARD_RAW_NAME: relative / "verifier" / REWARD_RAW_NAME,
        }
        for filename, target in locations.items():
            if (source / target).is_file():
                actions.append(f"kept {target.as_posix()}")
                continue
            candidate = _alternate_metadata(source, run, filename)
            if candidate is not None:
                actions.append(
                    f"would copy {candidate.relative_to(source).as_posix()} -> "
                    f"{target.as_posix()}"
                )
            else:
                actions.append(f"would synthesize {target.as_posix()}")
    return actions


def mask_bundle(
    source: Path,
    out_root: Path,
    *,
    apply: bool,
    provenance: str = "rewrite",
    scrub_paths: bool = True,
    slug: str | None = None,
    identifier: str | None = None,
    namespace: uuid.UUID = MASK_NAMESPACE,
    extra_terms: tuple[str, ...] = (),
    ensure_metadata: bool = False,
    normalize: bool = True,
) -> BundleReport:
    """Mask one bundle into ``out_root/<identifier>``.

    With ``apply`` false nothing is written; the returned report still names
    every file that would change and every count, so a dry run is a complete
    preview rather than a guess.
    """
    source = source.resolve()
    if not is_bundle_root(source):
        missing = [e for e in REQUIRED_ROOT_ENTRIES if not (source / e).exists()]
        raise ValueError(f"{source} is not a bundle root; missing {missing}")

    slug = slug or source.name
    if is_masked_name(slug) and identifier is None:
        raise ValueError(
            f"{source.name} is already a v5 UUID; pass --slug with the original "
            "name, or --uuid to pin the identifier, so the masking stays reproducible"
        )
    identifier = identifier or derive_uuid(slug, namespace)
    if not BUNDLE_NAME_RE.fullmatch(identifier):
        raise ValueError(f"derived identifier {identifier!r} fails the bundle name rule")

    destination = (out_root / identifier).resolve()
    if destination == source:
        raise ValueError("refusing to mask a bundle onto itself")
    if source in destination.parents:
        raise ValueError("the output directory sits inside the bundle under review")

    variants = build_variants(slug, identifier)
    for term in extra_terms:
        variants.append(Variant(f"extra:{term}", re.compile(re.escape(term)), identifier))

    report = BundleReport(
        slug=slug,
        identifier=identifier,
        source=str(source),
        destination=str(destination),
        applied=apply,
    )

    if apply:
        out_root.mkdir(parents=True, exist_ok=True)
        report.skipped = copy_bundle(source, destination)
        if ensure_metadata:
            report.supplements = ensure_trajectory_metadata(source, destination, slug)
        target_root = destination
    else:
        skipped = {
            str(path.relative_to(source))
            for path in source.rglob("*")
            if path.name in SKIP_NAMES or path.suffix in SKIP_SUFFIXES
        }
        skipped.update(
            child.name
            for child in source.iterdir()
            if child.name not in ROOT_DELIVERY_ENTRIES
        )
        report.skipped = sorted(skipped)
        if ensure_metadata:
            report.supplements = plan_trajectory_metadata(source)
        target_root = source

    for path in iter_payload_files(target_root):
        relative = path.relative_to(target_root).as_posix()
        if not apply and Path(relative).parts[0] not in ROOT_DELIVERY_ENTRIES:
            continue
        text = read_text(path)
        if text is None:
            raw = path.read_bytes()
            if any(
                needle.encode("utf-8") in raw
                for needle in (slug, slug.replace("-", "_"), *extra_terms)
            ):
                report.binary_leaks.append(relative)
            continue

        report.canaries.extend(canary_lines(text))

        if apply:
            new_text, counts = apply_variants(text, variants)
        else:
            counts = search_variants(text, variants)
            new_text = text

        change = FileChange(relative_path=relative, variant_counts=counts)

        if relative == "solution/TRUTH.md":
            if provenance == "strip":
                if apply:
                    new_text, stripped = strip_provenance(new_text)
                else:
                    _, stripped = strip_provenance(text)
                change.provenance_stripped = stripped
            else:
                if apply:
                    new_text, prov = rewrite_provenance(new_text, identifier)
                else:
                    _, prov = rewrite_provenance(text, identifier)
                change.provenance_counts = prov

        if scrub_paths:
            # Counting a dry run has to scrub the already-substituted text, or
            # paths holding the slug would not be anchored the way they will be.
            probe = new_text if apply else apply_variants(text, variants)[0]
            scrubbed, path_hits, samples = scrub_host_paths(probe, identifier)
            change.host_paths = path_hits
            report.path_samples.extend(samples)
            if apply:
                new_text = scrubbed

        if change.total:
            report.changes.append(change)
            if apply and new_text != text:
                path.write_text(new_text, encoding="utf-8")

    if normalize:
        report.normalizations = normalize_trajectory_metadata(
            target_root, identifier, apply=apply, scrub_paths=scrub_paths
        )

    return report


def write_manifest(path: Path, reports: list[BundleReport], out_root: Path) -> None:
    """Write the slug-to-identifier mapping, refusing to put it in the delivery.

    The manifest is the one artifact that undoes the masking, so it must stay
    on our side of the hand-off. Writing it under the output root would ship
    the answer key with the questions.
    """
    path = path.resolve()
    out_root = out_root.resolve()
    if path == out_root or out_root in path.parents:
        raise ValueError(
            f"refusing to write the mapping manifest inside the delivery root "
            f"({out_root}); it reverses the masking and must not ship"
        )
    payload = {
        "namespace_seed": NAMESPACE_SEED,
        "namespace": str(MASK_NAMESPACE),
        "derivation": "uuid5(namespace, original_bundle_directory_name)",
        "warning": "INTERNAL ONLY - this file reverses the masking. Never deliver it.",
        "mappings": [report.to_dict() for report in reports],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=False) + "\n", encoding="utf-8")
