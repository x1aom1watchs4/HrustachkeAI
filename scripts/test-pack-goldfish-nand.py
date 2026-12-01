#!/usr/bin/env python3
"""Dependency-free tests for pack-goldfish-nand.py."""
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT = Path(__file__).with_name("pack-goldfish-nand.py")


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
        source = root / "system.img"
        packed = root / "system.nand"
        yaffs_packed = root / "system-yaffs.nand"
        source.write_bytes(bytes(range(256)) * 16)  # 4096 bytes / 2 pages
        result = run(str(source), str(packed))
        assert result.returncode == 1
        assert "erase blocks" in result.stderr

        # API 20 ext4 profile: 512-byte pages, no OOB, 64 pages per erase.
        ext4 = bytes((i % 251 for i in range(32 * 1024)))
        source.write_bytes(ext4)
        result = run(str(source), str(packed))
        assert result.returncode == 0, result.stderr + result.stdout
        assert packed.read_bytes() == ext4

        # Classic YAFFS profile remains supported with explicit geometry.
        source.write_bytes(bytes((i % 251 for i in range(128 * 1024))))
        result = run(str(source), str(yaffs_packed), "--page-size", "2048",
                     "--oob-size", "64", "--erase-size", str(128 * 1024))
        assert result.returncode == 0, result.stderr + result.stdout
        expected = (128 * 1024 // 2048) * (2048 + 64)
        assert yaffs_packed.stat().st_size == expected
        with yaffs_packed.open("rb") as stream:
            first = stream.read(2048)
            oob = stream.read(64)
            second = stream.read(2048)
        assert first == bytes((i % 251 for i in range(2048)))
        assert oob == b"\xff" * 64
        assert second == bytes((i % 251 for i in range(2048, 4096)))

        # Existing outputs are never overwritten.
        result = run(str(source), str(yaffs_packed))
        assert result.returncode == 2
        assert "refusing to overwrite" in result.stderr

        unaligned = root / "unaligned.img"
        unaligned.write_bytes(b"x" * 2049)
        result = run(str(unaligned), str(root / "bad.nand"))
        assert result.returncode == 1
        assert "multiple of 512" in result.stderr

    print("PASS: Goldfish NAND image packer tests")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
