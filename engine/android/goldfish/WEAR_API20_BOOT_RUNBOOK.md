# Wear API 20 boot runbook

This is the reproducible path from the inspected SDK package to a real boot attempt. The steps use the classic emulator's source-verified ext4 NAND profile, but still require confirming the exact emulator revision/AVD config and the guest kernel command line.

## 1. Required guest files

The inspected archive `sysimg_wear_arm-20_r04.zip` contains:

- `armeabi-v7a/kernel-qemu` — ARM zImage
- `armeabi-v7a/ramdisk.img` — gzip/newc cpio ramdisk
- `armeabi-v7a/system.img` — ext4 system partition
- `armeabi-v7a/userdata.img` — ext4 data partition

The ramdisk's `fstab.goldfish` expects three MTD partitions (system/data/cache) and a removable Goldfish MMC volume. The archive does not provide a separate cache image or SD-card image.

## 2. Verify before packing

1. Run `scripts/inspect-wear-guest.py` against the authorized archive and compare its SHA-256/member hashes with `WEAR_API20_COMPATIBILITY.md`.
2. Identify the exact source/config for the shipped kernel. KitKat 4.4.x is generally associated with Goldfish 3.4, but that family-level clue is not enough to select boot arguments.
3. The classic emulator ext4 path sets NAND page-size 512 and OOB size 0; its internal erase unit is 64 pages (32768 bytes) and it reports erase-size zero to the guest. The ramdisk's ext4 fstab makes this the current best-supported profile.
4. Match the kernel's Goldfish NAND/MMC drivers and the AVD's optional NIC/audio devices to the same historical emulator source before treating the full board map as exact.

## 3. Prepare the storage images

After geometry is verified, pack system and userdata with explicit values:

```sh
python3 scripts/pack-goldfish-nand.py system.img system.nand \
  --page-size 512 --oob-size 0 --erase-size 32768
python3 scripts/pack-wear-nand.py userdata.img userdata.nand \
  --page-size PAGE --oob-size OOB --erase-size ERASE
```

Create a cache ext4 filesystem and removable FAT image sized for the target profile. For example, on a Linux host with `mkfs.ext4` and `mkfs.vfat` available:

```sh
truncate -s CACHE_BYTES cache.ext4
mkfs.ext4 -F cache.ext4
truncate -s SD_BYTES sdcard.img
mkfs.vfat sdcard.img
python3 scripts/pack-wear-nand.py cache.ext4 cache.nand \
  --page-size PAGE --oob-size OOB --erase-size ERASE
```

Choose cache/SD sizes from the target AVD configuration rather than treating the placeholders above as recommended dimensions. For the ext4 NAND profile, cache size must also be a multiple of 32768 bytes; OOB is zero, so the packer preserves the ext4 image byte-for-byte.

## 4. Start QEMU and capture logs

The experimental harness requires all four storage images, the kernel, ramdisk, explicit geometry and a verified command line:

```sh
WEAR_KERNEL=/path/kernel-qemu \
WEAR_RAMDISK=/path/ramdisk.img \
WEAR_SYSTEM_NAND=/path/system.nand \
WEAR_DATA_NAND=/path/userdata.nand \
WEAR_CACHE_NAND=/path/cache.nand \
WEAR_SDCARD=/path/sdcard.img \
WEAR_NAND_PAGE_SIZE=PAGE \
WEAR_NAND_OOB_SIZE=OOB \
WEAR_NAND_ERASE_SIZE=ERASE \
WEAR_KERNEL_CMDLINE='VERIFIED_KERNEL_ARGUMENTS' \
bash scripts/boot-wear-guest.sh
```

The script exposes both legacy serial ports: ttyGF0 is captured in `build/wear-api20-serial.log`, and ttyGF1 (the legacy qemud serial channel) is captured in `build/wear-api20-qemud-serial.log`. The second chardev is a write-only file capture, not a host qemud responder; qemud service replies over ttyGF1 are not implemented yet. QEMU guest-error diagnostics go to `build/wear-api20-qemu-debug.log`. It does not claim success simply because QEMU starts.

## 5. Boot acceptance criteria

A successful attempt must show, in order:

1. ARM kernel decompression and early console output on the Goldfish TTY.
2. Goldfish bus discovery of the expected devices and IRQs.
3. NAND driver discovery of system/data/cache with the verified geometry.
4. MTD partition registration and successful ext4 mounts for `/system`, `/data`, and `/cache`.
5. Goldfish MMC card detection and VFAT mount at the ramdisk's expected path.
6. Android init and userspace startup, ending with a genuine guest-originated `sys.boot_completed=1` or equivalent verified marker.

A QEMU machine smoke test, qtest, kernel decompression alone, or host-generated log line is not a successful Android boot.
