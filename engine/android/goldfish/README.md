# Goldfish compatibility layer

This folder contains independently written C models of selected legacy Goldfish MMIO protocols, informed by AOSP hardware documentation and historical Android ARM emulator source.

## Implemented standalone models

- `goldfish_legacy_board.c`: validates the classic 32-bit ARM fixed map, dynamic IRQ allocation marker, dynamic allocation window and Linux machine ID 1441. Historical one-CPU / ARM926 defaults still need validation against a specific Wear API 20 guest package.
- `goldfish_bus.c`: models platform-device enumeration, dynamic MMIO base and IRQ allocation, metadata registers and enumeration interrupt state. MMIO allocations are checked for overlap.
- `goldfish_fb.c`: models selected RGB565 framebuffer registers and status.
- `goldfish_interrupt.c`: models the legacy 32-line level/enable PIC protocol, including the legacy interrupt-number read.
- `goldfish_timer.c`: models the legacy virtual-time timer, latched high/low time reads, alarm programming, expiry and IRQ clearing. The caller supplies virtual time.

## QEMU 9.2 integration status

The `engine/qemu` sources provide QEMU `MemoryRegion` / `SysBusDevice` adapters for the legacy PIC, timer and platform bus, plus an initial ARM machine. The machine currently maps RAM, PIC, bus, TTY and timer at the historical fixed addresses. The platform bus advertises its own bus entry, the serial TTY and the timer to the guest using the documented enumeration protocol.

CI builds `qemu-system-arm` and starts the `goldfish-wear` machine as a smoke test. This verifies compilation, machine registration and basic machine initialization only. It does **not** verify guest kernel boot, platform-driver probing, framebuffer output or a running Wear OS userspace.

## Remaining work

1. Validate the board map and CPU configuration against the exact Android Wear API 20 kernel source/configuration.
2. Add and test the framebuffer, input/events, storage and required host/guest transport devices.
3. Obtain or build a legally redistributable matching guest kernel, ramdisk and system image.
4. Boot the guest and verify serial output, bus enumeration, interrupt handling and display updates.
5. Measure TCG performance before deciding whether the iPhone 7 can provide a usable experience.

## Compatibility warning

AOSP documents the classic emulator as a heavily modified QEMU 1.10-based runtime under `android/qemu1`. Its old Goldfish protocols are not automatically interchangeable with modern QEMU's devices. In particular, stock QEMU 9.2's Goldfish PIC exposes a pending bitmask at register 0x04 and its DISABLE_ALL write clears the enabled mask; the legacy PIC contract returns the lowest pending IRQ number at 0x04 and clears interrupt levels while retaining enable settings. The legacy timer uses CLEAR_INTERRUPT at 0x10 and CLEAR_ALARM at 0x14, unlike the modern QEMU RTC register layout. The project therefore uses explicit legacy-compatible device adapters rather than assuming modern devices are drop-in replacements.

## References

- [AOSP Goldfish virtual hardware specification](https://android.googlesource.com/platform/external/qemu/+/master/docs/GOLDFISH-VIRTUAL-HARDWARE.TXT)
- [AOSP classic emulator QEMU1 source layout](https://android.googlesource.com/platform/external/qemu/+/emu-master-dev/android/docs/DEVELOPMENT.md)
- [AOSP legacy ARM machine](https://android.googlesource.com/platform/external/qemu/+/eclair-release/hw/android_arm.c)
- [AOSP legacy Goldfish timer implementation](https://android.googlesource.com/platform/external/qemu/+/dcda949/hw/android/goldfish/timer.c)
- [QEMU 9.2 Goldfish PIC implementation](https://github.com/qemu/qemu/blob/v9.2.0/hw/intc/goldfish_pic.c)
- [QEMU 9.2 Goldfish RTC implementation](https://github.com/qemu/qemu/blob/v9.2.0/hw/rtc/goldfish_rtc.c)
