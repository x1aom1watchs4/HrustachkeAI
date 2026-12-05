from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "probe-wearos3-avd.py"
SPEC = importlib.util.spec_from_file_location("wearos3_avd_probe", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
PROBE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PROBE)

REQUIRED_FILES = (
    "kernel-ranchu", "ramdisk.img", "system.img", "vendor.img",
    "userdata.img", "encryptionkey.img",
)


class WearOS3AVDConfigTests(unittest.TestCase):
    def make_avd(self, root: Path) -> tuple[Path, Path]:
        sdk = root / "sdk"
        image = sdk / "system-images" / "android-30" / "android-wear" / "arm64-v8a"
        image.mkdir(parents=True)
        for name in REQUIRED_FILES:
            (image / name).write_bytes(b"fixture")
        (image / "source.properties").write_text(
            "AndroidVersion.ApiLevel=30\nSystemImage.Abi=arm64-v8a\n"
            "SystemImage.TagId=android-wear\nSystemImage.TagDisplay=Wear OS 3\n",
            encoding="utf-8",
        )
        avd = root / "avd" / "WearOS3_API30_ARM64.avd"
        avd.mkdir(parents=True)
        config = avd / "config.ini"
        config.write_text(
            "abi.type=arm64-v8a\n"
            "tag.id=android-wear\n"
            "image.sysdir.1=system-images/android-30/android-wear/arm64-v8a/\n",
            encoding="utf-8",
        )
        return sdk, config

    def test_accepts_matching_wear_os_3_avd(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            sdk, config = self.make_avd(Path(temporary))
            result = PROBE.validate_avd_config(config, sdk)
            self.assertEqual(result["api_level"], "30")
            self.assertEqual(result["abi"], "arm64-v8a")
            self.assertEqual(result["tag"], "Wear OS 3")

    def test_rejects_wrong_abi(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            sdk, config = self.make_avd(Path(temporary))
            config.write_text(
                "abi.type=x86_64\ntag.id=android-wear\n"
                "image.sysdir.1=system-images/android-30/android-wear/arm64-v8a/\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "ABI must be arm64-v8a"):
                PROBE.validate_avd_config(config, sdk)

    def test_rejects_wrong_system_image_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            sdk, config = self.make_avd(Path(temporary))
            image_properties = (
                sdk / "system-images" / "android-30" / "android-wear"
                / "arm64-v8a" / "source.properties"
            )
            image_properties.write_text(
                "AndroidVersion.ApiLevel=30\nSystemImage.Abi=x86_64\n"
                "SystemImage.TagId=android-wear\nSystemImage.TagDisplay=Wear OS 3\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "SystemImage.Abi"):
                PROBE.validate_avd_config(config, sdk)


if __name__ == "__main__":
    unittest.main()
