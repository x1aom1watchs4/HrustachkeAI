#!/usr/bin/env python3
"""Integrate the WearCore legacy Goldfish devices into a QEMU source checkout."""
from pathlib import Path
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
}
for source, target in copies.items():
    destination = qemu / target
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text((repo / source).read_text())

def insert_once(path: Path, needle: str, addition: str) -> None:
    data = path.read_text()
    if addition.strip() in data:
        return
    if needle not in data:
        raise SystemExit(f"expected integration anchor missing in {path}: {needle!r}")
    path.write_text(data.replace(needle, needle + addition, 1))

insert_once(qemu / "hw/intc/meson.build",
            "system_ss.add(files('intc.c'))\n",
            "system_ss.add(when: 'CONFIG_GOLDFISH_WEAR', if_true: files('goldfish_legacy_pic.c'))\n")
insert_once(qemu / "hw/intc/Kconfig",
            "config GOLDFISH_PIC\n    bool\n",
            "\nconfig GOLDFISH_WEAR\n    bool\n")
insert_once(qemu / "hw/timer/meson.build",
            "system_ss.add(when: 'CONFIG_A9_GTIMER', if_true: files('a9gtimer.c'))\n",
            "system_ss.add(when: 'CONFIG_GOLDFISH_WEAR', if_true: files('goldfish_legacy_timer.c'))\n")
insert_once(qemu / "hw/timer/Kconfig",
            "config ARM_TIMER\n    bool\n    select PTIMER\n",
            "\nconfig GOLDFISH_WEAR\n    bool\n")
insert_once(qemu / "hw/arm/meson.build",
            "arm_ss.add(files('boot.c'))\n",
            "arm_ss.add(when: 'CONFIG_GOLDFISH_WEAR', if_true: files('goldfish_wear.c'))\n")
insert_once(qemu / "hw/arm/Kconfig",
            "config ARM_VIRT\n",
            "config GOLDFISH_WEAR\n    bool\n    default y\n    depends on TCG && ARM\n    select GOLDFISH_TTY\n\n")
board_src = repo / "engine/qemu/goldfish_wear.c"
board_dst = qemu / "hw/arm/goldfish_wear.c"
board_dst.write_text(board_src.read_text())
print("Integrated WearCore legacy Goldfish PIC/timer and ARM board source.")
