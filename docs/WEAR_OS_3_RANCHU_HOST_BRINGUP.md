# Wear OS 3 API 30: Ranchu host bring-up

Status: engineering plan based on the inspected SDK image and AOSP emulator source documentation. No Ranchu guest boot has been performed by this repository.

## Key architecture finding

The API 30 package contains `kernel-ranchu` and is an ARM64 Android Wear emulator image. The current app runtime is not suitable for it: `WearQemuRuntime` loads `libqemu-arm-softmmu.dylib`, starts `qemu-system-arm`, and selects the custom `goldfish-wear` machine. That runtime is explicitly an ARM32/legacy Goldfish path.

AOSP's emulator development documentation describes the newer QEMU2 engine as a separate `qemu-system-aarch64` binary for ARM64 guests. The Ranchu launcher configures that engine with the Android-specific virtual hardware. The Ranchu board is not equivalent to upstream generic `virt`, nor is it the legacy `goldfish-wear` machine.

References:
- AOSP emulator development guide: https://android.googlesource.com/platform/external/qemu/+/refs/heads/emu-main-dev/android/docs/DEVELOPMENT.md
- AOSP QEMU development notes: https://android.googlesource.com/platform/external/qemu/+/refs/heads/emu-main-dev/docs/DEVELOPMENT.TXT
- AOSP kernel/board guidance: https://android.googlesource.com/platform/external/qemu/+/emu-master-dev/android/docs/ANDROID-KERNEL.TXT

## Experimental x86_64-host launcher compatibility patch

The AOSP `emu-main-dev` launcher source contains two independent ARM64-on-x86_64 blockers:

- In the AVD sanity check, an `__x86_64__` conditional rejects ARM64 guests at API 28 and newer.
- In `getQemuArch()`, the ARM64-to-`aarch64` mapping is compiled only under `__aarch64__`, while the x86_64 build's table contains x86 mappings.

The experimental patcher in `scripts/patch-aosp-ranchu-arm64-x86_64.py` targets those exact source patterns. It removes only the API-level guard and adds the ARM64 mapping to the x86_64 table. It intentionally fails closed if the source differs, contains an ambiguous match, or appears partially patched. It makes a backup before writing.

Source inspected: https://android.googlesource.com/platform/external/qemu/+/refs/heads/emu-main-dev/android/emulator/main-emulator.cpp (launcher guard around lines 1058–1065; architecture mapping around lines 1184–1197; inspected branch head `9f3d6a29379342823a903f19c29f996988c1cac8`).

Important limitation: the host bootstrap checks out `emu-main-dev`. The exact `emu-main-dev` branch source has now been inspected and matches the patcher's expected patterns. The patcher still performs its own fail-closed check against the actual synced checkout before writing, because the branch can move. Even a successful patch and build do not establish that the ARM64 guest boots; the Ranchu engine, Android-specific devices, AVD settings, and guest boot milestones must still be verified.

## Why the existing UTM build is not enough

The current `scripts/build-qemu-ios-utm.sh` pins UTM's QEMU 10.0.12 fork and builds only `arm-softmmu` for iOS TCI. Its integration script injects the project's custom legacy Goldfish devices. It does not build the Android emulator's Ranchu machine, Android-specific QEMU glue, or the `aarch64-softmmu` iOS runtime.

Building stock upstream QEMU with `aarch64-softmmu` alone would also be insufficient: the Android Ranchu platform includes Android-specific devices and glue in the AOSP emulator fork.

## Host-first bring-up sequence

1. Obtain a reproducible AOSP emulator source checkout from the documented `emu-main-dev` branch, including its required prebuilts and build tools.
2. Build the AOSP emulator QEMU2 engine for the desktop host using the repository's `android/rebuild.sh` build system.
3. Verify that the produced ARM64 engine advertises the Ranchu machine and required devices. Record exact source revision and build manifest.
4. Create an AVD configuration matching this exact Wear OS 3 package, including CPU, memory, display, storage, graphics, and boot properties. Do not copy settings from the API 20 profile.
5. Attempt a desktop boot with the supplied local SDK image. Capture UART, QEMU diagnostics, Android init milestones, zygote, system_server, and framebuffer output.
6. Only after a repeatable desktop boot, investigate an iOS TCI port of the required Ranchu QEMU2 engine and Android-specific glue.
7. Test on the target iPhone for peak memory, startup time, frame rate, and thermal behavior. A desktop boot is not evidence that iPhone 7 can run it acceptably.

## Current implementation boundary

- API 30 ARM64 package identity and required-file manifest are isolated in `WearOS3RuntimeProfile`.
- The package store imports the package and its optional `data/` directory.
- The API 20 ARM32 Goldfish runtime remains unchanged.
- No API 30 boot button or false success marker is exposed.
- No guest image binaries are stored in the repository.

## Acceptance criteria

Do not mark API 30 as booted until logs prove Android init, zygote, and system_server have started and a real guest framebuffer is displayed. Record the machine type, QEMU source revision, exact boot arguments, image hashes, and test host for every successful boot report.
