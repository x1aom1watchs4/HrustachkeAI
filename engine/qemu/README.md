# QEMU legacy Goldfish integration

The host-side QEMU integration is pinned to upstream QEMU `v9.2.0` and is applied by `scripts/integrate-qemu-goldfish.py` during the host build.

## Included in this bring-up

- A dedicated `goldfish-wear` ARM machine with one Cortex-A8 CPU, RAM at physical address zero and legacy Linux machine ID 1441.
- A legacy Goldfish PIC adapter at `0xff000000`, with CPU IRQ/FIQ parent outputs. FIQ remains deasserted because the documented legacy register interface does not unmask FIQ lines.
- A legacy Goldfish platform-bus adapter at `0xff001000`, implementing legacy device enumeration, IRQ signaling and guest-physical-memory name copies.
- QEMU's Goldfish TTY at `0xff002000`, connected to the first serial backend.
- A legacy Goldfish timer adapter at `0xff003000`, driven by QEMU's virtual clock.
- A legacy Goldfish RTC adapter at `0xff010000`, reporting host wall-clock time in whole-second nanoseconds and accepting the legacy no-op alarm/clear registers.
- A legacy RGB565 framebuffer adapter at `0xff011000`, with guest RAM reads, display refresh, rotation/blank controls, VSYNC and BASE_FLUSHED status.
- A legacy Goldfish events/input adapter at `0xff012000`, with an event FIFO and QEMU input-event integration.

The board's current source map is: PIC `0xff000000`, bus `0xff001000`, TTY `0xff002000`, timer `0xff003000`, MMC slots `0xff005000` and `0xff007000`, RTC `0xff010000`, framebuffer `0xff011000`, events `0xff012000`, NAND `0xff013000`, and qemu_pipe `0xff014000`. The board registers these devices on the legacy platform bus before realizing it. The current QTest smoke test checks bus enumeration and device-name copies, framebuffer register behavior and refresh status, and input-event FIFO behavior. This map is what the current source implements; it has not yet been confirmed against a real API 20 guest kernel.

## Build and verification

Run `scripts/build-qemu-host.sh`. It clones QEMU v9.2.0, applies the integration, compiles `qemu-system-arm`, and runs the host-side integration tests. CI currently verifies that both the QEMU ARM host job and the iOS ARM64 C-core compilation job pass.

## Explicit limitations

This is a **host-side machine/device bring-up, not a bootable Wear OS emulator yet**.

Still missing or not verified:

- A legally usable, exact Android Wear 4.4W / API 20 ARM guest package (kernel, ramdisk and system image) whose components are known to match.
- Booting that guest through the legacy `android_arm` Goldfish contract and confirming kernel device discovery from serial logs.
- Exact API 20 guest compatibility for the currently implemented framebuffer and events adapters.
- Legacy Exact RTC allocation/order expected by the target guest remains provisional; MMC/storage and pipe devices required by the actual kernel/userspace are still missing.
- Android userspace startup and the Wear watch UI.
- Embedding/running the CPU emulator and guest device loop inside the iOS app, then measuring performance on iPhone 7.

The historical Android Wear setup documentation identifies API 20 and the ARM `armeabi-v7a` ABI, but that does not by itself provide a currently available, redistributable guest image. Do not commit proprietary system images or use an unverified mirror. No claim is made that an Android guest boots.
