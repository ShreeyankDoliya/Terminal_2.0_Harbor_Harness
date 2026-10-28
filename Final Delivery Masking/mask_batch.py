#!/usr/bin/env python3
"""Mask every bundle under a tree into one flat delivery root.

    python3 mask_batch.py <tasks-root> --out <delivery-root> --manifest map.json
    python3 mask_batch.py <tasks-root> --out <delivery-root> --manifest map.json --apply

The input tree may be nested by QL and author; the delivery root is flat, one
directory per UUID, because the folder names are identity too. Already-masked
bundles are skipped rather than renumbered.
"""

from __future__ import annotations

import argparse
import sys
import uuid
from pathlib import Path

import mask_lib
from mask_bundle import print_report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Mask a whole tree of task bundles for delivery.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("root", type=Path, help="tree to search for bundles")
    parser.add_argument("--out", type=Path, required=True, help="flat delivery root")
    parser.add_argument("--apply", action="store_true", help="write the masked copies")
    parser.add_argument(
        "--manifest",
        type=Path,
        required=True,
        help="slug mapping destination; INTERNAL ONLY, refused inside --out",
    )
    parser.add_argument(
        "--namespace",
        type=uuid.UUID,
        default=mask_lib.MASK_NAMESPACE,
        help=f"UUIDv5 namespace (default {mask_lib.MASK_NAMESPACE})",
    )
    parser.add_argument(
        "--provenance", choices=("rewrite", "strip"), default="rewrite"
    )
    parser.add_argument(
        "--keep-host-paths",
        action="store_true",
        help="leave the authoring machine's absolute paths in the trajectories",
    )
    parser.add_argument(
        "--extra-term", action="append", default=[], metavar="TEXT", help="additional literal"
    )
    parser.add_argument(
        "--only",
        action="append",
        default=[],
        metavar="SLUG",
        help="mask only these bundle names, repeatable",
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


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = args.root.resolve()

    bundles = mask_lib.find_bundles(root)
    if not bundles:
        print(f"[batch] no bundle found under {root}", file=sys.stderr)
        return 2

    selected: list[Path] = []
    for bundle in bundles:
        if args.only and bundle.name not in args.only:
            continue
        if mask_lib.is_masked_name(bundle.name):
            print(f"[batch] skipping {bundle.name}: already masked")
            continue
        selected.append(bundle)

    if not selected:
        print("[batch] nothing to mask", file=sys.stderr)
        return 2

    print(f"[batch] {len(selected)} bundle(s) to mask into {args.out}")

    reports: list[mask_lib.BundleReport] = []
    collisions: dict[str, str] = {}
    failures: list[str] = []

    for bundle in selected:
        try:
            report = mask_lib.mask_bundle(
                bundle,
                args.out,
                apply=args.apply,
                provenance=args.provenance,
                scrub_paths=not args.keep_host_paths,
                namespace=args.namespace,
                extra_terms=tuple(args.extra_term),
                ensure_metadata=args.ensure_trajectory_metadata,
                normalize=not args.keep_run_metadata,
            )
        except ValueError as error:
            print(f"[batch] refused {bundle.name}: {error}", file=sys.stderr)
            failures.append(bundle.name)
            continue

        previous = collisions.get(report.identifier)
        if previous and previous != report.slug:
            print(
                f"[batch] FAILED: {report.identifier} derives from both "
                f"{previous!r} and {report.slug!r}",
                file=sys.stderr,
            )
            failures.append(report.slug)
            continue
        collisions[report.identifier] = report.slug

        print()
        print_report(report)
        if report.binary_leaks:
            print(
                f"[batch] FAILED {report.slug}: the name survives in binary input "
                f"files {report.binary_leaks}",
                file=sys.stderr,
            )
            failures.append(report.slug)
        reports.append(report)

    try:
        mask_lib.write_manifest(args.manifest, reports, args.out)
    except ValueError as error:
        print(f"[batch] refused: {error}", file=sys.stderr)
        return 2

    print()
    print(f"[batch] masked {len(reports)} bundle(s), {len(failures)} failure(s)")
    print(f"[batch] mapping written to {args.manifest} (internal only, do not deliver)")
    if not args.apply:
        print("[batch] preview only; re-run with --apply to write the masked copies")
    if failures:
        print(f"[batch] failures: {failures}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
