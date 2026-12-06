#!/usr/bin/env python3
"""Inspect Wear OS 3 API 30 boot assets without modifying guest image files."""
from __future__ import annotations

import argparse
import gzip
import hashlib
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
LP_METADATA_GEOMETRY_MAGIC = 0x616C4467
LP_METADATA_HEADER_MAGIC = 0x414C5030
LP_METADATA_GEOMETRY_SIZE = 4096
LP_METADATA_RESERVED_SIZE = 4096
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



def inspect_lp_metadata(path: Path, partition: dict[str, Any]) -> dict[str, Any]:
    """Validate Android liblp geometry, checksums, and logical partition names."""
    partition_start = int(partition["first_lba"]) * SECTOR_SIZE
    partition_size = int(partition["size_bytes"])
    if partition_size < 32 * 1024:
        raise InspectionError("super partition is too small for logical-partition metadata")

    geometry_offset = partition_start + LP_METADATA_RESERVED_SIZE
    with path.open("rb") as stream:
        stream.seek(geometry_offset)
        geometry = read_exact(stream, 52)
        magic, struct_size = struct.unpack_from("<II", geometry, 0)
        if magic != LP_METADATA_GEOMETRY_MAGIC or struct_size != 52:
            raise InspectionError("super partition has no valid liblp geometry header")

        expected_geometry_checksum = geometry[8:40]
        checksum_input = bytearray(geometry)
        checksum_input[8:40] = bytes(32)
        if hashlib.sha256(checksum_input).digest() != expected_geometry_checksum:
            raise InspectionError("super partition liblp geometry checksum mismatch")

        metadata_max_size, metadata_slot_count, logical_block_size = struct.unpack_from(
            "<III", geometry, 40
        )
        if (
            metadata_max_size < 512
            or metadata_max_size % SECTOR_SIZE
            or metadata_max_size > 16 * 1024 * 1024
            or metadata_slot_count < 1
            or metadata_slot_count > 4
            or logical_block_size < SECTOR_SIZE
            or logical_block_size % SECTOR_SIZE
        ):
            raise InspectionError("super partition has invalid liblp geometry dimensions")

        metadata_base = (
            partition_start + LP_METADATA_RESERVED_SIZE + 2 * LP_METADATA_GEOMETRY_SIZE
        )
        metadata_region_size = 2 * metadata_max_size * metadata_slot_count
        if metadata_base + metadata_region_size > partition_start + partition_size:
            raise InspectionError("super partition liblp metadata region exceeds its GPT bounds")

        # Android stores redundant primary and backup metadata copies.
        candidates = [
            metadata_base,
            metadata_base + metadata_max_size * metadata_slot_count,
        ]
        last_error = "no readable liblp metadata copy"
        for metadata_offset in candidates:
            try:
                stream.seek(metadata_offset)
                fixed_header = read_exact(stream, 128)
                header_magic, major_version, minor_version, header_size = struct.unpack_from(
                    "<IHHI", fixed_header, 0
                )
                if header_magic != LP_METADATA_HEADER_MAGIC:
                    raise InspectionError("liblp metadata header magic mismatch")
                if header_size < 128 or header_size > metadata_max_size:
                    raise InspectionError("liblp metadata header size is invalid")

                stream.seek(metadata_offset)
                header = bytearray(read_exact(stream, header_size))
                expected_header_checksum = bytes(header[12:44])
                header[12:44] = bytes(32)
                if hashlib.sha256(header).digest() != expected_header_checksum:
                    raise InspectionError("liblp metadata header checksum mismatch")

                tables_size = struct.unpack_from("<I", fixed_header, 44)[0]
                expected_tables_checksum = fixed_header[48:80]
                if tables_size <= 0 or tables_size > metadata_max_size - header_size:
                    raise InspectionError("liblp metadata table size is invalid")
                stream.seek(metadata_offset + header_size)
                tables = read_exact(stream, tables_size)
                if hashlib.sha256(tables).digest() != expected_tables_checksum:
                    raise InspectionError("liblp metadata tables checksum mismatch")

                partition_table_offset, partition_count, partition_entry_size = struct.unpack_from(
                    "<III", fixed_header, 80
                )
                if (
                    partition_count == 0
                    or partition_count > 4096
                    or partition_entry_size < 52
                    or partition_entry_size > 1024
                    or partition_table_offset > tables_size
                    or partition_count * partition_entry_size > tables_size - partition_table_offset
                ):
                    raise InspectionError("liblp logical partition table bounds are invalid")

                names = []
                for index in range(partition_count):
                    offset = partition_table_offset + index * partition_entry_size
                    raw_name = tables[offset:offset + 36].split(b"\x00", 1)[0]
                    try:
                        name = raw_name.decode("ascii")
                    except UnicodeDecodeError as exc:
                        raise InspectionError("liblp partition name is not ASCII") from exc
                    if not name or any(not (ch.isalnum() or ch == "_") for ch in name):
                        raise InspectionError("liblp partition name contains invalid characters")
                    names.append(name)

                return {
                    "format": "android-dynamic-partitions",
                    "geometry_magic": f"0x{magic:08x}",
                    "metadata_major_version": major_version,
                    "metadata_minor_version": minor_version,
                    "metadata_max_size": metadata_max_size,
                    "metadata_slot_count": metadata_slot_count,
                    "logical_block_size": logical_block_size,
                    "metadata_copy": "primary" if metadata_offset == candidates[0] else "backup",
                    "logical_partition_count": partition_count,
                    "logical_partitions": names,
                    "contains_system": "system" in names,
                }
            except (InspectionError, OSError) as exc:
                last_error = str(exc)

    raise InspectionError(f"super partition logical metadata is invalid: {last_error}")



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
    scheme = "none"
    if dm_params:
        if major_version != 1:
            raise InspectionError(
                f"{path.name}: dm_param is only supported with major_version 1"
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
        scheme = "dm-verity-v1"

    for token in kernel_params:
        if not token or re.search(r"\s", token):
            raise InspectionError(
                f"{path.name}: kernel param must be a non-empty single token"
            )
        cmdline_tokens.append(token)

    if major_version not in (1, 2):
        raise InspectionError(f"{path.name}: unsupported Verified Boot schema major_version")
    if major_version == 1 and not dm_params:
        raise InspectionError(f"{path.name}: dm-verity v1 requires dm_param entries")

    if major_version == 2:
        if dm_params:
            raise InspectionError(f"{path.name}: AVB major_version 2 must not contain dm_param")
        params = dict(token.split("=", 1) for token in kernel_params if "=" in token)
        vbmeta_size = params.get("androidboot.vbmeta.size", "")
        vbmeta_algorithm = params.get("androidboot.vbmeta.hash_alg", "").lower()
        vbmeta_digest = params.get("androidboot.vbmeta.digest", "")
        valid_digest = (
            re.fullmatch(r"[0-9a-fA-F]{64}", vbmeta_digest)
            if vbmeta_algorithm == "sha256"
            else re.fullmatch(r"[0-9a-fA-F]{128}", vbmeta_digest)
            if vbmeta_algorithm == "sha512"
            else None
        )
        if not vbmeta_size.isdigit() or int(vbmeta_size) <= 0 or not valid_digest:
            raise InspectionError(
                f"{path.name}: AVB v2 vbmeta kernel parameters are incomplete or invalid"
            )
        scheme = "avb-v2"
    elif dm_params and major_version != 1:
        raise InspectionError(f"{path.name}: unsupported Verified Boot schema major_version")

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
        "scheme": scheme,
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
        # The API 30 Wear image ships a small, initially unformatted raw
        # userdata block device. Android initializes it during first-stage init.
        accepted = ("android-sparse", "raw-ext4", "gpt-raw")
        if name == "userdata.img":
            accepted = accepted + ("opaque-raw",)
        if image_format not in accepted:
            blockers.append(f"{name} block-image format is not supported")

    system_disk = report["disks"]["system.img"]
    verified_boot = report["verified_boot"]
    if system_disk["format"] == "gpt-raw":
        system_partitions = system_disk["partitions"]
        expected_guids = set(verified_boot["partuuids"])
        if verified_boot["scheme"] == "avb-v2":
            super_partition = next(
                (part for part in system_partitions if part["name"].lower() == "super"),
                None,
            )
            vbmeta_partition = next(
                (part for part in system_partitions if part["name"].lower() == "vbmeta"),
                None,
            )
            if super_partition is None:
                blockers.append("AVB v2 system.img GPT has no physical 'super' partition")
            else:
                try:
                    dynamic_metadata = inspect_lp_metadata(root / "system.img", super_partition)
                    report["dynamic_partitions"] = dynamic_metadata
                    report["super_partition"] = super_partition
                    if not dynamic_metadata["contains_system"]:
                        blockers.append("super metadata has no logical 'system' partition")
                except InspectionError as exc:
                    blockers.append(str(exc))
            if vbmeta_partition is None:
                blockers.append("AVB v2 system.img GPT has no physical 'vbmeta' partition")
        else:
            system_partition = next(
                (part for part in system_partitions if part["name"].lower() == "system"),
                None,
            )
            report["system_partition"] = system_partition
            if system_partition is None:
                blockers.append("dm-verity system.img GPT has no physical partition named 'system'")
            elif not system_partition["ext4"]:
                blockers.append("dm-verity system GPT partition is not confirmed as ext4")

        if expected_guids:
            actual_guids = {
                part["partuuid"].lower() for part in system_partitions
            }
            if not expected_guids.issubset(actual_guids):
                blockers.append(
                    "VerifiedBootParams PARTUUID does not match a partition GUID in system.img"
                )
    elif verified_boot["partuuids"]:
        blockers.append(
            "VerifiedBootParams references PARTUUID, but system.img has no inspectable GPT"
        )

    encryption_key_format = report["disks"]["encryptionkey.img"]["format"]
    if encryption_key_format not in ("raw-ext4", "gpt-raw"):
        blockers.append(
            f"encryptionkey.img block-image format is not supported: {encryption_key_format}"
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
