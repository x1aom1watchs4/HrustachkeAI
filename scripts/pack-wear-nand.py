#!/usr/bin/env python3
"""Pack a raw ext4 image into legacy Goldfish NAND page+OOB layout.

This utility deliberately requires the NAND geometry to be supplied explicitly.
It does not guess the API 20 kernel's geometry, synthesize ECC, or mark bad blocks.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys
import tempfile


def pack_image(source: Path, destination: Path, page_size: int,
               oob_size: int, erase_size: int) -> tuple[int, int]:
    if page_size <= 0 or oob_size < 0 or erase_size <= 0:
        raise ValueError("page-size and erase-size must be positive; oob-size cannot be negative")
    if erase_size % page_size:
        raise ValueError("erase-size must be an exact multiple of page-size")

    source = source.resolve()
    destination = destination.resolve()
    if source == destination:
        raise ValueError("source and destination must be different files")
    if not source.is_file():
        raise ValueError(f"source image does not exist: {source}")

    logical_size = source.stat().st_size
    if logical_size <= 0:
        raise ValueError("source image is empty")
    if logical_size % page_size:
        raise ValueError("source size is not page-aligned")
    if logical_size % erase_size:
        raise ValueError("source size is not erase-block-aligned")

    page_count = logical_size // page_size
    raw_size = page_count * (page_size + oob_size)
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(
        prefix=destination.name + ".", suffix=".tmp", dir=destination.parent
    )
    os.close(fd)
    temporary = Path(temporary_name)
    erased_oob = b"\xff" * oob_size

    try:
        with source.open("rb") as src, temporary.open("wb") as dst:
            while True:
                page = src.read(page_size)
                if not page:
                    break
                if len(page) != page_size:
                    raise ValueError("source changed while being packed")
                dst.write(page)
                if oob_size:
                    dst.write(erased_oob)
            dst.flush()
            os.fsync(dst.fileno())
        if temporary.stat().st_size != raw_size:
            raise OSError("internal size check failed")
        os.replace(temporary, destination)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise

    return page_count, raw_size


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="raw ext4 image (not an Android sparse image)")
    parser.add_argument("destination", type=Path, help="output raw NAND image")
    parser.add_argument("--page-size", type=int, required=True,
                        help="guest NAND main-area bytes per page")
    parser.add_argument("--oob-size", type=int, required=True,
                        help="guest NAND OOB bytes per page")
    parser.add_argument("--erase-size", type=int, required=True,
                        help="guest NAND logical erase-block bytes")
    args = parser.parse_args(argv)

    try:
        pages, raw_size = pack_image(
            args.source, args.destination, args.page_size,
            args.oob_size, args.erase_size
        )
    except (OSError, ValueError) as exc:
        print(f"pack-wear-nand: error: {exc}", file=sys.stderr)
        return 2

    print(f"packed {pages} pages; raw NAND image size: {raw_size} bytes")
    print("OOB bytes were initialized to 0xff; no ECC or bad-block table was generated.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
