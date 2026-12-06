#!/usr/bin/env python3
"""Inspect Wear OS 3 API 30 boot assets without modifying guest image files."""
from __future__ import annotations

import argparse
import gzip
import json
import re
import struct
import sys
import uuid
import zlib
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
GPT_SIGNATURE = b"EFI PART"
SECTOR_SIZE = 512


class InspectionError(ValueError):
    pass


def read_exact(stream, size: int) -> bytes:
    data = stream.read(size)
    if len(data) != size:
        raise InspectionError(
            f"truncated input: expected {size} bytes, got {len(data)}"
        )
    return data


def inspect_sparse_image(path: Path) -> dict[str, Any]:
    """Validate Android sparse chunk layout and report its expanded byte size."""
    file_size = path.stat().st_size
    with path.open("rb") as stream:
        header = read_exact(stream, 28)
        (
            magic, major, minor, file_hdr_sz, chunk_hdr_sz,
            block_size, total_blocks, total_chunks, checksum,
        ) = struct.unpack("<IHHHHIIII", header)
        if magic != SPARSE_MAGIC:
            raise InspectionError(f"{path.name}: not an Android sparse image")
        if major != 1:
            raise InspectionError(
                f"{path.name}: unsupported sparse major version {major}"
            )
        if file_hdr_sz < 28 or chunk_hdr_sz < 12:
            raise InspectionError(f"{path.name}: invalid sparse header sizes")
        if file_hdr_sz > 4096 or chunk_hdr_sz > 4096:
            raise InspectionError(f"{path.name}: unreasonable sparse header sizes")
        if block_size < 4 or block_size % 4:
            raise InspectionError(
                f"{path.name}: invalid sparse block size {block_size}"
            )
        stream.seek(file_hdr_sz)
        total_output_blocks = 0
        chunks = []
        for index in range(total_chunks):
            chunk_header = read_exact(stream, chunk_hdr_sz)
            chunk_type, reserved, chunk_blocks, total_size = struct.unpack(
                "<HHII", chunk_header[:12]
            )
            if total_size < chunk_hdr_sz:
                raise InspectionError(
                    f"{path.name}: chunk {index} has invalid total size"
                )
            payload_size = total_size - chunk_hdr_sz
            if chunk_type == CHUNK_RAW:
                expected_payload = chunk_blocks * block_size
                if payload_size != expected_payload:
                    raise InspectionError(
                        f"{path.name}: RAW chunk {index} payload is "
                        f"{payload_size}, expected {expected_payload}"
                    )
                total_output_blocks += chunk_blocks
            elif chunk_type == CHUNK_FILL:
                if payload_size != 4:
                    raise InspectionError(
                        f"{path.name}: FILL chunk {index} must contain 4 bytes"
                    )
                total_output_blocks += chunk_blocks
            elif chunk_type == CHUNK_DONT_CARE:
                if payload_size != 0:
                    raise InspectionError(
                        f"{path.name}: DONT_CARE chunk {index} must have no payload"
                    )
                total_output_blocks += chunk_blocks
            elif chunk_type == CHUNK_CRC32:
                if chunk_blocks != 0 or payload_size != 4:
                    raise InspectionError(
                        f"{path.name}: invalid CRC32 chunk {index}"
                    )
            else:
                raise InspectionError(
                    f"{path.name}: unknown sparse chunk type 0x{chunk_type:04x}"
                )
            chunks.append({
                "type": f"0x{chunk_type:04x}",
                "blocks": chunk_blocks,
            })
            stream.seek(payload_size, 1)
        if total_output_blocks != total_blocks:
            raise InspectionError(
                f"{path.name}: chunks expand to {total_output_blocks} blocks, "
                f"header declares {total_blocks}"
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


def inspect_gpt(path: Path) -> dict[str, Any] | None:
    """Inspect a raw GPT disk and its named partition GUIDs."""
    size = path.stat().st_size
    if size < 3 * SECTOR_SIZE or size % SECTOR_SIZE:
        return None
    with path.open("rb") as stream:
        stream.seek(SECTOR_SIZE)
        header_sector = stream.read(SECTOR_SIZE)
        if len(header_sector) < 92 or header_sector[:8] != GPT_SIGNATURE:
            return None

        (
            revision, header_size, stored_header_crc, reserved,
            current_lba, backup_lba, first_usable, last_usable,
        ) = struct.unpack_from("<IIIIQQQQ", header_sector, 8)
        disk_guid_bytes = header_sector[56:72]
        entries_lba, entry_count, entry_size, stored_entries_crc = struct.unpack_from(
            "<QIII", header_sector, 72
        )
        if not (92 <= header_size <= SECTOR_SIZE):
            raise InspectionError(f"{path.name}: invalid GPT header size")
        if current_lba != 1 or backup_lba >= size // SECTOR_SIZE:
            raise InspectionError(f"{path.name}: invalid GPT header LBA values")
        if entry_count == 0 or entry_count > 4096:
            raise InspectionError(f"{path.name}: unreasonable GPT partition count")
        if entry_size < 128 or entry_size > 1024 or entry_size % 8:
            raise InspectionError(f"{path.name}: invalid GPT entry size")

        crc_header = bytearray(header_sector[:header_size])
        crc_header[16:20] = bytes(4)
        if zlib.crc32(crc_header) & 0xFFFFFFFF != stored_header_crc:
            raise InspectionError(f"{path.name}: GPT header CRC mismatch")

        table_size = entry_count * entry_size
        if table_size > 4 * 1024 * 1024:
            raise InspectionError(f"{path.name}: GPT partition table is too large")
        table_offset = entries_lba * SECTOR_SIZE
        if table_offset + table_size > size:
            raise InspectionError(f"{path.name}: GPT partition table exceeds image")
        stream.seek(table_offset)
        entries = read_exact(stream, table_size)
        if zlib.crc32(entries) & 0xFFFFFFFF != stored_entries_crc:
            raise InspectionError(f"{path.name}: GPT partition table CRC mismatch")

        total_sectors = size // SECTOR_SIZE
        if first_usable > last_usable or last_usable >= total_sectors:
            raise InspectionError(f"{path.name}: invalid GPT usable LBA range")

        partitions = []
        for index in range(entry_count):
            entry = entries[index * entry_size:(index + 1) * entry_size]
            type_bytes = entry[0:16]
            if type_bytes == bytes(16):
                continue
            unique_bytes = entry[16:32]
            first_lba, last_lba, attributes = struct.unpack_from("<QQQ", entry, 32)
            if first_lba > last_lba or last_lba >= total_sectors:
                raise InspectionError(
                    f"{path.name}: partition {index + 1} has invalid LBA bounds"
                )
            name_bytes = entry[56:min(entry_size, 128)]
            name = name_bytes.decode("utf-16le", errors="replace").rstrip("\x00")
            part_uuid = str(uuid.UUID(bytes_le=unique_bytes))
            part_type = str(uuid.UUID(bytes_le=type_bytes))
            partition = {
                "index": index + 1,
                "name": name,
                "partuuid": part_uuid,
                "type_guid": part_type,
                "first_lba": first_lba,
                "last_lba": last_lba,
                "size_bytes": (last_lba - first_lba + 1) * SECTOR_SIZE,
                "attributes": f"0x{attributes:016x}",
            }
            stream.seek(first_lba * SECTOR_SIZE + 1080)
            partition["ext4"] = stream.read(2) == EXT4_MAGIC
            partitions.append(partition)

    return {
        "format": "gpt-raw",
        "file_size": size,
        "disk_guid": str(uuid.UUID(bytes_le=disk_guid_bytes)),
        "partition_count": len(partitions),
        "partitions": partitions,
    }


def inspect_disk_image(path: Path) -> dict[str, Any]:
    size = path.stat().st_size
    if size == 0:
        raise InspectionError(f"{path.name}: file is empty")
    with path.open("rb") as stream:
        prefix = stream.read(4)
    if len(prefix) == 4 and struct.unpack("<I", prefix)[0] == SPARSE_MAGIC:
        return inspect_sparse_image(path)

    gpt = inspect_gpt(path)
    if gpt is not None:
        return gpt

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
        compressed = stream.read(2) == b"\x1f\x8b"
    try:
        if compressed:
            with gzip.open(path, "rb") as stream:
                header = stream.read(64)
        else:
            with path.open("rb") as stream:
                header = stream.read(64)
    except (OSError, EOFError) as exc:
        raise InspectionError(
            f"kernel-ranchu: gzip/header read failed: {exc}"
        ) from exc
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


def _parse_textproto_string(raw_value: str, path: Path, line_number: int) -> str:
    raw_value = raw_value.strip()
    if not raw_value.startswith('"'):
        raise InspectionError(
            f"{path.name}:{line_number}: expected a quoted textproto string"
        )
    try:
        value, end = json.JSONDecoder().raw_decode(raw_value)
    except json.JSONDecodeError as exc:
        raise InspectionError(
            f"{path.name}:{line_number}: invalid string field: {exc}"
        ) from exc
    if not isinstance(value, str) or raw_value[end:].strip().startswith("#") is False and raw_value[end:].strip():
        raise InspectionError(
            f"{path.name}:{line_number}: unexpected text after string value"
        )
    return value


def inspect_verified_boot(path: Path) -> dict[str, Any]:
    if not path.is_file() or path.is_symlink():
        raise InspectionError("VerifiedBootParams.textproto is missing or unsafe")
    text = path.read_text(encoding="utf-8", errors="replace")
    fields: list[dict[str, str]] = []
    dm_params: list[str] = []
    kernel_params: list[str] = []
    major_version: int | None = None

    for line_number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith("//"):
            continue
        match = re.match(r"^(major_version|dm_param|param)\s*:\s*(.*)$", line)
        if not match:
            continue
        key, raw_value = match.groups()
        if key == "major_version":
            try:
                major_version = int(raw_value.split("#", 1)[0].strip())
            except ValueError as exc:
                raise InspectionError(
                    f"{path.name}:{line_number}: invalid major_version"
                ) from exc
            value: str | int = major_version
        else:
            value = _parse_textproto_string(raw_value, path, line_number)
            if key == "dm_param":
                dm_params.append(value)
            else:
                kernel_params.append(value)
        fields.append({
            "line": str(line_number),
            "key": key,
            "value": str(value),
        })

    cmdline_tokens: list[str] = []
    if dm_params:
        if major_version != 1:
            raise InspectionError(
                f"{path.name}: unsupported or missing dm parameter major_version"
            )
        if len(dm_params) < 18:
            raise InspectionError(
                f"{path.name}: dm_param list is incomplete ({len(dm_params)} values)"
            )
        try:
            optional_count = int(dm_params[17])
        except ValueError as exc:
            raise InspectionError(
                f"{path.name}: invalid dm optional-parameter count"
            ) from exc
        if optional_count < 0 or len(dm_params) != 18 + optional_count:
            raise InspectionError(
                f"{path.name}: dm_param count does not match optional-parameter count"
            )
        if any(not token or re.search(r"\s|[\"]", token) for token in dm_params):
            raise InspectionError(
                f"{path.name}: dm_param contains whitespace or quoting"
            )
        cmdline_tokens.append('dm="' + " ".join(dm_params) + '"')

    for token in kernel_params:
        if not token or re.search(r"\s", token):
            raise InspectionError(
                f"{path.name}: kernel param must be a non-empty single token"
            )
        cmdline_tokens.append(token)

    partuuids = []
    if dm_params:
        for index in (8, 9):
            match = re.fullmatch(r"PARTUUID=([0-9a-fA-F-]{36})", dm_params[index])
            if not match:
                raise InspectionError(
                    f"{path.name}: dm_param device entry is not a PARTUUID"
                )
            partuuids.append(match.group(1).lower())

    return {
        "file_size": path.stat().st_size,
        "fields": fields,
        "major_version": major_version,
        "dm_params": dm_params,
        "kernel_params": kernel_params,
        "partuuids": partuuids,
        "kernel_cmdline_tokens": cmdline_tokens,
        "kernel_cmdline": " ".join(cmdline_tokens),
        "raw_text": text,
        "note": (
            "dm_param and param values are parsed from the AOSP textproto schema; "
            "verify partition GUIDs before using the generated command line."
        ),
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

    with (root / "ramdisk.img").open("rb") as ramdisk:
        ramdisk_gzip = ramdisk.read(2) == b"\x1f\x8b"

    report: dict[str, Any] = {
        "package": str(root.resolve()),
        "kernel": inspect_kernel(root / "kernel-ranchu"),
        "ramdisk": {
            "file_size": (root / "ramdisk.img").stat().st_size,
            "gzip_compressed": ramdisk_gzip,
        },
        "disks": {},
        "verified_boot": inspect_verified_boot(root / "VerifiedBootParams.textproto"),
    }
    for name in ("system.img", "vendor.img", "userdata.img", "encryptionkey.img"):
        report["disks"][name] = inspect_disk_image(root / name)

    blockers = []
    if not report["kernel"]["arm64_image_magic"]:
        blockers.append("kernel-ranchu is not confirmed as a Linux ARM64 Image")
    if not report["ramdisk"]["gzip_compressed"]:
        blockers.append(
            "ramdisk.img is not gzip-compressed; boot loader format needs review"
        )

    for name in ("system.img", "vendor.img", "userdata.img"):
        image_format = report["disks"][name]["format"]
        if image_format not in ("android-sparse", "raw-ext4", "gpt-raw"):
            blockers.append(f"{name} filesystem/container format is not confirmed")

    system_disk = report["disks"]["system.img"]
    if system_disk["format"] == "gpt-raw":
        system_partitions = system_disk["partitions"]
        system_partition = next(
            (part for part in system_partitions if part["name"].lower() == "system"),
            None,
        )
        report["system_partition"] = system_partition
        if system_partition is None:
            blockers.append("system.img GPT has no partition named 'system'")
        elif not system_partition["ext4"]:
            blockers.append("system.img GPT system partition is not confirmed as ext4")

        expected_guids = set(report["verified_boot"]["partuuids"])
        if expected_guids:
            actual_guids = {
                part["partuuid"].lower() for part in system_partitions
            }
            if not expected_guids.issubset(actual_guids):
                blockers.append(
                    "VerifiedBootParams PARTUUID does not match a partition GUID in system.img"
                )
    elif report["verified_boot"]["partuuids"]:
        blockers.append(
            "VerifiedBootParams references PARTUUID, but system.img has no inspectable GPT"
        )

    if not report["verified_boot"]["kernel_cmdline_tokens"]:
        blockers.append("VerifiedBootParams has no kernel command-line parameters")

    report["boot_preflight_passed"] = not blockers
    report["blockers"] = blockers
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "package",
        type=Path,
        help="Extracted Wear OS 3 API 30 ARM64 package",
    )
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
        print(
            f"Kernel: {report['kernel']['compression']}, "
            f"ARM64 Image magic: {report['kernel']['arm64_image_magic']}"
        )
        print(f"Ramdisk gzip: {report['ramdisk']['gzip_compressed']}")
        for name, image in report["disks"].items():
            print(f"{name}: {image['format']} ({image['file_size']} bytes)")
            if "expanded_size" in image:
                print(f"  expanded: {image['expanded_size']} bytes")
            if "partitions" in image:
                for part in image["partitions"]:
                    print(
                        f"  {part['name']}: PARTUUID={part['partuuid']} "
                        f"ext4={part['ext4']}"
                    )
        print("Verified boot kernel arguments:")
        print("  " + report["verified_boot"]["kernel_cmdline"])
        for blocker in report["blockers"]:
            print(f"BLOCKER: {blocker}")
        print(
            "Boot input preflight: "
            + ("PASS" if report["boot_preflight_passed"] else "NOT PASSED")
        )
    return 0 if report["boot_preflight_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
