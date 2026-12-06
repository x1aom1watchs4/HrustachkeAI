#!/usr/bin/env python3
"""Inspect Wear OS 3 API 30 boot assets without modifying guest image files."""
from __future__ import annotations

import argparse
import gzip
import json
import struct
import sys
from pathlib import Path
from typing import Any

REQUIRED = (
    "kernel-ranchu",
    "ramdisk.img",
    "system.img",
    "vendor.img",
    "userdata.img",
    "encryptionkey.img",
    "VerifiedBootParams.textproto",
)

SPARSE_MAGIC = 0xED26FF3A
CHUNK_RAW = 0xCAC1
CHUNK_FILL = 0xCAC2
CHUNK_DONT_CARE = 0xCAC3
CHUNK_CRC32 = 0xCAC4
EXT4_MAGIC = b"\x53\xef"
ARM64_IMAGE_MAGIC = b"ARM\x64"


class InspectionError(ValueError):
    pass


def read_exact(stream, size: int) -> bytes:
    data = stream.read(size)
    if len(data) != size:
        raise InspectionError(f"truncated input: expected {size} bytes, got {len(data)}")
    return data


def inspect_sparse_image(path: Path) -> dict[str, Any]:
    """Validate Android sparse chunk layout and report its expanded byte size."""
    file_size = path.stat().st_size
    with path.open("rb") as stream:
        header = read_exact(stream, 28)
        magic, major, minor, file_hdr_sz, chunk_hdr_sz, block_size, total_blocks, total_chunks, checksum = struct.unpack(
            "<IHHHHIIII", header
        )
        if magic != SPARSE_MAGIC:
            raise InspectionError(f"{path.name}: not an Android sparse image")
        if major != 1:
            raise InspectionError(f"{path.name}: unsupported sparse major version {major}")
        if file_hdr_sz < 28 or chunk_hdr_sz < 12:
            raise InspectionError(f"{path.name}: invalid sparse header sizes")
        if file_hdr_sz > 4096 or chunk_hdr_sz > 4096:
            raise InspectionError(f"{path.name}: unreasonable sparse header sizes")
        if block_size < 4 or block_size % 4:
            raise InspectionError(f"{path.name}: invalid sparse block size {block_size}")
        stream.seek(file_hdr_sz)
        total_output_blocks = 0
        chunks = []
        for index in range(total_chunks):
            chunk_header = read_exact(stream, chunk_hdr_sz)
            chunk_type, reserved, chunk_blocks, total_size = struct.unpack(
                "<HHII", chunk_header[:12]
            )
            if total_size < chunk_hdr_sz:
                raise InspectionError(f"{path.name}: chunk {index} has invalid total size")
            payload_size = total_size - chunk_hdr_sz
            if chunk_type == CHUNK_RAW:
                expected_payload = chunk_blocks * block_size
                if payload_size != expected_payload:
                    raise InspectionError(
                        f"{path.name}: RAW chunk {index} payload is {payload_size}, expected {expected_payload}"
                    )
                total_output_blocks += chunk_blocks
            elif chunk_type == CHUNK_FILL:
                if payload_size != 4:
                    raise InspectionError(f"{path.name}: FILL chunk {index} must contain 4 bytes")
                total_output_blocks += chunk_blocks
            elif chunk_type == CHUNK_DONT_CARE:
                if payload_size != 0:
                    raise InspectionError(f"{path.name}: DONT_CARE chunk {index} must have no payload")
                total_output_blocks += chunk_blocks
            elif chunk_type == CHUNK_CRC32:
                if chunk_blocks != 0 or payload_size != 4:
                    raise InspectionError(f"{path.name}: invalid CRC32 chunk {index}")
            else:
                raise InspectionError(
                    f"{path.name}: unknown sparse chunk type 0x{chunk_type:04x}"
                )
            chunks.append({"type": f"0x{chunk_type:04x}", "blocks": chunk_blocks})
            stream.seek(payload_size, 1)
        if total_output_blocks != total_blocks:
            raise InspectionError(
                f"{path.name}: chunks expand to {total_output_blocks} blocks, header declares {total_blocks}"
            )
        end = stream.tell()
        if end != file_size:
            raise InspectionError(
                f"{path.name}: trailing or unconsumed bytes ({file_size - end})"
            )

    return {
        "format": "android-sparse",
        "file_size": file_size,
        "block_size": block_size,
        "total_blocks": total_blocks,
        "expanded_size": block_size * total_blocks,
        "total_chunks": total_chunks,
        "image_checksum": f"0x{checksum:08x}",
        "chunks": chunks,
    }


def inspect_disk_image(path: Path) -> dict[str, Any]:
    size = path.stat().st_size
    if size == 0:
        raise InspectionError(f"{path.name}: file is empty")
    with path.open("rb") as stream:
        prefix = stream.read(4)
    if len(prefix) == 4 and struct.unpack("<I", prefix)[0] == SPARSE_MAGIC:
        return inspect_sparse_image(path)
    with path.open("rb") as stream:
        stream.seek(1080)
        ext4 = stream.read(2)
    if ext4 == EXT4_MAGIC:
        return {
            "format": "raw-ext4",
            "file_size": size,
            "expanded_size": size,
            "filesystem": "ext4",
        }
    return {
        "format": "opaque-raw",
        "file_size": size,
        "expanded_size": size,
        "filesystem": None,
        "note": "non-empty block image; filesystem/container not identified",
    }


def inspect_kernel(path: Path) -> dict[str, Any]:
    if not path.is_file() or path.is_symlink():
        raise InspectionError(f"kernel file is missing or is a symbolic link: {path}")
    with path.open("rb") as stream:
        prefix = stream.read(2)
    compressed = prefix == b"\x1f\x8b"
    try:
        if compressed:
            with gzip.open(path, "rb") as stream:
                header = stream.read(64)
        else:
            with path.open("rb") as stream:
                header = stream.read(64)
    except (OSError, EOFError) as exc:
        raise InspectionError(f"kernel-ranchu: gzip/header read failed: {exc}") from exc
    if len(header) < 64:
        raise InspectionError("kernel-ranchu: image header is shorter than 64 bytes")
    magic = header[0x38:0x3C]
    return {
        "file_size": path.stat().st_size,
        "compression": "gzip" if compressed else "none",
        "decompressed_header_bytes": len(header),
        "arm64_image_magic": magic == ARM64_IMAGE_MAGIC,
        "header_magic_hex": magic.hex(),
        "note": (
            "Recognized Linux ARM64 Image header"
            if magic == ARM64_IMAGE_MAGIC
            else "ARM64 Image magic not confirmed; inspect this kernel format before boot"
        ),
    }


def inspect_verified_boot(path: Path) -> dict[str, Any]:
    if not path.is_file() or path.is_symlink():
        raise InspectionError("VerifiedBootParams.textproto is missing or unsafe")
    text = path.read_text(encoding="utf-8", errors="replace")
    fields: list[dict[str, str]] = []
    for line_number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith("//"):
            continue
        if ":" in line:
            key, value = line.split(":", 1)
            fields.append({
                "line": str(line_number),
                "key": key.strip(),
                "value": value.strip(),
            })
    return {
        "file_size": path.stat().st_size,
        "fields": fields,
        "raw_text": text,
        "note": "Parsed for inspection only; values are not automatically converted to kernel arguments.",
    }


def inspect_package(root: Path) -> dict[str, Any]:
    if not root.is_dir() or root.is_symlink():
        raise InspectionError(f"package directory is missing or unsafe: {root}")
    missing = [
        name for name in REQUIRED
        if not (root / name).is_file() or (root / name).is_symlink()
    ]
    if missing:
        raise InspectionError(
            "missing or unsafe required boot assets: " + ", ".join(missing)
        )

    report: dict[str, Any] = {
        "package": str(root.resolve()),
        "kernel": inspect_kernel(root / "kernel-ranchu"),
        "ramdisk": {
            "file_size": (root / "ramdisk.img").stat().st_size,
            "gzip_compressed": (root / "ramdisk.img").read_bytes()[:2] == b"\x1f\x8b",
        },
        "disks": {},
        "verified_boot": inspect_verified_boot(root / "VerifiedBootParams.textproto"),
    }
    with (root / "ramdisk.img").open("rb") as ramdisk:
        report["ramdisk"]["gzip_compressed"] = ramdisk.read(2) == b"\\x1f\\x8b"
    for name in ("system.img", "vendor.img", "userdata.img", "encryptionkey.img"):
        report["disks"][name] = inspect_disk_image(root / name)

    blockers = []
    if not report["kernel"]["arm64_image_magic"]:
        blockers.append("kernel-ranchu is not confirmed as a Linux ARM64 Image")
    if not report["ramdisk"]["gzip_compressed"]:
        blockers.append("ramdisk.img is not gzip-compressed; boot loader format needs review")
    for name in ("system.img", "vendor.img", "userdata.img"):
        if report["disks"][name]["format"] not in ("android-sparse", "raw-ext4"):
            blockers.append(f"{name} filesystem format is not confirmed")
    report["boot_preflight_passed"] = not blockers
    report["blockers"] = blockers
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path, help="Extracted Wear OS 3 API 30 ARM64 package")
    parser.add_argument("--json", action="store_true", help="Print JSON report")
    args = parser.parse_args()
    try:
        report = inspect_package(args.package)
    except (OSError, InspectionError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(f"Package: {report['package']}")
        print(f"Kernel: {report['kernel']['compression']}, ARM64 Image magic: {report['kernel']['arm64_image_magic']}")
        print(f"Ramdisk gzip: {report['ramdisk']['gzip_compressed']}")
        for name, image in report["disks"].items():
            print(f"{name}: {image['format']} ({image['file_size']} bytes)")
            if "expanded_size" in image:
                print(f"  expanded: {image['expanded_size']} bytes")
        print("Verified boot fields:")
        for field in report["verified_boot"]["fields"]:
            print(f"  {field['key']}: {field['value']}")
        for blocker in report["blockers"]:
            print(f"BLOCKER: {blocker}")
        print("Boot input preflight: " + ("PASS" if report["boot_preflight_passed"] else "NOT PASSED"))
    return 0 if report["boot_preflight_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
