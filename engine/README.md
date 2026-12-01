# WearCore Engine

This directory contains the native engine work. The SwiftUI watch shell is a separate presentation layer and is not the guest operating system.

## Verified implementation state

- A portable C11 virtual-watch device model exists for a 320 × 320 RGB565 framebuffer, touch, side buttons and crown events.
- Standalone Goldfish framebuffer, interrupt-controller and device-bus protocol models exist with host unit tests. They are fixtures for the port, not QEMU devices.
- The C device models compile for iOS 15 arm64 in CI.
- A generic upstream QEMU 9.2 ARM host binary can be built in CI. This only proves the generic ARM emulator builds; it does not prove Android Goldfish compatibility.
- The actual legacy Android ARM Goldfish machine, guest kernel boot, Wear OS system image boot and iPhone 7 execution are not yet implemented or verified.

## Correct guest compatibility target

The intended first guest is historic Android Wear 4.4W / API 20 on ARM. AOSP documents two distinct emulator generations: the classic emulator is a heavily modified QEMU 1.10 tree using the legacy Goldfish board; the newer emulator generation uses the Ranchu board. Ranchu is not a drop-in replacement for the 32-bit ARM `android_arm` Goldfish machine.

The modern Android QEMU mirror inspected during development is based on QEMU 2.12 and provides an ARM64 Ranchu board. It is useful as a reference for some individual devices, but it is not the correct machine baseline for this guest.

AOSP's kernel guidance maps KitKat 4.4 to the Goldfish 3.4 kernel family. The exact guest boot image, kernel config, machine ID and device requirements still need to be identified and matched before implementation is considered compatible.

See [PORTING_PLAN.md](android/goldfish/PORTING_PLAN.md) and [ANDROID_ARM_BOARD.md](android/goldfish/ANDROID_ARM_BOARD.md).

## Integration strategy

1. Identify and pin the exact API 20 Wear guest kernel and matching classic AOSP QEMU1 revision.
2. Build the classic Goldfish ARM machine for desktop TCG.
3. Port the legacy ARM board, interrupt controller, device bus, timer/RTC, serial console and framebuffer/input devices.
4. Boot a legally obtained matching kernel and system image on desktop and verify Android userspace and the Wear UI.
5. Only after a reproducible desktop boot, integrate the engine into iOS and test an interpreter-only path on iPhone 7.

The independent C models in this repository are not a complete virtual board. A generic QEMU smoke-test binary is not a guest boot test. The app must not be labelled a working Wear OS emulator until the guest actually boots.

## Build portable device models

On a host with CMake and a C11 compiler:

```sh
cmake -S engine -B build/wearcore -DCMAKE_BUILD_TYPE=Release
cmake --build build/wearcore --parallel
ctest --test-dir build/wearcore --output-on-failure
```

## Build generic upstream QEMU ARM

On Ubuntu with the dependencies listed in `scripts/build-qemu-host.sh`:

```sh
./scripts/build-qemu-host.sh
```

The result is a generic host executable under `build/qemu-host/build/qemu-system-arm`. It is a build prerequisite and API reference only, not the Wear OS runtime.

## Guest image and performance

The project must not bundle proprietary Google Play services or a copyrighted system image without appropriate rights. Guest testing should use a legally obtained image supplied for local testing and should not publish that image in CI artifacts.

The iPhone 7 port also needs separate verification for memory use, interpreter speed, frame rate, startup time and thermal behavior. No performance claim is valid until measured on-device.
