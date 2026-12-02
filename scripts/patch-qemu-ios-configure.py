#!/usr/bin/env python3
"""Make QEMU's iOS cross build safe on Apple Silicon build runners."""

from pathlib import Path
import sys

CROSS_PROPERTIES_ANCHOR = '  echo "[properties]" >> $cross\\n'
PATCH_LINES = (
    '  # WearCore iOS target shares arm64 with macOS; never run target binaries here.\\n'
    '  echo "needs_exe_wrapper = true" >> $cross\\n'
)


def patch_configure(path: Path) -> bool:
    """Mark QEMU's generated Meson cross file as requiring an exe wrapper."""
    original = path.read_text(encoding="utf-8")
    if 'echo "needs_exe_wrapper = true" >> $cross' in original:
        return False
    if original.count(CROSS_PROPERTIES_ANCHOR) != 1:
        raise ValueError(
            "could not find the unique QEMU config-meson.cross [properties] block"
        )
    updated = original.replace(
        CROSS_PROPERTIES_ANCHOR,
        CROSS_PROPERTIES_ANCHOR + PATCH_LINES,
        1,
    )
    path.write_text(updated, encoding="utf-8")
    return True


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: patch-qemu-ios-configure.py PATH_TO_QEMU_CONFIGURE", file=sys.stderr)
        return 2
    path = Path(sys.argv[1])
    if not path.is_file():
        print(f"QEMU configure script not found: {path}", file=sys.stderr)
        return 2
    try:
        changed = patch_configure(path)
    except (OSError, UnicodeError, ValueError) as error:
        print(f"patch-qemu-ios-configure: error: {error}", file=sys.stderr)
        return 2
    print(
        "Patched QEMU Meson cross file to skip running iOS binaries."
        if changed
        else "QEMU Meson cross file already has the iOS exe-wrapper setting."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
