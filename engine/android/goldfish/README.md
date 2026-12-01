# Goldfish compatibility layer

This folder contains independently written C models of selected Goldfish MMIO protocols, informed by the public AOSP hardware specification and historical Android ARM emulator source.

## Implemented and tested standalone models

- `goldfish_legacy_board.c`: validated reference descriptor for the classic 32-bit ARM Goldfish fixed MMIO map, IRQ assignments, dynamic allocation window and Linux machine ID 1441. This is **not** a QEMU machine or CPU boot implementation.
- `goldfish_bus.c`: platform device enumeration, dynamic MMIO base and IRQ allocation, device metadata registers and enumeration interrupt state. MMIO allocations are checked for overlap.
- `goldfish_fb.c`: RGB565 framebuffer register model, dimensions, base address, rotation, blank state, VSYNC and base-flushed status.
- `goldfish_interrupt.c`: 32-line level/enable interrupt controller model.

## Reused upstream QEMU components

AOSP documents the classic Android emulator as a heavily modified QEMU 1.10-based runtime under `android/qemu1`; its legacy ARM board is not a drop-in board for stock QEMU 9.2. The current QEMU 9.2 build is only a generic ARM build smoke test. The next step is a deliberate legacy-QEMU build/port decision, not an assumption that modern QEMU already contains the required board.

## Not integrated yet

The standalone models are **not QEMU `MemoryRegion` / `SysBusDevice` adapters**, are not mapped into a virtual machine, and cannot boot Android by themselves. The board descriptor validates the legacy address contract only. The device bus model exposes the selected device name to a future QEMU adapter; it does not yet copy that name into guest physical memory.

## Next Goldfish work

1. Establish a reproducible host build for the compatible legacy AOSP QEMU1 runtime, or document and implement a full modern-QEMU board port.
2. Instantiate compatible Goldfish PIC, TTY and RTC devices at addresses expected by the selected API 20 guest.
3. Add storage and input/event devices required by the actual guest kernel.
4. Boot a matching guest kernel and system image, then add only the peripherals shown to be required by its boot logs.

References:
- [AOSP Goldfish virtual hardware specification](https://android.googlesource.com/platform/external/qemu/+/master/docs/GOLDFISH-VIRTUAL-HARDWARE.TXT)
- [AOSP legacy Android ARM machine](https://android.googlesource.com/platform/external/qemu/+/master/hw/android/android_arm.c)
- [AOSP Goldfish device bus](https://android.googlesource.com/platform/external/qemu/+/master/hw/android/goldfish/device.c)
