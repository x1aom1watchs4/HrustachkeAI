#!/usr/bin/env python3
"""Integrate the WearCore legacy Goldfish devices into a QEMU source checkout."""
from pathlib import Path
import re
import sys

if len(sys.argv) != 3:
    raise SystemExit("usage: integrate-qemu-goldfish.py QEMU_SOURCE REPO_ROOT")
qemu = Path(sys.argv[1]).resolve()
repo = Path(sys.argv[2]).resolve()
if not (qemu / "hw/arm/meson.build").is_file():
    raise SystemExit(f"not a QEMU source tree: {qemu}")

copies = {
    "engine/qemu/goldfish_legacy_pic.c": "hw/intc/goldfish_legacy_pic.c",
    "engine/qemu/goldfish_legacy_pic.h": "include/hw/intc/goldfish_legacy_pic.h",
    "engine/qemu/goldfish_legacy_timer.c": "hw/timer/goldfish_legacy_timer.c",
    "engine/qemu/goldfish_legacy_timer.h": "include/hw/timer/goldfish_legacy_timer.h",
    "engine/qemu/goldfish_legacy_rtc.c": "hw/timer/goldfish_legacy_rtc.c",
    "engine/qemu/goldfish_legacy_rtc.h": "include/hw/timer/goldfish_legacy_rtc.h",
    "engine/qemu/goldfish_legacy_bus.c": "hw/misc/goldfish_legacy_bus.c",
    "engine/qemu/goldfish_legacy_bus.h": "include/hw/misc/goldfish_legacy_bus.h",
    "engine/qemu/goldfish_legacy_nand.c": "hw/misc/goldfish_legacy_nand.c",
    "engine/qemu/goldfish_legacy_nand.h": "include/hw/misc/goldfish_legacy_nand.h",
    "engine/qemu/goldfish_legacy_mmc.c": "hw/misc/goldfish_legacy_mmc.c",
    "engine/qemu/goldfish_legacy_mmc.h": "include/hw/misc/goldfish_legacy_mmc.h",
    "engine/qemu/goldfish_legacy_pipe.c": "hw/misc/goldfish_legacy_pipe.c",
    "engine/qemu/goldfish_legacy_pipe.h": "include/hw/misc/goldfish_legacy_pipe.h",
    "engine/qemu/goldfish_ranchu_battery.c": "hw/misc/goldfish_ranchu_battery.c",
    "engine/qemu/goldfish_ranchu_battery.h": "include/hw/misc/goldfish_ranchu_battery.h",
    "engine/qemu/goldfish_legacy_fb.c": "hw/display/goldfish_legacy_fb.c",
    "engine/qemu/goldfish_legacy_fb.h": "include/hw/display/goldfish_legacy_fb.h",
    "engine/qemu/wearcore_framebuffer.h": "hw/display/wearcore_framebuffer.h",
    "engine/qemu/goldfish_legacy_events.c": "hw/input/goldfish_legacy_events.c",
    "engine/qemu/goldfish_legacy_events.h": "include/hw/input/goldfish_legacy_events.h",
    "engine/qemu/goldfish_wear.c": "hw/arm/goldfish_wear.c",
    "engine/qemu/goldfish_ranchu.c": "hw/arm/goldfish_ranchu.c",
}
for source, target in copies.items():
    destination = qemu / target
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text((repo / source).read_text())

# QEMU 10 removed DEFINE_PROP_END_OF_LIST() and changed
# device_class_set_props() to receive an explicit array length. Detect that
# API from qdev-properties.h (the macro is present in QEMU 9.2 but absent in
# the pinned UTM QEMU 10.0.12 headers), then adapt only the copied files.
properties_header = (qemu / "include/hw/qdev-properties.h").read_text()
if "DEFINE_PROP_END_OF_LIST" not in properties_header:
    for relative in (
        "hw/display/goldfish_legacy_fb.c",
        "hw/misc/goldfish_legacy_mmc.c",
        "hw/misc/goldfish_legacy_nand.c",
    ):
        destination = qemu / relative
        source = destination.read_text()
        updated, count = re.subn(
            r"(?m)^[ \t]*DEFINE_PROP_END_OF_LIST\(\),[ \t]*\n",
            "",
            source,
        )
        if count != 1:
            raise SystemExit(
                f"expected one legacy property-list sentinel in {relative}, found {count}"
            )
        updated, const_count = re.subn(
            r"(?m)^static Property (\w+_properties\[\]) =",
            r"static const Property \1 =",
            updated,
        )
        if const_count != 1:
            raise SystemExit(
                f"expected one mutable property array in {relative}, found {const_count}"
            )
        destination.write_text(updated)
        print(f"Adapted {relative} for QEMU 10 property-array API.")


# QEMU 10 moved several system headers from sysemu/ to system/.
# Apply this independently of the property-array API check: UTM's QEMU 10
# snapshot can retain compatibility macros while still moving these headers.
# Only the copied integration sources are modified; repository QEMU 9.2 files
# remain untouched.
header_moves = {
    "sysemu/block-backend.h": "system/block-backend.h",
    "sysemu/qtest.h": "system/qtest.h",
    "sysemu/sysemu.h": "system/system.h",
}
if (qemu / "include/system/block-backend.h").is_file():
    for target in copies.values():
        destination = qemu / target
        source = destination.read_text()
        updated = source
        for old_header, new_header in header_moves.items():
            updated = updated.replace(
                f'#include "{old_header}"',
                f'#include "{new_header}"',
            )
        if updated != source:
            destination.write_text(updated)
            print(f"Updated QEMU 10 system header includes in {target}.")


def insert_once(path: Path, needle: str, addition: str) -> None:
    data = path.read_text()
    if addition.strip() in data:
        return
    if needle not in data:
        raise SystemExit(f"expected integration anchor missing in {path}: {needle!r}")
    path.write_text(data.replace(needle, needle + addition, 1))


# The machine Kconfig symbol is defined once in hw/arm/Kconfig and consumed
# by the device and machine Meson source sets.
insert_once(qemu / "hw/intc/meson.build",
            "system_ss.add(files('intc.c'))\n",
            "system_ss.add(when: 'CONFIG_GOLDFISH_WEAR', if_true: files('goldfish_legacy_pic.c'))\n")
insert_once(qemu / "hw/timer/meson.build",
            "system_ss.add(when: 'CONFIG_A9_GTIMER', if_true: files('a9gtimer.c'))\n",
            "system_ss.add(when: 'CONFIG_GOLDFISH_WEAR', if_true: files('goldfish_legacy_timer.c', 'goldfish_legacy_rtc.c'))\n")
insert_once(qemu / "hw/misc/meson.build",
            "system_ss.add(when: 'CONFIG_EDU', if_true: files('edu.c'))\n",
            "system_ss.add(when: 'CONFIG_GOLDFISH_RANCHU_BATTERY', if_true: files('goldfish_ranchu_battery.c'))\n"
            "system_ss.add(when: 'CONFIG_GOLDFISH_RANCHU_PIPE', if_true: files('goldfish_legacy_pipe.c'))\n"
            "system_ss.add(when: 'CONFIG_GOLDFISH_WEAR', if_true: files('goldfish_legacy_bus.c', 'goldfish_legacy_nand.c', 'goldfish_legacy_mmc.c'))\n")
insert_once(qemu / "hw/arm/meson.build",
            "arm_ss.add(files('boot.c'))\n",
            "arm_ss.add(when: 'CONFIG_GOLDFISH_WEAR', if_true: files('goldfish_wear.c'))\n"
            "arm_ss.add(when: 'CONFIG_GOLDFISH_RANCHU', if_true: files('goldfish_ranchu.c'))\n")
insert_once(qemu / "hw/input/meson.build",
            "system_ss.add(files('hid.c'))\n",
            "system_ss.add(when: 'CONFIG_GOLDFISH_WEAR', if_true: files('goldfish_legacy_events.c'))\n"
            "system_ss.add(when: 'CONFIG_GOLDFISH_RANCHU', if_true: files('goldfish_legacy_events.c'))\n")
insert_once(qemu / "hw/display/meson.build",
            "system_ss.add(when: 'CONFIG_FRAMEBUFFER', if_true: files('framebuffer.c'))\n",
            "system_ss.add(when: 'CONFIG_GOLDFISH_WEAR', if_true: files('goldfish_legacy_fb.c'))\n"
            "system_ss.add(when: 'CONFIG_GOLDFISH_RANCHU', if_true: files('goldfish_legacy_fb.c'))\n")
insert_once(qemu / "hw/arm/Kconfig",
            "config ARM_VIRT\n",
            "config GOLDFISH_RANCHU_BATTERY\n    bool\n    default y\n    depends on TCG && (ARM || AARCH64)\n\n"+
            "config GOLDFISH_RANCHU_PIPE\n    bool\n    default y\n    depends on TCG && (ARM || AARCH64)\n\n"+
            "config GOLDFISH_RANCHU\n    bool\n    default y\n    depends on TCG && AARCH64\n    select ARM_GIC\n    select DEVICE_TREE\n    select PL011\n    select VIRTIO_MMIO\n\n"+
            "config GOLDFISH_WEAR\n    bool\n    default y\n    depends on TCG && ARM\n    select ARM_VIRT\n    select GOLDFISH_TTY\n\n")
print("Integrated WearCore legacy Goldfish PIC/timer/RTC/bus/NAND/MMC/pipe/framebuffer/events and ARM board sources.")
