#!/usr/bin/env python3
"""Synthetic tests for the Wear OS 3 boot-input inspector."""
from __future__ import annotations

import gzip
import hashlib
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



def make_verified_boot_avb_v2() -> str:
    return "\n".join([
        "major_version: 2",
        'param: "androidboot.vbmeta.size=6784"',
        'param: "androidboot.vbmeta.hash_alg=sha256"',
        'param: "androidboot.vbmeta.digest=' + "5f" * 32 + '"',
    ]) + "\n"


def make_gpt_dynamic_system_image(path: Path) -> None:
    """Create a small GPT image with vbmeta + super and valid liblp metadata."""
    total_sectors = 32 * 1024
    entry_count = 128
    entry_size = 128
    entries = bytearray(entry_count * entry_size)

    def set_gpt_entry(index: int, name: str, unique_guid: str, first_lba: int, last_lba: int) -> None:
        entry = memoryview(entries)[index * entry_size:(index + 1) * entry_size]
        entry[0:16] = uuid.UUID(
            "0fc63daf-8483-4772-8e79-3d69d8477de4"
        ).bytes_le
        entry[16:32] = uuid.UUID(unique_guid).bytes_le
        struct.pack_into("<QQQ", entry, 32, first_lba, last_lba, 0)
        entry[56:128] = name.encode("utf-16le").ljust(72, b"\x00")

    set_gpt_entry(0, "vbmeta", "11111111-2222-3333-4444-555555555555", 2048, 4095)
    set_gpt_entry(1, "super", "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", 4096, total_sectors - 34)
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
    struct.pack_into("<QIII", header, 72, 2, entry_count, entry_size, entries_crc)
    struct.pack_into("<I", header, 16, zlib.crc32(header[:92]) & 0xFFFFFFFF)

    image = bytearray(total_sectors * MODULE.SECTOR_SIZE)
    image[MODULE.SECTOR_SIZE:2 * MODULE.SECTOR_SIZE] = header
    entries_start = 2 * MODULE.SECTOR_SIZE
    image[entries_start:entries_start + len(entries)] = entries

    super_start = 4096 * MODULE.SECTOR_SIZE
    metadata_max_size = 65536
    metadata_slot_count = 2
    logical_block_size = 4096

    geometry = bytearray(52)
    struct.pack_into(
        "<II", geometry, 0, MODULE.LP_METADATA_GEOMETRY_MAGIC, 52
    )
    struct.pack_into(
        "<III", geometry, 40,
        metadata_max_size, metadata_slot_count, logical_block_size
    )
    geometry[8:40] = hashlib.sha256(geometry).digest()
    image[
        super_start + MODULE.LP_METADATA_RESERVED_SIZE:
        super_start + MODULE.LP_METADATA_RESERVED_SIZE + len(geometry)
    ] = geometry

    logical_names = ("system", "product")
    partition_entries = bytearray()
    for name in logical_names:
        partition_entries.extend(
            struct.pack("<36sIIII", name.encode("ascii"), 1, 0, 1, 0)
        )

    header_size = 128
    lp_header = bytearray(header_size)
    struct.pack_into(
        "<IHHI", lp_header, 0,
        MODULE.LP_METADATA_HEADER_MAGIC, 10, 0, header_size
    )
    struct.pack_into("<I", lp_header, 44, len(partition_entries))
    lp_header[48:80] = hashlib.sha256(partition_entries).digest()
    struct.pack_into("<III", lp_header, 80, 0, len(logical_names), 52)
    lp_header[12:44] = hashlib.sha256(lp_header).digest()

    metadata_offset = (
        super_start + MODULE.LP_METADATA_RESERVED_SIZE
        + 2 * MODULE.LP_METADATA_GEOMETRY_SIZE
    )
    image[metadata_offset:metadata_offset + header_size] = lp_header
    table_offset = metadata_offset + header_size
    image[table_offset:table_offset + len(partition_entries)] = partition_entries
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


    def test_parses_avb_v2_verified_boot_parameters(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "VerifiedBootParams.textproto"
            path.write_text(make_verified_boot_avb_v2(), encoding="utf-8")
            result = MODULE.inspect_verified_boot(path)
        self.assertEqual(result["major_version"], 2)
        self.assertEqual(result["scheme"], "avb-v2")
        self.assertEqual(result["partuuids"], [])
        self.assertIn("androidboot.vbmeta.size=6784", result["kernel_cmdline"])
        self.assertNotIn('dm="', result["kernel_cmdline"])

    def test_inspects_dynamic_super_geometry_and_logical_partition_table(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "system.img"
            make_gpt_dynamic_system_image(path)
            disk = MODULE.inspect_disk_image(path)
            super_partition = next(
                item for item in disk["partitions"] if item["name"] == "super"
            )
            result = MODULE.inspect_lp_metadata(path, super_partition)
        self.assertEqual(result["format"], "android-dynamic-partitions")
        self.assertEqual(result["metadata_major_version"], 10)
        self.assertEqual(result["logical_partitions"], ["system", "product"])
        self.assertTrue(result["contains_system"])

    def test_rejects_dynamic_super_metadata_checksum_mismatch(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "system.img"
            make_gpt_dynamic_system_image(path)
            with path.open("r+b") as stream:
                stream.seek(4096 * MODULE.SECTOR_SIZE + MODULE.LP_METADATA_RESERVED_SIZE + 40)
                stream.write(b"\\x00")
            disk = MODULE.inspect_disk_image(path)
            super_partition = next(
                item for item in disk["partitions"] if item["name"] == "super"
            )
            with self.assertRaisesRegex(MODULE.InspectionError, "geometry checksum mismatch"):
                MODULE.inspect_lp_metadata(path, super_partition)

    def test_avb_v2_package_preflight_accepts_dynamic_super_and_opaque_userdata(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            kernel = bytearray(64)
            kernel[0x38:0x3C] = MODULE.ARM64_IMAGE_MAGIC
            with (root / "kernel-ranchu").open("wb") as stream:
                with gzip.GzipFile(fileobj=stream, mode="wb") as compressed:
                    compressed.write(kernel)
            with gzip.open(root / "ramdisk.img", "wb") as stream:
                stream.write(b"wearos3-ramdisk-fixture")
            make_gpt_dynamic_system_image(root / "system.img")
            vendor = bytearray(4096)
            vendor[1080:1082] = MODULE.EXT4_MAGIC
            (root / "vendor.img").write_bytes(vendor)
            (root / "userdata.img").write_bytes(bytes(1024 * 1024))
            encryption_key = bytearray(4096)
            encryption_key[1080:1082] = MODULE.EXT4_MAGIC
            (root / "encryptionkey.img").write_bytes(encryption_key)
            (root / "VerifiedBootParams.textproto").write_text(
                make_verified_boot_avb_v2(), encoding="utf-8"
            )
            result = MODULE.inspect_package(root)
        self.assertTrue(result["boot_preflight_passed"], result["blockers"])
        self.assertEqual(result["verified_boot"]["scheme"], "avb-v2")
        self.assertEqual(result["dynamic_partitions"]["logical_partitions"], ["system", "product"])
        self.assertEqual(result["disks"]["userdata.img"]["format"], "opaque-raw")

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
            encryption_key = bytearray(4096)
            encryption_key[1080:1082] = MODULE.EXT4_MAGIC
            (root / "encryptionkey.img").write_bytes(encryption_key)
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
            encryption_key = bytearray(4096)
            encryption_key[1080:1082] = MODULE.EXT4_MAGIC
            (root / "encryptionkey.img").write_bytes(encryption_key)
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
