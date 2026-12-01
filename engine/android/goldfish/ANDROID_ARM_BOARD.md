# Legacy Android ARM Goldfish board reference

This document records the classic Android ARM Goldfish machine contract and the evidence used for the portable descriptor. The descriptor is **not** a QEMU MachineState and does not boot a CPU or guest kernel.

## Fixed hardware map

The historical AOSP `hw/android_arm.c` initializes a 32-bit ARM board with:

| Component | MMIO base | IRQ |
|---|---:|---:|
| Goldfish interrupt controller | `0xff000000` | parent CPU IRQ and FIQ |
| Goldfish device bus | `0xff001000` | 1 |
| Goldfish TTY / serial 0 | `0xff002000` | 4 |
| Goldfish timer + RTC | `0xff003000` | 3 |
| Goldfish audio | `0xff004000` | dynamic, 1 line |
| Goldfish MMC slot 0 | `0xff005000` | dynamic, 1 line |
| Goldfish memlog | `0xff006000` | none |
| Goldfish MMC slot 1 | `0xff007000` | dynamic, 1 line |
| Goldfish device allocation window | `0xff010000` .. `0xff800000` | base IRQ 10, 22 slots |

The fixed MMIO addresses and device initialization order are taken from the AOSP legacy ARM board source. The board also creates a framebuffer, an events input device and optional battery/NAND/network devices through the dynamic Goldfish device allocator. The framebuffer reports no IRQ in the Goldfish hardware specification; the events device has one IRQ. Those devices receive their allocated addresses/interrupts from the runtime bus and are not assigned guessed addresses in this fixed-map descriptor.

The historical board defaults to CPU model `arm926`, configures one CPU, maps RAM from guest physical address zero, and passes Linux machine ID **1441** to the ARM boot helper. The timer at `0xff003000` follows the legacy 0x00/0x04 time read, 0x08/0x0c alarm programming, 0x10 clear-interrupt and 0x14 clear-alarm protocol. A separate Goldfish RTC is registered dynamically by the legacy timer/RTC initialization helper. These are legacy-board reference values, not yet validated against a known-good Android Wear API 20 guest package. The exact Wear kernel build and its expected CPU/configuration remain open compatibility checks.

## Repository implementation

- `goldfish_legacy_board.h/.c` describes and validates the eight fixed MMIO entries, dynamic IRQ sentinel, allocation window, machine ID, and historical CPU defaults.
- `test_goldfish_legacy_board.c` verifies the fixed addresses, IRQ assignments and defaults.
- `goldfish_bus.c` models dynamic device enumeration and rejects overlapping MMIO windows.
- `goldfish_fb.c` and `goldfish_interrupt.c` model selected device protocols independently.

These are portable C contract models. They do not instantiate QEMU devices, connect QEMU IRQ objects, create guest RAM, configure an ARM CPU, or load a kernel.

## QEMU integration decision

AOSP documents the classic emulator as a heavily modified QEMU 1.10-based codebase under `android/qemu1`; its legacy ARM board and Goldfish devices are not a drop-in patch for stock QEMU 9.2. The current generic QEMU 9.2 ARM build is only a compiler/build smoke test. It is not the selected guest runtime.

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
