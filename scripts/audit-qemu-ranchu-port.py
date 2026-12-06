#!/usr/bin/env python3
"""Audit QEMU 10's ARM virt board against the Android Ranchu board contract.

This is a source-compatibility audit, not a Ranchu implementation or guest boot
test. It reads the exact QEMU source tree used by the UTM host build and reports
the overlapping MMIO windows that have to be replaced by Android devices.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Dict, Tuple


RANCHU_MAP: Dict[str, Tuple[int, int, int]] = {
    # name: (base, size, SPI)
    "UART": (0x09000000, 0x1000, 1),
    "GOLDFISH_FB": (0x09010000, 0x0100, 2),
    "GOLDFISH_BATTERY": (0x09020000, 0x1000, 3),
    "GOLDFISH_AUDIO": (0x09030000, 0x0100, 4),
    "GOLDFISH_EVDEV": (0x09040000, 0x1000, 5),
    "GOLDFISH_PIPE": (0x0A010000, 0x2000, 6),
    "GOLDFISH_SYNC": (0x0A020000, 0x2000, 7),
    "MMIO": (0x0A000000, 0x0200, 16),
    "MEM": (0x40000000, 0, 0),
}
QEMU_SHARED = {
    "VIRT_GIC_DIST": 0x08000000,
    "VIRT_GIC_CPU": 0x08010000,
    "VIRT_UART0": 0x09000000,
    "VIRT_MMIO": 0x0A000000,
    "VIRT_MEM": 0x40000000,
}
QEMU_CONFLICTS = (
    ("VIRT_RTC", "GOLDFISH_FB", "QEMU RTC must be replaced with Goldfish FB"),
    ("VIRT_FW_CFG", "GOLDFISH_BATTERY", "fw_cfg must be moved or omitted before Goldfish battery can use this window"),
    ("VIRT_GPIO", "GOLDFISH_AUDIO", "QEMU GPIO must be replaced with Goldfish audio"),
    ("VIRT_UART1", "GOLDFISH_EVDEV", "the second PL011 must be replaced with Goldfish events"),
)


def fail(message: str) -> None:
    raise RuntimeError(message)


def parse_c_number(value: str) -> int:
    value = value.strip()
    if value == "GiB":
        return 1024 ** 3
    if value == "MiB":
        return 1024 ** 2
    if value.lower().startswith("0x"):
        return int(value, 16)
    if value.isdigit():
        return int(value)
    fail(f"unsupported C integer expression in QEMU virt memory map: {value!r}")
    raise AssertionError("unreachable")


def parse_map(source: str) -> Dict[str, Tuple[int, str]]:
    match = re.search(
        r"static\\s+const\\s+MemMapEntry\\s+base_memmap\\[\\]\\s*=\\s*\\{(?P<body>.*?)\\n\\};",
        source,
        re.DOTALL,
    )
    if not match:
        fail("could not locate QEMU hw/arm/virt.c base_memmap[]")
    entries: Dict[str, Tuple[int, str]] = {}
    pattern = re.compile(
        r"\\[(?P<name>VIRT_[A-Z0-9_]+)\\]\\s*=\\s*\\{\\s*"
        r"(?P<base>0x[0-9a-fA-F]+|GiB|[0-9]+)\\s*,\\s*"
        r"(?P<size>[^}]+?)\\s*\\}",
    )
    for item in pattern.finditer(match.group("body")):
        entries[item.group("name")] = (
            parse_c_number(item.group("base")),
            item.group("size").strip(),
        )
    if not entries:
        fail("QEMU virt memory map was found but no entries could be parsed")
    return entries


def parse_irqmap(source: str) -> Dict[str, int]:
    match = re.search(
        r"static\\s+const\\s+int\\s+a15irqmap\\[\\]\\s*=\\s*\\{(?P<body>.*?)\\n\\};",
        source,
        re.DOTALL,
    )
    if not match:
        fail("could not locate QEMU hw/arm/virt.c a15irqmap[]")
    return {
        item.group("name"): int(item.group("irq"))
        for item in re.finditer(
            r"\\[(?P<name>VIRT_[A-Z0-9_]+)\\]\\s*=\\s*(?P<irq>[0-9]+)",
            match.group("body"),
        )
    }


def extract_function(source: str, signature: str) -> str:
    start = source.find(signature)
    if start < 0:
        fail(f"could not locate QEMU function: {signature}")
    opening = source.find("{", start)
    if opening < 0:
        fail(f"function has no body: {signature}")
    depth = 0
    in_string = False
    escaped = False
    for index in range(opening, len(source)):
        char = source[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return source[start:index + 1]
    fail(f"unterminated function body: {signature}")
    raise AssertionError("unreachable")


def main() -> int:
    if len(sys.argv) != 2:
        print(f"Usage: {Path(sys.argv[0]).name} /path/to/qemu-source", file=sys.stderr)
        return 2

    qemu = Path(sys.argv[1]).resolve()
    virt_c = qemu / "hw/arm/virt.c"
    if not virt_c.is_file():
        print(f"ERROR: QEMU source tree is missing {virt_c}", file=sys.stderr)
        return 2

    try:
        source = virt_c.read_text(encoding="utf-8")
        memmap = parse_map(source)
        irqmap = parse_irqmap(source)
        machine_init = extract_function(source, "static void machvirt_init(MachineState *machine)")

        for key, expected in QEMU_SHARED.items():
            if key not in memmap:
                fail(f"QEMU virt map is missing {key}")
            actual = memmap[key][0]
            if actual != expected:
                fail(f"QEMU {key} base changed: expected 0x{expected:x}, got 0x{actual:x}")

        for qemu_key, ranchu_key, reason in QEMU_CONFLICTS:
            if qemu_key not in memmap:
                fail(f"QEMU virt map is missing conflict slot {qemu_key}")
            qemu_base = memmap[qemu_key][0]
            ranchu_base = RANCHU_MAP[ranchu_key][0]
            if qemu_base != ranchu_base:
                fail(
                    f"expected documented {qemu_key}/{ranchu_key} collision at "
                    f"0x{ranchu_base:x}, found QEMU base 0x{qemu_base:x}"
                )
            print(
                f"CONFLICT: {qemu_key} at 0x{qemu_base:08x} overlaps "
                f"Ranchu {ranchu_key} (0x{RANCHU_MAP[ranchu_key][1]:x} bytes); {reason}."
            )

        expected_irq = {
            "VIRT_UART0": 1,
            "VIRT_RTC": 2,
            "VIRT_GPIO": 7,
            "VIRT_UART1": 8,
            "VIRT_MMIO": 16,
        }
        for key, expected in expected_irq.items():
            if irqmap.get(key) != expected:
                fail(f"QEMU IRQ map changed for {key}: expected {expected}, got {irqmap.get(key)}")

        required_calls = (
            "create_fdt(vms)",
            "create_gic(vms, sysmem)",
            "create_rtc(vms)",
            "create_gpio_devices(vms, VIRT_GPIO, sysmem)",
            "create_uart(vms, VIRT_UART1",
            "create_virtio_devices(vms)",
            "create_fw_cfg(vms",
            "create_pcie(vms)",
            "create_platform_bus(vms)",
        )
        missing_calls = [call for call in required_calls if call not in machine_init]
        if missing_calls:
            fail("QEMU machvirt_init structure changed; re-audit before porting: " + ", ".join(missing_calls))

        print("SHARED: QEMU virt and Ranchu align on GICv2 MMIO, PL011 UART0, virtio-mmio base and RAM base.")
        print("IRQ: QEMU and Ranchu both start UART at SPI 1 and virtio-mmio at SPI 16.")
        print("RESERVED: Ranchu pipe and sync use 0x0a010000 and 0x0a020000, after the 32 x 0x200 virtio windows.")
        print("FDT: QEMU virt emits linux,dummy-virt; Ranchu must emit compatible=ranchu and firmware/android hardware=ranchu.")
        print("MIGRATION: retain a dedicated Ranchu init path; do not alias the stock virt machine.")
        print("PASS: QEMU source parsed and the Ranchu/QEMU 10 compatibility boundary is consistent.")
        print("LIMITATION: source audit only; it does not add Ranchu devices or boot an Android guest.")
        return 0
    except (OSError, UnicodeError, RuntimeError) as exc:
        print(f"FAIL: Ranchu/QEMU compatibility audit: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
