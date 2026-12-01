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


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="wear-api20-runner-") as temp:
        root = Path(temp)
        guest = root / "guest"
        guest.mkdir()
        (guest / "kernel-qemu").write_bytes(b"kernel-stub")
        (guest / "ramdisk.img").write_bytes(b"ramdisk-stub")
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

        bad_guest = root / "bad-guest"
        bad_guest.mkdir()
        for filename in ("kernel-qemu", "ramdisk.img", "system.img", "userdata.img"):
            (bad_guest / filename).write_bytes(b"x" * 32768)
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
