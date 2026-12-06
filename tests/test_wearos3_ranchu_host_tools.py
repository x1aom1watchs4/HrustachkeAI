from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
INSPECTOR = REPO_ROOT / "scripts" / "inspect-wearos3-package.py"
BOOTSTRAP = REPO_ROOT / "scripts" / "bootstrap-aosp-ranchu-host.sh"

REQUIRED_FILES = (
    "kernel-ranchu", "ramdisk.img", "system.img", "vendor.img", "userdata.img",
    "encryptionkey.img", "advancedFeatures.ini", "build.prop", "source.properties",
    "VerifiedBootParams.textproto", "NOTICE.txt",
)


class WearOS3PackageTests(unittest.TestCase):
    def make_package(self, root: Path) -> None:
        root.mkdir(parents=True, exist_ok=True)
        for name in REQUIRED_FILES:
            (root / name).write_bytes(b"fixture")
        (root / "source.properties").write_text(
            "AndroidVersion.ApiLevel=30\nSystemImage.Abi=arm64-v8a\n"
            "SystemImage.TagId=android-wear\nSystemImage.TagDisplay=Wear OS 3\n",
            encoding="utf-8",
        )
        (root / "build.prop").write_text(
            "ro.build.version.sdk=30\nro.product.cpu.abi=arm64-v8a\n"
            "ro.build.version.release=11\n",
            encoding="utf-8",
        )

    def run_inspector(self, package: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["python3", str(INSPECTOR), str(package)],
            check=False, capture_output=True, text=True,
        )

    def test_valid_package_and_recursive_data_listing(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            package = Path(temporary) / "wear"
            self.make_package(package)
            nested = package / "data" / "misc" / "emulator" / "config"
            nested.mkdir(parents=True)
            (nested / "radioconfig.xml").write_text("<config/>", encoding="utf-8")
            result = self.run_inspector(package)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("Package valid: yes", result.stdout)
            self.assertIn("data/: 1 regular files", result.stdout)

    def test_missing_required_guest_asset_fails(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            package = Path(temporary) / "wear"
            self.make_package(package)
            (package / "vendor.img").unlink()
            result = self.run_inspector(package)
            self.assertEqual(result.returncode, 1)
            self.assertIn("missing required file: vendor.img", result.stdout)

    def test_wrong_package_identity_fails(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            package = Path(temporary) / "wear"
            self.make_package(package)
            (package / "source.properties").write_text(
                "AndroidVersion.ApiLevel=29\nSystemImage.Abi=x86_64\n"
                "SystemImage.TagId=android-wear\nSystemImage.TagDisplay=Wear OS 3\n",
                encoding="utf-8",
            )
            result = self.run_inspector(package)
            self.assertEqual(result.returncode, 1)
            self.assertIn("expected '30'", result.stdout)
            self.assertIn("expected 'arm64-v8a'", result.stdout)


class RanchuBootstrapTests(unittest.TestCase):
    def test_bootstrap_syncs_inside_checkout_and_verifies_machine(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fake_bin = root / "bin"
            fake_bin.mkdir()
            aosp = root / "aosp"
            fake_repo = fake_bin / "repo"
            fake_repo.write_text(
                r"""#!/usr/bin/env bash
set -euo pipefail
case "$1" in
  init) mkdir -p .repo ;;
  sync)
    if [[ "$PWD" != "$EXPECTED_AOSP_DIR" ]]; then
      echo "repo sync executed from the wrong directory: $PWD" >&2
      exit 81
    fi
    QEMU="$PWD/external/qemu"
    mkdir -p "$QEMU/android" "$QEMU/objs/distribution/emulator/lib64" "$QEMU/objs/distribution/emulator/qemu/linux-x86_64"
    cat > "$QEMU/android/rebuild.sh" <<'BUILD'
#!/usr/bin/env bash
set -euo pipefail
ENGINE="objs/distribution/emulator/qemu/linux-x86_64/qemu-system-aarch64"
cat > "$ENGINE" <<'ENGINE_SCRIPT'
#!/usr/bin/env bash
if [[ "$1" == "-machine" && "$2" == "help" ]]; then
  case "${LD_LIBRARY_PATH:-}" in
    *"$EXPECTED_LIB_DIR"*) ;;
    *) echo "Android runtime library path was not configured" >&2; exit 91 ;;
  esac
  echo "Supported machines: ranchu"
  exit 0
fi
exit 1
ENGINE_SCRIPT
chmod +x "$ENGINE"
touch objs/distribution/emulator/emulator
chmod +x objs/distribution/emulator/emulator
BUILD
    chmod +x "$QEMU/android/rebuild.sh"
    ;;
  *) echo "unexpected fake repo command: $*" >&2; exit 82 ;;
esac
""",
                encoding="utf-8",
            )
            fake_repo.chmod(0o755)
            env = os.environ.copy()
            env["PATH"] = f"{fake_bin}{os.pathsep}{env.get('PATH', '')}"
            env["EXPECTED_AOSP_DIR"] = str(aosp)
            env["EXPECTED_LIB_DIR"] = str(
                aosp / "external/qemu/objs/distribution/emulator/lib64"
            )
            result = subprocess.run(
                ["bash", str(BOOTSTRAP), str(aosp), "2"],
                check=False, capture_output=True, text=True, env=env,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("Ranchu ARM64 host engine verified", result.stdout)
            expected = aosp / "external/qemu/objs/distribution/emulator/qemu/linux-x86_64/qemu-system-aarch64"
            self.assertEqual(
                (aosp / "ranchu-qemu-system-aarch64.path").read_text(encoding="utf-8").strip(),
                str(expected),
            )
            self.assertIn(
                "verified_machine=ranchu",
                (aosp / "ranchu-build-info.txt").read_text(encoding="utf-8"),
            )


if __name__ == "__main__":
    unittest.main()
