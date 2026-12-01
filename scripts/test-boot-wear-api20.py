#!/usr/bin/env python3
"""Validate the API 20 boot runner without starting an emulator."""
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "boot-wear-api20.sh"


def make_ext4_stub(path: Path) -> None:
    data = bytearray(32768)
    data[1080:1082] = b"\x53\xef"
    path.write_bytes(data)


def make_kernel_stub(path: Path) -> None:
    data = bytearray(64)
    data[0x24:0x28] = b"\x18\x28\x6f\x01"
    path.write_bytes(data)


def make_ramdisk_stub(path: Path) -> None:
    path.write_bytes(b"\x1f\x8b" + bytes(64))


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="wear-api20-runner-") as temp:
        root = Path(temp)
        guest = root / "guest"
        guest.mkdir()
        make_kernel_stub(guest / "kernel-qemu")
        make_ramdisk_stub(guest / "ramdisk.img")
        make_ext4_stub(guest / "system.img")
        make_ext4_stub(guest / "userdata.img")

        qemu = root / "qemu-system-arm"
        qemu.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        qemu.chmod(0o755)
        log_dir = root / "logs"

        syntax = subprocess.run(
            ["bash", "-n", str(SCRIPT)],
            text=True, capture_output=True, check=False,
        )
        if syntax.returncode:
            raise AssertionError(f"boot script has invalid shell syntax: {syntax.stderr}")

        result = subprocess.run(
            [
                "bash", str(SCRIPT), str(guest),
                "--qemu", str(qemu),
                "--log-dir", str(log_dir),
                "--dry-run",
            ],
            text=True, capture_output=True, check=False,
        )
        if result.returncode:
            raise AssertionError(
                f"valid dry-run failed ({result.returncode}):\n{result.stdout}\n{result.stderr}"
            )
        for expected in (
            "goldfish-wear",
            "kernel-qemu",
            "ramdisk.img",
            "wear-system",
            "wear-data",
            "wear-cache",
            "readonly=on",
            "qemu-debug.log",
        ):
            if expected not in result.stdout:
                raise AssertionError(f"boot command omitted {expected!r}: {result.stdout}")
        if (log_dir / "cache.img").exists():
            raise AssertionError("dry-run must not create cache.img")

        # Existing cache images must be raw ext4 and 32 KiB aligned.
        valid_cache = root / "valid-cache.img"
        make_ext4_stub(valid_cache)
        cache_run = subprocess.run(
            [
                "bash", str(SCRIPT), str(guest),
                "--qemu", str(qemu),
                "--cache-image", str(valid_cache),
                "--log-dir", str(root / "cache-logs"),
                "--dry-run",
            ],
            text=True, capture_output=True, check=False,
        )
        if cache_run.returncode:
            raise AssertionError(f"valid cache image was rejected: {cache_run.stderr}")

        invalid_cache = root / "invalid-cache.img"
        cache_data = bytearray(32769)
        cache_data[1080:1082] = b"\x53\xef"
        invalid_cache.write_bytes(cache_data)
        rejected_cache = subprocess.run(
            [
                "bash", str(SCRIPT), str(guest),
                "--qemu", str(qemu),
                "--cache-image", str(invalid_cache),
                "--log-dir", str(root / "bad-cache-logs"),
                "--dry-run",
            ],
            text=True, capture_output=True, check=False,
        )
        if rejected_cache.returncode == 0 or "32 KiB" not in rejected_cache.stderr:
            raise AssertionError("boot runner did not reject misaligned cache image")

        # The removable MMC image must satisfy the device's sector/capacity limits.
        too_small_sd = root / "small-sdcard.img"
        too_small_sd.write_bytes(bytes(1024 * 1024))
        rejected_sd = subprocess.run(
            [
                "bash", str(SCRIPT), str(guest),
                "--qemu", str(qemu),
                "--cache-image", str(valid_cache),
                "--sdcard", str(too_small_sd),
                "--log-dir", str(root / "bad-sd-logs"),
                "--dry-run",
            ],
            text=True, capture_output=True, check=False,
        )
        if rejected_sd.returncode == 0 or "9 MiB" not in rejected_sd.stderr:
            raise AssertionError("boot runner did not reject undersized SD-card image")

        bad_guest = root / "bad-guest"
        bad_guest.mkdir()
        make_kernel_stub(bad_guest / "kernel-qemu")
        make_ramdisk_stub(bad_guest / "ramdisk.img")
        (bad_guest / "system.img").write_bytes(b"x" * 32768)
        (bad_guest / "userdata.img").write_bytes(b"x" * 32768)
        rejected = subprocess.run(
            [
                "bash", str(SCRIPT), str(bad_guest),
                "--qemu", str(qemu),
                "--log-dir", str(root / "bad-logs"),
                "--dry-run",
            ],
            text=True, capture_output=True, check=False,
        )
        if rejected.returncode == 0 or "ext4" not in (rejected.stderr + rejected.stdout).lower():
            raise AssertionError("boot runner did not reject a non-ext4 raw image")

    print("PASS: boot runner syntax, asset validation, ext4 checks, dry-run args and no side effects.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
