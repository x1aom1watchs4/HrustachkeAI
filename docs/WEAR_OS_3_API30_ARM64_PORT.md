# Wear OS 3 / API 30 ARM64 port investigation

Status: **architecture investigation only**. This document does not claim that a Wear OS 3 guest has booted, that a compatible image has been imported, or that iPhone 7 performance is viable.

## Why API 30 ARM64 is the first candidate

Wear OS 3 is based on Android 11 / API level 30. Historical Android SDK package indexes list the Wear OS 3 system-image package identifiers:

- `system-images;android-30;android-wear;arm64-v8a`
- `system-images;android-30;android-wear;x86`

The ARM64 package is the relevant candidate for an A10-based iPhone. The x86 package is not a direct match for the iPhone's ARM64 host.

These package identifiers are leads for locating and inspecting an authorized SDK installation, not proof that a particular archive is currently downloadable or that its image can boot under this project's QEMU build. Before using an image, record its SDK package metadata, revision, archive checksum, license/redistribution terms, image layout, and ABI.

Reference leads:
- Android SDK package catalog snapshot: https://gist.github.com/alvr/8db356880447d2c4bbe948ea92d22c23
- Android Developers, Wear OS emulator setup and architecture notes: https://developer.android.com/training/wearables/get-started/emulator
- Android Developers, AVD management and system-image metadata: https://developer.android.com/studio/run/managing-avds

## Why the current API 20 runtime cannot simply load it

The current app is explicitly wired for the legacy API 20 guest package:

- `WearGuestPackageStore.requiredFiles` expects `kernel-qemu`, `ramdisk.img`, `system.img`, and `userdata.img`.
- `WearQemuRuntime` starts the custom `goldfish-wear` machine with a legacy Goldfish kernel command line.
- The current board and its NAND/MMC/Pipe adapters were developed around the API 20 Goldfish device contract.
- The repository README correctly states that the QEMU CPU/device loop is not yet executed by the iOS app as a verified Android guest boot.

Android 11-era emulator images may use a different kernel, boot-image format, partition layout, device tree, board model, and hardware services. We must inspect the actual API 30 package before choosing between a compatible Goldfish configuration, a Ranchu/virt-style board, or another machine. Renaming files or passing an API 20 command line to a newer image would not establish compatibility.

## iPhone 7 constraints

- The A10 host is ARM64, so ARM64 guest code is architecturally closer than x86 guest code.
- An ordinary iOS app cannot assume hardware virtualization or unrestricted JIT execution.
- The current QEMU iOS build uses software translation; a modern guest can therefore be much slower than on Android Studio running on a desktop.
- iPhone 7 has 2 GB of physical memory. The guest's actual memory requirement, iOS process limits, graphics memory, and runtime overhead must be measured before promising a usable Wear OS 3 experience.

A successful desktop QEMU boot is necessary evidence, but it does not prove that the same guest will run acceptably inside an iPhone 7 app.

## Porting sequence and acceptance gates

1. **Acquire and inventory an authorized API 30 ARM64 SDK package.**
   - Record the exact package ID and revision from `source.properties` / `package.xml`.
   - Record archive SHA-256 and every relevant image member's size and SHA-256.
   - Identify kernel, ramdisk or boot image, system/vendor/product partitions, userdata, and any metadata.
   - Do not commit proprietary or large guest binaries to this repository.

2. **Identify the matching virtual hardware contract.**
   - Inspect the package's AVD hardware profile and config.
   - Determine machine/board, CPU features, RAM, display geometry, input devices, storage controllers, console, framebuffer/GPU, sensors, and required Android emulator services.
   - Inspect the kernel config and enabled drivers where available.
   - Compare those requirements against upstream QEMU and this project's devices. Do not infer the board solely from the Android API level.

3. **Create a separate guest profile.**
   - Keep API 20's `goldfish-wear` path unchanged.
   - Add an API 30 ARM64 profile only after its boot assets and board requirements are known.
   - Validate package identity and architecture at import time; never let a Wear OS 3 archive be mistaken for the API 20 four-file package.
   - Keep per-profile boot arguments and storage layout separate.

4. **Prove boot on a desktop host first.**
   - Capture kernel UART, QEMU guest-error log, machine configuration, and exit status.
   - Require evidence of Android `init`, then `zygote` and `system_server`.
   - Require a real rendered framebuffer before declaring the guest booted.

5. **Validate the iOS build and device limits.**
   - Build the ARM64 iOS runtime and app package.
   - Verify every embedded dylib architecture and dependency.
   - Measure peak resident memory, startup time, frame rate, and thermal behavior on the actual iPhone 7.
   - If the guest exceeds practical memory or performance limits, report that honestly rather than weakening the boot checks.

## Useful app improvements after the guest profile is proven

These are follow-up product tasks, not claims that they are implemented here:

- A guest-profile picker that clearly labels API 20 ARM32 and API 30 ARM64.
- Import validation that displays package ID, API level, ABI, and missing assets before copying files.
- Separate per-profile boot logs with export/copy support.
- A diagnostic screen showing selected machine, CPU, RAM, boot arguments, image hashes, and QEMU runtime version.
- Safe controls for stop/restart and a clear indication when QMP is not ready.
- Display-size profiles for round and square watch layouts, plus touch and crown mapping.
- A boot-state indicator based on actual guest milestones (`init`, `zygote`, `system_server`, framebuffer), never a fabricated success marker.

## Related public iOS Android-runtime research

- Twoyi describes an Android runtime that translates Android code ahead of time and supplies a Linux-kernel interface rather than emulating an entire computer: https://twoyi.app/
- Nestvane publishes a detailed description of its AOT translation and userspace Linux compatibility layer: https://github.com/atomsprout/nestvane
- UTM/QEMU remains a different approach: it emulates a whole machine and boots a guest OS. This project's current architecture is closest to that route.

These projects are architectural references only. Their runtime code, requirements, and licenses must be reviewed independently before any code is reused.

## Current conclusion

API 30 ARM64 is the right first Wear OS 3 candidate to investigate for this ARM64 host. The next engineering task is **image and hardware-contract inspection**, not changing the existing API 20 machine blindly. No runtime boot fix should be merged until the real guest reaches Android userspace and produces a verified framebuffer.
