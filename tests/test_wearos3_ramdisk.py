#!/usr/bin/env python3
"""Tests for first-stage ramdisk and vbmeta diagnostic extraction."""
from __future__ import annotations

import gzip
import importlib.util
import tempfile
import unittest
from pathlib import Path

from test_wearos3_boot_inputs import make_gpt_dynamic_system_image

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "inspect-wearos3-ramdisk.py"
SPEC = importlib.util.spec_from_file_location("inspect_wearos3_ramdisk", SCRIPT)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def newc_entry(name: str, payload: bytes, *, mode: int = 0o100644, inode: int = 1) -> bytes:
    encoded_name = name.encode("utf-8") + b"\x00"
    fields = [
        inode, mode, 0, 0, 1, 0, len(payload),
        0, 0, 0, 0, len(encoded_name), 0,
    ]
    header = b"070701" + b"".join(f"{value:08x}".encode("ascii") for value in fields)
    result = header + encoded_name
    result += bytes((-len(result)) % 4)
    result += payload
    result += bytes((-len(result)) % 4)
    return result


def make_ramdisk(path: Path) -> None:
    entries = [
        ("init", b"first-stage init fixture"),
        (
            "first_stage_ramdisk/fstab.ranchu",
            (
                "/dev/block/platform/virtio_mmio/by-name/vbmeta /vbmeta emmc defaults wait,first_stage_mount\n"
                "system /system ext4 ro wait,avb=vbmeta,logical,first_stage_mount\n"
                "vendor /vendor ext4 ro wait,avb,logical,first_stage_mount\n"
            ).encode("utf-8"),
        ),
        (
            "init.ranchu.rc",
            b"service qemu-props /system/bin/qemu-props\nservice qemud /system/bin/qemud\n",
        ),
        ("ueventd.ranchu.rc", b"/dev/block/vda 0660 system system\n"),
        ("system/etc/init/not-selected.rc", b"not selected"),
    ]
    payload = b"".join(
        newc_entry(name, data, inode=index + 1)
        for index, (name, data) in enumerate(entries)
    )
    payload += newc_entry("TRAILER!!!", b"", mode=0, inode=len(entries) + 1)
    with path.open("wb") as stream:
        with gzip.GzipFile(fileobj=stream, mode="wb") as compressed:
            compressed.write(payload)


class WearOS3RamdiskDiagnosticTests(unittest.TestCase):
    def test_extracts_ranchu_fstab_init_markers_and_vbmeta(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "package"
            out = Path(temp) / "diagnostics"
            root.mkdir()
            make_ramdisk(root / "ramdisk.img")
            make_gpt_dynamic_system_image(root / "system.img")

            # Put a marker in the GPT vbmeta partition to prove that the exact
            # partition bounds are used instead of copying a guessed byte range.
            system = root / "system.img"
            with system.open("r+b") as stream:
                stream.seek(2048 * 512)
                stream.write(b"AVB0-fixture")

            result = MODULE.inspect_package(root, out)
            self.assertEqual(result["ramdisk_archive"], "gzip-newc")
            self.assertIn(
                "first_stage_ramdisk/fstab.ranchu",
                [item["path"] for item in result["selected_files"]],
            )
            self.assertEqual(len(result["fstab_entries"]), 3)
            self.assertEqual(len(result["logical_first_stage_mount_entries"]), 2)
            self.assertTrue(result["first_stage_fstab_has_vbmeta_avb"])
            self.assertTrue(result["fstab_references_by_name"])
            self.assertEqual(
                result["init_rc_markers"]["init.ranchu.rc"],
                ["qemu-props", "qemud"],
            )
            self.assertEqual(len(result["vbmeta_partitions"]), 1)
            vbmeta = Path(result["vbmeta_partitions"][0]["path"])
            self.assertEqual(vbmeta.stat().st_size, 1024 * 1024)
            self.assertEqual(vbmeta.read_bytes()[:12], b"AVB0-fixture")
            self.assertTrue((out / "ramdisk-inspection.json").is_file())
            self.assertTrue(
                (out / "ramdisk-files/first_stage_ramdisk/fstab.ranchu").is_file()
            )

    def test_rejects_truncated_newc_archive(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "ramdisk.img"
            path.write_bytes(gzip.compress(b"070701short"))
            with self.assertRaises(MODULE.RamdiskError):
                MODULE.read_newc(path)

    def test_rejects_path_traversal_in_cpio(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "ramdisk.img"
            payload = newc_entry("../fstab.ranchu", b"/dev/block/super /super ext4 ro wait")
            payload += newc_entry("TRAILER!!!", b"", mode=0, inode=2)
            path.write_bytes(gzip.compress(payload))
            with self.assertRaisesRegex(MODULE.RamdiskError, "unsafe CPIO path"):
                MODULE.read_newc(path)


if __name__ == "__main__":
    unittest.main(verbosity=2)
