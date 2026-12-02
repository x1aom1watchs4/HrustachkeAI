# WearCore Port — technical plan

## Goal

Build a new, standalone emulator engine for iPhone 7 (A10, arm64, iOS 15.8.x) whose long-term target is an interactive, genuine Android Wear guest. This is not a watch-face mock-up and not a fork of the UTM user interface.

## First guest target

Use **Android Wear 4.4W (API level 20, June 2014)** as the first research target. Android Wear was the original product name; Google later renamed the platform Wear OS. The historic API 20 AVD profile was ARM `armeabi-v7a`, with 320 × 320 round or square watch display definitions.

Do not assume that a complete, redistributable Google Wear image or all Google system applications/services are available as open source. The first boot target may need to be an AOSP-compatible Android 4.4W-era base with an independently implemented watch system layer. Proprietary Google components must remain outside the project unless their licensing explicitly permits use and redistribution.

## Guest compatibility decision

A stock modern QEMU ARM machine is not automatically compatible with an old Android Wear AVD. Legacy Android SDK images use Android-specific virtual hardware known as **Goldfish**. Google's emulator documentation describes the classic engine (QEMU 1.x) as the engine for legacy images before Lollipop; the later QEMU2 engine did not support 32-bit ARM system images in the historical architecture.

Therefore the intended port is:

- Use a modern upstream QEMU ARM TCG core as the maintainable CPU/system-emulation base.
- Port/adapt the required Goldfish ARM board and peripheral models from AOSP's Android emulator sources.
- Boot a 32-bit ARMv7 Android Wear 4.4W-compatible kernel and system image against that Goldfish-compatible machine.
- Do not call a generic `versatilepb` or `virt` Linux boot an Android Wear boot.

The current upstream-QEMU CI build is only a host-side engine build smoke test. It does **not** prove Goldfish compatibility or Android boot.

## Proposed architecture

- `engine/core/`: emulator lifecycle, machine configuration, memory map, virtual clock and device bus.
- `engine/cpu/`: ARM guest execution through QEMU TCG; evaluate interpreter/TCI mode for iOS constraints.
- `engine/android/goldfish/`: Goldfish ARM board, interrupt/timer/RTC, serial, display/input, storage and other devices required by the selected API 20 guest.
- `engine/devices/`: WearCore host-facing round display, touch, side buttons, rotary crown and virtual sensors.
- `engine/android/boot/`: kernel, ramdisk, system image and boot-parameter loading.
- `engine/display/`: guest framebuffer to a native iOS view; never replace guest pixels with a simulated Wear interface.
- `Sources/`: SwiftUI front end and C bridge only.
- `engine/tests/`: host-side CPU, memory, Goldfish device, display, input and boot tests.

The engine must remain isolated from the iOS front end so it can be built and tested on a desktop host before being embedded in the phone app.

## Milestones and acceptance criteria

1. **Engine feasibility:** build upstream QEMU ARM TCG on a desktop host; prove the ARM system emulator starts. Add a minimal ARM boot fixture and serial-console test.
2. **Goldfish + Android boot proof:** port the Goldfish machine/peripherals needed by the selected kernel, then boot a legally obtained API 20-compatible image to Android userspace on the desktop host.
3. **Watch hardware model:** implement round display geometry, touch, side buttons and rotary input; verify events reach the guest input stack.
4. **iOS engine port:** compile the same core for arm64 iOS 15, using a non-JIT execution path for the first proof and bounded memory use.
5. **iPhone 7 performance test:** measure boot time, RAM, frame rate and thermal behavior. Do not claim support until these tests pass.
6. **Wear layer:** add only watch-specific system components that can be sourced, built and redistributed legally; clearly label missing proprietary services.

## Hard constraints / risks

- iPhone 7 has no user-accessible hardware virtualization path for this guest. ARM guest execution therefore needs software emulation and may be very slow.
- The guest is 32-bit ARMv7 while the iPhone app is arm64. QEMU must translate guest instructions in software.
- iOS code-signing and executable-memory rules constrain dynamic translation. The first iOS proof should not depend on generating executable code at runtime; interpreter execution may be substantially slower.
- A 320 × 320 display profile does not mean the complete Android system will fit comfortably in the phone's memory budget.
- Modern Wear OS images are not interchangeable with Android Wear 4.4W. Kernel, boot image, board and device-tree expectations must match.
- Google Play services, Play Store and other proprietary components are not part of a generic AOSP build and must not be represented as included when they are not.

## Reference material

- Android Developers: [Android 4.4W (API level 20) platform release notes](https://developer.android.com/tools/releases/platforms)
- Android Developers: [Historic Android Wear API 20 AVD profile (ARMv7, 320 × 320)](https://android.googlesource.com/platform/frameworks/base/+/3f7dac5a1ccf5d464070c1a067d1d50741bdbd0e/docs/html/training/wearables/apps/creating.jd)
- AOSP: [Goldfish virtual hardware specification](https://android.googlesource.com/platform/external/qemu/+/master/docs/GOLDFISH-VIRTUAL-HARDWARE.TXT)
- AOSP: [Android emulator source architecture — classic QEMU1 and QEMU2](https://android.googlesource.com/platform/external/qemu/+/emu-master-dev/android/docs/DEVELOPMENT.md)
- QEMU: [Build system architecture](https://www.qemu.org/docs/master/devel/build-system.html)

## Current status (2026-12-02)

Verified in GitHub Actions on the `wearcore-port` branch:

- The upstream QEMU ARM host build completed successfully, producing the host smoke-test binary.
- The UTM QEMU 10.0.12 ARM Goldfish integration and qtests completed successfully on Linux. This validates the injected machine/device sources against that QEMU revision, but does not prove that the iOS TCI build succeeds.
- The portable WearCore C device-model tests passed.
- The iOS 15 arm64 WearCore C device-model archive compiled successfully. This archive contains the portable device models only; it is not the QEMU CPU/runtime.
- The QEMU 9.2/10 property-array migration test, guest package inspection tests, NAND packer tests and API 20 boot-runner tests passed.

The first full UTM iOS TCI build attempt exposed a checkout-script defect: a `--no-checkout` clone could report the pinned commit in `HEAD` while leaving the working tree empty. The helper now explicitly checks out the pinned commit, and the macOS workflow installs the prerequisites required by UTM. That corrected full iOS build is pending CI verification.

The application remains a SwiftUI prototype with a native input-device model. The guest UART log store now marshals updates onto the main queue so a future QEMU worker-thread callback can safely feed it, but no QEMU serial producer is connected yet.

Not yet verified:

- A completed ARM32 QEMU TCI shared-library build for iOS.
- A supported in-process QEMU start/stop interface linked into the app.
- A guest serial callback or guest framebuffer connected to SwiftUI.
- A successful Android Wear API 20 guest boot on desktop or iPhone.
- A signed IPA, installation on iPhone 7, or performance/thermal measurements on that device.
- The complete Wear-specific system layer and any proprietary Google services.

Milestone interpretation: host QEMU feasibility and the host-side Goldfish integration gates have passed; the API 20 guest boot gate, full iOS runtime gate, app integration gate and physical-device performance gate remain open. No Android boot or iPhone compatibility claim is made.
