# QEMU legacy Goldfish integration

The QEMU integration is pinned to upstream QEMU `v9.2.0` and is applied by `scripts/integrate-qemu-goldfish.py` during the host build.

## Included in this bring-up

- A dedicated `goldfish-wear` ARM machine with one `arm926` CPU, RAM at physical address zero and legacy Linux machine ID 1441.
- A legacy Goldfish PIC adapter at `0xff000000`. It implements the classic protocol: STATUS returns the pending count, NUMBER returns the lowest pending IRQ number, and DISABLE_ALL clears asserted levels without changing enable bits. It exposes the legacy CPU IRQ and FIQ parent outputs; FIQ remains deasserted because the documented register interface does not unmask FIQ lines.
- A legacy Goldfish platform-bus adapter at `0xff001000`. It implements device enumeration, IRQ signaling and guest-physical-memory name copies. The board currently registers no dynamic peripherals on it.
- A legacy Goldfish timer adapter at `0xff003000` driven by QEMU's virtual clock, so its time pauses while the VM is paused.
- QEMU's existing Goldfish TTY at `0xff002000`, connected to the machine's first serial backend.

## Build and verification

Run `scripts/build-qemu-host.sh`. It clones QEMU v9.2.0, copies the adapters, adds the machine and device source files to QEMU's Meson/Kconfig build, compiles `qemu-system-arm`, and checks that `goldfish-wear` appears in `-machine help`.

## Explicit limitations

This is an initial machine bring-up, **not yet a bootable Wear OS emulator**. The dynamic framebuffer, events/input, RTC, audio, MMC/storage, pipes, and matching API 20 guest kernel/system image are not integrated. The platform bus is implemented but has no dynamic devices registered. No claim is made that an Android guest boots.
