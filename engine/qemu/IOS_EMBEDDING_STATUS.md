# iOS QEMU embedding status

## Verified current state

The iOS application is **not a QEMU emulator yet**.

- `project.yml` compiles the SwiftUI `Sources/` tree, `engine/src/wearcore_device.c`, and `Sources/WearCoreBridge.c`. It does not compile `engine/qemu/` or link a QEMU runtime.
- `WearCoreBridge.c` forwards touch, button, and crown events to the portable `wc_device` model. It does not create an ARM CPU, guest RAM, QEMU main loop, block devices, or a serial chardev.
- `WearCoreRuntime.swift` owns that input model only. `WearBootLogStore.appendGuestSerial(_:) ` accepts bytes, but no QEMU serial producer is connected.
- The `ios-arm64-core` CI job builds a native input/device-model archive. It is not an iOS QEMU build and does not prove a guest can boot.
- `scripts/build-qemu-host.sh` builds an Ubuntu/Linux `qemu-system-arm` executable for host qtests. That executable is not an iOS framework or an iPhone-compatible runtime.

## A verified iOS-capable QEMU path: UTM's fork

A real iOS build route exists; it is not the upstream QEMU 9.2 host build used by this repository.

The UTM project maintains a patched QEMU distribution. At UTM commit
`3d4b8d8cb1ce93a8b1a9610695c12487685f0c15` (2026-11-18), its source manifest pins
`utmapp/qemu` release `v10.0.12-utm`, and its build script supports
`ios`, `ios_simulator`, `ios-tci`, and `ios_simulator-tci` platforms.

For arm64, the `ios-tci` profile configures QEMU with a threaded TCG
interpreter (`--enable-tcg-threaded-interpreter`), a shared-library build
(`--enable-shared-lib`), iOS-specific coroutine/ucontext support, and a
target list that includes `aarch64-softmmu`. It skips USB builds. The UTM
script builds a matching iOS sysroot and applies its QEMU 10.0.12 patch set.

Reference checkout and documented build entry point:

```sh
git clone https://github.com/utmapp/UTM.git
cd UTM
git checkout 3d4b8d8cb1ce93a8b1a9610695c12487685f0c15
./scripts/build_dependencies.sh -p ios-tci -a arm64
```

This is a macOS/Xcode/Homebrew build, not a Linux cross-compile command. UTM's
script checks for Homebrew LLVM, the iOS SDK toolchain, and its own dependency
tooling, and downloads/builds a substantial dependency set. The result is a
candidate iOS QEMU sysroot under
`sysroot-iOS-TCI-arm64` (with the corresponding build directory
`build-iOS-TCI-arm64`).

**Important limitation:** this does not automatically make this repository's
`goldfish-wear` machine available in the UTM app. Our current machine and
device glue are integrated against upstream QEMU 9.2 APIs; UTM's pinned fork is
QEMU 10.0.12 with additional patches. The Goldfish device sources must be
ported to that fork, built into its shared runtime, and linked into this
project's Xcode target. The exported runtime symbols and exact library layout
must be inspected from the produced sysroot; they must not be guessed.

UTM references:
- UTM build scripts and pinned QEMU source manifest:
  https://github.com/utmapp/UTM/tree/3d4b8d8cb1ce93a8b1a9610695c12487685f0c15
- iOS development guide:
  https://docs.getutm.app/advanced/ios/
- UTM QEMU fork:
  https://github.com/utmapp/qemu

## Required embedding architecture

After the QEMU 10.0.12 port is built, the app still needs an owned in-process
C ABI, for example:

1. `wc_qemu_start(config, callbacks)` validates file URLs and starts the QEMU
   runtime on a dedicated worker thread.
2. `wc_qemu_stop()` requests a graceful stop and joins the worker; it must not
   terminate the app process.
3. A serial callback forwards guest UART bytes to Swift without blocking the
   vCPU thread.
4. A display callback publishes completed guest framebuffer frames to a
   Swift-managed buffer.
5. The app supplies the kernel, ramdisk, ext4 system/data/cache images, and
   optional removable-media image through app-owned file URLs.

The QEMU main loop and all guest-device state must remain off the SwiftUI main
thread. Callback lifetime, thread shutdown, file access, and memory ownership
need explicit tests. The QEMU CLI entry point currently assumes process-style
startup/shutdown; embedding requires a supported in-process entry point or a
carefully maintained integration patch.

## CPU execution options and risk

The UTM `ios-tci` profile is the most realistic first proof of concept for an
iPhone build that cannot rely on ordinary JIT access. TCI is a portability
interpreter and is very slow compared with native TCG JIT; performance on the
target iPhone must be measured before promising useful Android Wear speed.
UTM also has non-TCI iOS builds, but those rely on its iOS-specific private
hypervisor/JIT integration and should not be assumed to work in a normal
App-Store-style process.

References:
- QEMU TCI documentation and performance caveat:
  https://www.qemu.org/docs/master/devel/tcg.html
- UTM's iOS-specific build profiles:
  https://github.com/utmapp/UTM/blob/3d4b8d8cb1ce93a8b1a9610695c12487685f0c15/scripts/build_dependencies.sh

## Acceptance gates

- [ ] Build UTM's QEMU 10.0.12 fork for iOS arm64 with the `ios-tci` profile.
- [ ] Port this repository's Goldfish machine, NAND/MMC, qemu_pipe, and board
      integration from QEMU 9.2 to the pinned UTM QEMU 10.0.12 source.
- [ ] Confirm the shared runtime exports a stable start/stop entry point and
      determine all dynamic-library dependencies from the built sysroot.
- [ ] Link the runtime and dependencies into the actual Xcode app target.
- [ ] Start and stop a no-guest `goldfish-wear` machine from a Swift-owned
      runtime thread without hanging or terminating the app.
- [ ] Feed serial bytes through the bridge and verify the callback on Swift.
- [ ] Boot a small ARM test guest and render its framebuffer.
- [ ] Measure instruction throughput, memory use, thermal behavior, and
      sustained runtime on the target iPhone.
- [ ] Only after those gates pass, connect the API 20 kernel, ramdisk, and
      storage images.

Until these gates pass, the iOS application remains a UI plus a native
input-device model. No QEMU-in-IPA or Android Wear boot claim is made.
