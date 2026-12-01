# Goldfish compatibility layer

This folder contains independently written C models of selected legacy Goldfish MMIO protocols, informed by AOSP hardware documentation and historical Android ARM emulator source.

## Implemented standalone models

- `goldfish_legacy_board.c`: validates the classic 32-bit ARM fixed map, dynamic IRQ allocation marker, dynamic allocation window and Linux machine ID 1441. It also records historical one-CPU / ARM926 defaults; those defaults are not yet confirmed against a specific Wear API 20 guest package.
- `goldfish_bus.c`: models platform-device enumeration, dynamic MMIO base and IRQ allocation, metadata registers and enumeration interrupt state. MMIO allocations are checked for overlap.
- `goldfish_fb.c`: models selected RGB565 framebuffer registers and status.
- `goldfish_interrupt.c`: models the legacy 32-line level/enable PIC protocol, including the legacy interrupt-number read.
- `goldfish_timer.c`: models the legacy virtual-time timer, latched high/low time reads, alarm programming, expiry and IRQ clearing. The caller supplies virtual time so the model does not read wall-clock time.

## Compatibility warning for stock QEMU

AOSP documents the classic emulator as a heavily modified QEMU 1.10-based runtime under `android/qemu1`. Its old Goldfish protocols are not automatically interchangeable with modern QEMU's devices. In particular, stock QEMU 9.2's Goldfish PIC exposes a pending bitmask at register 0x04 and its DISABLE_ALL write clears the enabled mask; the legacy PIC contract returns the lowest pending IRQ number at 0x04 and clears interrupt levels while retaining enable settings. The legacy timer uses CLEAR_INTERRUPT at 0x10 and CLEAR_ALARM at 0x14, while the modern QEMU RTC has additional/differently placed registers. These differences require a compatibility adapter or a matching legacy device implementation.

The current QEMU 9.2 build is only a generic ARM build smoke test. It is not the selected guest runtime and does not prove Wear OS boot.

## Not integrated yet

The portable C models are **not QEMU `MemoryRegion` / `SysBusDevice` adapters**, are not mapped into a virtual machine, and cannot boot Android by themselves. The board descriptor validates the fixed address contract only. The bus model does not yet copy device names into guest physical memory. The timer model needs a QEMU virtual-clock adapter before it can drive an emulated CPU.

## Next Goldfish work

1. Establish a reproducible host build for the compatible legacy AOSP QEMU1 runtime, or implement modern-QEMU compatibility devices and a complete ARM machine.
2. Connect PIC, bus, TTY, timer/RTC, storage, framebuffer and input IRQs to an ARM CPU.
3. Load a matching API 20 kernel and system image, then verify serial boot output and peripheral discovery.

References:
- [AOSP Goldfish virtual hardware specification](https://android.googlesource.com/platform/external/qemu/+/master/docs/GOLDFISH-VIRTUAL-HARDWARE.TXT)
- [AOSP classic emulator QEMU1 source layout](https://android.googlesource.com/platform/external/qemu/+/emu-master-dev/android/docs/DEVELOPMENT.md)
- [AOSP legacy ARM machine](https://android.googlesource.com/platform/external/qemu/+/eclair-release/hw/android_arm.c)
- [AOSP legacy Goldfish timer implementation](https://android.googlesource.com/platform/external/qemu/+/dcda949/hw/android/goldfish/timer.c)
- [QEMU 9.2 Goldfish PIC implementation](https://github.com/qemu/qemu/blob/v9.2.0/hw/intc/goldfish_pic.c)
- [QEMU 9.2 Goldfish RTC implementation](https://github.com/qemu/qemu/blob/v9.2.0/hw/rtc/goldfish_rtc.c)
