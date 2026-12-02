# Wear API 20 guest compatibility evidence

This file separates facts supported by AOSP/Android documentation from assumptions that still require an actual guest image. It is not a claim that a compatible Wear image has been booted.

## Confirmed target properties

- Historical Android Wear target: **Android 4.4W / API 20**.
- Documented Wear AVD CPU/ABI: **ARM / armeabi-v7a**. The historical emulator selects **Cortex-A8** for this ABI; the bring-up machine now uses that CPU model rather than the ARM926/ARMv5 default.
- The inspected API 20 package's `devices.xml` defines **Android Wear Round** at 320 x 320 and **Android Wear Square** at 280 x 280; both declare 512 MiB RAM. These package-specific values take precedence over generic historical SDK documentation for this target.
- Documented AVD skin names: `AndroidWearRound` and `AndroidWearSquare`.
- Android's emulator kernel guidance maps Android 4.4.x (KitKat) to the **Goldfish 3.4 kernel family**. This is a version-family clue, not proof that every Wear API 20 image uses a particular 3.4 branch or config.
- The matching legacy emulator architecture is the **classic QEMU1 Goldfish** platform. The newer Ranchu board is a different virtual hardware contract.

## Evidence

1. Android Wear API 20 setup guide:
   https://android.googlesource.com/platform/frameworks/base/+/3f7dac5a1ccf5d464070c1a067d1d50741bdbd0e/docs/html/training/wearables/apps/creating.jd
   Documents Android 4.4W/API 20, Android Wear ARM (armeabi-v7a), round/square device types, and the 320 x 320 device profiles.

2. Android platform revision documentation:
   https://android.googlesource.com/platform/frameworks/base/+/9d28487e05b6f5b2c4d464467f932060de463067/docs/html/tools/revisions/platforms.jd
   Lists the Android Wear Round and Square device definitions as 320 x 320, hdpi.

3. AOSP emulator kernel guidance:
   https://android.googlesource.com/platform/external/qemu/+/master/docs/ANDROID-KERNEL.TXT
   Maps KitKat 4.4.x to the Goldfish 3.4 kernel family and explains that the exact kernel branch and config must match the system image and virtual board.

4. AOSP classic emulator architecture:
   https://android.googlesource.com/platform/external/qemu/+/emu-master-dev/android/docs/DEVELOPMENT.md
   Describes classic QEMU1 (1.10-derived) as the emulator line for legacy images through Lollipop, with Goldfish devices and ARM board implementations under android/qemu1.

5. AOSP Goldfish hardware documentation:
   https://android.googlesource.com/platform/external/qemu/+/master/docs/GOLDFISH-VIRTUAL-HARDWARE.TXT
   Describes the legacy Goldfish virtual hardware and its corresponding guest drivers.

6. Historical emulator CPU selection:
   https://android.googlesource.com/platform/external/qemu/+/emu-2.0-release/android/main-common.c
   The ABI selection logic chooses `cortex-a8` when the selected ARM ABI is `armeabi-v7a`. The WearCore API 20 machine uses that target-specific CPU default. This is separate from the generic legacy Goldfish board model's ARM926 fallback.

## Not yet verified

The user-provided Wear API 20 package has been inspected at the archive/member level, but it is not a known-good boot package: the kernel source/config, board contract, and boot arguments have not been established together. Therefore these values remain deliberately unset:

- exact kernel repository branch and commit;
- exact ARM defconfig/config fragment;
- exact kernel image format and boot protocol;
- RAM size and kernel command line;
- exact Goldfish device set and dynamic device-bus allocation;
- exact system image provenance and redistribution permissions.

Do not pin a kernel commit based only on the generic KitKat-to-3.4 mapping. First inspect a compatible guest package that can legally be used, then match its kernel config and drivers to the classic Goldfish QEMU source.

## Next acceptance step

Use the inspected API 20 package to identify the exact kernel source revision/configuration and boot arguments; compare its enabled Goldfish drivers and expected device discovery with the classic QEMU board. Then validate kernel-to-ramdisk boot and UART output under QEMU. Do not treat archive inspection or device-level qtests as a successful guest boot.

## Historical SDK package lead (not yet verified)

Historical Android SDK package indexes and archived SDK installation records identify an Android Wear API 20 ARM system-image package named `sysimg_wear_arm-20_r04.zip`, historically hosted at:

`https://dl.google.com/android/repository/sys-img/android-wear/sysimg_wear_arm-20_r04.zip`

This is recorded as a **candidate location only**. Current availability, archive integrity, package contents, redistribution terms, and the exact guest kernel/system compatibility have not been verified. Do not treat the URL as a confirmed working download or commit the binary into this repository.

Once a copy is obtained through an authorized source, run:

```sh
python3 scripts/inspect-wear-guest.py /path/to/sysimg_wear_arm-20_r04.zip --require-boot-assets --json
```

Record the archive SHA-256, package metadata, kernel/ramdisk/system image paths and hashes, then inspect the kernel config and boot parameters before changing the board implementation. The inspector intentionally performs no download, extraction, mounting, or execution.


## Board memory note (2026-12-01)

The current QEMU `goldfish-wear` machine allows up to 512 MiB of guest RAM and defaults to 512 MiB for bring-up. The host CI smoke test now initializes the board with 256 MiB, which verifies that the former 128 MiB implementation ceiling is gone. This is a provisional board limit/default, not a confirmed API 20 Wear AVD memory specification; revise it after inspecting the actual package/device profile.

## Inspected guest package (user-provided, 2026-12-01)

A local copy of `sysimg_wear_arm-20_r04.zip` was inspected without extracting or executing the guest images. ZIP member reads completed successfully and the archive SHA-256 is:

- Archive SHA-256: `a2508341b88478a2885dae0e1af123a44b5be1c9a70e7d41a3fa6f18f305e994`
- `armeabi-v7a/system.img`: 576,716,800 bytes; SHA-256 `c4605f69dbfe366c9fed5cecdf34ac3879abb97afc26109273ff522d20965efe`; ext4 superblock magic at offset 1080 is `53ef`.
- `armeabi-v7a/ramdisk.img`: 383,083 bytes; SHA-256 `8609e3e8f788c961a9a692d8f016ff6950c9a3eee4601834ccf62e6b1dfe3344`; gzip-compressed newc cpio archive.
- `armeabi-v7a/kernel-qemu`: 2,372,056 bytes; SHA-256 `a49a19dc5adf61d158e1e3481ee7844175ff6e4d96288358ef98f289dcf9c289`; ARM zImage magic `18286f01` at offset `0x24`.
- `armeabi-v7a/userdata.img`: 209,715,200 bytes; SHA-256 `7e2dfce4ebfdf0ccb75904c99bbc6325e1705d6105b14275ee349622f43acb73`; ext4 superblock magic at offset 1080 is `53ef`.

The package metadata identifies Android SDK Platform 4.4W.2, revision 4, API 20, ABI `armeabi-v7a`, tag `android-wear`. Its build properties identify build `KDX23C`, Android release `4.4W.2`, SDK `20`, and `ro.build.characteristics=nosdcard,watch`. The package's `devices.xml` defines Android Wear Square (280 x 280) and Android Wear Round (320 x 320), both with 512 MiB RAM. These are package metadata, not proof that the current QEMU board is compatible.

The ramdisk's `fstab.goldfish` explicitly expects:
- `/dev/block/mtdblock0` -> `/system` (ext4, read-only)
- `/dev/block/mtdblock1` -> `/data` (ext4)
- `/dev/block/mtdblock2` -> `/cache` (ext4)
- `/devices/platform/goldfish_mmc.0` -> auto-mounted VFAT removable storage

This is concrete evidence that the guest expects three MTD-backed ext4 volumes plus a Goldfish MMC device. It does not by itself prove the current QEMU NAND model matches the kernel driver's exact geometry/protocol, nor that the guest will boot.

The kernel is a standalone ARM zImage, but no embedded IKCONFIG marker was found by a simple signature check. Its exact source revision, config, boot arguments, and enabled Goldfish drivers therefore remain unverified. Next compatibility work must prioritize matching the NAND driver's geometry/partition presentation and implementing the Goldfish MMC device; then test the kernel/ramdisk boot protocol under QEMU. Do not claim a successful boot until the actual guest reaches Android userspace.

## Goldfish NAND guest-driver contract (source-verified, geometry still provisional)

The AOSP Goldfish NAND guest driver confirms the legacy MMIO contract used by this board:

- The guest selects a bank, then reads its flags, name length, page size, OOB size, erase-size-in-raw-bytes, and raw capacity from device registers.
- The guest converts raw capacity into logical MTD capacity by dividing by `page_size + oob_size` and multiplying by `page_size`.
- Main-area reads and writes convert logical page offsets into interleaved page+OOB offsets. A transfer crossing a page boundary skips the OOB slice.
- OOB reads and writes address the spare area directly.
- Erase requests use raw page+OOB lengths; bad-block queries are made at erase-block boundaries.

The generic QEMU transfer backend retains data/OOB address translation for nonzero-OOB profiles. For the inspected API 20 EXT4 partitions, historical emulator source configures `pagesize=512,extrasize=0`, so the selected mode is flat, has no OOB bytes, and must not be packed through the generic OOB image tool. The current model reports a zero MTD erase-size register for this pseudo-NAND mode; its internal erase implementation uses 64 pages per operation. The exact guest kernel driver revision and erase behavior still require boot validation.

Primary source: AOSP `drivers/staging/goldfish/goldfish_nand.c`:
https://android.googlesource.com/kernel/common/+/78f654f6cce3442937b8c7eb4b640357871363c1/drivers/staging/goldfish/goldfish_nand.c

Relevant source sections: geometry discovery (lines 305-327), page/OOB addressing (lines 136-192 and 200-241), erase translation (lines 102-123), and bad-block addressing (lines 244-286).

## Legacy Goldfish qemu_pipe transport (experimental)

The Android 4.4-era QEMU source `hw/goldfish_pipe.c` and its matching `hw/goldfish_pipe.h` define a 0x2000-byte MMIO device with registers at offsets 0x00-0x20, commands OPEN/CLOSE/POLL/WRITE_BUFFER/WAKE_ON_WRITE/READ_BUFFER/WAKE_ON_READ, per-channel identifiers, and an IRQ-driven wake queue. The implementation in this repository follows those 32-bit register offsets and command values and advertises the device as `qemu_pipe` on the legacy Goldfish bus.

The device is mapped after the legacy NAND slot at `0xff014000`, IRQ 15, following the classic ARM registration order. It resolves guest virtual buffer addresses through QEMU's CPU debug-memory access helper and supports the batch access-parameters register. The initial host services include `pipe:zero`, `pipe:pingpong`, and `pipe:echo` for transport testing.

The experimental `qemud:sensors` service implements the API-era four-hex-digit message framing. `list-sensors` advertises only one deterministic accelerometer, `wake` is echoed, `set-delay` controls a QEMU virtual-clock timer, and enabling acceleration emits an immediate sample followed by periodic acceleration/sync frames until disabled or the pipe closes. The stream is deterministic and is not connected to physical iPhone motion sensors. It does not model device orientation or provide magnetic-field, temperature, or proximity sensors. The experimental `qemud:boot-properties` service answers `list` with framed `qemu.sf.lcd_density=240` and `qemu.hw.mainkeys=0` properties followed by a framed NUL terminator. These two values are provisional Wear-profile defaults, not confirmed by an Android guest boot. `qemud:hw-control` is registered as a no-op endpoint: it accepts framed commands but does not change backlight or vibration because those device models are not connected. GSM/GPS, camera, and graphics services remain unsupported and are rejected.

The qemud service framing and sensor commands are based on AOSP's [ANDROID-QEMUD.TXT](https://android.googlesource.com/platform/external/qemu/+/master/docs/ANDROID-QEMUD.TXT), [ANDROID-QEMUD-SERVICES.TXT](https://android.googlesource.com/platform/external/qemu/+/emu-master-dev/android/docs/ANDROID-QEMUD-SERVICES.TXT), and historical [hw-sensors.c](https://android.googlesource.com/platform/external/qemu/+/master/android/hw-sensors.c). The guest pipe connector convention is documented in [ANDROID-QEMU-PIPE.TXT](https://android.googlesource.com/platform/external/qemu/+/master/docs/ANDROID-QEMU-PIPE.TXT).

This does **not** implement the complete Android Emulator host service registry. The exact API 20 kernel's register expectations, bus allocation, interrupt behavior, and actual service usage still need confirmation from the supplied guest kernel and a real boot attempt. Device-level qtest coverage is not evidence that Android userspace boots.

Host qtest coverage exercises bus enumeration, channel open/close, connector negotiation, pingpong data round-trip, poll, EAGAIN/read wake signaling, zero service, unknown-service rejection, periodic qemud sensors and the framed boot-properties list/terminator.


## Historical Goldfish EXT4 storage mode (verified against emulator source)

The inspected API 20 archive's system and userdata members are ext4 images. Historical AOSP emulator code adds `pagesize=512,extrasize=0` for EXT4-backed Goldfish NAND partitions. This is the flat pseudo-NAND mode: no OOB interleave or ECC packer is used for these volumes. The current QEMU model now defaults to 512-byte pages, zero OOB, and reports a zero MTD erase-size register in this mode; host erase operations retain an internal 64-page granularity.

The API 20 ramdisk fstab requires three ordered MTD devices (system, data, cache). The QEMU machine now rejects partial bank configuration, and the NAND qtest supplies and checks all three banks. The guest package does not provide a cache image, so a separate ext4 cache file must be created for an actual boot attempt. `scripts/boot-wear-api20.sh` now prepares that file and runs the Linux-host QEMU command with serial and diagnostic logs; `engine/qemu/API20_BOOT_ATTEMPT.md` documents the steps. The kernel command line remains provisional and no guest boot has yet been reported.

Primary historical reference: https://android.googlesource.com/platform/external/qemu/+/686f9a56672db5bd07b8dbae5fed2cc6da33145f/vl-android.c (EXT4 pseudo-NAND parameters).


## Classic Goldfish device allocation order

The host board now follows the AOSP classic ARM registration order with no optional NIC/audio/battery devices inserted: timer at `0xff003000`/IRQ 3; dynamically allocated RTC at `0xff010000`/IRQ 10; TTY at `0xff002000`/IRQ 4; framebuffer at `0xff011000`/IRQ 11; MMC slots at `0xff005000`/IRQ 12 and `0xff007000`/IRQ 13; events at `0xff012000`/IRQ 14; NAND at `0xff013000` with no IRQ in the selected classic ARM board descriptor; and the later qemu_pipe device at `0xff014000`/IRQ 15. The qtest bus-enumeration script asserts this complete device list and metadata. Optional emulator features can change dynamic allocation order; they are not enabled in this board profile.
