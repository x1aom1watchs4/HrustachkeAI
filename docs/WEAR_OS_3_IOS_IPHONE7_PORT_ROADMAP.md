# iPhone 7 port roadmap: Wear OS 3 / API 30 ARM64

Status: **not yet ported; no API 30 guest boot has been demonstrated on desktop or iPhone**.

This document separates the desktop Ranchu bring-up from the iOS port. They are different engineering milestones. The existing iOS runtime is the legacy ARM32/Goldfish path and cannot boot the API 30 ARM64 Ranchu image as-is.

## When can the iPhone port start?

The iPhone-specific port can start after a reproducible desktop boot of this exact Wear OS 3 API 30 ARM64 package. That boot must demonstrate Android init, zygote, system_server, and a real guest framebuffer. Until then, porting against a non-booting host engine would risk implementing the wrong device model and boot configuration.

There is no honest calendar date yet. The desktop milestone is currently blocked: the stock x86_64 Android Emulator launcher rejects ARM64 API 30 AVDs, and the experimental source patch only removes that launcher restriction. It does not build the engine or prove guest compatibility. The known Windows development host also lacks the Visual Studio C++ toolchain and sufficient free disk space for the documented AOSP bootstrap preflight, so no native build should be attempted on that machine in its current state.

## Required stages

### 1. Desktop reference boot — not complete

- Build the AOSP `emu-main-dev` Ranchu/QEMU2 host engine with the experimental ARM64-on-x86_64 launcher patch enabled.
- Verify that the produced `qemu-system-aarch64` actually advertises the Android `ranchu` machine.
- Create an AVD from the verified Wear OS 3 API 30 ARM64 package.
- Capture boot logs and framebuffer evidence for init, zygote, and system_server.
- Record the exact AOSP manifest revision, QEMU revision, build configuration, AVD settings, and image hashes.

Passing a patcher unit test or finding a Ranchu string in source is not a desktop boot.

### 2. iOS QEMU2/Ranchu feasibility — not started

- Identify the minimal AOSP QEMU2 target and Android-specific Ranchu device/glue source needed by the reference boot.
- Confirm the generic `aarch64-softmmu` output from the pinned UTM iOS arm64 build. Its pinned threaded-TCG target list already includes AArch64, but the current package script validates only the ARM32 library.
- Resolve the source-version gap before integrating Ranchu: the pinned UTM source is QEMU 10.0.12, while the current AOSP emulator `emu-main-dev` source identifies as QEMU 2.12.0. Direct source copying is not assumed to be compatible.
- Build an iOS ARM64 experimental Ranchu engine using either an explicitly adapted AOSP device layer on UTM QEMU 10, or an AOSP QEMU base with a custom iOS host layer.
- Audit and replace or disable host-only dependencies (desktop UI, host windowing, desktop graphics, unavailable system APIs, and platform-specific threading/memory assumptions).
- Keep the existing API 20 ARM32 Goldfish runtime isolated; do not silently route API 30 images through it.
- Add a dedicated API 30 runtime profile and engine selection only after the new engine can initialize the Ranchu machine.

The pinned UTM build already requests generic `aarch64-softmmu`, but that target alone does not include Android's Ranchu board and emulator-specific devices. The AOSP Ranchu source also comes from a substantially different QEMU source base, so source/API compatibility must be solved explicitly.

### 3. Device integration — not started

- Connect the iOS app's imported image store to the new engine without duplicating multi-gigabyte images unnecessarily.
- Implement guest display output, touch input, power/reset, storage, and diagnostics against the verified Ranchu device model.
- Ensure guest memory and image mappings fail safely under iOS memory pressure.
- Keep diagnostics explicit: engine created, machine initialized, kernel entered, init started, zygote started, system_server started, framebuffer received. Never show “booted” based only on QEMU process startup.

### 4. iPhone 7 acceptance test — not started

The target is an iPhone 7 (A10, 2 GB RAM, iOS 15.8.8). The device test must measure peak resident memory, launch time, sustained frame rate, thermal behavior, and stability. A successful desktop boot does not imply acceptable performance on this phone. Software CPU emulation and the device's memory limit are major feasibility risks.

## Current honest status

| Milestone | Status |
|---|---|
| Wear OS 3 API 30 ARM64 image identified and checksummed | Complete |
| Existing iOS runtime confirmed as legacy ARM32/Goldfish | Complete |
| AOSP x86_64 launcher blockers identified and experimental patch added | Complete as source work; not validated by a real build |
| Ranchu host engine built and machine verified | Not complete |
| Wear OS 3 desktop guest boot verified | Not complete |
| iOS ARM64 Ranchu engine built | Not started |
| iPhone 7 guest boot verified | Not started |

**Port ETA:** unknown until stages 1 and 2 have working results. The next meaningful milestone is a real desktop Ranchu build and boot, not another UI change in the iPhone app.
