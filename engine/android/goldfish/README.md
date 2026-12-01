# Goldfish compatibility layer

This folder contains independently written C models of selected Goldfish MMIO protocols, informed by the public AOSP hardware specification and historical Android ARM emulator source.

## Implemented and tested standalone models

- `goldfish_legacy_board.c`: validated reference descriptor for the classic 32-bit ARM Goldfish fixed MMIO map, IRQ assignments, dynamic allocation window and Linux machine ID 1441. This is **not** a QEMU machine or CPU boot implementation.
- `goldfish_bus.c`: platform device enumeration, dynamic MMIO base and IRQ allocation, device metadata registers and enumeration interrupt state. MMIO allocations are checked for overlap.
- `goldfish_fb.c`: RGB565 framebuffer register model, dimensions, base address, rotation, blank state, VSYNC and base-flushed status.
- `goldfish_interrupt.c`: 32-line level/enable interrupt controller model.

## Reused upstream QEMU components

QEMU 9.2 provides Goldfish PIC, TTY and RTC as SysBus devices. The host build smoke script builds generic QEMU ARM; it does not yet verify that the legacy Android board or all required Goldfish devices are integrated. The intended adapter should instantiate compatible upstream devices rather than carry duplicate implementations.

## Not integrated yet

The standalone models are **not QEMU `MemoryRegion` / `SysBusDevice` adapters**, are not mapped into a virtual machine, and cannot boot Android by themselves. The board descriptor validates the legacy address contract only. The device bus model exposes the selected device name to a future QEMU adapter; it does not yet copy that name into guest physical memory.

## Next Goldfish work

1. Implement QEMU adapters for the device bus and framebuffer, and connect bus/PIC/device IRQ lines to a real ARM machine.
2. Instantiate compatible Goldfish PIC, TTY and RTC devices at addresses expected by the selected API 20 guest.
3. Add storage and input/event devices required by the actual guest kernel.
4. Boot a matching guest kernel and system image, then add only the peripherals shown to be required by its boot logs.

References:
- [AOSP Goldfish virtual hardware specification](https://android.googlesource.com/platform/external/qemu/+/master/docs/GOLDFISH-VIRTUAL-HARDWARE.TXT)
- [AOSP legacy Android ARM machine](https://android.googlesource.com/platform/external/qemu/+/master/hw/android/android_arm.c)
- [AOSP Goldfish device bus](https://android.googlesource.com/platform/external/qemu/+/master/hw/android/goldfish/device.c)
