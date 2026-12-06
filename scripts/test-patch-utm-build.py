#!/usr/bin/env python3
"""Regression tests for the pinned UTM build-script patch."""

import importlib.util
from pathlib import Path
import subprocess
import tempfile

MODULE_PATH = Path(__file__).with_name("patch-utm-build.py")
SPEC = importlib.util.spec_from_file_location("patch_utm_build", MODULE_PATH)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError("could not load patch-utm-build.py")
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)

QEMU_PATCH_PATH = Path(__file__).with_name("patch-qemu-ios-configure.py")
QEMU_SPEC = importlib.util.spec_from_file_location("patch_qemu_ios_configure", QEMU_PATCH_PATH)
if QEMU_SPEC is None or QEMU_SPEC.loader is None:
    raise RuntimeError("could not load patch-qemu-ios-configure.py")
MODULE_QEMU = importlib.util.module_from_spec(QEMU_SPEC)
QEMU_SPEC.loader.exec_module(MODULE_QEMU)

FIXTURE = '''version_check() {
    [ "$1" = "$(echo "$1\\n$2" | sort -V | head -n1)" ]
}
CXX=$(xcrun --sdk $SDK --find g++)
TCI_BUILD_FLAGS="--enable-tcg-threaded-interpreter --target-list=aarch64-softmmu,i386-softmmu,x86_64-softmmu --extra-cflags=-Wno-unused-command-line-argument"
build () {
    if [ -z "$REBUILD" ]; then
        echo "${GREEN}Configuring ${NAME}...${NC}"
        ./configure --prefix="$PREFIX" --host="$CHOST" $@
    fi
    echo "${GREEN}Building ${NAME}...${NC}"
    make -j$NCPU
}
if [ ! -f "$BUILD_DIR/BUILD_SUCCESS" ]; then
    if [ ! -z "$REBUILD" ]; then
        echo "${RED}Error, no previous successful build found.${NC}"
        exit 1
    fi
fi
if [ -z "$REBUILD" ]; then
    download_all
fi
build $QEMU_DIR --cross-prefix="" $QEMU_PLATFORM_BUILD_FLAGS $QEMU_DEBUG_FLAGS
echo "Deleting old sysroot"
'''


def test_adds_arm_target_and_integration_hook() -> None:
    with tempfile.TemporaryDirectory() as temporary:
        path = Path(temporary) / "build_dependencies.sh"
        full_fixture = (
            FIXTURE
            + "\n"
            + MODULE.DOWNLOAD_ALL_BLOCK
            + "\n"
            + MODULE.QEMU_DEPENDENCIES_BLOCK
            + "\n"
            + MODULE.GST_CLEAN_BLOCK
            + "\n"
            + MODULE.POST_BUILD_RUNTIME_BLOCK
            + "\n"
        )
        path.write_text(full_fixture, encoding="utf-8")

        assert MODULE.patch_build_script(path) is True
        patched = path.read_text(encoding="utf-8")
        assert "--target-list=arm-softmmu,aarch64-softmmu,i386-softmmu,x86_64-softmmu" in patched
        assert 'CXX="$(xcrun --sdk $SDK --find g++) $CFLAGS_TARGET"' in patched
        assert MODULE.MARKER in patched
        assert "integrate-qemu-goldfish.py" in patched
        assert MODULE.VERSION_CHECK_MARKER in patched
        assert 'awk -v minimum="$1" -v actual="$2"' in patched
        assert "sort -V" not in patched
        assert patched.index("download_all") < patched.index("integrate-qemu-goldfish.py")
        assert "patch-qemu-ios-configure.py" in patched
        assert '--host-cc="${CC_FOR_BUILD:-cc}"' in patched
        assert 'if [ -z "$REBUILD" ] || [ "$DIR" = "$QEMU_DIR" ]; then' in patched
        assert './configure --prefix="$PREFIX" --host="$CHOST" "$@"' in patched
        assert '&& [ ! -d "$QEMU_DIR" ]; then' in patched
        assert MODULE.HEADLESS_TCI_MARKER in patched
        assert "WearCore ios-tci: skipped TPM, audio, network, Spice, USB and GPU dependencies." in patched
        assert MODULE.HEADLESS_TCI_QEMU_DEPENDENCIES in patched
        assert MODULE.POST_BUILD_HEADLESS_RUNTIME in patched
        assert "build_angle" not in MODULE.HEADLESS_TCI_QEMU_DEPENDENCIES
        assert "build_vulkan_drivers" not in MODULE.POST_BUILD_HEADLESS_RUNTIME
        assert "build_d3d_drivers" not in MODULE.POST_BUILD_HEADLESS_RUNTIME
        assert "build_spice_client" not in MODULE.POST_BUILD_HEADLESS_RUNTIME
        assert "download $SLIRP_SRC" in patched
        assert "meson_darwin_build $SLIRP_SRC" in patched
        assert "remove_shared_gst_plugins () {\n    if [ -d" in patched
        assert MODULE.patch_build_script(path) is False
        assert path.read_text(encoding="utf-8") == patched


def test_rejects_unknown_utm_layout() -> None:
    with tempfile.TemporaryDirectory() as temporary:
        path = Path(temporary) / "build_dependencies.sh"
        original = "echo 'different UTM build layout'\n"
        path.write_text(original, encoding="utf-8")
        try:
            MODULE.patch_build_script(path)
        except ValueError as error:
            assert "threaded-TCI --target-list" in str(error)
        else:
            raise AssertionError("unknown UTM layout must fail closed")
        assert path.read_text(encoding="utf-8") == original


def test_ios_builder_uses_native_meson_build_compiler() -> None:
    build_script = MODULE_PATH.with_name("build-qemu-ios-utm.sh").read_text(
        encoding="utf-8"
    )
    assert 'xcrun --sdk macosx --find clang' in build_script
    assert 'host_sdk="$(xcrun --sdk macosx --show-sdk-path)"' in build_script
    assert 'export CC_FOR_BUILD="env -u SDKROOT $host_clang -isysroot $host_sdk"' in build_script
    assert 'export WEARCORE_QEMU_SOURCE_ROOT="$repo_root"' in build_script
    assert 'build_args+=(-r)' in build_script
    assert 'WEARCORE_RESUME_BUILD' in build_script
    assert 'libqemu-aarch64-softmmu.dylib' in build_script
    assert 'lipo -archs "$aarch64_qemu_library" | grep -qw arm64' in build_script
    assert 'aarch64-probe/libqemu-aarch64-softmmu.dylib' in build_script
    assert '"$aarch64_qemu_library" "$sysroot_dir/lib" "$artifact_dir/aarch64-runtime"' in build_script
    assert 'test -s "$artifact_dir/aarch64-runtime/libqemu-aarch64-softmmu.dylib"' in build_script
    assert "AArch64 status: linked and packaged with its dependency closure" in build_script


def test_patch_qemu_configure_marks_target_binaries_unrunnable() -> None:
    with tempfile.TemporaryDirectory() as temporary:
        path = Path(temporary) / "configure"
        fixture = (
            'cross="config-meson.cross.new"\n'
            'echo "# Automatically generated by configure" > $cross\n'
            '  echo "[properties]" >> $cross\n'
            '  echo "[built-in options]" >> $cross\n'
        )
        path.write_text(fixture, encoding="utf-8")
        assert MODULE_QEMU.patch_configure(path) is True
        patched = path.read_text(encoding="utf-8")
        assert 'echo "needs_exe_wrapper = true" >> $cross' in patched
        assert patched.index('[properties]') < patched.index('needs_exe_wrapper = true')
        assert MODULE_QEMU.patch_configure(path) is False
        assert path.read_text(encoding="utf-8") == patched


def test_portable_bison_version_check() -> None:
    script = MODULE.PORTABLE_VERSION_CHECK
    supported = subprocess.run(
        ["bash", "-c", script + "\nversion_check 2.4 3.8.2"],
        check=False,
        capture_output=True,
        text=True,
    )
    unsupported = subprocess.run(
        ["bash", "-c", script + "\nversion_check 4.0 3.8.2"],
        check=False,
        capture_output=True,
        text=True,
    )
    assert supported.returncode == 0, supported.stderr
    assert unsupported.returncode != 0, unsupported.stderr


def main() -> None:
    test_adds_arm_target_and_integration_hook()
    test_rejects_unknown_utm_layout()
    test_portable_bison_version_check()
    test_ios_builder_uses_native_meson_build_compiler()
    test_patch_qemu_configure_marks_target_binaries_unrunnable()
    print("UTM build patch tests passed")


if __name__ == "__main__":
    main()
