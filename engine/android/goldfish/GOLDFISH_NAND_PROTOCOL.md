# Goldfish NAND protocol: verified guest-side contract

Status: QEMU SysBus NAND model is implemented and host-qtested. Exact compatibility with the supplied Wear API 20 kernel remains unverified.

## Source pairing

The guest-side driver reference is AOSP kernel/common commit `78f654f6cce3442937b8c7eb4b640357871363c1`, file `drivers/staging/goldfish/goldfish_nand.c`, together with `goldfish_nand_reg.h`. The driver is GPL-2.0. This source is a later Goldfish driver reference; it does not prove that the unknown Wear API 20 kernel contains the same revision or optional command-parameter extension. Verify the actual guest kernel before treating the whole contract as exact for Wear.

References:
- https://android.googlesource.com/kernel/common/+/78f654f6cce3442937b8c7eb4b640357871363c1/drivers/staging/goldfish/goldfish_nand.c
- https://www.mail-archive.com/linux-kernel@vger.kernel.org/msg369764.html (original driver and register-header patch; GPL-2.0)
- https://android.googlesource.com/platform/external/qemu/+/a7c579bdcbe2543472535718d3b637cb864f6f36/hw/android/android_arm.c (2015 classic ARM board registration and dynamic device allocation)
- https://android.googlesource.com/platform/external/qemu/+/a7c579bdcbe2543472535718d3b637cb864f6f36/hw/android/goldfish/nand.c (classic NAND defaults and ext4 erase-size behavior)
- https://android.googlesource.com/platform/external/qemu/+/02018f8babe7be237dc9f80f93edbe32a8de47e3/vl-android.c (ext4 NAND page-size/OOB selection)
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

The guest reads per-bank flags, name length, page size, extra/OOB size, erase size, and 64-bit raw size. The classic emulator has two important profiles:

- **ext4 partitions:** the Android emulator's `vl-android.c` explicitly configures `pagesize=512,extrasize=0`. The NAND controller still uses 64 pages per internal erase block (32 KiB), but reports `NAND_DEV_ERASE_SIZE=0` when OOB size is zero to disable the guest MTD cache. The raw backing image is the ext4 image unchanged.
- **YAFFS partitions:** the classic NAND controller defaults to 2048-byte pages, 64-byte OOB and 64 pages per erase block. The raw erase size is `64 * (2048 + 64) = 135168` bytes.

For OOB-enabled profiles, the guest converts raw physical layout to MTD geometry using page size plus OOB size. The size registers likewise describe the raw interleaved page+OOB backing length, not logical MTD data length.

The command address is a raw offset into the interleaved backing store, while transfer size is a logical byte count. For main-area reads/writes that cross page boundaries, the device must skip each page's OOB slice. OOB operations start within the OOB slice and transfer only within that slice. A flat contiguous read/write of transfer_size bytes would incorrectly copy spare bytes into main-area data when a request spans pages. The QEMU model and host test now explicitly exercise this page-crossing behavior.

Read-only banks must set READ_ONLY and reject writes/erase. Bounds, integer overflow, invalid bank IDs, invalid page alignment, and guest-memory access failures must return deterministic errors rather than access host memory outside the configured image.

## Board registration evidence

The 2015 classic QEMU ARM board source registers `goldfish_nand` with platform ID 0 and a 0x1000 region but no IRQ, then calls `goldfish_add_device_no_io()` and initializes the controller at the allocator-assigned base. In the no-NIC/no-audio configuration used by this project, RTC, framebuffer, battery, events, NAND and pipe occupy successive dynamic slots starting at 0xff010000; NAND therefore occupies 0xff014000 when MMC is present. The classic source is a stronger compatibility reference than the previous guessed fixed address/IRQ, but optional NIC/audio devices can shift this allocator sequence and must be checked against the actual API 20 AVD config.

## Implementation checklist

- [ ] Inspect the actual Wear API 20 kernel config/source and confirm the Goldfish NAND driver and register-header revision.
- [x] Match the classic 2015 QEMU NAND registration: ID 0, dynamically allocated MMIO slot, no IRQ.
- [ ] Verify optional NIC/audio devices and exact allocation order against the API 20 AVD configuration.
- [x] Add a QEMU SysBus model with explicit named bank backends; do not silently create or truncate images.
- [x] Implement version/count/geometry/name discovery and legacy commands.
- [x] Implement page data plus OOB storage, erase blocks, bad-block metadata, and read-only flags.
- [x] Add host qtest coverage for discovery, named banks, geometry, page-boundary reads/writes, OOB access, read-only behavior, erase, and bad-block operations.
- [x] Make page/OOB/erase geometry configurable as QOM properties; CI exercises default and alternate geometry.
- [x] Use the classic emulator's ext4 profile (512-byte page, zero OOB, 32-KiB internal erase unit, reported erase-size zero) as the current API 20 default candidate.
- [ ] Confirm the exact API 20 emulator revision and kernel driver match this source profile.
- [ ] Only enable optional command-parameter mode after its guest-memory ABI is validated.
- [ ] Boot a legally usable matching guest and verify MTD partitions appear and system/data/cache images mount.

Host qtests establish that the current model implements the tested register/data paths for configured geometries. They do not establish that the API 20 kernel expects the default geometry, that ECC/bad-block conventions match the historical emulator, or that the guest mounts system/data/cache. NAND guest compatibility and Android Wear userspace boot remain unverified.


## Current QEMU geometry controls

The `goldfish_legacy_nand` device exposes QOM properties `page-size`, `oob-size`, and `erase-size` (logical/internal erase unit). Defaults now follow the classic emulator's ext4 profile: 512, 0, and 32768 bytes. Host CI also exercises the classic YAFFS profile (2048, 64, 131072). Example YAFFS override:

```sh
-global goldfish_legacy_nand.page-size=2048 \\
-global goldfish_legacy_nand.oob-size=64 \\
-global goldfish_legacy_nand.erase-size=131072
```

All banks share one geometry. For OOB=0, the device reports erase-size register zero, matching the classic ext4 workaround, while retaining the internal erase unit for erase operations. The exact API 20 emulator revision and AVD config still need confirmation.
