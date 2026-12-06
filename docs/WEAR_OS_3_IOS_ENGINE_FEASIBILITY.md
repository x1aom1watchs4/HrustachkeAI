# iOS engine feasibility audit: why API 30 is not a target toggle

This audit is based on the current repository scripts and Swift runtime. It records the concrete delta between the working legacy integration and the required Wear OS 3 path.

## What the current iOS build actually produces

The existing iOS build pipeline is deliberately scoped to the legacy API 20 path:

- `scripts/patch-utm-build.py` inserts `arm-softmmu` into UTM's threaded-TCI target list. It does not request `aarch64-softmmu`.
- The same patcher calls `scripts/integrate-qemu-goldfish.py`, which injects the project's custom Goldfish device sources into the UTM QEMU tree.
- `scripts/build-qemu-ios-utm.sh` expects the output `libqemu-arm-softmmu.dylib` and verifies the injected `goldfish_wear` and legacy pipe sources.
- `Sources/WearQemuRuntime.swift` loads `libqemu-arm-softmmu.dylib`, invokes `qemu-system-arm`, and selects `-machine goldfish-wear`.
- `Sources/WearOS3RuntimeProfile.swift` correctly blocks API 30 from this runtime.

Therefore, adding an ARM64 target name to the current script would not port Wear OS 3. It would still lack the Android Emulator's Ranchu machine, Android-specific QEMU devices and glue, the right boot/storage contract, and an ARM64 runtime launcher.

## The required iOS port is a separate engine integration

A genuine API 30 iOS runtime needs all of the following:

1. **AOSP QEMU2/Ranchu source integration.** Use the Android Emulator fork and its Android-specific Ranchu implementation, not just generic upstream QEMU's ARM64 target.
2. **ARM64 guest target in the iOS build.** Build the appropriate AArch64 system emulator code for iOS arm64 host under the chosen TCG execution mode. Confirm that the target can be compiled and linked with the iOS SDK; do not assume the desktop AOSP build configuration is portable.
3. **Host platform adaptation.** Audit Android Emulator host dependencies and replace or disable desktop-only UI, graphics, windowing, host services, and unsupported OS interfaces while preserving required guest-facing device models.
4. **iOS process and memory model.** Validate executable memory/JIT constraints, TCI compatibility, thread behavior, file mapping, sandbox paths, and memory pressure on iOS 15.
5. **Dedicated runtime contract.** Add a distinct ARM64 Ranchu loader, argument builder, QMP/input bridge, UART diagnostics, and framebuffer output. Keep the existing ARM32 Goldfish runtime intact.
6. **End-to-end acceptance.** First reproduce the desktop reference boot, then prove Android init, zygote, system_server, and framebuffer on iPhone hardware.

## Immediate next engineering experiment

Before attempting a large iOS build, isolate the smallest buildable AOSP QEMU2/Ranchu subset and inventory its host dependencies. Produce a compile-only iOS ARM64 prototype for the AArch64 QEMU target and Ranchu device sources. The prototype must report which source files compile, which host dependencies block the build, and the final linked target architecture.

Do not modify the production app to select this experimental engine until the compile/link prototype exists. Do not remove the API 30 boot blocker until a real guest boot has been verified.

## Feasibility constraints

The target iPhone 7 has 2 GB RAM. A software-emulated ARM64 guest on an A10 device may be too slow or exceed memory limits even if the engine compiles. This is a feasibility risk, not a proven impossibility; only on-device measurements can settle it.

No ETA is claimed. The next measurable result is a compile/link feasibility report for an AArch64 Ranchu iOS prototype, followed by the desktop reference boot.
