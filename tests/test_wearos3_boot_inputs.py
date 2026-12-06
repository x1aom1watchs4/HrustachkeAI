#!/usr/bin/env python3
"""Synthetic tests for the Wear OS 3 boot-input inspector."""
from __future__ import annotations

import gzip
import importlib.util
import struct
import tempfile
import unittest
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

    def test_package_preflight_reports_formats_and_verified_boot(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            kernel = bytearray(64)
            kernel[0x38:0x3C] = MODULE.ARM64_IMAGE_MAGIC
            with (root / "kernel-ranchu").open("wb") as stream:
                with gzip.GzipFile(fileobj=stream, mode="wb") as compressed:
                    compressed.write(kernel)
            with gzip.open(root / "ramdisk.img", "wb") as stream:
                stream.write(b"ramdisk-fixture")
            for name in ("system.img", "vendor.img", "userdata.img"):
                image = bytearray(4096)
                image[1080:1082] = MODULE.EXT4_MAGIC
                (root / name).write_bytes(image)
            (root / "encryptionkey.img").write_bytes(b"fixture-key")
            (root / "VerifiedBootParams.textproto").write_text(
                'kernel_parameters: "console=ttyAMA0"\n',
                encoding="utf-8",
            )
            result = MODULE.inspect_package(root)
        self.assertTrue(result["boot_preflight_passed"])
        self.assertEqual(result["disks"]["system.img"]["format"], "raw-ext4")
        self.assertEqual(
            result["verified_boot"]["fields"][0]["key"],
            "kernel_parameters",
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
