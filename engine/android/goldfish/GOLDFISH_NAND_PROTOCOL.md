# Goldfish NAND protocol: verified guest-side contract

Status: an experimental QEMU SysBus NAND model and qtests are present. The model's API 20 EXT4 geometry now follows the historical emulator configuration; exact API 20 kernel binding and guest boot are still unverified.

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

### API 20 EXT4 pseudo-NAND mode

The supplied Wear API 20 archive contains ext4 `system.img` and `userdata.img`. Historical Android Emulator source explicitly configures EXT4 partitions with `pagesize=512,extrasize=0` when registering them with Goldfish NAND. This is a compatibility mode that approximates a block device; it is **not** a physical NAND geometry and must not be packed with synthetic OOB bytes.

The QEMU Wear machine therefore defaults to:

- page size: **512 bytes**
- extra/OOB size: **0 bytes**
- flat raw backing: host image offset equals guest logical byte offset
- internal erase granularity: 64 pages (32 KiB) for host-side erase implementation
- `NAND_DEV_ERASE_SIZE`: **0** when OOB size is zero; the historical emulator deliberately does this to disable MTD caching after observing writable ext4 partition corruption when caching was enabled
- bad-block GET/SET: no-op success because this mode has no OOB marker bytes

The raw size registers describe the actual backing-file byte length. Ext4 `system.img` and `userdata.img` can be passed directly as `wear-system` and `wear-data`; do not transform them with the OOB packer. The API 20 ramdisk expects three ordered MTD banks: `system`, `userdata`, and `cache`, corresponding to `/dev/block/mtdblock0`, `mtdblock1`, and `mtdblock2`. Supply a real ext4 cache image for a boot attempt.

Historical source evidence: AOSP `vl-android.c` sets `pagesize=512,extrasize=0` for `ANDROID_PARTITION_TYPE_EXT4` before calling `nand_add_dev`:
https://android.googlesource.com/platform/external/qemu/+/686f9a56672db5bd07b8dbae5fed2cc6da33145f/vl-android.c (see `android_add_nand_image`) sets `pagesize=512,extrasize=0`. The corresponding historical `hw/android/goldfish/nand.c` uses 512-byte pages, 64 pages per internal erase buffer, reports `NAND_DEV_ERASE_SIZE=0` for EXT4 to disable MTD caching, and implements bad-block GET/SET as no-op success. See https://android.googlesource.com/platform/external/qemu/+/a7c579bdcbe2543472535718d3b637cb864f6f36/hw/android/goldfish/nand.c. This verifies the historical host-emulator behavior, but the exact API 20 guest kernel revision still needs to be identified.

### Generic page+OOB mode

The transfer model retains the page+OOB address translation for future hardware profiles with nonzero OOB size: main-area transfer skips spare bytes at page boundaries and OOB transfer addresses the spare area directly. That path is not the selected API 20 EXT4 mode and currently is not exposed as a machine property.

Read-only banks must set READ_ONLY and reject writes/erase. Bounds, integer overflow, invalid bank IDs, invalid page alignment, and guest-memory access failures must return deterministic errors rather than access host memory outside the configured image.

## Board registration evidence

The generic Goldfish hardware specification describes a `goldfish_nand` device with ID -1 and one IRQ. The classic Android ARM board implementation is more specific: its `nand_device` descriptor sets ID 0, size 0x1000, and leaves `irq_count` at zero; it inserts this device after the events device through `goldfish_add_device_no_io`. With the classic ARM dynamic allocation window and no optional NICs, the board assigns NAND MMIO `0xff013000` and no IRQ. The WearCore QEMU board follows that board-specific registration contract, exposes the controller even when no banks are attached, and does not create an IRQ output. This distinction is source-version-specific and must still be checked against the exact API 20 guest kernel.

## Implementation checklist

- [ ] Inspect the actual Wear API 20 kernel config/source and confirm the Goldfish NAND driver and register-header revision.
- [ ] Verify device enumeration ID, base address, IRQ count, and allocation order against that exact kernel.
- [x] Add a QEMU SysBus model with explicit named bank backends; do not silently create or truncate images.
- [x] Implement version/count/geometry/name discovery and legacy commands.
- [x] Implement API 20 EXT4 512/0 geometry, flat transfers, erase blocks, no-OOB bad-block no-ops, and read-only flags.
- [x] Add qtest for three ordered banks, geometry, flat page-crossing data, erase, read-only and bounds behavior.
- [ ] Confirm the exact API 20 guest kernel's driver revision and confirm the MMIO base/IRQ it binds.
- [ ] Boot the matching guest and verify `system`, `userdata` and `cache` appear and mount.

Host-side NAND model and qtests are implemented, but exact API 20 guest-driver binding and Android Wear userspace boot remain unverified.
