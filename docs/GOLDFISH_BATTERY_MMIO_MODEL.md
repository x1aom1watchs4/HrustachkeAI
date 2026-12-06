# Goldfish battery MMIO model

## Scope

This change adds a small QEMU 10-compatible Goldfish battery MMIO device model as a preparatory device-porting step. It is currently attached to the existing ARM32 `goldfish-wear` test machine at a free legacy address. It is **not** attached to an AArch64 Ranchu board, and it does not provide Android 11/Wear OS 3 battery integration yet.

## Register contract

The model implements the Android Goldfish battery register offsets:

| Offset | Register | Current value / behavior |
|---:|---|---|
| `0x00` | interrupt status | read-and-clear of enabled pending bits |
| `0x04` | interrupt enable | writable, masked to the two defined status bits |
| `0x08` | AC online | 1 |
| `0x0c` | status | charging (1) |
| `0x10` | health | good (1) |
| `0x14` | present | 1 |
| `0x18` | capacity | 100 percent |
| `0x1c` | voltage | 5,000,000 microvolts |
| `0x20` | temperature | 250 tenths of a degree Celsius |
| `0x24` | charge counter | 10,000 microamp-hours |
| `0x28` | maximum voltage | 5,000,000 microvolts |
| `0x2c`–`0x34` | current values | 0 (not modelled) |
| `0x38` | full charge | 3,000,000 microamp-hours |
| `0x40` | cycle count | 10 |

The model exposes a 4 KiB little-endian MMIO region, 32-bit register accesses, one IRQ output, reset handling, and VMState for interrupt registers. Its separate Kconfig option makes the model available to both ARM32 and AArch64 TCG system-emulator targets. The values are static test defaults. There is no host battery service and no dynamic status-change event source, so enabling interrupts does not currently cause an interrupt.

## Current test-machine attachment

The experimental model is appended to the classic ARM32 Goldfish machine's enumeration list at `0xff015000`, IRQ 16. This keeps the existing API 20 board's other address assignments unchanged. The address and IRQ are only for exercising the device model in isolation; they are not the Ranchu API 30 map.

The QEMU host build runs:
- the existing platform-bus enumeration qtest, now including the battery entry;
- a dedicated ARM32 battery qtest for the register defaults, reset state and interrupt-enable mask;
- an AArch64 QMP/QOM smoke test that instantiates the battery device on generic `virt` and verifies that it is registered;
- the existing Goldfish NAND/MMC/pipe and QMP tests;
- the independent AArch64 `virtio-blk` baseline test.

## Next steps before API 30 use

1. Confirm both ARM32 and AArch64 device compilation, plus the two device tests, against the pinned UTM QEMU 10 source.
2. Port the model into a dedicated AArch64 Ranchu machine at the Ranchu battery MMIO base/IRQ, without reusing the ARM32 legacy machine address.
3. Test the device through qtest at the Ranchu MMIO address after the machine map and FDT are implemented.
4. Compare every register and power-supply value against the exact Wear OS 3/API 30 kernel driver.
5. Add a host power-state service and real change notifications only after the guest driver's event behavior is confirmed.
