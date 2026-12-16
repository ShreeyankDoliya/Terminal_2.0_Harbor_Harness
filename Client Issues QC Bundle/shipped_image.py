"""Parse environment/Dockerfile and report what the agent image actually ships.

Run: imported by bundle_model and the item<N>_qc.py scripts; not run directly.
Exit: 0 pass (warnings allowed), 1 fail, 2 usage.
"""
from __future__ import annotations

import fnmatch
import posixpath
import re
import zipfile
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from bundle_files import read_text

OPAQUE_SUFFIXES = frozenset(
    {".gz", ".bz2", ".xz", ".png", ".jpg", ".jpeg", ".gif", ".pdf",
     ".bin", ".so", ".whl", ".tar", ".7z", ".parquet", ".sqlite", ".db"}
)
ZIP_SUFFIXES = frozenset({".zip", ".xlsx", ".docx", ".pptx"})
MAX_TEXT_BYTES = 8_000_000


@dataclass(frozen=True, slots=True)
class Instruction:
    line: int
    opcode: str
    args: str


def dockerfile_instructions(path: Path) -> list[Instruction]:
    text = read_text(path)
    if not text:
        return []
    lines = text.splitlines()
    out: list[Instruction] = []
    index = 0
    while index < len(lines):
        stripped = lines[index].strip()
        if not stripped or stripped.startswith("#"):
            index += 1
            continue
        start = index + 1
        buffer = stripped
        while buffer.endswith("\\") and index + 1 < len(lines):
            buffer = buffer[:-1].rstrip() + " "
            index += 1
            nxt = lines[index].strip()
            if nxt.startswith("#"):
                continue
            buffer += nxt
        head = buffer.split(None, 1)
        if head:
            opcode = head[0].upper()
            arg = head[1] if len(head) > 1 else ""
            out.append(Instruction(line=start, opcode=opcode, args=arg))
        index += 1
    return out


type IgnoreRules = tuple[tuple[str, bool], ...]


def _load_dockerignore(environment: Path) -> IgnoreRules:
    """Patterns in file order; True marks a '!' line that re-includes what it matches."""
    patterns: list[tuple[str, bool]] = []
    for name in (".dockerignore", "Dockerfile.dockerignore"):
        text = read_text(environment / name)
        if not text:
            continue
        for raw in text.splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            keep = line.startswith("!")
            cleaned = line.removeprefix("!").strip().strip("/").removeprefix("./")
            if cleaned:
                patterns.append((cleaned, keep))
    return tuple(patterns)


def _ignored(patterns: IgnoreRules, relative: str) -> bool:
    # Docker semantics: the last pattern that matches decides.
    ignored = False
    for pattern, keep in patterns:
        if fnmatch.fnmatch(relative, pattern) or fnmatch.fnmatch(relative, pattern + "/*"):
            ignored = not keep
    return ignored


_GLOB_CHARS = frozenset("*?[")


def _resolve(environment: Path, pattern: str, ignored: IgnoreRules) -> list[Path]:
    if pattern.startswith("/") or ".." in Path(pattern).parts:
        return []
    if any(ch in pattern for ch in _GLOB_CHARS):
        matches = sorted(environment.glob(pattern))
    else:
        candidate = environment / pattern
        matches = [candidate] if candidate.exists() else []
    return [p for p in matches if not _ignored(ignored, p.relative_to(environment).as_posix())]


def _walk(root: Path, environment: Path, ignored: IgnoreRules) -> list[Path]:
    collected: list[Path] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        relative = path.relative_to(environment).as_posix()
        if not _ignored(ignored, relative):
            collected.append(path)
    return collected


@dataclass(frozen=True, slots=True)
class _Copied:
    root: str
    files: dict[str, Path] = field(default_factory=dict)
    mount: str = ""


def _copy_step(
    environment: Path, instruction: Instruction, workdir: str, ignored: IgnoreRules
) -> list[_Copied]:
    text = instruction.args
    if text.startswith("[") or "<<" in text:
        return []
    tokens = text.split()
    if any(token.startswith("--from=") or token == "--from" for token in tokens):
        return []
    tokens = [t for t in tokens if not t.startswith("--")]
    if len(tokens) < 2:
        return []
    sources, dest = tokens[:-1], tokens[-1]
    target = posixpath.normpath(posixpath.join(workdir, dest))
    into_directory = (
        dest.endswith("/")
        or dest in {".", "./"}
        or len(sources) > 1
        or any(ch in src for src in sources for ch in _GLOB_CHARS)
    )
    copied: list[_Copied] = []
    for source in sources:
        for path in _resolve(environment, source, ignored):
            if path.is_dir():
                files = {
                    posixpath.join(target, p.relative_to(path).as_posix()): p
                    for p in _walk(path, environment, ignored)
                }
                mount = target if path != environment else ""
                copied.append(_Copied(root=target, files=files, mount=mount))
            else:
                image_path = posixpath.join(target, path.name) if into_directory else target
                copied.append(_Copied(root=image_path, files={image_path: path}, mount=""))
    return copied


@dataclass(frozen=True, slots=True)
class ShippedImage:
    files: Mapping[str, Path]
    roots: tuple[str, ...]
    mounts: frozenset[str]

    def contains(self, path: str) -> bool | None:
        clean = posixpath.normpath(path)
        for image_path in self.files:
            if clean == image_path or image_path.startswith(clean + "/"):
                return True
        for root in self.roots:
            if clean == root or clean.startswith(root + "/"):
                return False
        return None

    def texts(self) -> Iterator[tuple[str, str]]:
        for image_path, local in self.files.items():
            yield (image_path, "")
            suffix = Path(image_path).suffix.lower()
            if suffix in OPAQUE_SUFFIXES:
                continue
            if suffix in ZIP_SUFFIXES:
                yield from _zip_members(image_path, local)
                continue
            try:
                size = local.stat().st_size
            except OSError:
                continue
            if size > MAX_TEXT_BYTES:
                continue
            yield (image_path, read_text(local))


def _zip_members(image_path: str, local: Path) -> Iterator[tuple[str, str]]:
    try:
        archive = zipfile.ZipFile(local)
    except (OSError, zipfile.BadZipFile):
        return
    with archive:
        for info in archive.infolist():
            if info.is_dir():
                continue
            suffix = Path(info.filename).suffix.lower()
            if suffix in OPAQUE_SUFFIXES or suffix in ZIP_SUFFIXES:
                yield (info.filename, "")
                continue
            if info.file_size > MAX_TEXT_BYTES:
                yield (info.filename, "")
                continue
            try:
                data = archive.read(info.filename)
            except (OSError, zipfile.BadZipFile):
                continue
            yield (info.filename, data.decode("utf-8", errors="replace"))


def shipped_image(environment: Path) -> ShippedImage:
    dockerfile = environment / "Dockerfile"
    instructions = dockerfile_instructions(dockerfile)
    if not instructions:
        return ShippedImage(files={}, roots=(), mounts=frozenset({"/app/data"}))
    last_from = max(
        (i for i, ins in enumerate(instructions) if ins.opcode == "FROM"), default=-1
    )
    final = instructions[last_from + 1:] if last_from >= 0 else instructions
    ignored = _load_dockerignore(environment)
    workdir = "/"
    files: dict[str, Path] = {}
    roots: set[str] = set()
    mounts: set[str] = {"/app/data"}
    for instruction in final:
        if instruction.opcode == "WORKDIR":
            cleaned = instruction.args.strip().strip('"').strip("'")
            workdir = posixpath.normpath(posixpath.join(workdir, cleaned))
        if instruction.opcode in {"COPY", "ADD"}:
            for copied in _copy_step(environment, instruction, workdir, ignored):
                roots.add(copied.root)
                files.update(copied.files)
                if copied.mount:
                    mounts.add(copied.mount)
    return ShippedImage(files=files, roots=tuple(sorted(roots)), mounts=frozenset(mounts))
