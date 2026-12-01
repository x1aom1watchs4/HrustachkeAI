# WearCore Engine

This directory is the native emulator-engine work area. The SwiftUI watch shell is not the guest system and must never be treated as proof of emulation.

## Current implementation state

- A portable C11 virtual-watch device model exists for the 320 × 320 RGB565 framebuffer, touch, side buttons, and crown events.
- Standalone Goldfish framebuffer and legacy interrupt-controller behavior models exist with unit tests. They are protocol-development fixtures, not yet QEMU devices.
- CMake builds the portable device-model libraries and CTest runs their host tests.
- Upstream QEMU 9.2 already contains reusable Goldfish PIC, TTY and RTC SysBus devices. The host build script checks that these device types are present in the compiled ARM emulator.
- No Goldfish ARM board, Goldfish framebuffer QEMU device, Android/Wear OS guest boot, iOS engine binary or iPhone 7 performance result exists yet.

## Guest compatibility warning

The historic Android Wear API 20 emulator profile was an ARM `armeabi-v7a` virtual device configured by Android's emulator tooling. A generic upstream QEMU ARM board is **not automatically compatible** with that image: Android's legacy emulator used Goldfish virtual hardware.

The selected approach is to reuse upstream QEMU's ARM TCG core and its existing Goldfish PIC/TTY/RTC implementations, then add the remaining board wiring, memory map, framebuffer and peripherals required by the actual guest kernel. The independent C models in this repository are not a complete virtual board and must not be presented as one.

The upstream QEMU host build and device-registration check are feasibility tests only; they do not prove guest compatibility or Android boot.

The project must not bundle proprietary Google Play services or a copyrighted system image without appropriate rights. A user-supplied, legally obtained image can be tested locally; CI should use only redistributable test fixtures.

## Build the portable device models

On a host with CMake and a C11 compiler:

```sh
cmake -S engine -B build/wearcore -DCMAKE_BUILD_TYPE=Release
cmake --build build/wearcore --parallel
ctest --test-dir build/wearcore --output-on-failure
```

## Build the upstream ARM host emulator

On Ubuntu with the dependencies listed in `scripts/build-qemu-host.sh`:

```sh
./scripts/build-qemu-host.sh
```

The result is a host executable under `build/qemu-host/build/qemu-system-arm`.

## Next engineering steps

1. Add a QEMU ARM machine with the memory map and board wiring expected by a selected Android Wear 4.4W kernel.
2. Connect QEMU's Goldfish PIC, TTY and RTC devices, then implement framebuffer, timer and input peripherals still missing from upstream QEMU.
3. Boot a legally obtained, matching Android Wear-era kernel and system image on desktop QEMU; use serial logs to resolve missing devices.
4. Port the engine to arm64 iOS using an interpreter-first execution path and verify iOS 15 build compatibility.
5. Benchmark boot time, RAM, frame rate and thermal behavior on iPhone 7 before making any performance claims.
