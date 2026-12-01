# Goldfish MMC protocol and Wear API 20 status

Status: a QEMU SysBus model exists and passes host qtest for card discovery, command completion, interrupts, and sector read/write persistence. Exact compatibility with the supplied Wear API 20 kernel remains unverified.

## Guest-side evidence

The inspected API 20 ramdisk's `fstab.goldfish` expects a removable VFAT volume at `/devices/platform/goldfish_mmc.0`. AOSP's Goldfish virtual-hardware documentation identifies the classic device as `goldfish_mmc`, platform ID -1, with one IRQ, used for the emulator's removable SD card. This is separate from system/data/cache, which are the three NAND-backed MTD banks.

References:
- AOSP Goldfish virtual hardware: https://android.googlesource.com/platform/external/qemu/+/master/docs/GOLDFISH-VIRTUAL-HARDWARE.TXT
- 2015 classic board registration: https://android.googlesource.com/platform/external/qemu/+/a7c579bdcbe2543472535718d3b637cb864f6f36/hw/android/android_arm.c
- Classic Goldfish MMC model: https://android.googlesource.com/platform/external/qemu/+/a7c579bdcbe2543472535718d3b637cb864f6f36/hw/android/goldfish/mmc.c
- AOSP Goldfish MMC host driver reference: https://android.googlesource.com/kernel/common/+/c7732dbce590e/drivers/mmc/host/android-goldfish.c

The linked driver is a later Goldfish source reference, not yet proven to be the exact source revision built into the API 20 package. It documents the same legacy register layout and command/interrupt interface, including a 16 KiB DMA buffer and block-length/count registers. The actual Wear kernel source/config must still be matched before claiming guest compatibility.

## Register layout implemented by this model

| Offset | Register | Meaning |
|---:|---|---|
| 0x00 | INT_STATUS | W1C interrupt status |
| 0x04 | INT_ENABLE | interrupt mask |
| 0x08 | SET_BUFFER | guest physical data-buffer address |
| 0x0c | COMMAND | SD/MMC command and opcode |
| 0x10 | ARGUMENT | command argument |
| 0x14-0x20 | RESPONSE0-3 | command response words |
| 0x24 | BLOCK_LENGTH | stored as value + 1 |
| 0x28 | BLOCK_COUNT | stored as value + 1 |
| 0x2c | STATE | inserted/read-only flags |

The model advertises card inserted state, reflects backend read-only state, services common card-identification/configuration commands, and copies sector data between guest RAM and a raw host image. The 2015 classic board uses the fixed MMC MMIO base 0xff005000, platform ID 0, and allocates its IRQ dynamically after RTC/framebuffer and any optional NIC/audio devices. In this project's current no-NIC/no-audio layout, MMC is IRQ 12. It is exposed only when a `wear-sdcard` backend is supplied.

## Host verification

`scripts/test-qemu-goldfish-mmc.py` starts the QEMU machine under qtest, checks platform-bus enumeration, checks inserted/writable state, issues SEND_IF_COND, verifies command/data interrupt completion, writes and reads SDSC sector 1 using byte address 512, and checks that the sector persisted in the backing image.

This is device-model testing. It does not execute the Linux MMC host driver, validate its complete card initialization sequence, test every SD command/response field, or prove that the API 20 kernel mounts the removable FAT volume.

## Remaining compatibility work

- [ ] Obtain/identify the exact API 20 Goldfish MMC driver source and config from the supplied kernel.
- [ ] Compare the exact platform device ID, base address, IRQ, bus registration order, and probe sequence.
- [ ] Validate the complete SD initialization command sequence emitted by that driver, including command flags/response types and interrupt handling.
- [ ] Verify SDSC/SDHC capacity reporting and multi-block transfers against the guest driver.
- [ ] Boot the actual guest and confirm `goldfish_mmc.0` appears and the VFAT removable volume mounts.

Do not infer a successful guest mount from qtest success.
