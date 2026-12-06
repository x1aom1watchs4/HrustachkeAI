# AArch64 Ranchu board bring-up

## Implemented in this change

A dedicated QEMU 10 machine named `ranchu` is added for AArch64 TCG. It is not an alias of the generic `virt` machine. The initial board creates:

- One Cortex-A53 CPU and a GICv2 distributor/CPU interface at `0x08000000` and `0x08010000`
- Guest RAM at `0x40000000`
- PL011 UART0 at `0x09000000`, SPI 1, with a 24 MHz APB clock and serial console alias
- Goldfish framebuffer at `0x09010000`, SPI 2
- Goldfish battery at `0x09020000`, SPI 3
- Goldfish input/events at `0x09040000`, SPI 5
- 32 virtio-mmio windows from `0x0A000000`, stride `0x200`, SPIs 16–47
- Goldfish pipe at `0x0A010000`, SPI 6

The generated device tree identifies the board as `ranchu`, exposes the Android firmware hardware property, the CPU, memory, GIC, architected timer, UART, Goldfish devices and virtio transports. The QEMU ARM boot loader is pointed at RAM base `0x40000000` and receives the generated DTB.

The machine is deliberately limited to one vCPU for this first bring-up. Its memory check currently accepts up to 2 GiB.

## Validation

`scripts/test-qemu-aarch64-ranchu.py` starts the actual `-machine ranchu` board with TCG, connects over QMP, checks that one CPU is present, and inspects `info mtree` for the expected GIC, UART, Goldfish, virtio and pipe MMIO windows.

The test proves board initialization and the mapped address topology only. It does not claim the API 30 Wear OS kernel or Android userspace has booted.

## Not implemented / not yet proven

- Goldfish audio at `0x09030000`
- Goldfish sync at `0x0A020000`
- Full Goldfish/Ranchu host service parity, especially optional qemud endpoints and deferred I/O/DMA host mapping
- Exact compatibility between the image's bundled goldfish pipe driver and the implemented v2 protocol; the image's own kernel source/revision still needs verification
- Storage/controller wiring and the complete Android boot-device graph expected by this specific Wear OS image
- Successful boot through Android init, zygote and system_server
- Display-framebuffer delivery to the SwiftUI host and touch/input round-trip
- Performance and memory measurements on the physical iPhone 7
- iOS QEMU AArch64 dylib integration, final app linking and IPA packaging

The existing battery model returns static test values; it is not connected to a live host battery service. The framebuffer and events models are the currently implemented legacy Goldfish devices and still require validation against the API 30 guest drivers.

## Next required milestones

1. Build the new machine against the exact pinned UTM QEMU 10.0.12 source and pass the QMP/MMIO smoke test.
2. Compare the Ranchu FDT and every used MMIO/IRQ tuple against the Wear OS API 30 kernel and image metadata.
3. Attach the image's `kernel-ranchu`, ramdisk and storage images; capture serial logs and fix the first real guest boot blockers.
4. Verify Android init, zygote and system_server, then verify the graphical framebuffer and input.
5. Produce and test the iOS AArch64 engine library and integrate it into the iOS app target.
6. Build/sign/package an installable iOS app only after the actual AArch64 runtime and guest boot are verified.

**Status:** an initial dedicated Ranchu board implementation and an MMIO initialization test are added on the development branch. This is not yet a working Wear OS 3 port or an installable iPhone app.

## Diagnostic API 30 guest boot attempt

`scripts/boot-wearos3-ranchu.py` now builds a headless QEMU command for the imported Wear OS 3 package. It runs the dedicated `ranchu` machine, passes `kernel-ranchu` and `ramdisk.img`, attaches system/vendor/userdata through virtio-blk, uses the verified-boot command line from `VerifiedBootParams.textproto`, and records PL011 output.

The runner requires an executable AArch64 QEMU binary and a package which passes `scripts/inspect-wearos3-boot-inputs.py`. The current runner accepts a raw GPT `system.img` when dm-verity PARTUUIDs are present, plus raw ext4 or raw GPT vendor/userdata images. Android sparse disks are deliberately rejected until a conversion path is added; they are not passed to QEMU as though they were raw disks.

Example diagnostic invocation:

```bash
python3 scripts/boot-wearos3-ranchu.py \
  /path/to/qemu-system-aarch64 \
  /path/to/android-wear/arm64-v8a \
  --output-dir wearos3-ranchu-boot
```

Use `--dry-run` to validate the package and inspect the generated QEMU command without starting the guest. The runner uses QEMU snapshot mode so the imported images are not changed. The default 1536 MiB guest RAM is configurable from 512 MiB to 2 GiB.

The runner reports kernel and init markers from the serial log. Even a Linux kernel banner is only evidence that the kernel began running. It does **not** prove Android userspace readiness. Final boot acceptance still requires `sys.boot_completed=1`, zygote, system_server and a real guest framebuffer. The current runner does not implement ADB, qemud host services, encrypted userdata integration, audio, sync or the iOS display bridge.

## iOS app-side Ranchu path

The Swift runtime now contains a separate `startWearOS3(packageFiles:)` entrypoint. It selects only `Frameworks/AArch64/libqemu-aarch64-softmmu.dylib`, validates the API 30 Wear image identity, rejects Android sparse block images, derives the kernel command line from the Verified Boot textproto, attaches system/vendor/userdata as virtio-blk devices, and starts the common C/QMP/framebuffer lifecycle in snapshot mode.

`WearOS3RuntimeProfile.bundledQemuURL()` detects the separately embedded AArch64 library. The Wear OS 3 UI deliberately does not call `startWearOS3` yet. The method is a diagnostic integration point, not an accepted boot path; it still needs a successful real-image boot, verified Android init/zygote/system_server, the host service bridge, and a working framebuffer before the UI can enable it.

The old API 20 ARM32 start path and its Goldfish image handling remain separate and unchanged.
