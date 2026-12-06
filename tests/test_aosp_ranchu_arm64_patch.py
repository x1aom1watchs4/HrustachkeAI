from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATCH_SCRIPT = ROOT / "scripts" / "patch-aosp-ranchu-arm64-x86_64.py"
SPEC = importlib.util.spec_from_file_location("aosp_ranchu_arm64_patch", PATCH_SCRIPT)
assert SPEC is not None and SPEC.loader is not None
PATCH = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PATCH)

AOSP_FIXTURE = """static void example() {
    const std::string sarch(avdarch);
    #ifdef __x86_64__
    if (sarch == "arm64" && apiLevel >= 28) {
        APANIC("Avd's CPU Architecture '%s' is not supported by the "
               "QEMU2 emulator on x86_64 host.\\n",
               avdarch);
    }
    #endif
}
static const struct {
    const char* arch;
    const char* qemuArch;
    const char* qemuArch64;
} kQemuArchs[] = {
    #ifdef __aarch64__
    {"arm64", "aarch64", "aarch64"},
    #endif
    #ifdef __x86_64__
    {"x86", "i386", "x86_64"},
    {"x86_64", "x86_64", "x86_64"},
    #endif
};
"""


class RanchuArm64PatchTests(unittest.TestCase):
    def test_patch_removes_host_guard_and_adds_arm64_mapping(self) -> None:
        patched, changed = PATCH.transform_source(AOSP_FIXTURE)
        self.assertTrue(changed)
        self.assertNotIn('if (sarch == "arm64" && apiLevel >= 28)', patched)
        self.assertIn('{"arm64", "aarch64", "aarch64"},', patched)
        self.assertIn('{"x86_64", "x86_64", "x86_64"},', patched)

    def test_patch_is_idempotent(self) -> None:
        once, changed_once = PATCH.transform_source(AOSP_FIXTURE)
        twice, changed_twice = PATCH.transform_source(once)
        self.assertTrue(changed_once)
        self.assertFalse(changed_twice)
        self.assertEqual(once, twice)

    def test_partial_patch_is_rejected(self) -> None:
        partial = AOSP_FIXTURE.replace(
            '{"x86", "i386", "x86_64"},',
            '{"arm64", "aarch64", "aarch64"},\n    {"x86", "i386", "x86_64"},',
        )
        with self.assertRaises(PATCH.PatchError):
            PATCH.transform_source(partial)

    def test_unrecognized_source_is_not_modified(self) -> None:
        source = "int main() { return 0; }\n"
        with self.assertRaises(PATCH.PatchError):
            PATCH.transform_source(source)

    def test_cli_patch_creates_backup_and_preserves_original(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            qemu = Path(temporary)
            source = qemu / "android" / "emulator" / "main-emulator.cpp"
            source.parent.mkdir(parents=True)
            source.write_text(AOSP_FIXTURE, encoding="utf-8")

            self.assertTrue(PATCH.patch_source(source, apply=True))
            backup = source.with_name(source.name + ".wearcore-original")
            self.assertEqual(backup.read_text(encoding="utf-8"), AOSP_FIXTURE)
            self.assertIn('{"arm64", "aarch64", "aarch64"},', source.read_text(encoding="utf-8"))
            self.assertFalse(PATCH.patch_source(source, apply=True))
    
    def test_dry_run_does_not_change_source_or_create_backup(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            qemu = Path(temporary)
            source = qemu / "android" / "emulator" / "main-emulator.cpp"
            source.parent.mkdir(parents=True)
            source.write_text(AOSP_FIXTURE, encoding="utf-8")

            self.assertTrue(PATCH.patch_source(source, apply=False))
            self.assertEqual(source.read_text(encoding="utf-8"), AOSP_FIXTURE)
            self.assertFalse(source.with_name(source.name + ".wearcore-original").exists())

if __name__ == "__main__":
    unittest.main()
