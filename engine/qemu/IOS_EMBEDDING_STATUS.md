# iOS QEMU embedding status

## Verified current state

The iOS application is **not a QEMU emulator yet**.

- `project.yml` compiles the SwiftUI `Sources/` tree, `engine/src/wearcore_device.c`, and `Sources/WearCoreBridge.c`. It does not compile `engine/qemu/` or link a QEMU library.
- `WearCoreBridge.c` forwards touch, button, and crown events to the portable `wc_device` model. It does not create an ARM CPU, guest RAM, QEMU main loop, block devices, or a serial chardev.
- `WearCoreRuntime.swift` owns that input model only. `WearBootLogStore.appendGuestSerial(_:) ` accepts bytes, but no QEMU serial producer is connected.
- The current `ios-arm64-core` CI job builds a native input/device-model archive. It is not an iOS QEMU build and does not prove a guest can boot.
- `scripts/build-qemu-host.sh` builds an Ubuntu/Linux `qemu-system-arm` executable for host qtests. That executable is not an iOS framework or an iPhone-compatible runtime.

## Required embedding architecture

A production app cannot rely on the current Linux host executable. The iOS target needs a separately built ARM64 QEMU system-emulation library/framework and a narrow, owned C ABI, for example:

1. `wc_qemu_start(config, callbacks)` validates paths and starts the QEMU runtime on a dedicated worker thread.
2. `wc_qemu_stop()` requests a graceful stop and joins the worker; it must not terminate the app process.
3. A serial callback forwards guest UART bytes to Swift without blocking the vCPU thread.
4. A display callback publishes completed guest framebuffer frames to a Swift-managed buffer.
5. The app supplies the kernel, ramdisk, ext4 system/data/cache images, and optional removable-media image through app-owned file URLs.

The QEMU main loop and all guest-device state must remain off the SwiftUI main thread. Callback lifetime, thread shutdown, file access, and memory ownership need explicit tests. The QEMU CLI entry point currently assumes process-style startup/shutdown; embedding requires a supported in-process entry point or a carefully maintained QEMU integration patch. Merely adding the existing host executable to Xcode will not work.

## CPU execution options and risk

The host build currently uses QEMU TCG. The QEMU ARM host architecture is supported by upstream TCG, but iOS packaging, executable-memory policy, and runtime behavior have not been tested for this project.

Upstream QEMU provides TCI, a bytecode interpreter backend, configured with `--enable-tcg-interpreter`. TCI is a portability/debugging option and is documented as very slow; it is a candidate for an iOS proof of concept, not evidence that Wear OS will run at an acceptable speed. The current Linux build option `-Dtcg_interpreter=true` does not make the result an iOS binary.

References:
- QEMU TCI implementation and configuration: https://github.com/qemu/qemu/blob/master/tcg/tci/README
- QEMU supported host build platforms and TCI performance caveat: https://www.qemu.org/docs/master/about/build-platforms.html
- QEMU system-emulation scope: https://www.qemu.org/docs/master/about/emulation.html

## Acceptance gates

- [ ] Build QEMU system emulation for the iOS 15+ arm64 SDK without relying on a subprocess.
- [ ] Link the QEMU library into the actual Xcode app target.
- [ ] Start and stop a no-guest `goldfish-wear` machine from a Swift-owned runtime thread without hanging or terminating the app.
- [ ] Feed serial bytes through the bridge and verify the callback on the Swift side.
- [ ] Boot a small ARM test guest and render its framebuffer.
- [ ] Measure instruction throughput, memory use, thermal behavior, and sustained runtime on the target iPhone.
- [ ] Only after those gates pass, connect the API 20 kernel, ramdisk, and storage images.

Until these gates pass, the iOS application remains a UI plus a native input-device model. No QEMU-in-IPA or Android Wear boot claim is made.
