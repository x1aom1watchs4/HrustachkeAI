#!/usr/bin/env python3
"""Pack a flat ext4 image into the interleaved page+OOB layout used by our
experimental Goldfish NAND backend.

This is a byte-layout converter, not a NAND programmer: OOB bytes are erased
(0xff), and no ECC or vendor-specific bad-block metadata is synthesized.
"""
from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

PAGE_SIZE = 512
OOB_SIZE = 0
ERASE_SIZE = 32 * 1024
CHUNK_PAGES = 128


def pack(
    source: Path,
    destination: Path,
    page_size: int = PAGE_SIZE,
    oob_size: int = OOB_SIZE,
    erase_size: int = ERASE_SIZE,
) -> dict[str, int | str]:
    if page_size <= 0 or oob_size < 0 or erase_size <= 0 or erase_size % page_size:
        raise ValueError(
            f"invalid geometry page={page_size} oob={oob_size} erase={erase_size}"
        )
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
            f"{pages_per_block}-page ({ERASE_SIZE}-byte) erase blocks"
        )
    if source.resolve() == destination.resolve():
        raise ValueError("input and output must be different files")

    digest = hashlib.sha256()
    output_size = 0
    erased_oob = b"\xff" * oob_size
    with source.open("rb") as src, destination.open("wb") as dst:
        while True:
            data = src.read(page_size * CHUNK_PAGES)
            if not data:
                break
            if len(data) % page_size:
                raise ValueError("short final page encountered")
            digest.update(data)
            for offset in range(0, len(data), page_size):
                dst.write(data[offset : offset + page_size])
                dst.write(erased_oob)
                output_size += page_size + oob_size
        dst.flush()

    return {
        "input_bytes": size,
        "output_bytes": output_size,
        "pages": pages,
        "erase_blocks": pages // pages_per_block,
        "sha256_input": digest.hexdigest(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="flat ext4 image (e.g. system.img)")
    parser.add_argument("output", type=Path, help="new NAND raw image to create")
    parser.add_argument("--page-size", type=int, default=PAGE_SIZE,
                        help=f"main-area bytes per page (default: {PAGE_SIZE})")
    parser.add_argument("--oob-size", type=int, default=OOB_SIZE,
                        help=f"spare/OOB bytes per page (default: {OOB_SIZE})")
    parser.add_argument("--erase-size", type=int, default=ERASE_SIZE,
                        help=f"logical/internal erase unit in main-area bytes (default: {ERASE_SIZE})")
    args = parser.parse_args()
    if not args.input.is_file():
        parser.error(f"input image does not exist: {args.input}")
    if args.output.exists():
        parser.error(f"refusing to overwrite existing output: {args.output}")
    try:
        report = pack(args.input, args.output, args.page_size,
                      args.oob_size, args.erase_size)
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(f"Packed {args.input} -> {args.output}")
    for key, value in report.items():
        print(f"{key}: {value}")
    print(f"geometry: page={args.page_size} oob={args.oob_size} erase={args.erase_size}")
    print("OOB bytes: erased (0xff); ECC and bad-block tables are not generated.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
