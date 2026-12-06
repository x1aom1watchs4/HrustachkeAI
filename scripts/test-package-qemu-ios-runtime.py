#!/usr/bin/env python3
"""Regression tests for package-qemu-ios-runtime.py."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).with_name("package-qemu-ios-runtime.py")
SPEC = importlib.util.spec_from_file_location("package_qemu_ios_runtime", SCRIPT)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class RuntimePackagerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.sysroot = self.root / "sysroot"
        self.sysroot.mkdir()
        self.source = self.root / "libqemu-arm-softmmu.dylib"
        self.glib = self.sysroot / "libglib-2.0.0.dylib"
        self.intl = self.sysroot / "libintl.8.dylib"
        self.unused = self.sysroot / "libunused.dylib"
        for path in (self.source, self.glib, self.intl, self.unused):
            path.write_bytes(b"fixture")
        self.output = self.root / "package"
        self.calls = []
        self.dep_map = {
            str(self.source.resolve()): [
                "@rpath/libglib-2.0.0.dylib",
                "/usr/lib/libSystem.B.dylib",
            ],
            str(self.glib.resolve()): [
                "@rpath/libintl.8.dylib",
            ],
            str(self.intl.resolve()): [],
        }

        def fake_run(*args):
            self.calls.append(args)
            if args[0] == "otool":
                binary_path = Path(args[-1])
                binary = str(binary_path.resolve())
                # The packager invokes otool on copies in its output folder.
                # Resolve those paths back to the original fixture binaries.
                if binary not in self.dep_map:
                    candidate = str((self.sysroot / binary_path.name).resolve())
                    if candidate in self.dep_map:
                        binary = candidate
                    elif binary_path.name == self.source.name:
                        binary = str(self.source.resolve())
                if binary not in self.dep_map:
                    raise AssertionError(f"unexpected otool target in test: {binary_path}")
                install_id = f"@rpath/{binary_path.name}"
                return (
                    "binary:\n"
                    f"\t{install_id} (compatibility version 1.0.0, current version 1.0.0)\n"
                    + "".join(
                        f"\t{dep} (compatibility version 1.0.0, current version 1.0.0)\n"
                        for dep in self.dep_map[binary]
                    )
                )
            if args[0] == "lipo":
                return "arm64"
            return ""

        self.fake_run = fake_run

    def test_packages_only_transitive_arm64_dependencies(self):
        with patch.object(MODULE.shutil, "which", return_value="/mock/tool"), patch.object(
            MODULE, "run", side_effect=self.fake_run
        ):
            MODULE.package(self.source, self.sysroot, self.output)

        self.assertTrue((self.output / self.source.name).is_file())
        self.assertTrue((self.output / "lib" / self.glib.name).is_file())
        self.assertTrue((self.output / "lib" / self.intl.name).is_file())
        self.assertFalse((self.output / "lib" / self.unused.name).exists())
        manifest = (self.output / "RuntimeManifest.txt").read_text()
        self.assertIn("@rpath/libintl.8.dylib", manifest)
        self.assertTrue(any("install_name_tool" == call[0] and "-change" in call for call in self.calls))
        self.assertGreaterEqual(
            sum(1 for call in self.calls if call[0] == "install_name_tool"
                and "-add_rpath" in call and "@loader_path" in call),
            3,
        )

    def test_deduplicates_identical_qemu_runtime_dependency(self):
        duplicate = self.sysroot / self.source.name
        duplicate.write_bytes(self.source.read_bytes())
        self.dep_map[str(self.source.resolve())] = [
            "@rpath/" + self.source.name,
            "/usr/lib/libSystem.B.dylib",
        ]
        self.dep_map[str(duplicate.resolve())] = []
        with patch.object(MODULE.shutil, "which", return_value="/mock/tool"), patch.object(
            MODULE, "run", side_effect=self.fake_run
        ):
            MODULE.package(self.source, self.sysroot, self.output)

        self.assertTrue((self.output / self.source.name).is_file())
        self.assertFalse((self.output / "lib" / self.source.name).exists())
        manifest = (self.output / "RuntimeManifest.txt").read_text()
        self.assertIn("deduplicated identical QEMU runtime dependency", manifest)
        self.assertIn("deduplicated identical QEMU runtime dependency: @rpath/libqemu-arm-softmmu.dylib", manifest)

    def test_ignores_own_install_id_when_sysroot_has_same_name(self):
        # The sysroot may contain a different file with the same basename.
        # The source dylib's LC_ID_DYLIB is metadata, not a dependency.
        duplicate = self.sysroot / self.source.name
        duplicate.write_bytes(b"different binary")
        with patch.object(MODULE.shutil, "which", return_value="/mock/tool"), patch.object(
            MODULE, "run", side_effect=self.fake_run
        ):
            MODULE.package(self.source, self.sysroot, self.output)

        self.assertTrue((self.output / self.source.name).is_file())
        self.assertFalse((self.output / "lib" / self.source.name).exists())
        manifest = (self.output / "RuntimeManifest.txt").read_text()
        self.assertNotIn("collision", manifest)

    def test_packages_aarch64_runtime_into_its_own_dependency_closure(self):
        aarch64_source = self.root / "libqemu-aarch64-softmmu.dylib"
        aarch64_source.write_bytes(b"aarch64 fixture")
        self.source = aarch64_source
        self.dep_map = {
            str(self.source.resolve()): [
                "@rpath/libglib-2.0.0.dylib",
                "/usr/lib/libSystem.B.dylib",
            ],
            str(self.glib.resolve()): ["@rpath/libintl.8.dylib"],
            str(self.intl.resolve()): [],
        }
        output = self.root / "aarch64-runtime"

        with patch.object(MODULE.shutil, "which", return_value="/mock/tool"), patch.object(
            MODULE, "run", side_effect=self.fake_run
        ):
            MODULE.package(self.source, self.sysroot, output)

        self.assertTrue((output / "libqemu-aarch64-softmmu.dylib").is_file())
        self.assertTrue((output / "lib" / self.glib.name).is_file())
        self.assertTrue((output / "lib" / self.intl.name).is_file())
        self.assertFalse((output / "lib" / "libqemu-arm-softmmu.dylib").exists())
        self.assertIn(
            "QEMU AArch64 Ranchu guest runtime",
            (output / "RuntimeManifest.txt").read_text(),
        )

    def test_rejects_unresolved_dependency(self):
        self.dep_map[str(self.source.resolve())] = ["@rpath/libmissing.dylib"]
        with patch.object(MODULE.shutil, "which", return_value="/mock/tool"), patch.object(
            MODULE, "run", side_effect=self.fake_run
        ):
            with self.assertRaises(FileNotFoundError):
                MODULE.package(self.source, self.sysroot, self.output)


if __name__ == "__main__":
    unittest.main()
