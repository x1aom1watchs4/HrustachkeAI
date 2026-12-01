# Android Wear ARM Goldfish port plan

## Compatibility baseline

The historical Android ARM emulator board is named `android_arm`. The AOSP board implementation is the authoritative reference for the first compatibility layer; it is not the same board as QEMU's generic ARM `virt` machine.

The legacy AOSP board performs these operations as one machine initialization sequence:

1. Creates one ARM CPU and maps RAM from physical address zero.
2. Connects the ARM CPU interrupt and fast-interrupt inputs to the Goldfish interrupt controller at `0xff000000`.
3. Creates the dynamic Goldfish device bus at `0xff001000`, with dynamic device MMIO beginning at `0xff010000`, base IRQ 10 and 22 interrupt slots.
4. Creates the early serial console at `0xff002000`, IRQ 4.
5. Creates timer/RTC at `0xff003000`, IRQ 3.
6. Registers framebuffer, audio, MMC, events/input, battery, pipe and optional devices.
7. Loads the ARM kernel with legacy Linux board ID 1441.

The exact register behavior, IRQ numbering and dynamic-device enumeration must be checked against the selected API 20 kernel source and the matching emulator revision before claiming compatibility. A later Goldfish/Ranchu map must not be substituted just because the device names look similar.

## Porting boundary

The current repository's `goldfish_fb.c`, `goldfish_interrupt.c` and `goldfish_bus.c` are standalone C protocol models. They do not implement QEMU's `MemoryRegion`, `SysBusDevice`, `qemu_irq`, CPU reset, ARM boot protocol or guest physical memory interfaces.

The first QEMU integration change must therefore be an adapter layer, not a direct link of these standalone files into QEMU. The adapter will:

- map guest MMIO reads/writes into the register-level models where behavior matches the reference;
- route device IRQ assertions/deassertions to the ARM CPU interrupt inputs;
- expose the legacy device-bus enumeration expected by the kernel;
- connect framebuffer memory updates to QEMU's display surface;
- translate QEMU input events to the Goldfish events protocol.

Any register or interrupt behavior not implemented in the standalone models remains explicitly unsupported until added and tested.

## Boot acceptance gates

A successful build is not a successful emulator. Acceptance must be recorded separately for each gate:

- [ ] ARM machine is listed by the actual emulator binary as `android_arm` (or an explicitly documented compatible replacement).
- [ ] CPU resets to the expected ARM boot state and the kernel receives machine ID 1441.
- [ ] Serial output reaches the kernel's early console through Goldfish TTY.
- [ ] Kernel discovers the Goldfish PIC, device bus, timer/RTC and framebuffer.
- [ ] Kernel mounts the guest system image and starts Android userspace.
- [ ] Wear OS framework reaches its watch UI and accepts touch/button input.
- [ ] The same guest boots through the iOS interpreter backend.
- [ ] iPhone 7 performance, memory and thermal behavior are measured.

Until the guest userspace and watch UI gates pass, the deliverable remains an engine-development build, not a Wear OS emulator release.
