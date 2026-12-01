# Goldfish storage porting notes (API 20 investigation)

## Do not confuse MMC with the Android system disk

The legacy Goldfish devices expose two distinct storage paths:

- **Goldfish MMC** (goldfish_mmc) is the higher-level SD-card interface. The classic AOSP QEMU source explicitly describes it as being used for the virtual SDCard device.
- **Goldfish NAND** (goldfish_nand) is the flash-backed virtual partition interface. The Goldfish hardware documentation identifies the Android virtual partition images system.img, data.img, and cache.img as NAND-backed.

Therefore, adding an MMC controller alone would not make an Android Wear guest able to mount its system partition. The NAND device and the guest's matching MTD/NAND driver are a separate required investigation.

## Verified legacy MMC register contract

The classic AOSP implementation at commit c973b058ebe38bb585a9a6026e39519db1f91c33 defines:

| Offset | Register | Meaning |
|---:|---|---|
| 0x00 | INT_STATUS | W1C interrupt status |
| 0x04 | INT_ENABLE | Interrupt mask |
| 0x08 | SET_BUFFER | Guest physical buffer address |
| 0x0c | CMD | MMC/SD command opcode |
| 0x10 | ARG | Command argument |
| 0x14–0x20 | RESP_0..RESP_3 | 128-bit response words |
| 0x24 | BLOCK_LENGTH | Block length register |
| 0x28 | BLOCK_COUNT | Block count register |
| 0x2c | STATE | Inserted/read-only flags |

Status bits: END_OF_CMD (bit 0), END_OF_DATA (bit 1), STATE_CHANGE (bit 2).
State bits: INSERTED (bit 0), READ_ONLY (bit 1).

The classic model performs 512-byte block transfers between guest physical memory and a QEMU block backend. It implements SD/MMC command responses, capacity-dependent CSD values, and SDHC block addressing. A modern adapter must preserve the guest-visible semantics while using the QEMU 9.2 block and address-space APIs; copying the old QEMU1 implementation verbatim is not compatible.

## References

1. Classic AOSP Goldfish MMC implementation (GPL-2.0):
   https://android.googlesource.com/platform/external/qemu/+/c973b058ebe38bb585a9a6026e39519db1f91c33/hw/goldfish_mmc.c
2. Goldfish virtual hardware documentation:
   https://android.googlesource.com/platform/external/qemu/+/emu-master-dev/android/docs/GOLDFISH-VIRTUAL-HARDWARE.TXT
3. Classic emulator source architecture:
   https://android.googlesource.com/platform/external/qemu/+/emu-master-dev/android/docs/DEVELOPMENT.md

## Implementation gates

- [ ] Inspect the actual Wear API 20 kernel config and determine whether it enables CONFIG_MMC_GOLDFISH, CONFIG_MTD_GOLDFISH_NAND, or equivalent driver symbols.
- [ ] Confirm the guest's expected device-bus IDs, allocation order, IRQs, and buffer-address semantics from the matching kernel source.
- [ ] Implement MMC as an SD-card device backed by an explicit QEMU block backend; never silently create or overwrite a host image.
- [ ] Implement NAND separately for the system/data/cache images only after its exact register protocol and partition layout are verified.
- [ ] Add QTest coverage for command responses, status/IRQ behavior, bounds checks, read-only media, and guest-memory transfers.
- [ ] Boot the matching guest and verify it discovers and mounts the intended storage devices.

Until these gates pass, the current QEMU board has no working guest storage device and cannot claim to boot Android Wear userspace.


## Current QEMU adapter status (2026-12-01)

The experimental NAND adapter now rejects sparse bank configurations so guest-visible bank indices remain stable: `system`, then `userdata`, then `cache`. Its reset callback uses QEMU's Resettable interface rather than the removed `DeviceClass::reset` member, and the source explicitly includes the QAPI error declarations used by realize-time validation.

The adapter's 2048-byte data pages, 64-byte OOB areas, and 128-KiB erase blocks are still provisional defaults. They are not confirmed against a matching Android Wear API 20 kernel or image. The QTest coverage validates the adapter's own chosen geometry and must not be interpreted as proof of guest compatibility. The next acceptance step is a successful upstream QEMU 9.2 build plus QTests; guest boot and mount validation remain separate required gates.

## Flat ext4 to experimental NAND layout converter

The inspected Wear API 20 package supplies flat ext4 `system.img` and `userdata.img` files, while the current experimental NAND backend expects interleaved 2048-byte main pages plus 64-byte OOB areas. The helper `scripts/pack-goldfish-nand.py` converts a flat image into that byte layout without modifying the input:

```sh
python3 scripts/pack-goldfish-nand.py system.img system.nand
python3 scripts/pack-goldfish-nand.py userdata.img userdata.nand
```

The converter refuses to overwrite an existing output and requires the input size to align to both 2048-byte pages and 128-KiB logical erase blocks. OOB bytes are initialized to `0xff`. It does **not** synthesize ECC, bad-block tables, or vendor-specific metadata. Consequently, this is only a layout adapter for testing; it is not proof that the Wear API 20 kernel accepts the resulting NAND images. The 2048+64 / 128-KiB geometry remains provisional until checked against the matching kernel driver.

The converter's dependency-free tests run in the WearCore Engine CI workflow. Do not use the generated files as a replacement for the original SDK images; keep them as separate derived files.

## Goldfish MMC removable SD-card controller

The historical Android Goldfish hardware documentation distinguishes the MMC device from NAND: NAND backs the system/data/cache MTD partitions, while MMC provides the removable virtual SD card. The API 20 guest ramdisk's `fstab.goldfish` references `/devices/platform/goldfish_mmc.0` for removable VFAT storage.

The experimental QEMU board now exposes an optional `goldfish_mmc` device at `0xff014000`, IRQ 14, enumerated through the legacy platform bus. Attach a separate raw SD-card image with:

```sh
-drive if=none,id=wear-sdcard,file=sdcard.img,format=raw
```

The controller implements the legacy register window (interrupt status/enable, guest buffer address, command/argument, four response words, block length/count and card state) and the basic SD command flow used for card identification, selection, status, SCR, and single/multiple 512-byte block transfers. It reports card insertion and read-only state from the backing block device. Sector transfers are bounds checked and use QEMU's block backend.

Host qtest coverage exercises platform-bus enumeration, card state, CMD8 response, command/data completion flags, and a sector write/read round trip. This is a first protocol implementation based on the historical Goldfish emulator source; it is not yet validated against the exact Wear API 20 kernel driver. In particular, command sequencing, CSD/CID values, timing, multi-block behavior, and SDHC edge cases still need validation from an actual guest boot. MMC is not a replacement for the three NAND-backed MTD partitions.
