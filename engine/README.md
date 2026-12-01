# WearCore Engine

This directory is the native emulator-engine work area. The SwiftUI watch shell is not the guest system and must never be treated as proof of emulation.

## Current implementation state

- QEMU upstream ARM system-emulator build is exercised by `.github/workflows/wearcore-engine.yml`.
- The CI smoke test verifies that `qemu-system-arm` can be built and started.
- No Android/Wear OS guest has booted yet.
- No iOS engine binary is produced yet.

## Guest compatibility warning

The historic Android Wear API 20 emulator profile was an ARM `armeabi-v7a` virtual device configured by Android's emulator tooling. A generic upstream QEMU ARM board is **not automatically compatible** with that image: Android emulator images can depend on emulator-specific boards and peripherals (for example legacy Goldfish devices). The next guest milestone must identify the exact image's machine, kernel, boot image and device dependencies before selecting a board or claiming compatibility.

The project must not bundle proprietary Google Play services or a copyrighted system image without appropriate rights. A user-supplied, legally obtained image can be tested locally; CI should use only redistributable test fixtures.

## Build the upstream ARM host emulator

On Ubuntu with the dependencies listed in `scripts/build-qemu-host.sh`:

```sh
./scripts/build-qemu-host.sh
```

The result is a host executable under `build/qemu-host/build/arm-softmmu/qemu-system-arm`.

## Planned separation

- QEMU core and ARM TCG: guest execution and machine emulation.
- Android machine compatibility: board and peripheral models required by the chosen guest image.
- WearCore devices: round display, touch, side buttons, rotary input and virtual sensors.
- iOS front end: rendering and input only; it must not fake guest operating-system screens.
