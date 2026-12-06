#!/usr/bin/env python3
"""Extract first-stage Android boot metadata from the Wear OS 3 ramdisk.

The guest disk images are opened read-only. Only small boot configuration files
and GPT vbmeta partitions are copied into the diagnostics output directory.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import importlib.util
import json
import re
import stat
import sys
from pathlib import Path
from typing import Any

INSPECTOR_PATH = Path(__file__).with_name("inspect-wearos3-boot-inputs.py")
SPEC = importlib.util.spec_from_file_location("wearos3_boot_inspector", INSPECTOR_PATH)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError(f"cannot load boot-input inspector: {INSPECTOR_PATH}")
INSPECTOR = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(INSPECTOR)

NEWC_MAGICS = (b"070701", b"070702")
MAX_RAMDISK_BYTES = 128 * 1024 * 1024
MAX_ENTRY_BYTES = 16 * 1024 * 1024
MAX_ENTRIES = 100_000
SELECTED_BASENAMES = {
    "fstab.ranchu",
    "fstab.goldfish",
    "fstab",
    "init.ranchu.rc",
    "init.goldfish.rc",
    "ueventd.ranchu.rc",
    "ueventd.goldfish.rc",
}

class RamdiskError(ValueError):
    pass


def _align4(value: int) -> int:
    return (value + 3) & ~3


def read_newc(path: Path) -> tuple[str, list[dict[str, Any]], dict[str, bytes]]:
    if not path.is_file() or path.is_symlink():
        raise RamdiskError(f"ramdisk is missing or unsafe: {path}")
    if path.stat().st_size > MAX_RAMDISK_BYTES:
        raise RamdiskError("ramdisk exceeds the configured diagnostic size limit")

    compressed = False
    try:
        with path.open("rb") as source:
            compressed = source.read(2) == b"\x1f\x8b"
        if compressed:
            with gzip.open(path, "rb") as source:
                archive = source.read(MAX_RAMDISK_BYTES + 1)
        else:
            archive = path.read_bytes()
    except (OSError, EOFError) as exc:
        raise RamdiskError(f"ramdisk gzip decompression failed: {exc}") from exc
    if len(archive) > MAX_RAMDISK_BYTES:
        raise RamdiskError("decompressed ramdisk exceeds the configured diagnostic size limit")

    entries: list[dict[str, Any]] = []
    selected: dict[str, bytes] = {}
    offset = 0

    while offset < len(archive):
        if archive[offset:offset + 6] not in NEWC_MAGICS:
            # CPIO writers may append zero padding after TRAILER!!!.
            if not archive[offset:].strip(b"\x00"):
                break
            raise RamdiskError(
                f"ramdisk is not a supported newc CPIO archive at offset {offset}"
            )
        if len(archive) - offset < 110:
            raise RamdiskError("truncated newc CPIO header")

        header = archive[offset:offset + 110]
        values: list[int] = []
        for field in range(13):
            start = 6 + field * 8
            token = header[start:start + 8]
            try:
                values.append(int(token, 16))
            except ValueError as exc:
                raise RamdiskError(f"invalid newc CPIO header field {field}") from exc

        mode = values[1]
        file_size = values[6]
        name_size = values[11]
        if name_size < 1 or name_size > 4096:
            raise RamdiskError("newc CPIO entry has invalid filename length")
        if file_size > MAX_ENTRY_BYTES:
            raise RamdiskError("newc CPIO entry exceeds diagnostic extraction limit")

        name_start = offset + 110
        name_end = name_start + name_size
        if name_end > len(archive):
            raise RamdiskError("truncated newc CPIO filename")
        name_bytes = archive[name_start:name_end]
        if not name_bytes.endswith(b"\x00"):
            raise RamdiskError("newc CPIO filename is not NUL terminated")
        try:
            name = name_bytes[:-1].decode("utf-8")
        except UnicodeDecodeError as exc:
            raise RamdiskError("newc CPIO filename is not UTF-8") from exc

        data_start = _align4(name_end)
        data_end = data_start + file_size
        if data_end > len(archive):
            raise RamdiskError(f"truncated newc CPIO data for {name!r}")
        payload = archive[data_start:data_end]
        offset = _align4(data_end)

        normalized = name.removeprefix("./")
        if normalized == "TRAILER!!!":
            break
        if (
            normalized.startswith("/")
            or any(part in ("", ".", "..") for part in Path(normalized).parts)
        ):
            raise RamdiskError(f"unsafe CPIO path rejected: {name!r}")

        file_type = stat.S_IFMT(mode)
        entries.append({
            "path": normalized,
            "mode": oct(mode),
            "type": (
                "regular" if file_type == stat.S_IFREG else
                "directory" if file_type == stat.S_IFDIR else
                "symlink" if file_type == stat.S_IFLNK else "other"
            ),
            "size": file_size,
        })
        if (
            file_type == stat.S_IFREG
            and Path(normalized).name in SELECTED_BASENAMES
        ):
            selected[normalized] = payload

        if len(entries) > MAX_ENTRIES:
            raise RamdiskError("ramdisk contains too many CPIO entries")

    if not entries:
        raise RamdiskError("ramdisk CPIO archive contains no entries")
    return ("gzip-newc" if compressed else "newc"), entries, selected


def parse_fstab(path: str, data: bytes) -> list[dict[str, Any]]:
    text = data.decode("utf-8", errors="replace")
    rows: list[dict[str, Any]] = []
    for line_number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        columns = line.split()
        if len(columns) < 5:
            continue
        flags = columns[4].split(",")
        rows.append({
            "source": columns[0],
            "mount_point": columns[1],
            "fs_type": columns[2],
            "mount_options": columns[3],
            "fs_mgr_flags": flags,
            "logical": "logical" in flags,
            "first_stage_mount": "first_stage_mount" in flags,
            "avb_flags": [flag for flag in flags if flag == "avb" or flag.startswith("avb=")],
            "by_name_source": "by-name" in columns[0],
            "line": line_number,
        })
    return rows


def extract_vbmeta_partitions(system_image: Path, output_dir: Path) -> list[dict[str, Any]]:
    disk = INSPECTOR.inspect_gpt(system_image)
    if disk is None:
        raise RamdiskError("system.img does not contain a valid GPT")
    output_dir.mkdir(parents=True, exist_ok=True)
    found: list[dict[str, Any]] = []
    with system_image.open("rb") as source:
        for partition in disk["partitions"]:
            name = str(partition["name"]).lower()
            if not name.startswith("vbmeta"):
                continue
            size = int(partition["size_bytes"])
            start = int(partition["first_lba"]) * INSPECTOR.SECTOR_SIZE
            if size <= 0 or size > 32 * 1024 * 1024:
                raise RamdiskError(f"refusing unusual {name} partition size: {size}")
            source.seek(start)
            payload = source.read(size)
            if len(payload) != size:
                raise RamdiskError(f"truncated {name} GPT partition")
            target = output_dir / f"{name}.img"
            target.write_bytes(payload)
            found.append({
                "name": name,
                "path": str(target),
                "size_bytes": size,
                "sha256": hashlib.sha256(payload).hexdigest(),
                "first_lba": int(partition["first_lba"]),
                "partuuid": partition["partuuid"],
            })
    if not found:
        raise RamdiskError("system.img GPT does not contain a vbmeta partition")
    return found


VENDOR_CONFIG_PATHS = (
    "/etc/fstab.ranchu",
    "/etc/fstab.goldfish",
    "/etc/fstab",
    "/first_stage_ramdisk/fstab.ranchu",
    "/etc/init/init.ranchu.rc",
    "/etc/init/hw/init.ranchu.rc",
    "/etc/ueventd.ranchu.rc",
    "/etc/ueventd.rc",
)


def inspect_vendor_ext4(vendor_image: Path, output_dir: Path) -> dict[str, Any]:
    """Extract the vendor GPT ext4 partition and read known boot config files."""
    import shutil
    import subprocess

    debugfs = shutil.which("debugfs")
    if not debugfs:
        return {"available": False, "reason": "debugfs/e2fsprogs is not installed"}

    disk = INSPECTOR.inspect_gpt(vendor_image)
    if disk is None:
        return {"available": False, "reason": "vendor.img does not contain GPT"}
    partition = next(
        (
            item for item in disk["partitions"]
            if str(item["name"]).lower() == "vendor" and item.get("ext4")
        ),
        None,
    )
    if partition is None:
        return {"available": False, "reason": "vendor GPT has no ext4 vendor partition"}

    output_dir.mkdir(parents=True, exist_ok=True)
    ext4_image = output_dir / "vendor-partition.ext4"
    size = int(partition["size_bytes"])
    start = int(partition["first_lba"]) * INSPECTOR.SECTOR_SIZE
    with vendor_image.open("rb") as source:
        source.seek(start)
        payload = source.read(size)
    if len(payload) != size:
        raise RamdiskError("truncated vendor ext4 GPT partition")
    ext4_image.write_bytes(payload)

    extracted: list[dict[str, Any]] = []
    fstab_rows: list[dict[str, Any]] = []
    init_markers: dict[str, list[str]] = {}
    files_dir = output_dir / "vendor-files"
    files_dir.mkdir(parents=True, exist_ok=True)

    for index, internal_path in enumerate(VENDOR_CONFIG_PATHS):
        target = files_dir / f"{index:02d}-{Path(internal_path).name}"
        try:
            result = subprocess.run(
                [debugfs, "-R", f"dump {internal_path} {target}", str(ext4_image)],
                check=False,
                capture_output=True,
                text=True,
                timeout=15,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RamdiskError(f"debugfs failed while reading {internal_path}: {exc}") from exc
        if result.returncode != 0 or not target.is_file() or target.stat().st_size == 0:
            try:
                target.unlink()
            except FileNotFoundError:
                pass
            continue

        data = target.read_bytes()
        extracted.append({
            "path": internal_path,
            "extracted_path": str(target),
            "size_bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        })
        if Path(internal_path).name.startswith("fstab"):
            fstab_rows.extend(parse_fstab(internal_path, data))
        if Path(internal_path).name.startswith("init.") and internal_path.endswith(".rc"):
            text = data.decode("utf-8", errors="replace")
            init_markers[internal_path] = [
                token for token in ("qemu-props", "qemud", "goldfish_pipe", "boot-properties")
                if token in text
            ]

    return {
        "available": True,
        "partition": {
            "name": str(partition["name"]),
            "first_lba": int(partition["first_lba"]),
            "partuuid": partition["partuuid"],
            "size_bytes": size,
            "ext4_image": str(ext4_image),
        },
        "extracted_files": extracted,
        "fstab_entries": fstab_rows,
        "logical_first_stage_mount_entries": [
            row for row in fstab_rows if row["logical"] and row["first_stage_mount"]
        ],
        "first_stage_fstab_has_vbmeta_avb": any(
            row["first_stage_mount"] and row["avb_flags"] for row in fstab_rows
        ),
        "fstab_references_by_name": any(row["by_name_source"] for row in fstab_rows),
        "init_rc_markers": init_markers,
    }


def inspect_package(package: Path, output_dir: Path) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    archive_type, entries, selected = read_newc(package / "ramdisk.img")
    extracted_root = output_dir / "ramdisk-files"
    extracted_root.mkdir(parents=True, exist_ok=True)

    files: list[dict[str, Any]] = []
    fstab_rows: list[dict[str, Any]] = []
    init_markers: dict[str, list[str]] = {}
    for original_path, payload in sorted(selected.items()):
        relative = Path(original_path)
        target = extracted_root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
        files.append({
            "path": original_path,
            "extracted_path": str(target),
            "size_bytes": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
        })
        if relative.name.startswith("fstab"):
            fstab_rows.extend(parse_fstab(original_path, payload))
        if relative.name.startswith("init.") and relative.name.endswith(".rc"):
            text = payload.decode("utf-8", errors="replace")
            markers = []
            for token in ("qemu-props", "qemud", "goldfish_pipe", "boot-properties"):
                if token in text:
                    markers.append(token)
            init_markers[original_path] = markers

    vbmeta = extract_vbmeta_partitions(package / "system.img", output_dir / "vbmeta")
    vendor_image = package / "vendor.img"
    vendor = (
        inspect_vendor_ext4(vendor_image, output_dir / "vendor")
        if vendor_image.is_file()
        else {"available": False, "reason": "vendor.img is missing"}
    )
    fstab_rows.extend(vendor.get("fstab_entries", []))
    init_markers.update(vendor.get("init_rc_markers", {}))
    boot_devices_required = any(row["by_name_source"] for row in fstab_rows)
    logical_entries = [row for row in fstab_rows if row["logical"]]
    report = {
        "package": str(package.resolve()),
        "ramdisk_archive": archive_type,
        "ramdisk_entry_count": len(entries),
        "ramdisk_file_entries": sum(1 for entry in entries if entry["type"] == "regular"),
        "selected_files": files,
        "fstab_entries": fstab_rows,
        "logical_first_stage_mount_entries": [
            row for row in logical_entries if row["first_stage_mount"]
        ],
        "first_stage_fstab_has_vbmeta_avb": any(
            row["first_stage_mount"] and row["avb_flags"] for row in fstab_rows
        ),
        "fstab_references_by_name": boot_devices_required,
        "init_rc_markers": init_markers,
        "vbmeta_partitions": vbmeta,
        "vendor_ext4_inspection": vendor,
        "boot_property_hints": {
            "androidboot_hardware": "ranchu",
            "androidboot_boot_devices_needed_for_by_name": boot_devices_required,
            "androidboot_vbmeta_size": True,
            "androidboot_vbmeta_hash_alg": True,
            "androidboot_vbmeta_digest": True,
        },
        "note": (
            "This is static ramdisk/GPT metadata inspection. It does not prove that "
            "first-stage init can resolve every device or that Android userspace boots."
        ),
    }
    (output_dir / "ramdisk-inspection.json").write_text(
        json.dumps(report, indent=2, sort_keys=True), encoding="utf-8"
    )
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path, help="Extracted Wear OS 3 API 30 ARM64 package")
    parser.add_argument("--output-dir", type=Path, default=Path("wearos3-ramdisk-inspection"))
    args = parser.parse_args()
    try:
        report = inspect_package(args.package, args.output_dir)
    except (OSError, RamdiskError, INSPECTOR.InspectionError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({
        "ramdisk_archive": report["ramdisk_archive"],
        "ramdisk_entry_count": report["ramdisk_entry_count"],
        "selected_files": [item["path"] for item in report["selected_files"]],
        "fstab_entries": len(report["fstab_entries"]),
        "vbmeta_partitions": report["vbmeta_partitions"],
        "report": str(args.output_dir / "ramdisk-inspection.json"),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
