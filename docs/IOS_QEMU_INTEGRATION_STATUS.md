# iOS QEMU integration status

## What is actually in the iOS app today

- The SwiftUI app builds a watch-shaped interactive prototype.
- `WearCoreRuntime` owns the native C input/event model.
- Touch, power/volume buttons, and crown gestures are forwarded to that model.
- The app target compiles `engine/src/wearcore_device.c` and the C bridge.
- The boot-log view accepts guest serial bytes, but no serial source is connected.
- No QEMU CPU, machine, RAM map, Goldfish NAND/MMC devices, or Android guest is currently linked into the app.

## What CI now checks

The macOS workflow compiles the iOS arm64 C core and builds/links the SwiftUI app for the iOS Simulator. These checks validate app integration and the native input bridge only. They are not an iOS QEMU build and do not produce a bootable Android emulator IPA.

## Remaining engineering gates

1. Port the QEMU 9.2 ARM system-emulation sources and required GLib/Pixman dependencies into an iOS arm64 build. The current Linux CI build is a host executable and cannot be linked into the iOS app.
2. Refactor the QEMU system entry point/event loop into an in-process library lifecycle with explicit create/start/stop and serial/framebuffer callbacks. Calling a command-line `qemu-system-arm` executable or spawning a child process is not an iOS app integration strategy.
3. Validate TCG code generation and executable-memory policy on the actual iOS 15 device. Do not assume JIT entitlement or executable-memory permissions are available to an ordinary app or because the device is managed by TrollStore.
4. Implement bounded guest RAM, display/framebuffer presentation, input injection, block backends, and serial output on the iOS app's lifecycle/threads.
5. Only then add the actual guest image and boot tests. A simulator app build or a native C-core archive must never be reported as a successful guest boot.

## Current acceptance state

- [x] iOS arm64 native device-model C sources compile in CI.
- [x] SwiftUI app target is configured to compile/link in the iOS Simulator CI job.
- [x] UI touch/button/crown events reach the native event model.
- [ ] QEMU ARM system emulator is built for iOS arm64.
- [ ] QEMU is linked and runs in-process in the app.
- [ ] UART is connected to the boot-log store.
- [ ] Android Wear API 20 guest reaches Android userspace on a physical iPhone.

The final four items are deliberately open. No QEMU embedding or Android boot is claimed.
