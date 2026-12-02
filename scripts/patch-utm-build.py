#!/usr/bin/env python3
"""Patch the pinned UTM build script for the 32-bit ARM Wear API 20 guest."""

from pathlib import Path
import re
import sys

MARKER = "# WearCore Goldfish integration hook (managed by WearCore)."
TARGET_PATTERN = re.compile(
    r'(?m)^(?P<prefix>[ \\t]*TCI_BUILD_FLAGS="[^"\\n]*--target-list=)'
    r'(?P<targets>[^"\\s]+)(?P<suffix>[^"\\n]*")\\s*$'
)
DOWNLOAD_ANCHOR = (
    'if [ -z "$REBUILD" ]; then\\n'
    '    download_all\\n'
    'fi\\n'
)
HOOK = (
    MARKER + "\\n"
    'if [ -n "${WEARCORE_QEMU_SOURCE_ROOT:-}" ]; then\\n'
    '    command -v python3 >/dev/null 2>&1 || { echo "python3 is required for WearCore QEMU integration" >&2; exit 1; }\\n'
    '    python3 "$WEARCORE_QEMU_SOURCE_ROOT/scripts/integrate-qemu-goldfish.py" "$QEMU_DIR" "$WEARCORE_QEMU_SOURCE_ROOT"\\n'
    'fi\\n'
)


def patch_build_script(path: Path) -> bool:
    """Add arm-softmmu and the pre-build Goldfish injection hook.

    Returns True when the file changed. Raises ValueError for an unrecognized
    UTM script instead of silently producing a QEMU build without ARM32.
    """
    original = path.read_text(encoding="utf-8")
    updated = original

    matches = list(TARGET_PATTERN.finditer(updated))
    if len(matches) != 1:
        raise ValueError(
            "expected exactly one threaded-TCI --target-list in the pinned "
            f"UTM build script, found {len(matches)}"
        )

    match = matches[0]
    targets = match.group("targets").split(",")
    if "arm-softmmu" not in targets:
        targets.insert(0, "arm-softmmu")
        replacement = match.group("prefix") + ",".join(targets) + match.group("suffix")
        updated = updated[:match.start()] + replacement + updated[match.end():]

    if MARKER not in updated:
        if updated.count(DOWNLOAD_ANCHOR) != 1:
            raise ValueError(
                "could not find the unique download_all block in the pinned "
                "UTM build script; refusing an unsafe integration"
            )
        updated = updated.replace(DOWNLOAD_ANCHOR, DOWNLOAD_ANCHOR + HOOK, 1)
    elif "integrate-qemu-goldfish.py" not in updated:
        raise ValueError("WearCore integration marker exists but hook is incomplete")

    if updated != original:
        path.write_text(updated, encoding="utf-8")
        return True
    return False


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: patch-utm-build.py PATH_TO_UTM_BUILD_DEPENDENCIES_SH", file=sys.stderr)
        return 2

    path = Path(sys.argv[1])
    if not path.is_file():
        print(f"UTM build script not found: {path}", file=sys.stderr)
        return 2

    try:
        changed = patch_build_script(path)
    except (OSError, UnicodeError, ValueError) as error:
        print(f"patch-utm-build: error: {error}", file=sys.stderr)
        return 2

    print(
        "Patched UTM TCI build for arm-softmmu and Goldfish integration."
        if changed
        else "UTM TCI build already has the required ARM32 target and integration hook."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
