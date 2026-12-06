# Wear OS 3 API 30: minimum Ranchu guest-device graph

This note turns the AOSP Ranchu board source into an implementation checklist for the verified Wear OS 3 API 30 ARM64 image. It is a source inventory, not a claim that the devices have been ported or that the guest boots.

## The key storage difference

AOSP's emulator development guide distinguishes the old Goldfish platform from Ranchu: Ranchu replaces legacy NAND and MMC storage with virtio block devices. Therefore the API 20 Goldfish NAND/MMC implementation in this repository is not the storage backend for the API 30 Ranchu image.

The Wear OS 3 package contains a Ranchu kernel, ramdisk, system, vendor and userdata images. The future runtime must connect the appropriate image files to the virtio block devices expected by the selected AVD configuration. It must not pass API 30 partitions through the API 20 Goldfish NAND packer.

## Board-level requirements from AOSP Ranchu

The AOSP `hw/arm/ranchu.c` source describes a 64-bit ARM board and constructs a Flattened Device Tree (FDT). The board contract includes:

| Part | AOSP Ranchu contract | Porting implication |
|---|---|---|
| CPU | AArch64 CPU model selected by machine configuration | Build and register the AArch64 QEMU target; verify CPU model supported by this QEMU fork |
| RAM | Guest RAM begins at physical address `0x40000000` | Map RAM at the Ranchu guest address, not at address zero |
| GIC | ARM GIC v2, distributor and CPU interface in the CPU peripheral window | Implement interrupt controller and connect CPU/timer/device IRQs |
| Timer | ARM generic timer FDT node | Preserve PPI interrupt descriptions and timer wiring |
| UART | PL011 at `0x09000000`, IRQ 1 | Attach serial backend and FDT clock properties; use for boot diagnostics |
| Goldfish framebuffer | `0x09010000`, IRQ 2 | Required display path to validate; connect guest framebuffer memory to iOS display |
| Goldfish battery | `0x09020000`, IRQ 3 | Expose expected battery device semantics |
| Goldfish audio | `0x09030000`, IRQ 4 | Optional for initial headless boot; later needed if guest audio path is used |
| Goldfish events | `0x09040000`, IRQ 5 | Input device contract for touch/buttons |
| Goldfish pipe | `0x0A010000`, IRQ 6 | Android guest-to-host service transport; needs a compatible host service bridge |
| Goldfish sync | `0x0A020000`, IRQ 7 | Android synchronization primitive used by guest/host services |
| Virtio-mmio | 32 transports, base `0x0A000000`, stride `0x200`, IRQs starting at 16 | Provide virtio-mmio transport and attach only the backends required by the AVD |
| Boot FDT | Root compatible `ranchu`; firmware hardware `ranchu` | Device tree is part of the boot ABI; a Goldfish legacy board descriptor is not interchangeable |

The source reserves the lower 128 MiB for boot ROM, uses the 128–256 MiB range for device I/O, reserves 256 MiB–1 GiB for possible PCI, and places RAM at 1 GiB. The FDT describes the CPU, timer, GIC, UART, Android firmware identity and peripheral nodes. The board uses `arm_load_kernel` with the FDT callback.

## Storage and boot path

The first end-to-end target should be deliberately small:

1. Load `kernel-ranchu` and `ramdisk.img` using the AArch64 Ranchu boot path.
2. Build the Ranchu FDT with the exact memory map, CPU, GIC, timer and PL011 nodes.
3. Attach virtio block backends for the partitions required by the API 30 AVD configuration. Verify device ordering and partition identity rather than assuming filename order.
4. Add the Verified Boot metadata and boot arguments required by this image; the package's `VerifiedBootParams.textproto` must be interpreted rather than ignored.
5. Capture PL011 output and confirm Android init progresses before attempting the UI.

The system image alone is not a bootable guest. Kernel, ramdisk, vendor, userdata, verified-boot parameters, device tree and matching virtual devices must agree.

## Host glue boundary

Ranchu's board file registers guest-facing devices, but some Android Emulator devices also depend on host-side glue. In particular, the pipe and sync devices expose host service interfaces. A minimal iOS port should implement only the service surface needed by the Wear OS 3 image, behind explicit interfaces, rather than importing the full desktop Android Emulator UI, graphics and console stack.

A generic `aarch64-softmmu` library is only the CPU/system-emulation base. It does not by itself register the Ranchu machine, add these device models, create the FDT or attach virtio block images.

## Repository gap

The current `engine/android/goldfish/` code is a portable model of legacy Goldfish protocols and a classic ARM board descriptor. It is not the Ranchu board implementation and it does not yet provide the complete QEMU `SysBusDevice`, ARM CPU, GIC, FDT, virtio-mmio and virtio-block integration required above.

Keep API 30 blocked until:
- [ ] the iOS AArch64 guest library actually links;
- [ ] the selected QEMU source base registers a Ranchu machine;
- [ ] the board creates and validates the expected FDT;
- [ ] virtio block exposes the API 30 partition set in the expected order;
- [ ] PL011 logs show Android init, zygote and system_server;
- [ ] a real framebuffer is displayed;
- [ ] the same boot path is tested on iPhone hardware with memory/performance measurements.

## Primary AOSP references

- [Ranchu board source, emu-main-dev](https://android.googlesource.com/platform/external/qemu/+/emu-main-dev/hw/arm/ranchu.c)
- [AOSP QEMU version marker, emu-main-dev](https://android.googlesource.com/platform/external/qemu/+/emu-main-dev/QEMU_VERSION)
- [AOSP emulator development guide](https://android.googlesource.com/platform/external/qemu/+/emu-main-dev/android/docs/DEVELOPMENT.md)
