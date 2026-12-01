# Goldfish compatibility layer

This folder contains independently written C models of selected Goldfish MMIO protocols, informed by the public AOSP hardware specification and historical Android ARM emulator source.

## Implemented and tested standalone models

- `goldfish_bus.c`: platform device enumeration, dynamic MMIO base and IRQ allocation, device metadata registers and enumeration interrupt state.
- `goldfish_fb.c`: RGB565 framebuffer register model, dimensions, base address, rotation, blank state, VSYNC and base-flushed status.
- `goldfish_interrupt.c`: 32-line level/enable interrupt controller model.

## Reused upstream QEMU components

QEMU 9.2 already supplies Goldfish PIC, TTY and RTC as SysBus devices. The host build smoke script verifies these device types are present in the compiled ARM system emulator. WearCore should instantiate these upstream devices rather than carry duplicate implementations.

## Not integrated yet

The standalone models are **not yet QEMU `MemoryRegion` / `SysBusDevice` adapters**, are not mapped into a virtual machine, and cannot boot Android by themselves. The device bus model currently exposes the selected device name to a future QEMU adapter; it does not yet copy that name into guest physical memory.

## Next Goldfish work

1. Add QEMU adapters for the device bus and framebuffer, and connect bus/PIC/device IRQ lines to an Android ARM board.
2. Instantiate upstream Goldfish PIC, TTY and RTC devices at the addresses expected by the selected API 20 guest.
3. Add storage and input/event devices required by the actual guest kernel.
4. Boot a matching guest kernel and system image, then add only the peripherals shown to be required by its boot logs.

References:
- [AOSP Goldfish virtual hardware specification](https://android.googlesource.com/platform/external/qemu/+/master/docs/GOLDFISH-VIRTUAL-HARDWARE.TXT)
- [AOSP legacy Android ARM machine](https://android.googlesource.com/platform/external/qemu/+/master/hw/android/android_arm.c)
- [AOSP Goldfish device bus](https://android.googlesource.com/platform/external/qemu/+/master/hw/android/goldfish/device.c)
