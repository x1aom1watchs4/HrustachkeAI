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

PAGE_SIZE = 2048
OOB_SIZE = 64
ERASE_SIZE = 128 * 1024
CHUNK_PAGES = 128


def pack(source: Path, destination: Path) -> dict[str, int | str]:
    size = source.stat().st_size
    if size <= 0 or size % PAGE_SIZE:
        raise ValueError(
            f"input size {size} must be a positive multiple of {PAGE_SIZE} bytes"
        )
    pages = size // PAGE_SIZE
    pages_per_block = ERASE_SIZE // PAGE_SIZE
    if pages % pages_per_block:
        raise ValueError(
            f"input has {pages} pages; page count must align to "
            f"{pages_per_block}-page ({ERASE_SIZE}-byte) erase blocks"
        )
    if source.resolve() == destination.resolve():
        raise ValueError("input and output must be different files")

    digest = hashlib.sha256()
    output_size = 0
    erased_oob = b"\\xff" * OOB_SIZE
    with source.open("rb") as src, destination.open("wb") as dst:
        while True:
            data = src.read(PAGE_SIZE * CHUNK_PAGES)
            if not data:
                break
            if len(data) % PAGE_SIZE:
                raise ValueError("short final page encountered")
            digest.update(data)
            for offset in range(0, len(data), PAGE_SIZE):
                dst.write(data[offset : offset + PAGE_SIZE])
                dst.write(erased_oob)
                output_size += PAGE_SIZE + OOB_SIZE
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
    args = parser.parse_args()
    if not args.input.is_file():
        parser.error(f"input image does not exist: {args.input}")
    if args.output.exists():
        parser.error(f"refusing to overwrite existing output: {args.output}")
    try:
        report = pack(args.input, args.output)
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
