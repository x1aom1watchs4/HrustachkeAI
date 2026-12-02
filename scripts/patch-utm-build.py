#!/usr/bin/env python3
"""Patch the pinned UTM build script for the 32-bit ARM Wear API 20 guest."""

from pathlib import Path
import re
import sys

MARKER = "# WearCore Goldfish integration hook (managed by WearCore)."
TARGET_PATTERN = re.compile(
    r'(?m)^(?P<prefix>[ \t]*TCI_BUILD_FLAGS="[^"\n]*--target-list=)'
    r'(?P<targets>[^"\s]+)(?P<suffix>[^"\n]*")\s*$'
)
VERSION_CHECK_BLOCK = "version_check() {\n    [ \"$1\" = \"$(echo \"$1\\n$2\" | sort -V | head -n1)\" ]\n}"
VERSION_CHECK_MARKER = "# WearCore portable bison version check."
PORTABLE_VERSION_CHECK = """# WearCore portable bison version check.
version_check() {
    # macOS ships BSD sort, which does not support GNU sort's -V option.
    # Compare dotted numeric components with awk so the check works on macOS.
    awk -v minimum="$1" -v actual="$2" 'BEGIN {
        n = split(minimum, min_parts, ".")
        m = split(actual, actual_parts, ".")
        count = (n > m ? n : m)
        for (i = 1; i <= count; i++) {
            min_value = (i <= n ? min_parts[i] + 0 : 0)
            actual_value = (i <= m ? actual_parts[i] + 0 : 0)
            if (actual_value > min_value) exit 0
            if (actual_value < min_value) exit 1
        }
        exit 0
    }'
}"""

DOWNLOAD_ANCHOR = (
    'if [ -z "$REBUILD" ]; then\n'
    '    download_all\n'
    'fi\n'
)
HOOK = (
    MARKER + "\n"
    'if [ -n "${WEARCORE_QEMU_SOURCE_ROOT:-}" ]; then\n'
    '    command -v python3 >/dev/null 2>&1 || { echo "python3 is required for WearCore QEMU integration" >&2; exit 1; }\n'
    '    python3 "$WEARCORE_QEMU_SOURCE_ROOT/scripts/integrate-qemu-goldfish.py" "$QEMU_DIR" "$WEARCORE_QEMU_SOURCE_ROOT"\n'
    '    python3 "$WEARCORE_QEMU_SOURCE_ROOT/scripts/patch-qemu-ios-configure.py" "$QEMU_DIR/configure"\n'
    'fi\n'
)

RESUME_GUARD = (
    'if [ ! -f "$BUILD_DIR/BUILD_SUCCESS" ]; then\n'
    '    if [ ! -z "$REBUILD" ]; then\n'
    '        echo "${RED}Error, no previous successful build found.${NC}"\n'
    '        exit 1\n'
    '    fi\n'
    'fi\n'
)
RESUME_GUARD_PATCH = (
    'if [ ! -f "$BUILD_DIR/BUILD_SUCCESS" ] && [ ! -z "$REBUILD" ] && [ ! -d "$QEMU_DIR" ]; then\n'
    '    echo "${RED}Error, no cached QEMU source tree is available to resume.${NC}"\n'
    '    exit 1\n'
    'fi\n'
)
BUILD_CONFIGURE_BLOCK = (
    '    if [ -z "$REBUILD" ]; then\n'
    '        echo "${GREEN}Configuring ${NAME}...${NC}"\n'
    '        ./configure --prefix="$PREFIX" --host="$CHOST" $@\n'
    '    fi\n'
)
BUILD_CONFIGURE_PATCH = (
    '    if [ -z "$REBUILD" ] || [ "$DIR" = "$QEMU_DIR" ]; then\n'
    '        echo "${GREEN}Configuring ${NAME}...${NC}"\n'
    '        ./configure --prefix="$PREFIX" --host="$CHOST" "$@"\n'
    '    fi\n'
)
QEMU_BUILD_CALL = 'build $QEMU_DIR --cross-prefix="" $QEMU_PLATFORM_BUILD_FLAGS $QEMU_DEBUG_FLAGS\n'
QEMU_BUILD_CALL_PATCH = 'build $QEMU_DIR --cross-prefix="" --host-cc="${CC_FOR_BUILD:-cc}" $QEMU_PLATFORM_BUILD_FLAGS $QEMU_DEBUG_FLAGS\n'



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

    if VERSION_CHECK_MARKER not in updated:
        if updated.count(VERSION_CHECK_BLOCK) != 1:
            raise ValueError(
                "could not find the unique upstream bison version check in the pinned "
                "UTM build script; refusing an unsafe compatibility patch"
            )
        updated = updated.replace(VERSION_CHECK_BLOCK, PORTABLE_VERSION_CHECK, 1)


    if RESUME_GUARD in updated:
        updated = updated.replace(RESUME_GUARD, RESUME_GUARD_PATCH, 1)
    elif RESUME_GUARD_PATCH not in updated:
        raise ValueError("could not find the unique UTM resume guard")

    if BUILD_CONFIGURE_BLOCK in updated:
        updated = updated.replace(BUILD_CONFIGURE_BLOCK, BUILD_CONFIGURE_PATCH, 1)
    elif BUILD_CONFIGURE_PATCH not in updated:
        raise ValueError("could not find the unique UTM build() configure block")

    if QEMU_BUILD_CALL in updated:
        updated = updated.replace(QEMU_BUILD_CALL, QEMU_BUILD_CALL_PATCH, 1)
    elif QEMU_BUILD_CALL_PATCH not in updated:
        raise ValueError("could not find the unique UTM QEMU build invocation")

    if MARKER not in updated:
        if updated.count(DOWNLOAD_ANCHOR) != 1:
            raise ValueError(
                "could not find the unique download_all block in the pinned "
                "UTM build script; refusing an unsafe integration"
            )
        updated = updated.replace(DOWNLOAD_ANCHOR, DOWNLOAD_ANCHOR + HOOK, 1)
    elif "patch-qemu-ios-configure.py" not in updated:
        raise ValueError("WearCore integration marker exists but QEMU configure patch hook is incomplete")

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
