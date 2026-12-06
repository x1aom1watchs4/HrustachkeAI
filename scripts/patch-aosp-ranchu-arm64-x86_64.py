#!/usr/bin/env python3
"""Apply an experimental AOSP launcher patch for ARM64 guests on x86_64 hosts.

This patch removes the upstream API-28+ ARM64/x86_64 launcher rejection and
adds the AArch64 QEMU target mapping to x86_64 builds. It is an experiment, not
an official Android Emulator configuration or proof that a guest will boot.
"""
from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path


GUARD = re.compile(
    r"(?m)^[ \t]*#ifdef __x86_64__[ \t]*\r?\n"
    r"[ \t]*if \(sarch == \"arm64\" && apiLevel >= 28\) \{\r?\n"
    r".*?^[ \t]*#endif[ \t]*\r?\n",
    re.DOTALL,
)
X86_MAPPING = re.compile(
    r"(?m)^(?P<indent>[ \t]*)#ifdef __x86_64__[ \t]*\r?\n"
    r"(?P<entry_indent>[ \t]*)\{\"x86\", \"i386\", \"x86_64\"\},"
)
ARM64_X86_MAPPING = re.compile(
    r"(?m)^[ \t]*#ifdef __x86_64__[ \t]*\r?\n"
    r"[ \t]*\{\"arm64\", \"aarch64\", \"aarch64\"\},"
)


class PatchError(RuntimeError):
    """Raised when the checked AOSP source layout does not match."""


def transform_source(source: str) -> tuple[str, bool]:
    """Return patched source and whether a change was made."""
    guards = list(GUARD.finditer(source))
    mappings = list(X86_MAPPING.finditer(source))
    patched_mappings = list(ARM64_X86_MAPPING.finditer(source))

    if not guards and len(patched_mappings) == 1 and not mappings:
        return source, False

    if len(guards) != 1 or len(mappings) != 1 or patched_mappings:
        raise PatchError(
            "AOSP source does not match the expected emu-main-dev layout, "
            "or contains a partial/ambiguous patch. No file was changed."
        )

    newline = "\r\n" if "\r\n" in source else "\n"
    without_guard = GUARD.sub("", source, count=1)

    def add_arm64_mapping(match: re.Match[str]) -> str:
        indent = match.group("indent")
        entry_indent = match.group("entry_indent")
        return (
            f"{indent}#ifdef __x86_64__{newline}"
            f'{entry_indent}{{"arm64", "aarch64", "aarch64"}},{newline}'
            f'{entry_indent}{{"x86", "i386", "x86_64"}},'
        )

    patched, count = X86_MAPPING.subn(add_arm64_mapping, without_guard, count=1)
    if count != 1:
        raise PatchError("Could not add the ARM64 QEMU target mapping safely.")
    return patched, True


def patch_source(source_path: Path, apply: bool) -> bool:
    if not source_path.is_file():
        raise PatchError(f"AOSP launcher source not found: {source_path}")

    original = source_path.read_text(encoding="utf-8")
    updated, changed = transform_source(original)
    if not changed:
        print(f"Already patched: {source_path}")
        return False

    if not apply:
        print(f"Patch available (dry run): {source_path}")
        print("Re-run with --apply to modify the AOSP checkout.")
        return True

    backup = source_path.with_name(source_path.name + ".wearcore-original")
    if backup.exists():
        saved = backup.read_text(encoding="utf-8")
        if saved != original:
            raise PatchError(
                f"Backup already exists but differs from the current source: {backup}"
            )
    else:
        shutil.copy2(source_path, backup)

    source_path.write_text(updated, encoding="utf-8", newline="")
    print(f"Patched: {source_path}")
    print(f"Original source backup: {backup}")
    print("The Android Emulator must be rebuilt before this change has any effect.")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "qemu_source",
        type=Path,
        help="Path to the AOSP external/qemu checkout",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write the patch (default is a non-mutating dry run)",
    )
    args = parser.parse_args()
    source_path = args.qemu_source / "android" / "emulator" / "main-emulator.cpp"

    try:
        patch_source(source_path, apply=args.apply)
    except (OSError, PatchError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
