# QEMU legacy Goldfish integration

The QEMU integration is pinned to upstream QEMU `v9.2.0` and is applied by `scripts/integrate-qemu-goldfish.py` during the host build.

## Included in this bring-up

- A dedicated `goldfish-wear` ARM machine with one `arm926` CPU and RAM at physical address zero.
- A legacy Goldfish PIC adapter at `0xff000000`. It implements the classic protocol: STATUS returns the pending count, NUMBER returns the lowest pending IRQ number, and DISABLE_ALL clears asserted levels without changing enable bits.
- A legacy Goldfish timer adapter at `0xff003000` driven by QEMU's virtual clock, so its time pauses when the VM is paused.
- QEMU's existing Goldfish TTY at `0xff002000`, connected to the machine's first serial backend.

## Build and verification

Run `scripts/build-qemu-host.sh`. It clones QEMU v9.2.0, copies the adapters, adds the machine and device source files to QEMU's Meson/Kconfig build, compiles `qemu-system-arm`, and checks that `goldfish-wear` appears in `-machine help`.

## Explicit limitations

This is an initial machine bring-up, **not yet a bootable Wear OS emulator**. The Goldfish platform bus, framebuffer, input/events, audio, MMC/storage, pipes, and matching API 20 guest kernel/system image are not integrated. No claim is made that an Android guest boots.
