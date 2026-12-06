# iOS engine feasibility audit: ARM64 target exists, Ranchu integration does not

This audit corrects the earlier statement that the pinned iOS build does not request `aarch64-softmmu`. The exact pinned UTM build script already requests that generic guest target for its arm64 iOS threaded-TCG profile. The missing work is the Android Emulator Ranchu machine/device integration and the compatibility gap between the two QEMU forks.

## What the pinned iOS build already provides

The repository pins UTM at `3d4b8d8cb1ce93a8b1a9610695c12487685f0c15`. Its `scripts/build_dependencies.sh` sets the arm64 `ios-tci` target list to include:

- `aarch64-softmmu`
- `i386-softmmu`
- `ppc-softmmu`
- `ppc64-softmmu`
- `riscv64-softmmu`
- `x86_64-softmmu`
- `m68k-softmmu`

The repository's `scripts/patch-utm-build.py` inserts `arm-softmmu` into that list; it does not remove `aarch64-softmmu`. Therefore the pinned build configuration already asks QEMU to compile a generic AArch64 system-emulation target for an iOS arm64 host.

However, `scripts/build-qemu-ios-utm.sh` currently validates and packages only `libqemu-arm-softmmu.dylib`. It does not verify or package the AArch64 library. More importantly, the Goldfish integration hook injects only the legacy WearCore Goldfish board/devices. It does not integrate Android Emulator's Ranchu machine or its device contract.

## The real compatibility gap: two very different QEMU source trees

The current iOS build uses UTM's pinned `qemu-10.0.12-utm` source tree.

The AOSP Android Emulator `emu-main-dev` source tree identifies itself as QEMU `2.12.0` in its `QEMU_VERSION` file. Its Ranchu board implementation is `hw/arm/ranchu.c`. That file explicitly describes Ranchu as a 64-bit ARM board combining virtio devices with Android-specific devices inherited from Goldfish.

This is not a small version difference. Copying AOSP Ranchu C files into UTM's QEMU 10 tree is not a safe drop-in integration: QEMU internal APIs, device registration, build descriptions, headers, and Android glue have diverged. The earlier plan to simply add Ranchu source files to the current UTM integration is therefore not validated.

AOSP's documented emulator build targets are desktop hosts such as `darwin_aarch64`; its documented target list does not include iOS. An iOS build would need a separate host-platform adaptation in addition to the QEMU source compatibility work.

## What Ranchu actually brings

The AOSP `hw/arm/ranchu.c` board code does more than select an ARM64 CPU. It:

- builds the guest device tree and identifies the board as `ranchu`;
- wires up the GIC and ARM timer;
- creates PL011 serial and multiple virtio-mmio transports;
- describes Android-specific Goldfish-derived framebuffer, battery, audio, input, pipe and sync devices.

A generic `aarch64-softmmu` target alone does not provide this board or its Android guest-facing device graph.

## Revised engineering plan

1. **Keep the existing API 20 runtime unchanged.** It remains the ARM32 Goldfish path.
2. **Confirm the generic iOS AArch64 output.** Extend the build validation to report whether the pinned UTM build actually emits `libqemu-aarch64-softmmu.dylib`; do not infer success from the configure target list.
3. **Choose a source strategy before porting devices.** Either adapt the required Ranchu/device sources from AOSP QEMU 2.12.0 to UTM QEMU 10.0.12, or evaluate building a compatible AOSP QEMU source base with a custom iOS host layer. Do not mix the two source trees without an explicit compatibility layer.
4. **Inventory the minimum Android device graph.** Trace Ranchu's required device models, Android glue and runtime services for this exact Wear OS 3 image. Separate mandatory guest-facing devices from desktop-only host UI and optional graphics services.
5. **Produce a compile/link prototype.** It must use the chosen source base, target iOS arm64, build the AArch64 engine and register a Ranchu machine. Record exact compiler output and linked dependencies.
6. **Only then add a dedicated Swift runtime.** Keep API 30 blocked until the ARM64 Ranchu engine, boot arguments, storage graph, UART, input and framebuffer are validated.
7. **Verify the desktop guest boot before iPhone testing.** Require Android init, zygote, system_server and a real framebuffer. Then measure memory and performance on the iPhone 7.

## Feasibility constraints

The iPhone 7 has 2 GB RAM. Software-emulating an ARM64 guest on an A10 device may be too slow or exceed memory limits even if the engine compiles. This remains an unmeasured risk, not a proven impossibility.

No build or guest boot is claimed by this audit. The next measurable result is an AArch64 library build check followed by a minimal Ranchu compile/link prototype.

## Primary source references

- [Pinned UTM build script](https://github.com/utmapp/UTM/blob/3d4b8d8cb1ce93a8b1a9610695c12487685f0c15/scripts/build_dependencies.sh)
- [AOSP QEMU version marker](https://android.googlesource.com/platform/external/qemu/+/refs/heads/emu-main-dev/QEMU_VERSION)
- [AOSP Ranchu board source](https://android.googlesource.com/platform/external/qemu/+/refs/heads/emu-main-dev/hw/arm/ranchu.c)
- [AOSP emulator build guide](https://android.googlesource.com/platform/external/qemu/+/refs/heads/emu-main-dev/android/docs/DEVELOPMENT.md)
