# Legacy Android ARM Goldfish board reference

This document describes the classic Android ARM Goldfish hardware contract. The repository now has a C descriptor that validates the fixed map, but it is **not yet a QEMU MachineState** and does not boot a CPU or guest kernel.

## Fixed hardware map

The historical AOSP `hw/android/android_arm.c` initializes the ARM Goldfish board with these fixed addresses and IRQ wiring:

| Component | MMIO base | IRQ |
|---|---:|---:|
| Goldfish interrupt controller | `0xff000000` | CPU IRQ and FIQ outputs |
| Goldfish device bus | `0xff001000` | 1 |
| Goldfish TTY / serial 0 | `0xff002000` | 4 |
| Goldfish timer + RTC | `0xff003000` | 3 |
| Goldfish audio | `0xff004000` | 0 |
| Goldfish MMC | `0xff005000` | 0 |
| Goldfish device allocation window | `0xff010000` .. `0xff800000` | base IRQ 10, 22 IRQ slots |

The old board also creates a framebuffer via `goldfish_fb_init(0)`, a Goldfish events input device, battery device, and Goldfish pipe service. Their addresses are allocated by the legacy device bus and must be obtained from the matching guest/kernel registration protocol rather than guessed.

The board passes Linux machine ID **1441** to the old ARM boot helper. That ID and the device map must be matched to the exact API 20 kernel build selected for the first guest.

## Repository implementation

- `goldfish_legacy_board.h/.c` exposes the fixed map, machine ID and a validator that checks the descriptor for overlaps and range consistency.
- `test_goldfish_legacy_board.c` verifies the expected machine ID, addresses and IRQ values.
- `goldfish_bus.c` provides a standalone model of dynamic device enumeration and rejects overlapping MMIO windows.

These are portable C contract models. They do not instantiate QEMU devices, connect QEMU IRQ objects, create guest RAM, configure an ARM CPU, or load a kernel.

## Required QEMU machine work

A real machine integration still needs to:

1. Register a QEMU ARM machine and select a CPU model compatible with the guest kernel.
2. Create guest RAM and wire CPU reset and boot protocol correctly.
3. Instantiate/map the Goldfish PIC, device bus, TTY, timer/RTC, and other required peripherals.
4. Connect peripheral IRQ outputs to the PIC and PIC outputs to the ARM CPU.
5. implement the matching kernel's boot parameters and machine ID 1441 handling.
6. Verify serial output and kernel device discovery with a matching API 20 guest.

## Upstream references

- [AOSP legacy Android ARM machine source](https://android.googlesource.com/platform/external/qemu/+/master/hw/android/android_arm.c)
- [AOSP Goldfish device bus and peripheral source](https://android.googlesource.com/platform/external/qemu/+/master/hw/android/goldfish/)
- [QEMU 9.2 Goldfish PIC](https://github.com/qemu/qemu/blob/v9.2.0/hw/intc/goldfish_pic.c)
- [QEMU 9.2 Goldfish TTY](https://github.com/qemu/qemu/blob/v9.2.0/hw/char/goldfish_tty.c)
- [QEMU 9.2 Goldfish RTC](https://github.com/qemu/qemu/blob/v9.2.0/hw/rtc/goldfish_rtc.c)
