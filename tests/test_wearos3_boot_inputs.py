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


def make_gpt_image(path: Path, partition_name: str, part_uuid: uuid.UUID) -> None:
    total_sectors = 4096
    entry_count = 128
    entry_size = 128
    entries = bytearray(entry_count * entry_size)
    entry = bytearray(entry_size)
    linux_fs_guid = uuid.UUID("0fc63daf-8483-4772-8e79-3d69d8477de4")
    entry[0:16] = linux_fs_guid.bytes_le
    entry[16:32] = part_uuid.bytes_le
    first_lba, last_lba = 2048, 3071
    struct.pack_into("<QQQ", entry, 32, first_lba, last_lba, 0)
    encoded_name = partition_name.encode("utf-16le")
    entry[56:56 + len(encoded_name)] = encoded_name
    entries[:entry_size] = entry
    entries_crc = zlib.crc32(entries) & 0xFFFFFFFF

    header = bytearray(MODULE.SECTOR_SIZE)
    struct.pack_into(
        "<8sIIIIQQQQ16sQIII",
        header,
        0,
        MODULE.GPT_SIGNATURE,
        0x00010000,
        92,
        0,
        0,
        1,
        total_sectors - 1,
        34,
        total_sectors - 34,
        uuid.uuid4().bytes_le,
        2,
        entry_count,
        entry_size,
        entries_crc,
    )
    header_crc = zlib.crc32(header[:92]) & 0xFFFFFFFF
    struct.pack_into("<I", header, 16, header_crc)

    image = bytearray(total_sectors * MODULE.SECTOR_SIZE)
    image[MODULE.SECTOR_SIZE:2 * MODULE.SECTOR_SIZE] = header
    image[2 * MODULE.SECTOR_SIZE:2 * MODULE.SECTOR_SIZE + len(entries)] = entries
    ext4_offset = first_lba * MODULE.SECTOR_SIZE + 1080
    image[ext4_offset:ext4_offset + 2] = MODULE.EXT4_MAGIC
    path.write_bytes(image)


def verified_boot_textproto(part_uuid: uuid.UUID) -> str:
    values = [
        "1", "vroot", "none", "ro", "1,0", "8192", "verity", "1",
        f"PARTUUID={part_uuid}", f"PARTUUID={part_uuid}",
        "4096", "4096", "1024", "1024", "sha1",
        "0123456789abcdef0123456789abcdef01234567",
        "89abcdef0123456789abcdef0123456789abcdef",
        "1", "ignore_zero_blocks",
    ]
    lines = ["major_version: 1"]
    lines.extend(f'dm_param: "{value}"' for value in values)
    lines.extend([
        'param: "androidboot.veritymode=enforcing"',
        'param: "androidboot.verifiedbootstate=orange"',
        'param: "root=/dev/dm-0"',
    ])
    return "\n".join(lines) + "\n"


class BootInputInspectionTests(unittest.TestCase):
    def test_android_sparse_raw_and_fill_chunks(self):
        block_size = 4096
        raw_payload = bytes([0x5A]) * block_size
        fill_pattern = bytes((0x11, 0x22, 0x33, 0x44))
        raw_chunk = struct.pack("<HHII", MODULE.CHUNK_RAW, 0, 1, 12 + len(raw_payload))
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

    def test_recognizes_gpt_partition_guid_and_ext4(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "system.img"
            part_uuid = uuid.uuid4()
            make_gpt_image(path, "system", part_uuid)
            result = MODULE.inspect_disk_image(path)
        self.assertEqual(result["format"], "gpt-raw")
        self.assertEqual(result["partitions"][0]["name"], "system")
        self.assertEqual(result["partitions"][0]["partuuid"], str(part_uuid))
        self.assertTrue(result["partitions"][0]["ext4"])

    def test_parses_verified_boot_dm_verity_kernel_arguments(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "VerifiedBootParams.textproto"
            part_uuid = uuid.uuid4()
            path.write_text(verified_boot_textproto(part_uuid), encoding="utf-8")
            result = MODULE.inspect_verified_boot(path)
        self.assertEqual(result["major_version"], 1)
        self.assertEqual(len(result["dm_params"]), 19)
        self.assertEqual(result["partuuids"], [str(part_uuid), str(part_uuid)])
        self.assertIn('dm="1 vroot none ro 1,0 8192 verity 1', result["kernel_cmdline"])
        self.assertIn("androidboot.veritymode=enforcing", result["kernel_cmdline"])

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

    def test_package_preflight_matches_system_gpt_to_verified_boot(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            kernel = bytearray(64)
            kernel[0x38:0x3C] = MODULE.ARM64_IMAGE_MAGIC
            with (root / "kernel-ranchu").open("wb") as stream:
                with gzip.GzipFile(fileobj=stream, mode="wb") as compressed:
                    compressed.write(kernel)
            with gzip.open(root / "ramdisk.img", "wb") as stream:
                stream.write(b"ramdisk-fixture")

            system_guid = uuid.uuid4()
            make_gpt_image(root / "system.img", "system", system_guid)

            for name in ("vendor.img", "userdata.img"):
                image = bytearray(4096)
                image[1080:1082] = MODULE.EXT4_MAGIC
                (root / name).write_bytes(image)

            (root / "encryptionkey.img").write_bytes(b"fixture-key")
            (root / "VerifiedBootParams.textproto").write_text(
                verified_boot_textproto(system_guid),
                encoding="utf-8",
            )
            result = MODULE.inspect_package(root)
        self.assertTrue(result["boot_preflight_passed"], result["blockers"])
        self.assertEqual(result["disks"]["system.img"]["format"], "gpt-raw")
        self.assertEqual(
            result["system_partition"]["partuuid"],
            str(system_guid),
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
