#!/usr/bin/env python3
"""Mask one task bundle for client delivery.

    python3 mask_bundle.py <bundle> --out <delivery-root>              # preview
    python3 mask_bundle.py <bundle> --out <delivery-root> --apply      # write

Prints nothing but a preview unless --apply is given, so the default run cannot
damage anything. The source bundle is never modified in either mode.
"""

from __future__ import annotations

import argparse
import sys
import uuid
from pathlib import Path

import mask_lib


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Replace a task's name with its delivery UUIDv5.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("bundle", type=Path, help="bundle root to mask")
    parser.add_argument(
        "--out",
        type=Path,
        required=True,
        help="delivery root; the masked bundle lands at <out>/<uuid>",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="write the masked copy (without this the run is a preview)",
    )
    parser.add_argument(
        "--slug",
        help="original bundle name to derive from, when the directory was already renamed",
    )
    parser.add_argument(
        "--uuid",
        dest="identifier",
        help="pin the identifier instead of deriving it, to re-deliver under the shipped name",
    )
    parser.add_argument(
        "--namespace",
        type=uuid.UUID,
        default=mask_lib.MASK_NAMESPACE,
        help=f"UUIDv5 namespace (default {mask_lib.MASK_NAMESPACE})",
    )
    parser.add_argument(
        "--provenance",
        choices=("rewrite", "strip"),
        default="rewrite",
        help="point solution/TRUTH.md provenance at the masked identity, or delete the block",
    )
    parser.add_argument(
        "--keep-host-paths",
        action="store_true",
        help="leave the authoring machine's absolute paths in the trajectories",
    )
    parser.add_argument(
        "--extra-term",
        action="append",
        default=[],
        metavar="TEXT",
        help="additional literal to mask, repeatable (codenames, ticket ids)",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        help="write the slug mapping here; INTERNAL ONLY, refused inside --out",
    )
    parser.add_argument(
        "--keep-run-metadata",
        action="store_true",
        help="leave recorded-run paths, weights and tool versions exactly as captured",
    )
    parser.add_argument(
        "--ensure-trajectory-metadata",
        action="store_true",
        help="copy or transparently synthesize canonical trajectory metadata when absent",
    )
    return parser


def print_report(report: mask_lib.BundleReport) -> None:
    tag = "mask" if report.applied else "mask --dry-run"
    print(f"[{tag}] {report.slug} -> {report.identifier}")
    print(f"[{tag}] source      {report.source}")
    print(f"[{tag}] destination {report.destination}")
    for change in report.changes:
        detail = ", ".join(
            f"{label}x{count}" for label, count in sorted(change.variant_counts.items())
        )
        if change.provenance_counts:
            detail += ", provenance " + ", ".join(
                f"{key}x{count}" for key, count in sorted(change.provenance_counts.items())
            )
        if change.provenance_stripped:
            detail += f", provenance block removed x{change.provenance_stripped}"
        if change.host_paths:
            detail += f", host-pathx{change.host_paths}"
        print(f"[{tag}]   {change.relative_path}: {detail.lstrip(', ')}")
    for sample in dict.fromkeys(report.path_samples):
        print(f"[{tag}] path {sample}")
    for entry in report.skipped:
        print(f"[{tag}] dropped {entry}")
    for action in report.supplements:
        print(f"[{tag}] metadata {action}")
    print(
        f"[{tag}] {report.replacements} replacement(s) across "
        f"{report.rewritten_files} file(s)"
    )
    if report.canaries:
        print(f"[{tag}] {len(report.canaries)} canary line(s) left byte-identical")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    try:
        report = mask_lib.mask_bundle(
            args.bundle,
            args.out,
            apply=args.apply,
            provenance=args.provenance,
            scrub_paths=not args.keep_host_paths,
            slug=args.slug,
            identifier=args.identifier,
            namespace=args.namespace,
            extra_terms=tuple(args.extra_term),
            ensure_metadata=args.ensure_trajectory_metadata,
            normalize=not args.keep_run_metadata,
        )
    except ValueError as error:
        print(f"[mask] refused: {error}", file=sys.stderr)
        return 2

    print_report(report)

    if report.binary_leaks:
        print(
            "[mask] FAILED: the task name survives inside binary files, which "
            "cannot be rewritten without corrupting them:",
            file=sys.stderr,
        )
        for entry in report.binary_leaks:
            print(f"[mask]   {entry}", file=sys.stderr)
        print(
            "[mask] regenerate those inputs from a name-free source, then mask again.",
            file=sys.stderr,
        )
        return 1

    if args.manifest:
        try:
            mask_lib.write_manifest(args.manifest, [report], args.out)
        except ValueError as error:
            print(f"[mask] refused: {error}", file=sys.stderr)
            return 2
        print(f"[mask] mapping written to {args.manifest} (internal only, do not deliver)")

    if not args.apply:
        print("[mask] preview only; re-run with --apply to write the masked copy")
    return 0


if __name__ == "__main__":
    sys.exit(main())
