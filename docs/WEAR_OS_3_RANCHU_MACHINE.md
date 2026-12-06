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

The generated device tree identifies the board as `ranchu`, exposes the Android firmware hardware property, the CPU, memory, GIC, architected timer, UART, Goldfish devices and virtio transports. Virtio transport nodes are emitted in reverse slot order to match AOSP Ranchu's final FDT node ordering. The QEMU ARM boot loader is pointed at RAM base `0x40000000` and receives the generated DTB.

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

`scripts/boot-wearos3-ranchu.py` builds a headless QEMU command for the imported Wear OS 3 package. It runs the dedicated `ranchu` machine, passes `kernel-ranchu` and `ramdisk.img`, attaches vendor/encryption-key/userdata/cache/system through virtio-blk in the AOSP ARM64 command-line order, uses the verified-boot command line from `VerifiedBootParams.textproto`, and records PL011 output.

The runner requires an executable AArch64 QEMU binary and a package which passes `scripts/inspect-wearos3-boot-inputs.py`. It supports both the older dm-verity v1/GPT-system layout and the actual Wear OS API 30 revision 12 layout observed in CI: AVB v2 parameters, a physical GPT `vbmeta` partition, a physical `super` partition with validated Android liblp metadata, and a logical `system` partition inside `super`. It also accepts the package's initially opaque raw userdata block image and attaches `encryptionkey.img` read-only. A 64 MiB ext4 `cache.img` is created in the diagnostic output directory (or supplied with `--cache-image`) and attached writable under QEMU snapshot mode. For ARM64 the AOSP command-line order (with no SD card) is `vendor`, `encryptionkey`, `userdata`, `cache`, then `system`; the guest enumerates these in reverse as `system` (vda), `cache` (vdb), `userdata` (vdc), `encryptionkey` (vdd), then `vendor` (vde). The encryption-key image contains the `metadata` GPT partition referenced by `fstab.ranchu`, so its platform parent is `a003c00.virtio_mmio`. Separately, AOSP derives `androidboot.boot_devices` from the `system` image parent, which is `a003600.virtio_mmio` for this five-disk, no-SD layout. Android sparse disks remain deliberately rejected until a verified expansion path is added; they are not passed to QEMU as though they were raw disks.

Example diagnostic invocation:

```bash
python3 scripts/boot-wearos3-ranchu.py \
  /path/to/qemu-system-aarch64 \
  /path/to/android-wear/arm64-v8a \
  --legacy-initramfs \
  --output-dir wearos3-ranchu-boot
```

Use `--dry-run` to validate the package and inspect the generated QEMU command without starting the guest. The runner creates a private ext4 cache image with `mke2fs` unless `--cache-image` is supplied, and uses QEMU snapshot mode so the imported SDK images are not changed. The default 1536 MiB guest RAM is configurable from 512 MiB to 2 GiB. The AVB v2/dynamic-super boot profile keeps the ramdisk active so first-stage init can map logical partitions; it does not use the legacy `skip_initramfs` system-as-root arguments.

The runner reports kernel and init markers from the serial log. Even a Linux kernel banner is only evidence that the kernel began running. It does **not** prove Android userspace readiness. Final boot acceptance still requires `sys.boot_completed=1`, zygote, system_server and a real guest framebuffer. The current runner does not implement ADB, qemud host services, encrypted userdata integration, audio, sync or the iOS display bridge.

## iOS app-side Ranchu path

The Swift runtime now contains a separate `startWearOS3(packageFiles:)` entrypoint. It selects only `Frameworks/AArch64/libqemu-aarch64-softmmu.dylib`, validates the API 30 Wear image identity using `source.properties` plus `build.prop`, rejects Android sparse block images, and derives either dm-verity v1 or AVB v2 kernel arguments from the Verified Boot textproto. For AVB v2 it validates the GPT `vbmeta/super` layout and liblp geometry/header/table SHA-256 checksums, keeps the initramfs active for first-stage logical partition mapping, validates the bundled ext4 cache, and attaches vendor/encryption-key/userdata/cache/system in the AOSP ARM64 command-line order before starting the common C/QMP/framebuffer lifecycle in snapshot mode.

`WearOS3RuntimeProfile.bundledQemuURL()` detects the separately embedded AArch64 library. The Wear OS 3 UI deliberately does not call `startWearOS3` yet. The method is a diagnostic integration point, not an accepted boot path; it still needs a successful real-image boot, verified Android init/zygote/system_server, the host service bridge, and a working framebuffer before the UI can enable it.

The old API 20 ARM32 start path and its Goldfish image handling remain separate and unchanged.

## SDK GPT image and Verified Boot contract

The SDK filename `system.img` is not necessarily a bare ext4 filesystem. The API 30 revision 12 archive downloaded by CI contains a raw GPT disk with physical `vbmeta` and `super` partitions; `super` contains Android dynamic-partition metadata, including the logical `system` partition. The `VerifiedBootParams.textproto` in this archive has `major_version: 2` and carries `androidboot.vbmeta.size`, `androidboot.vbmeta.hash_alg`, and `androidboot.vbmeta.digest` parameters. It does not contain the old `dm_param` PARTUUID table. The image therefore uses AVB v2 and Android logical partitions, not the legacy dm-verity v1 layout.

The API 30 preflight checks the GPT header and partition-array CRCs, requires both physical `vbmeta` and `super` entries, validates the liblp geometry signature and SHA-256 checksum, validates a primary or backup metadata header and partition-table checksum, and confirms that the logical table includes `system`. The vendor image is separately inspected as a GPT disk. The 1 MiB userdata input is treated as an initially unformatted raw block device, and `encryptionkey.img` is attached as a separate read-only disk. The older dm-verity v1 path still validates the system ext4 superblock and matches both Verified Boot PARTUUIDs against GPT entries. Sparse images are rejected in either path unless explicitly expanded and revalidated.

AOSP source references:
- [SDK image mapping: system-qemu.img becomes SDK system.img](https://android.googlesource.com/platform/development/+/5ef95b451579bd3deb425b55be7567596a1f2718/build/sdk.atree)
- [Verified Boot v2 SDK metadata example](https://android.googlesource.com/platform/prebuilts/android-emulator-build/system-images/+/refs/heads/main/generic/system-images/android-34/google_apis_tablet/x86_64/VerifiedBootParams.textproto)
- [AOSP liblp geometry and metadata format](https://android.googlesource.com/platform/system/core/+/refs/heads/main/fs_mgr/liblp/include/liblp/metadata_format.h)
- [Android dynamic partitions and the `super` metadata model](https://source.android.com/docs/core/ota/dynamic_partitions/implement)
- [AOSP Android Emulator ARM64 block image order](https://android.googlesource.com/platform/external/qemu/+/refs/heads/aosp-emu-30-release/android-qemu2-glue/main.cpp)
- [Verified Boot v1 generator reads partition 1 GUID and writes PARTUUIDs](https://android.googlesource.com/device/generic/goldfish/+/1320f28/tools/mk_verified_boot_params.sh)
- [QEMU image generation in the Android build](https://android.googlesource.com/platform/build/+/d14b895665f9fb122f93edb16655fd3a49510032/core/Makefile#3317)
