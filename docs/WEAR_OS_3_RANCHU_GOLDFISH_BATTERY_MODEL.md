# Wear OS 3 Ranchu Goldfish battery model

## Current implementation

`engine/qemu/goldfish_ranchu_battery.c` adds a small QEMU SysBus device implementing the Goldfish battery MMIO register ABI. The model exposes the standard status, capacity, voltage, temperature, charge-counter, and interrupt-control registers. It is built for both ARM and AArch64 TCG targets through `CONFIG_GOLDFISH_RANCHU_BATTERY`.

The model currently returns deterministic defaults to make register-level bring-up testable. It does **not** read the iPhone's battery state, does not expose a host battery service, and does not generate dynamic battery/AC change events. Its IRQ register block implements the two documented interrupt-enable bits and read-to-clear status semantics, but the current static model does not originate those events.

## Test-only placement in the legacy machine

The qtest path attaches the model to the existing ARM `goldfish-wear` legacy board at `0xff015000`, IRQ 16. This is a temporary test aperture placed after the legacy machine's pipe device so the register model can be exercised without changing existing device addresses.

This is **not** the Ranchu memory map. The Android Ranchu board contract maps Goldfish battery at `0x09020000`, SPI 3. The generic QEMU `virt` board currently places `fw_cfg` at that address, so the dedicated Ranchu machine must omit or relocate the conflicting generic device before mapping the battery there.

## Automated checks

- The legacy Goldfish platform-bus qtest requires a `goldfish_battery` entry at the test aperture and verifies its device ID, MMIO size, and IRQ metadata.
- `scripts/test-qemu-goldfish-battery.py` reads each static power-supply register, verifies reset defaults, checks interrupt-enable readback, and confirms unsupported enable bits are masked.
- The UTM QEMU 10 host build runs the battery qtest alongside the existing ARM Goldfish tests.
- The model source is included in both ARM and AArch64 TCG build configurations so a future AArch64 Ranchu board can instantiate the same device.

## Validation boundary

Passing this qtest validates only the device's register model and its temporary legacy-board wiring. It does not register an AArch64 Ranchu machine, create Ranchu's FDT, implement the full set of Goldfish devices, connect virtio-backed Wear OS partitions, or boot Android 11/API 30.
