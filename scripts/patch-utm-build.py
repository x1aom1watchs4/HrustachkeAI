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

CXX_TARGET_ASSIGNMENT = "CXX=$(xcrun --sdk $SDK --find g++)"
CXX_TARGET_PATCH = 'CXX="$(xcrun --sdk $SDK --find g++) $CFLAGS_TARGET"'

HEADLESS_TCI_MARKER = "# WearCore headless TCI dependency profile (managed by WearCore)."
DOWNLOAD_ALL_BLOCK = """download_all () {
    [ -d "$BUILD_DIR" ] || mkdir -p "$BUILD_DIR"
    download $PKG_CONFIG_SRC
    download $FFI_SRC
    download $ICONV_SRC
    download $GETTEXT_SRC
    download $PNG_SRC
    download $JPEG_TURBO_SRC
    download $GLIB_SRC
    download $GPG_ERROR_SRC
    download $GCRYPT_SRC
    download $PIXMAN_SRC
    download $OPENSSL_SRC
    download $TPMS_SRC
    download $SWTPM_SRC
    download $OPUS_SRC
    download $SPICE_PROTOCOL_SRC
    download $SPICE_SERVER_SRC
    download $JSON_GLIB_SRC
    download $GST_SRC
    download $GST_BASE_SRC
    download $GST_GOOD_SRC
    download $XML2_SRC
    download $SOUP_SRC
    download $PHODAV_SRC
    download $SPICE_CLIENT_SRC
    download $ZSTD_SRC
    download $SLIRP_SRC
    download $QEMU_SRC
    if [ -z "$SKIP_USB_BUILD" ]; then
        download $USB_SRC
        download $USBREDIR_SRC
    fi
    clone $WEBKIT_REPO $WEBKIT_COMMIT "$WEBKIT_SUBDIRS"
    clone $EPOXY_REPO $EPOXY_COMMIT
    clone $VULKAN_LOADER_REPO $VULKAN_LOADER_COMMIT
    clone $VIRGLRENDERER_REPO $VIRGLRENDERER_COMMIT
    clone $HYPERVISOR_REPO $HYPERVISOR_COMMIT
    clone $LIBUCONTEXT_REPO $LIBUCONTEXT_COMMIT
    clone $MESA_REPO $MESA_COMMIT
    clone $MOLTENVK_REPO $MOLTENVK_COMMIT
    clone_moltenvk_dependences $MOLTENVK_REPO
    download $LLVM15_SRC
    clone $DXMT_REPO $DXMT_COMMIT
    clone $D3DMETAL_REPO $D3DMETAL_COMMIT
}"""
HEADLESS_TCI_DOWNLOAD_ALL = """download_all () {
    [ -d "$BUILD_DIR" ] || mkdir -p "$BUILD_DIR"
    # Only fetch libraries used by the headless ARM TCI runtime.
    download $PKG_CONFIG_SRC
    download $FFI_SRC
    download $ICONV_SRC
    download $GETTEXT_SRC
    download $PNG_SRC
    download $JPEG_TURBO_SRC
    download $GLIB_SRC
    download $GPG_ERROR_SRC
    download $GCRYPT_SRC
    download $PIXMAN_SRC
    download $OPENSSL_SRC
    download $SLIRP_SRC
    download $ZSTD_SRC
    download $QEMU_SRC
}"""

QEMU_DEPENDENCIES_BLOCK = """build_qemu_dependencies () {
    build $FFI_SRC
    build $ICONV_SRC
    gl_cv_onwards_func_strchrnul=future build $GETTEXT_SRC --disable-java
    build $PNG_SRC
    build $JPEG_TURBO_SRC
    meson_build $GLIB_SRC -Dtests=false -Ddtrace=disabled
    build $GPG_ERROR_SRC
    build $GCRYPT_SRC
    build $PIXMAN_SRC
    build_openssl $OPENSSL_SRC
    build $TPMS_SRC --disable-shared
    build $SWTPM_SRC --enable-shared-lib
    build $OPUS_SRC
    ZSTD_BASENAME="$(basename $ZSTD_SRC)"
    meson_build "$BUILD_DIR/${ZSTD_BASENAME%.tar.*}/build/meson"
    meson_build $GST_SRC -Dtests=disabled -Ddefault_library=both -Dregistry=false
    meson_build $GST_BASE_SRC -Dtests=disabled -Ddefault_library=both -Dgl=disabled
    meson_build $GST_GOOD_SRC -Dtests=disabled -Ddefault_library=both
    meson_build $SPICE_PROTOCOL_SRC
    meson_build $SPICE_SERVER_SRC -Dlz4=false -Dsasl=false
    meson_darwin_build $SLIRP_SRC
    # USB support
    if [ -z "$SKIP_USB_BUILD" ]; then
        build $USB_SRC
        meson_build $USBREDIR_SRC
    fi
    # GPU support
    build_angle
    meson_build $EPOXY_REPO -Dtests=false -Dglx=no -Degl=yes
    cmake_build $VULKAN_LOADER_REPO -D UPDATE_DEPS=On
    # strip the minor versions
    VULKAN_DYLIB="$PREFIX/lib/libvulkan.1.dylib"
    mv "$(dirname $VULKAN_DYLIB)/$(readlink $VULKAN_DYLIB)" "$VULKAN_DYLIB"
    if [ "$PLATFORM" == "macos" ]; then
        VIRGL_RENDER_SERVER_MODE="process"
    else
        VIRGL_RENDER_SERVER_MODE="thread"
    fi
    meson_darwin_build $VIRGLRENDERER_REPO -Dtests=false -Dcheck-gl-errors=false -Dvenus=true -Dneptune=true -Dvulkan-dload=false -Drender-server-mode="$VIRGL_RENDER_SERVER_MODE"
    # Hypervisor for iOS
    if [ "$PLATFORM" == "ios" ] || [ "$PLATFORM" == "ios_simulator" ]; then
        build_hypervisor
    fi
}"""
HEADLESS_TCI_QEMU_DEPENDENCIES = """build_qemu_dependencies () {
    build $FFI_SRC
    build $ICONV_SRC
    gl_cv_onwards_func_strchrnul=future build $GETTEXT_SRC --disable-java
    build $PNG_SRC
    build $JPEG_TURBO_SRC
    meson_build $GLIB_SRC -Dtests=false -Ddtrace=disabled
    build $GPG_ERROR_SRC
    build $GCRYPT_SRC
    build $PIXMAN_SRC
    build_openssl $OPENSSL_SRC
    meson_darwin_build $SLIRP_SRC
    ZSTD_BASENAME="$(basename $ZSTD_SRC)"
    meson_build "$BUILD_DIR/${ZSTD_BASENAME%.tar.*}/build/meson"
    echo "WearCore ios-tci: skipped TPM, audio, network, Spice, USB and GPU dependencies."
}"""

POST_BUILD_RUNTIME_BLOCK = """build_spice_client
build_vulkan_drivers
build_d3d_drivers
fixup_all
remove_shared_gst_plugins # another hack..."""
POST_BUILD_HEADLESS_RUNTIME = """echo "WearCore ios-tci: skipping UTM GUI, Vulkan and D3D client libraries."
fixup_all
remove_shared_gst_plugins # another hack..."""

GST_CLEAN_BLOCK = """remove_shared_gst_plugins () {
    find "$SYSROOT_DIR/lib/gstreamer-1.0" -name '*.dylib' -exec rm \\{\\} \\;
}"""
GST_CLEAN_PATCH = """remove_shared_gst_plugins () {
    if [ -d "$SYSROOT_DIR/lib/gstreamer-1.0" ]; then
        find "$SYSROOT_DIR/lib/gstreamer-1.0" -name '*.dylib' -exec rm \\{\\} \\;
    fi
}"""



def patch_build_script(path: Path) -> bool:
    """Add arm-softmmu and the pre-build Goldfish injection hook.

    Returns True when the file changed. Raises ValueError for an unrecognized
    UTM script instead of silently producing a QEMU build without ARM32.
    """
    original = path.read_text(encoding="utf-8")
    updated = original

    # GNU libtool's Darwin relink path can drop CXXFLAGS (including -target)
    # when it re-links a C++ convenience library. Keep the Apple target triple
    # in the compiler command itself so every C++ compile and relink remains
    # an iOS/visionOS/macOS target rather than silently defaulting to macOS.
    if CXX_TARGET_ASSIGNMENT in updated:
        updated = updated.replace(CXX_TARGET_ASSIGNMENT, CXX_TARGET_PATCH, 1)
    elif CXX_TARGET_PATCH not in updated:
        raise ValueError("could not find the unique UTM C++ compiler assignment")

    # The compiler patch above changes the text length, so compute target
    # assignment offsets only after it has been applied.
    matches = list(TARGET_PATTERN.finditer(updated))

    # GNU libtool's Darwin relink path can drop CXXFLAGS (including -target)
    # when it re-links a C++ convenience library. Keep the Apple target triple
    # in the compiler command itself so every C++ compile and relink remains
    # an iOS/visionOS/macOS target rather than silently defaulting to macOS.
    if CXX_TARGET_ASSIGNMENT in updated:
        updated = updated.replace(CXX_TARGET_ASSIGNMENT, CXX_TARGET_PATCH, 1)
    elif CXX_TARGET_PATCH not in updated:
        raise ValueError("could not find the unique UTM C++ compiler assignment")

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


    # The WearCore TCI guest uses its own shared-memory framebuffer and QMP
    # input bridge. UTM's ANGLE/Vulkan/VirGL/Spice/GStreamer/D3D frontends are
    # not used by this headless runtime and dramatically inflate the iOS build.
    for original_block, patched_block, description in (
        (DOWNLOAD_ALL_BLOCK, HEADLESS_TCI_DOWNLOAD_ALL, "download_all"),
        (QEMU_DEPENDENCIES_BLOCK, HEADLESS_TCI_QEMU_DEPENDENCIES, "QEMU dependency profile"),
        (POST_BUILD_RUNTIME_BLOCK, POST_BUILD_HEADLESS_RUNTIME, "post-build GUI dependencies"),
        (GST_CLEAN_BLOCK, GST_CLEAN_PATCH, "GStreamer cleanup guard"),
    ):
        if original_block in updated:
            updated = updated.replace(original_block, patched_block, 1)
        elif patched_block not in updated:
            raise ValueError(f"could not find the pinned UTM {description} block")
    if HEADLESS_TCI_MARKER not in updated:
        marker_anchor = 'download_all () {'
        updated = updated.replace(marker_anchor, HEADLESS_TCI_MARKER + "\n" + marker_anchor, 1)
    if "WearCore ios-tci: skipped TPM, audio, network, Spice, USB and GPU dependencies." not in updated:
        raise ValueError("WearCore headless TCI dependency profile was not applied")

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
