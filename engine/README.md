# WearCore Engine

This directory is the native emulator-engine work area. The SwiftUI watch shell is not the guest system and must never be treated as proof of emulation.

## Current implementation state

- A portable C11 virtual-watch device model exists for the 320 × 320 RGB565 framebuffer, touch, side buttons, and crown events.
- Standalone Goldfish framebuffer and interrupt-controller MMIO behavior models exist with unit tests.
- CMake builds the portable device-model libraries and CTest runs their host tests.
- A CI smoke build is configured for upstream QEMU's ARM system emulator.
- The Goldfish models are not yet adapted to QEMU `MemoryRegion`/`SysBusDevice`, and no Android/Wear OS guest has booted.
- No iOS engine binary is produced yet.

## Guest compatibility warning

The historic Android Wear API 20 emulator profile was an ARM `armeabi-v7a` virtual device configured by Android's emulator tooling. A generic upstream QEMU ARM board is **not automatically compatible** with that image: Android's legacy emulator used Goldfish virtual hardware. The Goldfish device models in this repository are an initial standalone implementation, not a complete virtual board.

The intended architecture is a modern QEMU ARM TCG core plus a Goldfish compatibility layer ported from the public AOSP hardware specification. The upstream QEMU host build is only a build smoke test; it does not prove guest compatibility.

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

The result is a host executable under `build/qemu-host/build/arm-softmmu/qemu-system-arm`.

## Next engineering steps

1. Adapt the standalone Goldfish models to QEMU's device framework and connect their IRQs to an ARM board.
2. Implement the Goldfish platform bus, timer/RTC, serial console and storage needed by the selected API 20 kernel.
3. Boot a matching Android Wear-era guest on desktop QEMU.
4. Port the engine to arm64 iOS using an interpreter-first execution path.
5. Benchmark on iPhone 7 before making any performance claims.
