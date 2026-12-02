#!/usr/bin/env python3
"""Check QEMU 9.2/10 Property-array migration in the Goldfish integration."""

from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
INTEGRATOR = ROOT / "scripts" / "integrate-qemu-goldfish.py"
PROPERTY_SOURCES = (
    "hw/display/goldfish_legacy_fb.c",
    "hw/misc/goldfish_legacy_mmc.c",
    "hw/misc/goldfish_legacy_nand.c",
)


def make_qemu_fixture(root: Path, legacy_property_api: bool) -> None:
    files = {
        "include/hw/qdev-properties.h": (
            "#define DEFINE_PROP_END_OF_LIST() { 0 }\n"
            if legacy_property_api
            else "/* QEMU 10 explicit property-array length API */\n"
        ),
        "hw/arm/meson.build": "arm_ss.add(files('boot.c'))\n",
        "hw/arm/Kconfig": "config ARM_VIRT\n    bool\n",
        "hw/intc/meson.build": "system_ss.add(files('intc.c'))\n",
        "hw/timer/meson.build": (
            "system_ss.add(when: 'CONFIG_A9_GTIMER', if_true: files('a9gtimer.c'))\n"
        ),
        "hw/misc/meson.build": (
            "system_ss.add(when: 'CONFIG_EDU', if_true: files('edu.c'))\n"
        ),
        "hw/input/meson.build": "system_ss.add(files('hid.c'))\n",
        "hw/display/meson.build": (
            "system_ss.add(when: 'CONFIG_FRAMEBUFFER', if_true: files('framebuffer.c'))\n"
        ),
    }
    if not legacy_property_api:
        files.update({
            "include/system/block-backend.h": "/* QEMU 10 moved header */\\n",
            "include/system/qtest.h": "/* QEMU 10 moved header */\\n",
            "include/system/system.h": "/* QEMU 10 moved header */\\n",
        })
    for relative, content in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")


def run_integration(qemu: Path) -> None:
    result = subprocess.run(
        [sys.executable, str(INTEGRATOR), str(qemu), str(ROOT)],
        check=False,
        text=True,
        capture_output=True,
    )
    if result.returncode != 0:
        raise RuntimeError(
            "Goldfish integration failed\\n"
            f"stdout:\\n{result.stdout}\\n"
            f"stderr:\\n{result.stderr}"
        )


def test_qemu_9_2_keeps_legacy_terminators() -> None:
    with tempfile.TemporaryDirectory() as temporary:
        qemu = Path(temporary) / "qemu"
        make_qemu_fixture(qemu, legacy_property_api=True)
        run_integration(qemu)
        for relative in PROPERTY_SOURCES:
            source = (qemu / relative).read_text(encoding="utf-8")
            assert "DEFINE_PROP_END_OF_LIST()" in source, relative

        legacy_headers = {
            "hw/misc/goldfish_legacy_nand.c": ("sysemu/block-backend.h", "system/block-backend.h"),
            "hw/misc/goldfish_legacy_mmc.c": ("sysemu/block-backend.h", "system/block-backend.h"),
            "hw/misc/goldfish_legacy_bus.c": ("sysemu/qtest.h", "system/qtest.h"),
            "hw/arm/goldfish_wear.c": ("sysemu/sysemu.h", "system/system.h"),
        }
        for relative, (legacy_header, moved_header) in legacy_headers.items():
            source = (qemu / relative).read_text(encoding="utf-8")
            assert f'#include "{legacy_header}"' in source, relative
            assert f'#include "{moved_header}"' not in source, relative


def test_qemu_10_strips_legacy_terminators_from_copies() -> None:
    with tempfile.TemporaryDirectory() as temporary:
        qemu = Path(temporary) / "qemu"
        make_qemu_fixture(qemu, legacy_property_api=False)
        run_integration(qemu)
        for relative in PROPERTY_SOURCES:
            source = (qemu / relative).read_text(encoding="utf-8")
            assert "DEFINE_PROP_END_OF_LIST()" not in source, relative
            assert "static const Property " in source, relative
            assert "static Property " not in source, relative

        moved_headers = {
            "hw/misc/goldfish_legacy_nand.c": ("system/block-backend.h", "sysemu/block-backend.h"),
            "hw/misc/goldfish_legacy_mmc.c": ("system/block-backend.h", "sysemu/block-backend.h"),
            "hw/misc/goldfish_legacy_bus.c": ("system/qtest.h", "sysemu/qtest.h"),
            "hw/arm/goldfish_wear.c": ("system/system.h", "sysemu/sysemu.h"),
        }
        for relative, (moved_header, legacy_header) in moved_headers.items():
            source = (qemu / relative).read_text(encoding="utf-8")
            assert f'#include "{moved_header}"' in source, relative
            assert f'#include "{legacy_header}"' not in source, relative

        # The repository's QEMU 9.2 source templates remain untouched.
        for relative in (
            "engine/qemu/goldfish_legacy_fb.c",
            "engine/qemu/goldfish_legacy_mmc.c",
            "engine/qemu/goldfish_legacy_nand.c",
        ):
            source = (ROOT / relative).read_text(encoding="utf-8")
            assert "DEFINE_PROP_END_OF_LIST()" in source, relative
            assert "static Property " in source, relative
            assert "static const Property " not in source, relative


def main() -> None:
    test_qemu_9_2_keeps_legacy_terminators()
    test_qemu_10_strips_legacy_terminators_from_copies()
    print("QEMU 9.2/10 Goldfish property migration tests passed")


if __name__ == "__main__":
    main()
