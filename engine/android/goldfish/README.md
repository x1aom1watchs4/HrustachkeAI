# Goldfish compatibility layer

This folder contains independently written C models of selected legacy Goldfish MMIO protocols, informed by AOSP hardware documentation and historical Android ARM emulator source.

## Implemented standalone models

- `goldfish_legacy_board.c`: validates the classic 32-bit ARM fixed map, dynamic IRQ allocation marker, dynamic allocation window and Linux machine ID 1441. Historical one-CPU / ARM926 defaults still need validation against a specific Wear API 20 guest package.
- `goldfish_bus.c`: models platform-device enumeration, dynamic MMIO base and IRQ allocation, metadata registers and enumeration interrupt state. MMIO allocations are checked for overlap.
- `goldfish_fb.c`: models selected RGB565 framebuffer registers and status.
- `goldfish_interrupt.c`: models the legacy 32-line level/enable PIC protocol, including the legacy interrupt-number read.
- `goldfish_timer.c`: models the legacy virtual-time timer, latched high/low time reads, alarm programming, expiry and IRQ clearing. The caller supplies virtual time.

## QEMU 9.2 integration status

The `engine/qemu` sources provide QEMU `MemoryRegion` / `SysBusDevice` adapters for the legacy PIC, timer, platform bus and RGB565 framebuffer, plus an initial ARM machine and a legacy evdev input device. The machine maps RAM, PIC, bus, TTY and timer at the historical fixed addresses. It registers a 320x320 framebuffer in the dynamic device region at `0xff010000`, IRQ 10, and advertises it through the legacy platform bus. The framebuffer reads the guest-selected physical buffer, converts RGB565 pixels for QEMU display, supports quarter-turn rotation and blanking, and reports VSYNC / BASE_FLUSHED status.

CI builds `qemu-system-arm` and uses qtest to exercise bus enumeration, guest-memory name copies, framebuffer MMIO registers, a virtual refresh from guest RAM and framebuffer status clearing, and input-device capability/name pages. This verifies the QEMU device path in a host test; it does **not** verify compatibility with the exact Wear API 20 kernel, guest kernel boot, a real watch framebuffer mode or a running Wear OS userspace. The 320x320 dimensions and dynamic IRQ assignment are bring-up defaults pending confirmation against the selected API 20 image.

## Remaining work

1. Validate the board map and CPU configuration against the exact Android Wear API 20 kernel source/configuration.
2. Validate framebuffer dimensions/IRQ and input capabilities/event delivery against the target guest; storage and required host/guest transport devices remain future work.
3. Obtain or build a legally redistributable matching guest kernel, ramdisk and system image.
4. Boot the guest and verify serial output, bus enumeration, interrupt handling, input and display updates.
5. Measure TCG performance before deciding whether the iPhone 7 can provide a usable experience.

## Compatibility warning

AOSP documents the classic emulator as a heavily modified QEMU 1.10-based runtime under `android/qemu1`. Its old Goldfish protocols are not automatically interchangeable with modern QEMU's devices. In particular, stock QEMU 9.2's Goldfish PIC exposes a pending bitmask at register 0x04 and its DISABLE_ALL write clears the enabled mask; the legacy PIC contract returns the lowest pending IRQ number at 0x04 and clears interrupt levels while retaining enable settings. The legacy timer uses CLEAR_INTERRUPT at 0x10 and CLEAR_ALARM at 0x14, unlike the modern QEMU RTC register layout. The project therefore uses explicit legacy-compatible device adapters rather than assuming modern devices are drop-in replacements.

## References

- [AOSP Goldfish virtual hardware specification](https://android.googlesource.com/platform/external/qemu/+/master/docs/GOLDFISH-VIRTUAL-HARDWARE.TXT)
- [Linux Goldfish framebuffer driver](https://android.googlesource.com/kernel/common/+/6be2ad4f0073c541146caa66c5ae936c955a8224/drivers/video/fbdev/goldfishfb.c)
- [AOSP classic emulator QEMU1 source layout](https://android.googlesource.com/platform/external/qemu/+/emu-master-dev/android/docs/DEVELOPMENT.md)
- [AOSP legacy ARM machine](https://android.googlesource.com/platform/external/qemu/+/eclair-release/hw/android_arm.c)
- [AOSP legacy Goldfish timer implementation](https://android.googlesource.com/platform/external/qemu/+/dcda949/hw/android/goldfish/timer.c)
- [QEMU 9.2 Goldfish PIC implementation](https://github.com/qemu/qemu/blob/v9.2.0/hw/intc/goldfish_pic.c)
- [QEMU 9.2 Goldfish RTC implementation](https://github.com/qemu/qemu/blob/v9.2.0/hw/rtc/goldfish_rtc.c)

## Experimental NAND image preparation

The host-side page/OOB image packer is documented in [`NAND_IMAGE_PACKER.md`](NAND_IMAGE_PACKER.md). It requires explicit guest geometry and does not claim that the current provisional defaults match the Wear API 20 kernel. Unit tests are in `tests/test_pack_wear_nand.py`; passing these tests only verifies image-layout transformation, not guest boot compatibility.
