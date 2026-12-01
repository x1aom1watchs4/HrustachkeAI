# Android Wear ARM Goldfish port plan

## Compatibility baseline (research update)

The target is the historic Android Wear 4.4W / API 20 ARM guest. It must not be confused with the newer Android emulator's `ranchu` board.

AOSP documents two distinct emulator code lines:

- The **classic emulator** is based on a heavily modified QEMU 1.10 tree and implements the legacy Goldfish platform. Its board and devices are under the classic emulator's `android/qemu1/hw/android/` and `android/qemu1/hw/android/goldfish/` source trees.
- The newer emulator line was based on QEMU 2.2 at the time of the documentation and uses the `ranchu` board. Ranchu is not a drop-in replacement for the 32-bit ARM Goldfish machine.

The modern Android QEMU mirror currently inspected in this project reports QEMU base version 2.12.0 and has an ARM64 `ranchu` board. It is useful as a reference for some individual devices, but it is not the selected board implementation for a legacy ARM Wear 4.4W guest.

The correct porting baseline is therefore the classic AOSP QEMU1 Goldfish implementation, not upstream QEMU 9.2 and not the QEMU 2.12 Ranchu board. Before pinning a commit, the exact Wear guest kernel and boot image must be identified; AOSP's kernel guidance maps KitKat 4.4 to the Goldfish 3.4 kernel family. The actual image's kernel/config and boot parameters remain authoritative.

## Legacy Goldfish board contract

The historical ARM board implementation is named `android_arm`. Its source initializes the Goldfish ARM machine, maps RAM from address zero, wires the Goldfish interrupt controller, registers the Goldfish device bus and peripherals, and loads the kernel with legacy Linux board ID 1441.

The current reference map in this repository records the known legacy addresses:

| Component | MMIO base | IRQ |
|---|---:|---:|
| Goldfish interrupt controller | `0xff000000` | CPU IRQ/FIQ |
| Goldfish device bus | `0xff001000` | 1 |
| Goldfish TTY / serial 0 | `0xff002000` | 4 |
| Goldfish timer + RTC | `0xff003000` | 3 |
| Goldfish audio | `0xff004000` | 0 |
| Goldfish MMC | `0xff005000` | 0 |
| Dynamic device allocation | `0xff010000..0xff800000` | base IRQ 10, 22 slots |

Framebuffer, events/input, battery, pipe, and some storage devices are registered through the legacy device bus. Their exact allocation and register contracts must be copied from the selected matching source/kernel pair, not guessed from a different Goldfish generation.

## Porting boundary

The current repository's `goldfish_fb.c`, `goldfish_interrupt.c` and `goldfish_bus.c` are standalone C protocol models. They do not implement QEMU's memory regions, SysBus devices, IRQ objects, ARM CPU reset/boot setup, guest physical memory interfaces or display console.

A direct link of these standalone files into QEMU is not a valid integration. The board port needs a QEMU adapter layer or a deliberate backport of the compatible AOSP device implementations. Any upstream AOSP source copied into this repository must retain its copyright and GPL notices and be accompanied by the applicable license texts and source-offer obligations.

## Implementation sequence

1. Identify the exact API 20 Wear guest kernel build and record its kernel version, config, machine ID, memory requirements and required Goldfish devices.
2. Pin the matching classic AOSP QEMU1 source revision and build it for desktop ARM TCG. Do not mix Ranchu device-tree bindings with the legacy `android_arm` guest.
3. Build a minimal legacy ARM machine with CPU, RAM, board ID 1441, interrupt controller and serial console.
4. Add the legacy Goldfish device bus and the exact peripherals demanded by the kernel: timer/RTC, framebuffer, events/input, MMC, battery and pipe as needed.
5. Boot a legally obtained matching kernel and system image on desktop first. Save serial logs and verify that the kernel discovers devices and starts Android userspace.
6. Only after a reproducible desktop guest boot, integrate the CPU and device loop into the iOS app and test an interpreter-only path on iPhone 7.
7. Measure boot time, RAM, frame rate, stability and thermal behavior on-device.

## Boot acceptance gates

- [ ] The actual emulator lists the legacy `android_arm` machine.
- [ ] CPU resets with the expected ARM state and the kernel receives machine ID 1441.
- [ ] Goldfish serial output reaches the host console.
- [ ] The kernel discovers the PIC, device bus, timer/RTC and framebuffer.
- [ ] The kernel mounts the system image and starts Android userspace.
- [ ] The Wear framework reaches its watch UI and accepts touch/button input.
- [ ] The same guest boots through the iOS interpreter backend.
- [ ] iPhone 7 performance, memory and thermal behavior are measured.

A generic QEMU build, an app UI preview or a device-model unit test does not pass any guest-boot gate. Until the Wear userspace and watch UI gates pass, this remains engine development, not a Wear OS emulator release.

## Storage protocol research (NAND)

The legacy Goldfish platform uses two distinct storage devices. MMC is the virtual SD card; NAND provides the flash banks used for virtual Android partitions. AOSP's Goldfish hardware documentation explicitly distinguishes these interfaces.

The guest-side NAND register ABI is recorded in `GOLDFISH_NAND_PROTOCOL.md`. It includes version/device discovery, geometry and OOB metadata, bank selection, 64-bit addresses, guest buffer pointers, read/write/erase, bad-block operations, and an optional command-parameter structure. A plain block-device adapter is not equivalent to this MTD/NAND interface.

Do not register a fake NAND device that reports banks but cannot perform correct reads. The exact Wear API 20 kernel driver revision, CONFIG_MTD_GOLDFISH_NAND setting, board allocation order, and partition geometry still need verification against a legally usable guest package.

## Storage acceptance gates

- [ ] Confirm the API 20 guest kernel contains the matching Goldfish NAND driver and register header.
- [ ] Implement NAND banks with explicit backing files, correct page/OOB/erase geometry and bad-block metadata.
- [ ] Add host QTests for every command and boundary condition.
- [ ] Verify the guest discovers MTD devices and mounts its expected partitions.
- [ ] Implement MMC separately if the guest needs an SD-card image.

