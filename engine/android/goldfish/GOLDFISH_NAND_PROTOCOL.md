# Goldfish NAND protocol: verified guest-side contract

Status: protocol research only. No QEMU NAND implementation is present yet.

## Source pairing

The guest-side driver reference is AOSP kernel/common commit `78f654f6cce3442937b8c7eb4b640357871363c1`, file `drivers/staging/goldfish/goldfish_nand.c`, together with `goldfish_nand_reg.h`. The driver is GPL-2.0. This source is a later Goldfish driver reference; it does not prove that the unknown Wear API 20 kernel contains the same revision or optional command-parameter extension. Verify the actual guest kernel before treating the whole contract as exact for Wear.

References:
- https://android.googlesource.com/kernel/common/+/78f654f6cce3442937b8c7eb4b640357871363c1/drivers/staging/goldfish/goldfish_nand.c
- https://www.mail-archive.com/linux-kernel@vger.kernel.org/msg369764.html (original driver and register-header patch; GPL-2.0)
- https://android.googlesource.com/platform/external/qemu/+/eclair-release/hw/android_arm.c (classic ARM board registration)
- https://android.googlesource.com/platform/external/qemu/+/master/docs/GOLDFISH-VIRTUAL-HARDWARE.TXT

## Register contract from goldfish_nand_reg.h

| Offset | Register |
|---:|---|
| 0x000 | NAND_VERSION |
| 0x004 | NAND_NUM_DEV |
| 0x008 | NAND_DEV |
| 0x010 | NAND_DEV_FLAGS |
| 0x014 | NAND_DEV_NAME_LEN |
| 0x018 | NAND_DEV_PAGE_SIZE |
| 0x01c | NAND_DEV_EXTRA_SIZE |
| 0x020 | NAND_DEV_ERASE_SIZE |
| 0x028 | NAND_DEV_SIZE_LOW |
| 0x02c | NAND_DEV_SIZE_HIGH |
| 0x040 | NAND_RESULT |
| 0x044 | NAND_COMMAND |
| 0x048 | NAND_DATA |
| 0x04c | NAND_TRANSFER_SIZE |
| 0x050 | NAND_ADDR_LOW |
| 0x054 | NAND_ADDR_HIGH |
| 0x058 | NAND_CMD_PARAMS_ADDR_LOW |
| 0x05c | NAND_CMD_PARAMS_ADDR_HIGH |

Version 1 is expected by the reference guest driver. The selected device index is written to NAND_DEV before reading per-device geometry and flags.

## Commands

| Value | Command |
|---:|---|
| 0 | GET_DEV_NAME |
| 1 | READ |
| 2 | WRITE |
| 3 | ERASE |
| 4 | BLOCK_BAD_GET |
| 5 | BLOCK_BAD_SET |
| 6 | READ_WITH_PARAMS |
| 7 | WRITE_WITH_PARAMS |
| 8 | ERASE_WITH_PARAMS |

Legacy commands use NAND_DEV, 64-bit address (HIGH/LOW), transfer size, guest buffer address in NAND_DATA, then NAND_COMMAND. NAND_RESULT returns the operation result. GET_DEV_NAME copies the selected bank name into guest memory and returns the byte count.

The optional command-parameter path is enabled only when NAND_DEV_FLAGS includes CMD_PARAMS_CAP. It uses a guest-memory struct containing device index, 64-bit offset, transfer size, guest data pointer and result. Do not advertise this flag until that structure and address-width behavior are implemented and tested.

## Device geometry and backing-store semantics

The guest reads per-bank flags, name length, page size, extra/OOB size, erase size, and 64-bit total size. It converts the raw physical layout to MTD geometry using page size plus OOB size. The model must preserve OOB bytes, erase behavior, and bad-block queries/updates; treating NAND as a plain flat disk image would not satisfy this interface.

Read-only banks must set READ_ONLY and reject writes/erase. Bounds, integer overflow, invalid bank IDs, invalid page alignment, and guest-memory access failures must return deterministic errors rather than access host memory outside the configured image.

## Board registration evidence

The classic `android_arm.c` reference registers a `goldfish_nand` device dynamically only when CONFIG_NAND is enabled, after framebuffer and events initialization. Its static descriptor has ID 0 and a 0x1000 MMIO window; IRQ count is left at zero in that source. The precise dynamic address therefore depends on the device-allocation sequence. Do not hard-code an assumed address or IRQ for the current board without matching the selected guest kernel and board source.

## Implementation checklist

- [ ] Inspect the actual Wear API 20 kernel config/source and confirm the Goldfish NAND driver and register-header revision.
- [ ] Verify device enumeration ID, base address, IRQ count, and allocation order against that exact kernel.
- [ ] Add a QEMU SysBus model with explicit named bank backends; do not silently create or truncate images.
- [ ] Implement version/count/geometry/name discovery and legacy commands first.
- [ ] Implement page data plus OOB storage, erase blocks, bad-block metadata, and read-only flags.
- [ ] Add QTest for every register, command, bank boundary, guest-buffer boundary, read-only behavior, OOB, erase, and bad-block operation.
- [ ] Only enable optional command-parameter mode after its guest-memory ABI is validated.
- [ ] Boot a legally usable matching guest and verify MTD partitions appear and system/data/cache images mount.

Until these tests and the guest boot pass, NAND is not implemented and the project cannot claim Android Wear userspace boot.
