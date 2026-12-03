# iOS QEMU embedding status

## Current implementation state (source present, runtime not yet verified)

The iOS application is still **not a verified Android Wear emulator**. The repository now contains an experimental QEMU integration path, but a successful iOS QEMU build and guest boot have not been demonstrated.

Implemented in the current feature branch:

- `Sources/WearGuestPackageStore.swift` imports `kernel-qemu`, `ramdisk.img`, `system.img`, `userdata.img`, `cache.img`, and an optional raw `sdcard.img`. It validates the ARM zImage marker, gzip ramdisk signature, ext4 superblock, image alignment and SD-card sector size, then copies the files into app-owned Application Support storage and restores them on later launches.
- `Sources/WearQemuProcess.c/.h` now load UTM's QEMU dylib with `dlopen` and start only the `qemu_init` / `qemu_main_loop` / `qemu_cleanup` API on a dedicated pthread in the app process. The previous `fork` / PID / `waitpid` lifecycle is removed. QEMU must be asked to quit through QMP before the worker thread can be joined.
- `Sources/WearQemuRuntime.swift` owns that in-process runner, passes the Goldfish board and guest image paths, supports the optional `wear-sdcard` MMC backend and an editable provisional kernel command line, reads guest UART from a file-backed serial chardev, and reads a shared framebuffer buffer.
- `engine/qemu/goldfish_legacy_fb.c` contains an experimental shared-memory BGRA framebuffer publisher. The protocol is defined in `engine/qemu/wearcore_framebuffer.h`; the C reader checks frame sequence consistency before Swift turns pixels into a `UIImage`.
- QEMU's QMP Unix socket is used for touchscreen ABS/BTN events, power/volume key events and crown wheel events. These are sent to the Goldfish legacy input handler in `engine/qemu/goldfish_legacy_events.c`.
- `Sources/WearEmulatorView.swift` now has guest-image import, start/stop controls, QEMU/serial status, a live-frame display path, and QMP-backed touch/button/crown controls. Its local watch-face preview remains a fallback until a guest frame arrives.
- `.github/workflows/wearcore-engine.yml` contains process/framebuffer tests, Unix QMP handshake/input tests, the pinned UTM iOS TCI build, and a dependent job intended to embed the QEMU dylib/dependencies plus a generated ext4 cache image into an unsigned IPA. A bundle verifier checks arm64 slices, `@loader_path` resolution and cache format before packaging.

These are source-level implementation claims, not test results. The latest feature-branch CI must compile these files and pass the QEMU process/framebuffer tests. The pinned UTM QEMU build must separately succeed before the runtime-enabled IPA job can run.

Important distinctions:

- `ios-arm64-core` only compiles the native WearCore C sources; by itself it is not an iOS QEMU build.
- The Linux `qemu-arm-host` artifact is for host smoke tests and is not an iOS runtime.
- The separate `iOS Build` workflow produces an unsigned prototype IPA; it does not embed the QEMU dylib.
- The `ios-app-runtime-package` job is the path intended to make an unsigned IPA with QEMU in `Frameworks/`. It has not yet been confirmed successful on the current implementation.
- No Android Wear kernel, ramdisk or system/data image is currently bundled by this repository. Those guest files must be imported into the app.
- A QEMU process starting, a kernel banner, or a displayed UI preview does not count as a successful Android boot.

The native `WearCoreBridge.c` input-device model remains a separate portable device-model library. Guest input is sent through QMP to the QEMU Goldfish input device; the older `WearCoreRuntime.swift` bridge is not itself a guest CPU or emulator.

## A verified iOS-capable QEMU path: UTM's fork

A real iOS build route exists; it is not the upstream QEMU 9.2 host build used by this repository.

The UTM project maintains a patched QEMU distribution. At UTM commit
`3d4b8d8cb1ce93a8b1a9610695c12487685f0c15` (2026-11-18), its source manifest pins
`utmapp/qemu` release `v10.0.12-utm`, and its build script supports
`ios`, `ios_simulator`, `ios-tci`, and `ios_simulator-tci` platforms.

For arm64, the `ios-tci` profile configures QEMU with a threaded TCG
interpreter (`--enable-tcg-threaded-interpreter`), a shared-library build
(`--enable-shared-lib`), iOS-specific coroutine/ucontext support, and a
target list that includes `aarch64-softmmu`, x86, PPC, RISC-V and m68k. It
skips USB builds. **The pinned UTM target list originally omits
`arm-softmmu`**, which this project needs for its 32-bit `armeabi-v7a` /
Cortex-A8 Wear API 20 guest. An AArch64-only target would not create the
required ARM32 machine.

The repository now has a guarded patch step in `scripts/patch-utm-build.py`.
It adds `arm-softmmu` to the pinned TCI target list and inserts a pre-build
hook after UTM unpacks QEMU 10.0.12 but before its QEMU compilation. That hook
runs `scripts/integrate-qemu-goldfish.py` against the extracted UTM QEMU source,
copying the current Goldfish devices and adding their Meson/Kconfig entries.
The patch rejects an unknown UTM script layout instead of silently building
without ARM32 or without the Wear machine. Regression tests cover the target
injection, hook placement and idempotence.

Reference checkout and documented build entry point:

```sh
bash scripts/build-qemu-ios-utm.sh ../UTM
```

This is a macOS/Xcode/Homebrew build, not a Linux cross-compile command. UTM's
script checks for Homebrew LLVM, the iOS SDK toolchain, and its own dependency
tooling, and downloads/builds a substantial dependency set. The WearCore helper
patches the pinned UTM build script, applies the Goldfish integration before
QEMU compilation, and checks for the integrated machine and qemu_pipe sources
after the build. The result is a candidate iOS QEMU sysroot under
`sysroot-iOS-TCI-arm64` (with the corresponding build directory
`build-iOS-TCI-arm64`).

The packaging step is deliberately separate from app integration.
`scripts/package-qemu-ios-runtime.py` walks the ARM32 dylib's transitive
Mach-O dependencies with `otool -L`, verifies each bundled dependency is
arm64, rewrites non-system load names to `@rpath`, and copies only the
required dependency closure. This avoids shipping every unrelated UTM
architecture and media/graphics library in the app candidate. Its regression
test uses a mocked Mach-O toolchain; the real dependency closure is validated
during the macOS workflow run. The resulting artifact contains the QEMU dylib,
a minimal `lib/` directory, and `RuntimeManifest.txt`. It is still a build
artifact, not yet linked or signed into the iOS application.

**Important limitation:** the new integration hook has not yet been proven by
a completed UTM QEMU 10.0.12 iOS build. QEMU 9.2 and UTM's QEMU 10.0.12 are
different source revisions; the Meson/Kconfig anchors are verified against the
pinned UTM source, but compiler/API compatibility still has to be tested. The
separate Linux compatibility job builds the same UTM QEMU release with the
Goldfish injection and its host qtests; it is not an iOS dylib build. After a
successful macOS build, the actual ARM32 shared library and its runtime
dependencies still need inspection, then linking into this app.

UTM references:
- UTM build scripts and pinned QEMU source manifest:
  https://github.com/utmapp/UTM/tree/3d4b8d8cb1ce93a8b1a9610695c12487685f0c15
- iOS development guide:
  https://docs.getutm.app/advanced/ios/
- UTM QEMU fork:
  https://github.com/utmapp/qemu

## UTM runtime launch model

The pinned UTM source contains `QEMULauncher/Bootstrap.c`, which loads a QEMU
shared library with `dlopen`, resolves `qemu_init`, `qemu_main_loop` and
`qemu_cleanup`, and offers two launch paths: `startQemuFork` starts QEMU in a
child after `fork`, while `startQemuProcess` calls the QEMU lifecycle directly.
UTM's helper is non-returning and ends with `exit()`; it cannot be copied as a
reusable application lifecycle without adaptation.

This branch now implements that adaptation in `WearQemuProcess.c`: it invokes
the three QEMU lifecycle symbols on a dedicated pthread, never calls QEMU's
`main()` entry point, retains the dylib until the QEMU thread completes, and
waits for `qemu_cleanup` to return before joining. The Swift runtime sends QMP
`quit` before waiting for that thread. This is a source-level design change;
macOS CI, real iOS runtime behavior, QMP shutdown and guest boot still need to
be demonstrated.

## Current runtime bridge architecture

The current branch uses an in-process runner rather than relying on a child
process:

1. The app validates and stores guest files in its Application Support
   directory.
2. `WearQemuRuntime` creates a shared framebuffer file, a file-backed guest
   UART log, and a short AF_UNIX QMP socket path in the app's temporary
   directory.
3. `WearQemuProcess.c` loads `libqemu-arm-softmmu.dylib` and starts
   `qemu_init`, `qemu_main_loop` and `qemu_cleanup` on a dedicated pthread.
   It retains a private copy of argv and the dylib handle for the entire
   thread lifetime. The thread sets `WEARCORE_FB_PATH` before QEMU init and
   restores the previous value after cleanup.
4. QEMU's `-serial file:` chardev writes the guest UART log. Swift polls that
   file and forwards newly-read bytes to `WearBootLogStore`. QMP
   `input-send-event` commands deliver touchscreen, keyboard and wheel events
   to the Goldfish input device. Stop sends QMP `quit`, then joins the thread.
5. The Goldfish framebuffer publisher writes BGRA8888 frames into a shared
   mmap buffer with an even/odd sequence counter. Swift copies only a stable
   frame and publishes it as the watch display image.

This design is source-level only until CI and device tests pass. QEMU and the
host app now share one process: unexpected QEMU calls to process-wide exit,
abort, or unsafe global signal/environment handlers could still terminate or
destabilize the app. QMP availability, UART writes, shared framebuffer pixels,
QEMU shutdown, Android kernel compatibility and a real guest userspace boot
must all be verified separately.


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

- [x] Add an app-side guest-image importer with format checks and persistent
      app-owned storage.
- [x] Add source for an in-process pthread QEMU lifecycle bridge, QMP-based
      stop/join, file-backed UART forwarding, and safe dylib lifetime rules.
- [x] Add source for a shared framebuffer protocol and Swift display path.
- [x] Add source for QMP touch, key and crown input routing.
- [x] Add optional raw SD-card import and an editable guest kernel command line.
- [x] Add host regression coverage for shared BGRA frame publication and Unix QMP input.
- [x] Add a runtime bundle dependency/rpath verifier for the unsigned IPA job.
- [ ] Pass the latest macOS iOS compile and process/framebuffer regression tests.
- [ ] Complete the pinned UTM QEMU 10.0.12 `ios-tci` build with
      `arm-softmmu` and the Goldfish machine integrated.
- [ ] Inspect the ARM32 dylib and the complete dependency closure.
- [ ] Produce the runtime-enabled unsigned IPA from the dependent CI job.
- [ ] Validate QMP, UART and real guest framebuffer against the built iOS dylib.
- [ ] Obtain/import the matching API 20 ARM guest images and boot a test guest.
- [ ] Verify Android userspace readiness from actual guest serial output.
- [ ] Sign and install the app on the target iPhone 7.
- [ ] Measure instruction throughput, memory use, thermal behavior and
      sustained runtime on the target phone.

The checked boxes describe implementation present in source only. They do
not mean those components have passed CI or run successfully on a device.
There is currently no verified QEMU-enabled IPA, signed install, or Android
Wear boot result.
