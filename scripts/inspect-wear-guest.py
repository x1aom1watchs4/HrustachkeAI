#!/usr/bin/env python3
"""Inspect a locally obtained Android Wear guest package without extracting it.

This deliberately does not download, redistribute, or execute guest images. It
creates a reproducible inventory so the kernel/ramdisk/system image can be
reviewed before attempting a QEMU boot.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path
from typing import Any

CHUNK_SIZE = 1024 * 1024
KERNEL_NAMES = {"kernel", "kernel-qemu", "zimage", "image", "kernel-ranchu"}
REQUIRED = ("system.img",)


def sha256_stream(stream: Any) -> str:
    digest = hashlib.sha256()
    while True:
        chunk = stream.read(CHUNK_SIZE)
        if not chunk:
            break
        digest.update(chunk)
    return digest.hexdigest()


def member_sha256(archive: zipfile.ZipFile, name: str) -> str:
    with archive.open(name) as stream:
        return sha256_stream(stream)


def inspect_archive(path: Path) -> dict[str, Any]:
    report: dict[str, Any] = {
        "archive": path.name,
        "archive_size": path.stat().st_size,
        "archive_sha256": sha256_stream(path.open("rb")),
        "format": "zip",
        "members": [],
        "assets": {},
        "warnings": [],
    }

    with zipfile.ZipFile(path) as archive:
        files = [item for item in archive.infolist() if not item.is_dir()]
        by_basename: dict[str, list[zipfile.ZipInfo]] = {}
        for item in files:
            by_basename.setdefault(Path(item.filename).name.lower(), []).append(item)

        selected = set(REQUIRED)
        selected.update(("ramdisk.img", "boot.img", "package.xml", "source.properties"))
        for basename in KERNEL_NAMES:
            if basename in by_basename:
                selected.add(basename)

        for basename in sorted(selected):
            matches = by_basename.get(basename, [])
            if not matches:
                continue
            # Duplicate basenames are ambiguous: retain all paths in the report.
            for item in matches:
                entry: dict[str, Any] = {
                    "path": item.filename,
                    "size": item.file_size,
                }
                if basename not in ("package.xml", "source.properties"):
                    entry["sha256"] = member_sha256(archive, item.filename)
                report["members"].append(entry)

        def one(name: str) -> dict[str, Any] | None:
            matches = by_basename.get(name, [])
            if len(matches) > 1:
                report["warnings"].append(
                    f"Multiple {name} entries found; package layout is ambiguous."
                )
            if not matches:
                return None
            return {"path": matches[0].filename, "size": matches[0].file_size}

        report["assets"]["system_image"] = one("system.img")
        report["assets"]["ramdisk"] = one("ramdisk.img")
        report["assets"]["boot_image"] = one("boot.img")
        kernel_matches = [
            item for item in files if Path(item.filename).name.lower() in KERNEL_NAMES
        ]
        report["assets"]["kernel_candidates"] = [
            {"path": item.filename, "size": item.file_size}
            for item in kernel_matches
        ]
        report["assets"]["package_metadata"] = (
            one("package.xml") or one("source.properties")
        )

        if not report["assets"]["system_image"]:
            report["warnings"].append("system.img was not found.")
        if not report["assets"]["ramdisk"] and not report["assets"]["boot_image"]:
            report["warnings"].append("No ramdisk.img or boot.img was found.")
        if not kernel_matches and not report["assets"]["boot_image"]:
            report["warnings"].append("No standalone kernel candidate was found.")

        # Read only the superblock signature location; do not mount or extract.
        system_entries = by_basename.get("system.img", [])
        if system_entries:
            with archive.open(system_entries[0].filename) as stream:
                stream.seek(1080)
                magic = stream.read(2)
            report["assets"]["system_image_ext_magic"] = (
                magic.hex() if len(magic) == 2 else None
            )

    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="Local Android SDK system-image ZIP")
    parser.add_argument(
        "--require-boot-assets",
        action="store_true",
        help="Fail unless system image, ramdisk (or boot.img), and kernel (or boot.img) exist",
    )
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON")
    args = parser.parse_args()

    if not args.archive.is_file():
        parser.error(f"archive does not exist: {args.archive}")

    try:
        report = inspect_archive(args.archive)
    except (OSError, zipfile.BadZipFile, RuntimeError) as exc:
        print(f"ERROR: cannot inspect {args.archive}: {exc}", file=sys.stderr)
        return 2

    assets = report["assets"]
    complete = bool(
        assets["system_image"]
        and (assets["ramdisk"] or assets["boot_image"])
        and (assets["kernel_candidates"] or assets["boot_image"])
    )
    report["boot_asset_set_complete"] = complete

    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(f"Archive: {report['archive']} ({report['archive_size']} bytes)")
        print(f"SHA-256: {report['archive_sha256']}")
        print(f"System image: {assets['system_image'] or 'MISSING'}")
        print(f"Ramdisk: {assets['ramdisk'] or assets['boot_image'] or 'MISSING'}")
        print(f"Kernel candidates: {len(assets['kernel_candidates'])}")
        print(f"Boot asset set complete: {'yes' if complete else 'no'}")
        for warning in report["warnings"]:
            print(f"WARNING: {warning}")

    if args.require_boot_assets and not complete:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
