#!/usr/bin/env python3
"""Unit tests for the dual-architecture iOS QEMU app-bundle verifier."""
from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "test-qemu-ios-runtime-bundle.py"
SPEC = importlib.util.spec_from_file_location("qemu_runtime_bundle_verifier", SCRIPT)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class RuntimeBundleVerifierTests(unittest.TestCase):
    def make_app(self, root: Path) -> Path:
        app = root / "HrustachkeAI.app"
        frameworks = app / "Frameworks"
        aarch64 = frameworks / "AArch64"
        aarch64.mkdir(parents=True)
        (app / "HrustachkeAI").write_bytes(b"fixture-executable")
        (frameworks / "libqemu-arm-softmmu.dylib").write_bytes(b"arm32-qemu")
        (frameworks / "libarm32-dep.dylib").write_bytes(b"arm32-dependency")
        (aarch64 / "libqemu-aarch64-softmmu.dylib").write_bytes(b"aarch64-qemu")
        (aarch64 / "libaarch64-dep.dylib").write_bytes(b"aarch64-dependency")
        cache = app / "cache.img"
        with cache.open("wb") as stream:
            stream.truncate(64 * 1024 * 1024)
            stream.seek(1080)
            stream.write(bytes((0x53, 0xEF)))
        return app

    def fake_runtime_tools(self, path: Path) -> None:
        original_verify_arm64 = MODULE.verify_arm64
        original_verify_entrypoints = MODULE.verify_qemu_entrypoints

        def verify_arm64(binary: Path) -> None:
            if not binary.is_file():
                raise FileNotFoundError(binary)

        def verify_entrypoints(binary: Path) -> None:
            if "qemu-" in binary.name:
                return

        def fake_rpaths(binary: Path) -> set[str]:
            if binary.name == "HrustachkeAI":
                return {"@executable_path/Frameworks"}
            return {"@loader_path"}

        def fake_load_names(binary: Path) -> list[str]:
            name = binary.name
            if name == "libqemu-arm-softmmu.dylib":
                return [
                    "@rpath/libqemu-arm-softmmu.dylib",
                    "@rpath/libarm32-dep.dylib",
                    "/usr/lib/libSystem.B.dylib",
                ]
            if name == "libarm32-dep.dylib":
                return ["@rpath/libarm32-dep.dylib"]
            if name == "libqemu-aarch64-softmmu.dylib":
                return [
                    "@rpath/libqemu-aarch64-softmmu.dylib",
                    "@rpath/libaarch64-dep.dylib",
                    "/usr/lib/libSystem.B.dylib",
                ]
            if name == "libaarch64-dep.dylib":
                return ["@rpath/libaarch64-dep.dylib"]
            return []

        self.enterContext(patch.object(MODULE, "verify_arm64", side_effect=verify_arm64))
        self.enterContext(patch.object(MODULE, "verify_qemu_entrypoints", side_effect=verify_entrypoints))
        self.enterContext(patch.object(MODULE, "rpaths", side_effect=fake_rpaths))
        self.enterContext(patch.object(MODULE, "load_names", side_effect=fake_load_names))

    def test_verifies_both_architecture_runtime_closures(self):
        with tempfile.TemporaryDirectory() as temp:
            app = self.make_app(Path(temp))
            self.fake_runtime_tools(app)
            self.assertEqual(MODULE.verify_bundle(app), 0)

    def test_rejects_missing_aarch64_runtime(self):
        with tempfile.TemporaryDirectory() as temp:
            app = self.make_app(Path(temp))
            (app / "Frameworks" / "AArch64" / "libqemu-aarch64-softmmu.dylib").unlink()
            with self.assertRaises(FileNotFoundError):
                MODULE.verify_bundle(app)

    def test_rejects_missing_aarch64_dependency(self):
        with tempfile.TemporaryDirectory() as temp:
            app = self.make_app(Path(temp))
            (app / "Frameworks" / "AArch64" / "libaarch64-dep.dylib").unlink()
            self.fake_runtime_tools(app)
            with self.assertRaisesRegex(RuntimeError, "unresolved bundled dependency"):
                MODULE.verify_bundle(app)


if __name__ == "__main__":
    unittest.main(verbosity=2)
