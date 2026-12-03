# Android Wear API 20 boot attempt

This runbook prepares a **host-side diagnostic boot attempt** for the inspected Android Wear 4.4W/API 20 ARM package. It does not claim that the current machine has booted the guest.

## Required local files

Obtain the SDK package through an authorized source, extract it locally, and keep the original guest images out of Git:

- `armeabi-v7a/kernel-qemu`
- `armeabi-v7a/ramdisk.img`
- `armeabi-v7a/system.img`
- `armeabi-v7a/userdata.img`

The supplied archive does not contain a separate cache image. The runner creates a 64 MiB ext4 `cache.img` in the output directory using `truncate` and `mkfs.ext4`. Provide `--cache-image` to use an existing ext4 cache filesystem instead.

The current machine's EXT4 pseudo-NAND mode is flat, with 512-byte pages and zero OOB bytes. Pass the ext4 files directly: do not run them through `pack-wear-nand.py`. The QEMU board expects three ordered bank backends: system, userdata, cache.

## Import the guest into the iOS app

The current iOS prototype includes a guest-package importer. Select these four files
from an authorized Android SDK installation:

- `kernel-qemu`
- `ramdisk.img`
- `system.img`
- `userdata.img`

The app validates the kernel zImage marker, gzip ramdisk header and raw ext4
superblock/alignment before copying them into its private Application Support
directory. A compatible `cache.img` is created and embedded by the CI IPA job;
the importer can also accept a manually prepared ext4 cache image. An optional
raw `sdcard.img` is accepted when it is at least 9 MiB and sector-aligned.

The app exposes a kernel command line field. The default now includes
`android.qemud=1`, which the Android Emulator's QEMU1 setup code adds for API
levels 14 and later as a dummy value for the RIL qemud probe. API 20 is in this
range. This is a source-backed compatibility correction, not proof that the
candidate kernel accepts every other board setting. Guest UART output appears
in the in-app boot console. A displayed guest frame and a guest serial
readiness marker are required before reporting the guest as booted.

Reference: Android Emulator
`android/emulation/SetupParameters.cpp`, `setupVirtualSerialPorts()`:
https://android.googlesource.com/platform/external/qemu/+/emu-master-qemu/android/android-emu/android/emulation/SetupParameters.cpp

**Import success does not prove guest boot.** The app's runtime-enabled IPA and
the real API 20 guest package must both be present. The iOS TCI runtime build,
QMP input, serial forwarding, shared framebuffer and boot sequence still need
end-to-end validation on the target iPhone.

## Validate command construction

From the repository root:

```sh
bash -n bash scripts/boot-wear-api20.sh
python3 scripts/test-boot-wear-api20.py
bash scripts/boot-wear-api20.sh /path/to/extracted/system-image --qemu /path/to/qemu-system-arm --dry-run
```

The dry run verifies the ARM zImage signature, gzip ramdisk header, raw ext4 superblock signatures, system/data/cache image alignment, optional SD-card capacity and sector alignment, QEMU executable presence, and prints the final QEMU command without starting a guest or creating a cache image.

## Start the diagnostic boot

```sh
bash scripts/boot-wear-api20.sh /path/to/extracted/system-image \
  --qemu /path/to/qemu-system-arm \
  --log-dir ./wear-api20-boot
```

The default kernel command line is deliberately provisional:

`console=ttyS0,115200 androidboot.hardware=goldfish android.qemud=1 qemu=1`

Override it with `--append` after confirming the exact command line expected by this image's kernel and ramdisk. An optional removable FAT image can be connected to MMC slot 0 with `--sdcard /path/to/sdcard.img`.

The runner displays serial output and stores:
- `wear-api20-boot/guest-serial.log` — guest UART output
- `wear-api20-boot/qemu-debug.log` — QEMU guest error and unimplemented-device diagnostics
- `wear-api20-boot/cache.img` — generated ext4 cache filesystem

## What counts as boot evidence

A started QEMU process or a kernel banner alone is not a successful Android boot. Inspect the UART log for kernel progress, successful Goldfish NAND/MMC probes, MTD partition registration, ext4 mounts for system/data/cache, and the transition through Android init into userspace. Preserve the logs and exact image hashes with any report. The app UI's manual `systemReady` marker is not guest-boot evidence.

## Known blockers

- The exact kernel source/configuration and complete boot command line have not yet been recovered from the package.
- The guest kernel's driver probe/bind against the QEMU board map has not yet been observed.
- No cache filesystem is included in the supplied archive; the generated filesystem is only a bring-up default.
- This is a Linux host diagnostic run. QEMU is not yet embedded in the iOS app.
