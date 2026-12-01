# Goldfish compatibility layer

This folder contains small, independently written C models of selected Goldfish MMIO behavior, based on the public AOSP hardware specification.

## Implemented and tested models

- `goldfish_fb.c`: 320 × 320-capable RGB565 framebuffer register model, base address, rotation, blank state, VSYNC and base-flushed status.
- `goldfish_interrupt.c`: 32-line level/enable interrupt controller model.

## Not integrated yet

These are currently standalone behavioral models with unit tests. They are **not yet QEMU `MemoryRegion` / `SysBusDevice` implementations**, are not mapped into a virtual machine, and cannot boot Android by themselves.

## Next Goldfish work

1. Add QEMU adapters for the models and connect IRQ outputs to the ARM board.
2. Implement the Goldfish platform device bus and timer/RTC.
3. Add serial console and storage devices required by the selected API 20 boot image.
4. Add input/event devices and verify touch reaches Android's input stack.
5. Boot a matching guest kernel and system image, then add only the peripherals shown to be required by its boot logs.

Reference: [AOSP Goldfish virtual hardware specification](https://android.googlesource.com/platform/external/qemu/+/master/docs/GOLDFISH-VIRTUAL-HARDWARE.TXT)
