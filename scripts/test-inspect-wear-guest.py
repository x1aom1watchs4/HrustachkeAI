#!/usr/bin/env python3
"""Small dependency-free tests for inspect-wear-guest.py."""
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

SCRIPT = Path(__file__).with_name("inspect-wear-guest.py")


def run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        check=False,
        text=True,
        capture_output=True,
    )


def main() -> int:
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        complete = root / "wear-api20-arm.zip"
        with zipfile.ZipFile(complete, "w") as archive:
            archive.writestr("package.xml", "<sdk-package><api-level>20</api-level></sdk-package>")
            archive.writestr("kernel-qemu", b"test-kernel")
            archive.writestr("ramdisk.img", b"test-ramdisk")
            archive.writestr("system.img", b"\x00" * 2048)

        result = run(str(complete), "--require-boot-assets", "--json")
        assert result.returncode == 0, result.stderr + result.stdout
        report = json.loads(result.stdout)
        assert report["boot_asset_set_complete"] is True
        assert report["assets"]["system_image"]["path"] == "system.img"
        assert len(report["archive_sha256"]) == 64
        assert len(report["members"]) >= 3

        incomplete = root / "partial.zip"
        with zipfile.ZipFile(incomplete, "w") as archive:
            archive.writestr("system.img", b"system-only")
        result = run(str(incomplete), "--require-boot-assets")
        assert result.returncode == 1, result.stdout + result.stderr
        assert "No ramdisk.img or boot.img" in result.stdout

        invalid = root / "not-a-zip.zip"
        invalid.write_text("not a zip")
        result = run(str(invalid))
        assert result.returncode == 2, result.stdout + result.stderr

    print("PASS: Wear guest archive inspection tests")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
