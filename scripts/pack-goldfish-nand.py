#!/usr/bin/env python3
"""Pack a flat image into a Goldfish NAND page+OOB layout.

Geometry is mandatory. For Android Wear API 20 EXT4 pseudo-NAND use
--page-size 512 --oob-size 0 --erase-size 32768; this produces a flat,
byte-identical data image. No ECC or bad-block metadata is synthesized.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import sys
import tempfile
from pathlib import Path


def pack(source: Path, destination: Path, page_size: int,
         oob_size: int, erase_size: int) -> dict[str, int | str]:
    if page_size <= 0 or oob_size < 0 or erase_size <= 0:
        raise ValueError("page size and erase size must be positive; OOB size cannot be negative")
    if erase_size % page_size:
        raise ValueError("erase size must be a multiple of page size")
    source = source.resolve()
    destination = destination.resolve()
    if source == destination:
        raise ValueError("input and output must be different files")
    if not source.is_file():
        raise ValueError(f"input image does not exist: {source}")
    if destination.exists():
        raise FileExistsError(f"refusing to overwrite existing output: {destination}")

    size = source.stat().st_size
    if size <= 0 or size % page_size:
        raise ValueError(
            f"input size {size} must be a positive multiple of {page_size} bytes"
        )
    pages = size // page_size
    pages_per_block = erase_size // page_size
    if pages % pages_per_block:
        raise ValueError(
            f"input has {pages} pages; page count must align to "
            f"{pages_per_block}-page ({erase_size}-byte) erase blocks"
        )

    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=destination.name + ".", suffix=".tmp", dir=destination.parent
    )
    os.close(fd)
    temporary = Path(tmp_name)
    digest = hashlib.sha256()
    output_size = pages * (page_size + oob_size)
    erased_oob = b"\xff" * oob_size
    try:
        with source.open("rb") as src, temporary.open("wb") as dst:
            while True:
                data = src.read(page_size * 128)
                if not data:
                    break
                if len(data) % page_size:
                    raise ValueError("short final page encountered")
                digest.update(data)
                for offset in range(0, len(data), page_size):
                    dst.write(data[offset:offset + page_size])
                    if oob_size:
                        dst.write(erased_oob)
            dst.flush()
            os.fsync(dst.fileno())
        if temporary.stat().st_size != output_size:
            raise OSError("internal output-size check failed")
        os.replace(temporary, destination)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise

    return {
        "input_bytes": size,
        "output_bytes": output_size,
        "pages": pages,
        "erase_blocks": pages // pages_per_block,
        "sha256_input": digest.hexdigest(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="flat input image")
    parser.add_argument("output", type=Path, help="new NAND image to create")
    parser.add_argument("--page-size", type=int, required=True,
                        help="guest page data bytes (API 20 EXT4: 512)")
    parser.add_argument("--oob-size", type=int, required=True,
                        help="guest OOB bytes per page (API 20 EXT4: 0)")
    parser.add_argument("--erase-size", type=int, required=True,
                        help="guest logical erase block bytes (API 20 EXT4: 32768)")
    args = parser.parse_args()
    if not args.input.is_file():
        parser.error(f"input image does not exist: {args.input}")
    try:
        report = pack(args.input, args.output, args.page_size,
                      args.oob_size, args.erase_size)
    except FileExistsError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(f"Packed {args.input} -> {args.output}")
    for key, value in report.items():
        print(f"{key}: {value}")
    print("OOB bytes: erased (0xff); ECC and bad-block tables are not generated.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
