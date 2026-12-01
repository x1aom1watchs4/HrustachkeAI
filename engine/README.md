# WearCore Engine

This directory contains the native engine work. The SwiftUI watch shell is a separate presentation layer and is not the guest operating system.

## Verified implementation state

- A portable C11 virtual-watch device model exists for a 320 × 320 RGB565 framebuffer, touch, side buttons and crown events.
- Standalone Goldfish framebuffer, interrupt-controller and device-bus protocol models exist with host unit tests. They are fixtures for the port, not QEMU devices.
- The C device models compile for iOS 15 arm64 in CI.
- A generic upstream QEMU 9.2 ARM host binary can be built in CI. This only proves the generic ARM emulator builds; it does not prove Android Goldfish compatibility.
- The actual legacy Android ARM Goldfish machine, guest kernel boot, Wear OS system image boot and iPhone 7 execution are not yet implemented or verified.

## Correct guest target

The intended first guest is the historic Android Wear 4.4W / API 20 ARM environment. It expects the legacy Android emulator's `android_arm` machine, not a generic QEMU `virt` or `versatilepb` board.

The AOSP legacy board source shows the required machine ID (1441), Goldfish interrupt controller, dynamic device bus, serial console, timer/RTC, framebuffer, input/events, storage and other peripherals. The board map is recorded in [ANDROID_ARM_BOARD.md](android/goldfish/ANDROID_ARM_BOARD.md).

Modern QEMU 9.2 contains some Goldfish device implementations in target-specific configurations, but its standard `arm-softmmu` build does not provide the legacy Android ARM machine or the complete old Goldfish device bus. The project must not claim those devices are integrated merely because a different QEMU target contains a Goldfish device implementation.

## Integration strategy

The next implementation target is a compatibility layer for the legacy ARM Goldfish board:

1. Select and pin the AOSP QEMU revision that matches the Android Wear API 20 guest protocol.
2. Port the ARM board's CPU reset/boot setup, RAM layout, machine ID 1441 and Goldfish interrupt wiring.
3. Implement and register the Goldfish device bus and required peripherals: framebuffer, events/input, timer/RTC, TTY, storage and Android pipe as demanded by the selected kernel.
4. Boot a legally obtained matching kernel and system image on a desktop ARM TCG build, capturing serial logs and framebuffer output.
5. Only after a reproducible desktop boot, integrate the engine into the iOS app and test the interpreter path on the iPhone 7.

A generic QEMU smoke-test binary is not a guest boot test. The app must not be labelled a working Wear OS emulator until the guest actually boots.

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
