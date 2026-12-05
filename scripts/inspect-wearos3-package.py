#!/usr/bin/env python3
"""Validate a locally extracted Wear OS 3 API 30 ARM64 system-image package.

This checks package identity, required files and the optional data/ tree. It
does not mount, modify, execute, download, or redistribute guest images.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any

REQUIRED_FILES = (
    "kernel-ranchu",
    "ramdisk.img",
    "system.img",
    "vendor.img",
    "userdata.img",
    "encryptionkey.img",
    "advancedFeatures.ini",
    "build.prop",
    "source.properties",
    "VerifiedBootParams.textproto",
    "NOTICE.txt",
)

EXPECTED_SOURCE_PROPERTIES = {
    "AndroidVersion.ApiLevel": "30",
    "SystemImage.Abi": "arm64-v8a",
    "SystemImage.TagId": "android-wear",
    "SystemImage.TagDisplay": "Wear OS 3",
}


def read_properties(path: Path) -> dict[str, str]:
    properties: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        properties[key.strip()] = value.strip()
    return properties


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def inspect_data_tree(data_dir: Path) -> tuple[list[dict[str, Any]], list[str]]:
    entries: list[dict[str, Any]] = []
    problems: list[str] = []

    if not data_dir.exists():
        return entries, problems
    if data_dir.is_symlink():
        return entries, ["data is a symbolic link; importers should reject it."]
    if not data_dir.is_dir():
        return entries, ["data exists but is not a directory."]

    for current, dirnames, filenames in os.walk(data_dir, followlinks=False):
        current_path = Path(current)
        safe_dirs: list[str] = []
        for dirname in sorted(dirnames):
            child = current_path / dirname
            if child.is_symlink():
                problems.append(f"{child.relative_to(data_dir).as_posix()}/: symbolic link skipped")
            else:
                safe_dirs.append(dirname)
        dirnames[:] = safe_dirs

        for filename in sorted(filenames):
            child = current_path / filename
            relative = child.relative_to(data_dir).as_posix()
            if child.is_symlink():
                problems.append(f"{relative}: symbolic link skipped")
                continue
            try:
                if not child.is_file():
                    problems.append(f"{relative}: not a regular file")
                    continue
                entries.append({"path": relative, "size": child.stat().st_size})
            except OSError as exc:
                problems.append(f"{relative}: {exc}")

    entries.sort(key=lambda item: item["path"])
    return entries, problems


def inspect_package(root: Path, include_hashes: bool = False) -> dict[str, Any]:
    report: dict[str, Any] = {
        "package": str(root),
        "identity": {},
        "files": [],
        "missing_files": [],
        "data": {"present": False, "file_count": 0, "files": [], "problems": []},
        "errors": [],
    }

    if not root.is_dir():
        report["errors"].append("package path is not a directory")
        report["valid"] = False
        return report

    source_properties_path = root / "source.properties"
    build_properties_path = root / "build.prop"

    if source_properties_path.is_file():
        source_properties = read_properties(source_properties_path)
        report["identity"]["source_properties"] = source_properties
        for key, expected in EXPECTED_SOURCE_PROPERTIES.items():
            actual = source_properties.get(key)
            if actual != expected:
                report["errors"].append(
                    f"source.properties: {key} expected {expected!r}, found {actual!r}"
                )
    else:
        report["errors"].append("source.properties is missing")

    if build_properties_path.is_file():
        build_properties = read_properties(build_properties_path)
        sdk = build_properties.get("ro.build.version.sdk") or build_properties.get(
            "ro.system.build.version.sdk"
        )
        abi = build_properties.get("ro.product.cpu.abi")
        report["identity"]["build_prop"] = {
            "sdk": sdk,
            "abi": abi,
            "release": build_properties.get("ro.build.version.release")
            or build_properties.get("ro.system.build.version.release"),
        }
        if sdk != "30":
            report["errors"].append(f"build.prop: expected Android SDK 30, found {sdk!r}")
        if abi != "arm64-v8a":
            report["errors"].append(f"build.prop: expected arm64-v8a, found {abi!r}")
    else:
        report["errors"].append("build.prop is missing")

    for name in REQUIRED_FILES:
        path = root / name
        entry: dict[str, Any] = {"name": name, "present": False}
        if path.is_symlink():
            report["errors"].append(f"{name}: symbolic links are not accepted")
        elif path.is_file():
            size = path.stat().st_size
            entry.update({"present": True, "size": size})
            if size == 0:
                report["errors"].append(f"{name}: file is empty")
            if include_hashes:
                entry["sha256"] = sha256_file(path)
        else:
            report["missing_files"].append(name)
        report["files"].append(entry)

    data_dir = root / "data"
    if data_dir.exists() or data_dir.is_symlink():
        report["data"]["present"] = True
        data_files, data_problems = inspect_data_tree(data_dir)
        report["data"]["files"] = data_files
        report["data"]["file_count"] = len(data_files)
        report["data"]["problems"] = data_problems
        if data_problems:
            report["errors"].extend(f"data/: {problem}" for problem in data_problems)

    report["valid"] = not report["errors"] and not report["missing_files"]
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path, help="Extracted Wear OS 3 SDK image directory")
    parser.add_argument("--json", action="store_true", help="Print JSON output")
    parser.add_argument("--list-data", action="store_true", help="List every file inside data/")
    parser.add_argument(
        "--hash",
        action="store_true",
        help="Calculate SHA-256 for each required package file (system.img can be several GB)",
    )
    args = parser.parse_args()

    try:
        report = inspect_package(args.package, include_hashes=args.hash)
    except OSError as exc:
        print(f"ERROR: cannot inspect package: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        identity = report["identity"].get("build_prop", {})
        tag = report["identity"].get("source_properties", {}).get("SystemImage.TagDisplay", "unknown")
        print(f"Package: {report['package']}")
        print(
            "Identity: API "
            f"{identity.get('sdk', 'unknown')} / {identity.get('abi', 'unknown')} / {tag}"
        )
        for entry in report["files"]:
            status = f"OK ({entry['size']} bytes)" if entry["present"] else "MISSING"
            print(f"{entry['name']}: {status}")
        data = report["data"]
        if data["present"]:
            print(f"data/: {data['file_count']} regular files")
            if args.list_data:
                for entry in data["files"]:
                    print(f"  {entry['path']} ({entry['size']} bytes)")
        else:
            print("data/: not present")
        for missing in report["missing_files"]:
            print(f"ERROR: missing required file: {missing}")
        for error in report["errors"]:
            print(f"ERROR: {error}")
        print(f"Package valid: {'yes' if report['valid'] else 'no'}")

    return 0 if report["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
