# WearCore Port — technical plan

## Goal

Build a new, standalone emulator engine for iPhone 7 (A10, arm64, iOS 15.8.x) whose long-term target is an interactive, genuine Wear OS guest. This is not a watch-face mock-up and not a fork of the UTM user interface.

## First guest target

Use **Android Wear 4.4W (API level 20, June 2014)** as the first research target. Android Wear was the original product name; Google later renamed the platform Wear OS. The first SDK release specifically targeted Android Wear at API 20, with round and square watch profiles.

Important qualification: do not assume that a complete, redistributable Google Wear OS image or all Google system applications/services are available as open source. The first boot target may need to be an AOSP-compatible Android 4.4W-era base with an independently implemented watch system layer. Any proprietary Google components must remain outside the project unless their licensing explicitly permits use and redistribution.

## Proposed architecture

- `core/`: emulator lifecycle, machine configuration, memory map, virtual clock and device bus.
- `cpu/`: ARM guest execution through QEMU TCG, initially interpreter-first for the iOS feasibility test.
- `devices/`: virtual display, touch, buttons, rotary crown, storage, timer and basic sensors.
- `android/`: boot image, kernel/ramdisk/system image loading and Android boot protocol.
- `display/`: guest framebuffer to a native iOS view; no simulated Wear UI in place of guest pixels.
- `ios-app/`: SwiftUI shell and input mapping only.
- `tests/`: host-side boot, CPU, memory, display and input tests.

The engine should be isolated from the iOS front end so it can be built and tested on a desktop host before being embedded in the phone app.

## Milestones and acceptance criteria

1. **Feasibility spike:** build a minimal ARM system under QEMU TCG on a desktop host; prove CPU, RAM, serial console and storage work.
2. **Android boot proof:** boot a legally obtained, compatible Android Wear-era/AOSP image to an Android userspace console or launcher on the desktop host.
3. **Watch hardware model:** implement round display geometry, touch, side buttons and rotary input; verify events reach the guest.
4. **iOS engine port:** compile the same core for arm64 iOS 15, with a static/interpreter execution path and bounded memory use.
5. **iPhone 7 performance test:** measure boot time, RAM, frame rate and thermal behavior. Do not claim support until these tests pass.
6. **Wear layer:** add only the watch-specific system components that can be sourced, built and redistributed legally; clearly label missing proprietary services.

## Hard constraints / risks

- iPhone 7 has no user-accessible hardware virtualization path for this guest. ARM guest execution therefore needs software emulation and may be very slow.
- The original Android Wear API 20 emulator target used the ARM `armeabi-v7a` ABI; emulating this 32-bit guest on the phone is only a starting experiment and does not guarantee acceptable performance.
- iOS code-signing and executable-memory rules constrain dynamic translation. The initial iOS proof should not depend on generating executable code at runtime.
- Modern Wear OS images are not interchangeable with old Android Wear images. Current official emulator images use the Android Emulator's AVD stack and specific device profiles.
- Google Play services, Play Store and other proprietary components are not part of a generic AOSP build and must not be represented as included when they are not.

## Reference material

- AOSP: [Android Emulator virtual devices and custom system images](https://source.android.com/docs/setup/test/avd)
- Android Developers: [Android 4.4W (API level 20) platform release notes](https://developer.android.com/tools/releases/platforms)
- Android Developers: [Original Android Wear API 20 development documentation](https://android.googlesource.com/platform/frameworks/base/+/3f7dac5a1ccf5d464070c1a067d1d50741bdbd0e/docs/html/training/wearables/apps/creating.jd)
- Android Developers: [Testing on the Wear OS emulator](https://developer.android.com/training/wearables/get-started/emulator)

## Current status

Planning document only. No QEMU engine, Android image, or successful guest boot is included yet. The next implementation task is the desktop-host ARM/QEMU feasibility spike, not another SwiftUI mock-up.
