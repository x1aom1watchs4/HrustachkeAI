#!/usr/bin/env python3
"""Synthetic tests for the Wear OS 3 Ranchu boot-attempt command builder."""
from __future__ import annotations

import gzip
import importlib.util
import tempfile
import unittest
import sys
from pathlib import Path

from test_wearos3_boot_inputs import (
    make_gpt_dynamic_system_image,
    make_gpt_system_image,
    make_verified_boot,
    make_verified_boot_avb_v2,
)

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "boot-wearos3-ranchu.py"
SPEC = importlib.util.spec_from_file_location("boot_wearos3_ranchu", SCRIPT)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def create_package(root: Path, *, vendor_sparse: bool = False) -> None:
    root.mkdir(parents=True, exist_ok=True)
    kernel = bytearray(64)
    kernel[0x38:0x3C] = MODULE.INSPECTOR.ARM64_IMAGE_MAGIC
    with (root / "kernel-ranchu").open("wb") as stream:
        with gzip.GzipFile(fileobj=stream, mode="wb") as compressed:
            compressed.write(kernel)
    with gzip.open(root / "ramdisk.img", "wb") as stream:
        stream.write(b"wearos3-ramdisk-fixture")

    system_guid = "aabbccdd-eeff-0011-2233-445566778899"
    make_gpt_system_image(root / "system.img", system_guid)

    if vendor_sparse:
        import struct
        block_size = 4096
        payload = bytearray(block_size)
        payload[1080:1082] = MODULE.INSPECTOR.EXT4_MAGIC
        header = struct.pack(
            "<IHHHHIIII",
            MODULE.INSPECTOR.SPARSE_MAGIC, 1, 0, 28, 12,
            block_size, 1, 1, 0,
        )
        chunk = struct.pack(
            "<HHII",
            MODULE.INSPECTOR.CHUNK_RAW, 0, 1, 12 + len(payload),
        )
        (root / "vendor.img").write_bytes(header + chunk + payload)
    else:
        ext4 = bytearray(4096)
        ext4[1080:1082] = MODULE.INSPECTOR.EXT4_MAGIC
        (root / "vendor.img").write_bytes(ext4)

    userdata = bytearray(4096)
    userdata[1080:1082] = MODULE.INSPECTOR.EXT4_MAGIC
    (root / "userdata.img").write_bytes(userdata)
    encryption_key = bytearray(4096)
    encryption_key[1080:1082] = MODULE.INSPECTOR.EXT4_MAGIC
    (root / "encryptionkey.img").write_bytes(encryption_key)
    cache = bytearray(4096)
    cache[1080:1082] = MODULE.INSPECTOR.EXT4_MAGIC
    (root / "cache.img").write_bytes(cache)
    (root / "VerifiedBootParams.textproto").write_text(
        make_verified_boot(system_guid), encoding="utf-8"
    )


class RanchuBootCommandTests(unittest.TestCase):
    def test_prepare_cache_image_creates_a_private_ext4_disk(self):
        with tempfile.TemporaryDirectory() as temp:
            output_dir = Path(temp) / "boot-output"
            cache = MODULE.prepare_cache_image(output_dir)
            inspected = MODULE.INSPECTOR.inspect_disk_image(cache)
            self.assertEqual(inspected["format"], "raw-ext4")
            self.assertEqual(cache.name, "cache.img")
            self.assertEqual(cache.stat().st_size, 64 * 1024 * 1024)

    def test_prepare_cache_image_rejects_non_ext4_override(self):
        with tempfile.TemporaryDirectory() as temp:
            output_dir = Path(temp)
            invalid = output_dir / "not-ext4.img"
            invalid.write_bytes(bytes(4096))
            with self.assertRaisesRegex(MODULE.BootError, "raw ext4"):
                MODULE.prepare_cache_image(output_dir, invalid)

    def test_prepare_cache_image_reuses_valid_existing_ext4(self):
        with tempfile.TemporaryDirectory() as temp:
            output_dir = Path(temp)
            cache = output_dir / "cache.img"
            cache.write_bytes(bytes(4096))
            # Make this a minimally recognizable ext4 superblock.
            with cache.open("r+b") as stream:
                stream.seek(1080)
                stream.write(MODULE.INSPECTOR.EXT4_MAGIC)
            selected = MODULE.prepare_cache_image(output_dir)
        self.assertEqual(selected, cache.resolve())
    def test_builds_snapshot_safe_ranchu_command_with_verity(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "package"
            create_package(root)
            serial_log = Path(temp) / "serial.log"
            command, metadata = MODULE.build_qemu_command(
                Path("/opt/qemu-system-aarch64"),
                root,
                serial_log,
                memory="1536M",
                system_as_root=True,
                cache_image=root / "cache.img",
            )

        self.assertIn("-machine", command)
        self.assertEqual(command[command.index("-machine") + 1], "ranchu")
        self.assertIn("-snapshot", command)
        self.assertIn("-kernel", command)
        self.assertEqual(command[command.index("-kernel") + 1], str(root / "kernel-ranchu"))
        self.assertIn("-initrd", command)
        self.assertIn("-append", command)
        cmdline = command[command.index("-append") + 1]
        self.assertIn("androidboot.hardware=ranchu", cmdline)
        self.assertIn("console=ttyAMA0,115200n8", cmdline)
        self.assertIn("skip_initramfs", cmdline)
        self.assertIn('dm="1 vroot none ro', cmdline)
        self.assertIn("root=/dev/dm-0", cmdline)
        self.assertTrue(metadata["original_images_protected"])
        self.assertEqual(metadata["system_format"], "gpt-raw")

        drive_args = [item for item in command if item.startswith("index=")]
        self.assertEqual(len(drive_args), 5)
        self.assertTrue(any("id=system" in item and "readonly=on" in item for item in drive_args))
        self.assertTrue(any("id=cache" in item and "readonly=off" in item for item in drive_args))
        self.assertTrue(any("id=vendor" in item and "readonly=on" in item for item in drive_args))
        self.assertTrue(any("id=userdata" in item and "readonly=off" in item for item in drive_args))
        self.assertTrue(any("id=encryptionkey" in item and "readonly=on" in item for item in drive_args))
        device_order = [
            item.split("drive=", 1)[1].split(",", 1)[0]
            for item in command
            if item.startswith("virtio-blk-device,drive=")
        ]
        self.assertEqual(
            device_order,
            ["vendor", "encryptionkey", "userdata", "cache", "system"],
        )
        self.assertEqual(
            metadata["drive_order"],
            ["vendor", "encryptionkey", "userdata", "cache", "system"],
        )
        self.assertEqual(
            metadata["guest_block_order"],
            ["system", "cache", "userdata", "encryptionkey", "vendor"],
        )
        self.assertEqual(metadata["metadata_partition_device"], "vdd")
        self.assertEqual(metadata["metadata_partition_parent"], "a003c00.virtio_mmio")
        self.assertEqual(metadata["system_boot_device"], "a003600.virtio_mmio")
        self.assertEqual(metadata["androidboot_boot_devices"], "a003600.virtio_mmio")
        drive_indexes = [
            item.split("index=", 1)[1].split(",", 1)[0]
            for item in drive_args
        ]
        self.assertEqual(drive_indexes, ["0", "1", "2", "3", "4"])

    def test_initramfs_mode_does_not_force_system_root_arguments(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "package"
            create_package(root)
            command, _ = MODULE.build_qemu_command(
                Path("/opt/qemu-system-aarch64"),
                root,
                Path(temp) / "serial.log",
                system_as_root=False,
                cache_image=root / "cache.img",
            )
        cmdline = command[command.index("-append") + 1]
        self.assertNotIn("skip_initramfs", cmdline)
        self.assertNotIn("root=/dev/ram0", cmdline)
        self.assertIn("root=/dev/dm-0", cmdline)

    def test_refuses_sparse_block_backend_until_expanded(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "package"
            create_package(root, vendor_sparse=True)
            with self.assertRaisesRegex(MODULE.BootError, "must be expanded to raw"):
                MODULE.build_qemu_command(
                    Path("/opt/qemu-system-aarch64"),
                    root,
                    Path(temp) / "serial.log",
                    cache_image=root / "cache.img",
                )


    def test_builds_avb_v2_dynamic_partition_boot_with_initramfs(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "package"
            create_package(root)
            make_gpt_dynamic_system_image(root / "system.img")
            (root / "userdata.img").write_bytes(bytes(1024 * 1024))
            (root / "VerifiedBootParams.textproto").write_text(
                make_verified_boot_avb_v2(), encoding="utf-8"
            )
            command, metadata = MODULE.build_qemu_command(
                Path("/opt/qemu-system-aarch64"),
                root,
                Path(temp) / "serial.log",
                memory="1536M",
                system_as_root=False,
                cache_image=root / "cache.img",
            )

        cmdline = command[command.index("-append") + 1]
        self.assertIn("androidboot.vbmeta.size=6784", cmdline)
        self.assertIn("androidboot.vbmeta.hash_alg=sha256", cmdline)
        self.assertIn(
            "androidboot.boot_devices=a003600.virtio_mmio",
            cmdline,
        )
        self.assertNotIn('dm="', cmdline)
        self.assertNotIn("skip_initramfs", cmdline)
        self.assertEqual(metadata["verified_boot_scheme"], "avb-v2")
        self.assertIn("system", metadata["dynamic_partitions"]["logical_partitions"])
        self.assertTrue(any("id=system" in item and "readonly=on" in item
                            for item in command if item.startswith("if=none,id=")))

    def test_summarizes_guest_virtio_block_devices_in_linux_order(self):
        with tempfile.TemporaryDirectory() as temp:
            serial_log = Path(temp) / "ranchu-serial.log"
            serial_log.write_text(
                "\\n".join([
                    "virtio_blk virtio0: [vda] 1024 512-byte logical blocks",
                    "virtio_blk virtio1: [vdb] 1024 512-byte logical blocks",
                    "virtio_blk virtio2: [vdc] 1024 512-byte logical blocks",
                    "virtio_blk virtio3: [vdd] 1024 512-byte logical blocks",
                    "virtio_blk virtio4: [vde] 1024 512-byte logical blocks",
                ]),
                encoding="utf-8",
            )
            result = MODULE.summarize_serial_log(serial_log)

        self.assertEqual(
            result["virtio_block_devices"],
            [
                {"virtio_index": 0, "guest_device": "vda"},
                {"virtio_index": 1, "guest_device": "vdb"},
                {"virtio_index": 2, "guest_device": "vdc"},
                {"virtio_index": 3, "guest_device": "vdd"},
                {"virtio_index": 4, "guest_device": "vde"},
            ],
        )

    def test_keeps_qemu_host_output_separate_from_guest_uart(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            serial_log = root / "ranchu-serial.log"
            report_path = root / "boot-report.json"
            command = [
                sys.executable,
                "-c",
                (
                    "import pathlib, sys; "
                    "pathlib.Path(sys.argv[1]).write_text("
                    "'Linux version 6.1.0-test\\\\nKernel command line: test', "
                    "encoding='utf-8'); "
                    "print('QEMU host diagnostic', flush=True)"
                ),
                str(serial_log),
            ]
            result = MODULE.run_boot(
                command,
                serial_log,
                timeout_seconds=5,
                report_path=report_path,
                metadata={},
            )

            host_log = root / "qemu-host.log"
            self.assertTrue(result["linux_banner_seen"])
            self.assertIn("Kernel command line:", serial_log.read_text(encoding="utf-8"))
            self.assertIn("QEMU host diagnostic", host_log.read_text(encoding="utf-8"))
            self.assertEqual(result["qemu_host_log"], str(host_log))
            self.assertTrue(report_path.is_file())


if __name__ == "__main__":
    unittest.main(verbosity=2)
