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

FIXTURE = '''version_check() {
    [ "$1" = "$(echo "$1\\n$2" | sort -V | head -n1)" ]
}
TCI_BUILD_FLAGS="--enable-tcg-threaded-interpreter --target-list=aarch64-softmmu,i386-softmmu,x86_64-softmmu --extra-cflags=-Wno-unused-command-line-argument"
if [ -z "$REBUILD" ]; then
    download_all
fi
echo "Deleting old sysroot"
'''


def test_adds_arm_target_and_integration_hook() -> None:
    with tempfile.TemporaryDirectory() as temporary:
        path = Path(temporary) / "build_dependencies.sh"
        path.write_text(FIXTURE, encoding="utf-8")

        assert MODULE.patch_build_script(path) is True
        patched = path.read_text(encoding="utf-8")
        assert "--target-list=arm-softmmu,aarch64-softmmu,i386-softmmu,x86_64-softmmu" in patched
        assert MODULE.MARKER in patched
        assert "integrate-qemu-goldfish.py" in patched
        assert MODULE.VERSION_CHECK_MARKER in patched
        assert "printf '%s\\n%s\\n'" in patched
        assert patched.index("download_all") < patched.index("integrate-qemu-goldfish.py")
        assert MODULE.patch_build_script(path) is False
        assert path.read_text(encoding="utf-8") == patched


def test_rejects_unknown_utm_layout() -> None:
    with tempfile.TemporaryDirectory() as temporary:
        path = Path(temporary) / "build_dependencies.sh"
        path.write_text("echo 'different UTM build layout'\n", encoding="utf-8")
        try:
            MODULE.patch_build_script(path)
        except ValueError as error:
            assert "threaded-TCI --target-list" in str(error)
        else:
            raise AssertionError("unknown UTM layout must fail closed")


def test_ios_builder_uses_native_meson_build_compiler() -> None:
    build_script = MODULE_PATH.with_name("build-qemu-ios-utm.sh").read_text(
        encoding="utf-8"
    )
    assert 'xcrun --sdk macosx --find clang' in build_script
    assert 'host_sdk="$(xcrun --sdk macosx --show-sdk-path)"' in build_script
    assert 'export CC_FOR_BUILD="env -u SDKROOT $host_clang -isysroot $host_sdk"' in build_script
    assert 'export WEARCORE_QEMU_SOURCE_ROOT="$repo_root"' in build_script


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
    print("UTM build patch tests passed")


if __name__ == "__main__":
    main()
