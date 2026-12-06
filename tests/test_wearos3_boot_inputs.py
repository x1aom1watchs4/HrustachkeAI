#!/usr/bin/env python3
"""Synthetic tests for the Wear OS 3 boot-input inspector."""
from __future__ import annotations

import gzip
import importlib.util
import struct
import tempfile
import unittest
import uuid
import zlib
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "inspect-wearos3-boot-inputs.py"
SPEC = importlib.util.spec_from_file_location("inspect_wearos3_boot_inputs", SCRIPT)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def sparse_header(block_size: int, total_blocks: int, total_chunks: int) -> bytes:
    return struct.pack(
        "<IHHHHIIII",
        MODULE.SPARSE_MAGIC, 1, 0, 28, 12,
        block_size, total_blocks, total_chunks, 0,
    )


def make_verified_boot(guid: str) -> str:
    values = [
        "1", "vroot", "none", "ro", "1,0", "102400",
        "verity", "1", f"PARTUUID={guid}", f"PARTUUID={guid}",
        "4096", "4096", "500", "500", "sha1",
        "a" * 40, "b" * 40, "1", "ignore_zero_blocks",
    ]
    lines = ["major_version: 1"]
    lines.extend(f'dm_param: "{value}"' for value in values)
    lines.extend([
        'param: "androidboot.veritymode=enforcing"',
        'param: "androidboot.verifiedbootstate=orange"',
        'param: "root=/dev/dm-0"',
    ])
    return "\n".join(lines) + "\n"


def make_gpt_system_image(path: Path, partition_guid: str) -> None:
    """Create a small CRC-correct GPT image containing one ext4 system partition."""
    total_sectors = 64 * 1024 * 1024 // MODULE.SECTOR_SIZE
    entry_count = 128
    entry_size = 128
    entries = bytearray(entry_count * entry_size)
    entry = memoryview(entries)[:entry_size]
    entry[0:16] = uuid.UUID(
        "0fc63daf-8483-4772-8e79-3d69d8477de4"
    ).bytes_le
    entry[16:32] = uuid.UUID(partition_guid).bytes_le
    first_lba = 2048
    last_lba = total_sectors - 34
    struct.pack_into("<QQQ", entry, 32, first_lba, last_lba, 0)
    entry[56:128] = "system".encode("utf-16le").ljust(72, b"\x00")
    entries_crc = zlib.crc32(entries) & 0xFFFFFFFF

    header = bytearray(MODULE.SECTOR_SIZE)
    header[:8] = MODULE.GPT_SIGNATURE
    struct.pack_into(
        "<IIIIQQQQ",
        header,
        8,
        0x00010000,
        92,
        0,
        0,
        1,
        total_sectors - 1,
        34,
        total_sectors - 34,
    )
    header[56:72] = uuid.uuid4().bytes_le
    struct.pack_into(
        "<QIII",
        header,
        72,
        2,
        entry_count,
        entry_size,
        entries_crc,
    )
    header_crc = zlib.crc32(header[:92]) & 0xFFFFFFFF
    struct.pack_into("<I", header, 16, header_crc)

    image = bytearray(total_sectors * MODULE.SECTOR_SIZE)
    image[MODULE.SECTOR_SIZE:2 * MODULE.SECTOR_SIZE] = header
    entries_start = 2 * MODULE.SECTOR_SIZE
    image[entries_start:entries_start + len(entries)] = entries
    ext4_offset = first_lba * MODULE.SECTOR_SIZE + 1080
    image[ext4_offset:ext4_offset + 2] = MODULE.EXT4_MAGIC
    path.write_bytes(image)


class BootInputInspectionTests(unittest.TestCase):
    def test_android_sparse_raw_and_fill_chunks(self):
        block_size = 4096
        raw_payload = bytes([0x5A]) * block_size
        fill_pattern = bytes((0x11, 0x22, 0x33, 0x44))
        raw_chunk = struct.pack(
            "<HHII", MODULE.CHUNK_RAW, 0, 1, 12 + len(raw_payload)
        )
        fill_chunk = struct.pack("<HHII", MODULE.CHUNK_FILL, 0, 1, 16)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "system.img"
            path.write_bytes(
                sparse_header(block_size, 2, 2)
                + raw_chunk + raw_payload
                + fill_chunk + fill_pattern
            )
            result = MODULE.inspect_sparse_image(path)
        self.assertEqual(result["format"], "android-sparse")
        self.assertEqual(result["expanded_size"], 2 * block_size)
        self.assertEqual(result["total_chunks"], 2)

    def test_rejects_sparse_chunk_block_mismatch(self):
        block_size = 4096
        bad_chunk = struct.pack("<HHII", MODULE.CHUNK_RAW, 0, 2, 12 + block_size)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "bad.img"
            path.write_bytes(
                sparse_header(block_size, 2, 1)
                + bad_chunk + bytes(block_size)
            )
            with self.assertRaises(MODULE.InspectionError):
                MODULE.inspect_sparse_image(path)

    def test_recognizes_raw_ext4(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "vendor.img"
            data = bytearray(4096)
            data[1080:1082] = MODULE.EXT4_MAGIC
            path.write_bytes(data)
            result = MODULE.inspect_disk_image(path)
        self.assertEqual(result["format"], "raw-ext4")

    def test_recognizes_gpt_and_partition_uuid(self):
        guid = "aabbccdd-eeff-0011-2233-445566778899"
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "system.img"
            make_gpt_system_image(path, guid)
            result = MODULE.inspect_disk_image(path)
        self.assertEqual(result["format"], "gpt-raw")
        self.assertEqual(result["partition_count"], 1)
        self.assertEqual(result["partitions"][0]["name"], "system")
        self.assertEqual(result["partitions"][0]["partuuid"], guid)
        self.assertTrue(result["partitions"][0]["ext4"])

    def test_rejects_gpt_header_crc_mismatch(self):
        guid = "aabbccdd-eeff-0011-2233-445566778899"
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "system.img"
            make_gpt_system_image(path, guid)
            with path.open("r+b") as stream:
                stream.seek(MODULE.SECTOR_SIZE + 56)
                stream.write(b"\xff")
            with self.assertRaisesRegex(MODULE.InspectionError, "header CRC mismatch"):
                MODULE.inspect_gpt(path)

    def test_recognizes_gzip_arm64_kernel_header(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "kernel-ranchu"
            image = bytearray(64)
            image[0x38:0x3C] = MODULE.ARM64_IMAGE_MAGIC
            with path.open("wb") as stream:
                with gzip.GzipFile(fileobj=stream, mode="wb") as compressed:
                    compressed.write(image)
            result = MODULE.inspect_kernel(path)
        self.assertEqual(result["compression"], "gzip")
        self.assertTrue(result["arm64_image_magic"])

    def test_parses_verified_boot_dm_verity_schema(self):
        guid = "aabbccdd-eeff-0011-2233-445566778899"
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "VerifiedBootParams.textproto"
            path.write_text(make_verified_boot(guid), encoding="utf-8")
            result = MODULE.inspect_verified_boot(path)
        self.assertEqual(result["major_version"], 1)
        self.assertEqual(result["partuuids"], [guid, guid])
        self.assertIn('dm="1 vroot none ro 1,0', result["kernel_cmdline"])
        self.assertIn("root=/dev/dm-0", result["kernel_cmdline"])

    def test_package_preflight_checks_gpt_and_verified_boot_guids(self):
        guid = "aabbccdd-eeff-0011-2233-445566778899"
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            kernel = bytearray(64)
            kernel[0x38:0x3C] = MODULE.ARM64_IMAGE_MAGIC
            with (root / "kernel-ranchu").open("wb") as stream:
                with gzip.GzipFile(fileobj=stream, mode="wb") as compressed:
                    compressed.write(kernel)
            with gzip.open(root / "ramdisk.img", "wb") as stream:
                stream.write(b"ramdisk-fixture")
            make_gpt_system_image(root / "system.img", guid)
            for name in ("vendor.img", "userdata.img"):
                image = bytearray(4096)
                image[1080:1082] = MODULE.EXT4_MAGIC
                (root / name).write_bytes(image)
            (root / "encryptionkey.img").write_bytes(b"fixture-key")
            (root / "VerifiedBootParams.textproto").write_text(
                make_verified_boot(guid), encoding="utf-8"
            )
            result = MODULE.inspect_package(root)
        self.assertTrue(result["boot_preflight_passed"], result["blockers"])
        self.assertEqual(result["disks"]["system.img"]["format"], "gpt-raw")
        self.assertEqual(result["system_partition"]["partuuid"], guid)
        self.assertIn("androidboot.veritymode=enforcing",
                      result["verified_boot"]["kernel_cmdline"])

    def test_package_preflight_rejects_mismatched_partition_guid(self):
        actual_guid = "aabbccdd-eeff-0011-2233-445566778899"
        wrong_guid = "11223344-5566-7788-99aa-bbccddeeff00"
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            kernel = bytearray(64)
            kernel[0x38:0x3C] = MODULE.ARM64_IMAGE_MAGIC
            with (root / "kernel-ranchu").open("wb") as stream:
                with gzip.GzipFile(fileobj=stream, mode="wb") as compressed:
                    compressed.write(kernel)
            with gzip.open(root / "ramdisk.img", "wb") as stream:
                stream.write(b"ramdisk-fixture")
            make_gpt_system_image(root / "system.img", actual_guid)
            for name in ("vendor.img", "userdata.img"):
                image = bytearray(4096)
                image[1080:1082] = MODULE.EXT4_MAGIC
                (root / name).write_bytes(image)
            (root / "encryptionkey.img").write_bytes(b"fixture-key")
            (root / "VerifiedBootParams.textproto").write_text(
                make_verified_boot(wrong_guid), encoding="utf-8"
            )
            result = MODULE.inspect_package(root)
        self.assertFalse(result["boot_preflight_passed"])
        self.assertTrue(
            any("PARTUUID" in item for item in result["blockers"]),
            result["blockers"],
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
