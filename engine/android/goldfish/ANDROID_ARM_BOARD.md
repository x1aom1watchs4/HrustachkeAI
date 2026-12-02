# Legacy Android ARM Goldfish board reference

This document records the classic Android ARM Goldfish machine contract and the evidence used for the portable descriptor. The descriptor is **not** a QEMU MachineState and does not boot a CPU or guest kernel.

## Fixed hardware map

The historical AOSP `hw/android_arm.c` initializes a 32-bit ARM board with:

| Component | MMIO base | IRQ |
|---|---:|---:|
| Goldfish interrupt controller | `0xff000000` | parent CPU IRQ and FIQ |
| Goldfish device bus | `0xff001000` | 1 |
| Goldfish TTY / serial 0 | `0xff002000` | 4 |
| Goldfish timer | `0xff003000` | 3 |
| Goldfish audio | `0xff004000` | optional, fixed base |
| Goldfish MMC slot 0 (ID 0) | `0xff005000` | allocated IRQ 12 on two-slot ARM setup |
| Goldfish memlog | `0xff006000` | none |
| Goldfish MMC slot 1 (ID 1) | `0xff007000` | allocated IRQ 13 on two-slot ARM setup |
| Goldfish device allocation window | `0xff010000` .. `0xff800000` | base IRQ 10, 22 slots |

The fixed addresses and initialization order are taken from AOSP's classic ARM board implementation. In its two-slot variant, the dynamic allocator begins at base `0xff010000` and IRQ 10. Timer is registered first at its fixed address/IRQ, then RTC receives `0xff010000`/IRQ 10; framebuffer receives `0xff011000`/IRQ 11; MMC slots keep their fixed bases and consume IRQs 12 and 13; events receives `0xff012000`/IRQ 14; NAND receives `0xff013000` and has no IRQ line in this board descriptor. The QEMU pipe device is registered after NAND at `0xff014000`/IRQ 15 in the later classic-emulator board implementation. Optional NICs or battery devices can change dynamic allocation order and therefore are intentionally not enabled in the WearCore board.

The generic legacy board model retains `arm926` as its ARMv5 fallback, configures one CPU, maps RAM from guest physical address zero, and passes Linux machine ID **1441** to the ARM boot helper. The inspected Wear API 20 package is `armeabi-v7a`; historical Android Emulator CPU selection chooses `cortex-a8` for that ABI, so the QEMU `goldfish-wear` machine deliberately overrides the generic fallback and defaults to Cortex-A8. The timer at `0xff003000` follows the legacy 0x00/0x04 time read, 0x08/0x0c alarm programming, 0x10 clear-interrupt and 0x14 clear-alarm protocol. A separate Goldfish RTC is registered dynamically by the legacy timer/RTC initialization helper. The exact Wear kernel source/configuration and CPU acceptance remain open until a guest boot is observed.

## Repository implementation

- `goldfish_legacy_board.h/.c` describes and validates the eight fixed MMIO entries, dynamic IRQ sentinel, allocation window, machine ID, and historical CPU defaults.
- `test_goldfish_legacy_board.c` verifies the fixed addresses, IRQ assignments and defaults.
- `goldfish_bus.c` models dynamic device enumeration and rejects overlapping MMIO windows.
- `goldfish_fb.c` and `goldfish_interrupt.c` model selected device protocols independently.

These are portable C contract models. The separate QEMU `goldfish-wear` machine now instantiates host-side devices, but its fixed IRQ assignments and overall API 20 kernel compatibility still need guest validation.

## QEMU integration status

The host QEMU machine now mirrors the two-slot classic ARM layout: MMC slot 0 at `0xff005000`/ID 0/IRQ 12 and slot 1 at `0xff007000`/ID 1/IRQ 13. Both slots are enumerated even without media; `wear-sdcard` and `wear-sdcard2` attach optional raw sector images. The dynamic device map is RTC `0xff010000`/IRQ 10, framebuffer `0xff011000`/IRQ 11, events `0xff012000`/IRQ 14, NAND `0xff013000` with no IRQ, and qemu_pipe `0xff014000`/IRQ 15. QEMU qtests assert enumeration metadata, empty-slot state, and slot-0 sector read/write. Exact API 20 kernel acceptance is still unverified.

## QEMU integration decision

AOSP documents the classic emulator as a heavily modified QEMU 1.10-based codebase under `android/qemu1`; its legacy ARM board and Goldfish devices are not a drop-in patch for stock QEMU 9.2. The current QEMU 9.2 ARM build is a host-side engine build and qtest target. It does not by itself prove Goldfish compatibility or Android guest boot.

The next integration path must be chosen deliberately:

1. Build and test a compatible, licensed legacy AOSP QEMU1 target in a reproducible host environment, or implement a complete modern QEMU machine by adapting the documented legacy hardware protocols.
2. Instantiate RAM, a matching ARM CPU, PIC, bus, TTY, timer/RTC, fixed MMC/audio/memlog devices and dynamic framebuffer/events devices.
3. Connect all device IRQs through the Goldfish PIC to the CPU.
4. Implement the correct ARM boot protocol, command line and machine ID.
5. Boot a matching API 20 kernel and verify serial logs and peripheral discovery before integrating the runtime into the iOS app.

## Upstream references

- [AOSP historical Android ARM machine source](https://android.googlesource.com/platform/external/qemu/+/eclair-release/hw/android_arm.c)
- [AOSP Goldfish virtual hardware specification](https://android.googlesource.com/platform/external/qemu/+/master/docs/GOLDFISH-VIRTUAL-HARDWARE.TXT)
- [AOSP classic emulator source layout and QEMU1 notes](https://android.googlesource.com/platform/external/qemu/+/emu-master-dev/android/docs/DEVELOPMENT.md)
- [AOSP Goldfish MMC implementation](https://android.googlesource.com/platform/external/qemu/+/c973b058ebe38bb585a9a6026e39519db1f91c33/hw/goldfish_mmc.c)
