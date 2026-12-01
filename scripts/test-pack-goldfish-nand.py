#!/usr/bin/env python3
"""Dependency-free tests for pack-goldfish-nand.py."""
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT = Path(__file__).with_name("pack-goldfish-nand.py")


def run(source: Path, output: Path, page: int, oob: int, erase: int):
    return subprocess.run(
        [
            sys.executable, str(SCRIPT), str(source), str(output),
            "--page-size", str(page),
            "--oob-size", str(oob),
            "--erase-size", str(erase),
        ],
        check=False, text=True, capture_output=True,
    )


def main() -> int:
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        source = root / "system.img"

        # Non-API-20 geometry is only accepted when explicitly selected.
        packed = root / "legacy.nand"
        source.write_bytes(bytes(range(256)) * 16)  # 4096 bytes / 2 pages
        result = run(source, packed, 2048, 64, 128 * 1024)
        assert result.returncode == 1
        assert "erase blocks" in result.stderr

        source.write_bytes(bytes((i % 251 for i in range(128 * 1024))))
        result = run(source, packed, 2048, 64, 128 * 1024)
        assert result.returncode == 0, result.stderr + result.stdout
        expected = (128 * 1024 // 2048) * (2048 + 64)
        assert packed.stat().st_size == expected
        with packed.open("rb") as stream:
            first = stream.read(2048)
            oob_bytes = stream.read(64)
            second = stream.read(2048)
        assert first == bytes((i % 251 for i in range(2048)))
        assert oob_bytes == b"\xff" * 64
        assert second == bytes((i % 251 for i in range(2048, 4096)))

        # Existing outputs are never overwritten.
        result = run(source, packed, 2048, 64, 128 * 1024)
        assert result.returncode == 2
        assert "refusing to overwrite" in result.stderr

        unaligned = root / "unaligned.img"
        unaligned.write_bytes(b"x" * 2049)
        result = run(unaligned, root / "bad.nand", 2048, 64, 128 * 1024)
        assert result.returncode == 1
        assert "multiple of 2048" in result.stderr

        # Wear API 20 EXT4 pseudo-NAND is flat 512/0: no OOB bytes added.
        api20 = root / "api20-system.img"
        flat_output = root / "api20-flat.nand"
        payload = bytes((i % 239 for i in range(32 * 1024)))
        api20.write_bytes(payload)
        result = run(api20, flat_output, 512, 0, 32 * 1024)
        assert result.returncode == 0, result.stderr + result.stdout
        assert flat_output.stat().st_size == len(payload)
        assert flat_output.read_bytes() == payload

        # No geometry defaults are supplied by the CLI.
        no_geometry = subprocess.run(
            [sys.executable, str(SCRIPT), str(api20), str(root / "missing.nand")],
            text=True, capture_output=True, check=False,
        )
        assert no_geometry.returncode == 2
        assert "--page-size" in no_geometry.stderr

    print("PASS: Goldfish NAND packer requires explicit geometry and handles flat API 20 512/0 mode.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
