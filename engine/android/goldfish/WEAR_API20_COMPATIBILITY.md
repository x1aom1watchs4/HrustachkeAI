# Wear API 20 guest compatibility evidence

This file separates facts supported by AOSP/Android documentation from assumptions that still require an actual guest image. It is not a claim that a compatible Wear image has been booted.

## Confirmed target properties

- Historical Android Wear target: **Android 4.4W / API 20**.
- Documented Wear AVD CPU/ABI: **ARM / armeabi-v7a**.
- Documented device profiles: **Android Wear Round** and **Android Wear Square**, each 320 x 320 (hdpi). This project targets the round profile first.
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

## Not yet verified

The repository does not yet have a known-good Wear API 20 guest package whose kernel, ramdisk, system image, board config, and boot arguments have been inspected together. Therefore these values remain deliberately unset:

- exact kernel repository branch and commit;
- exact ARM defconfig/config fragment;
- exact kernel image format and boot protocol;
- RAM size and kernel command line;
- exact Goldfish device set and dynamic device-bus allocation;
- exact system image provenance and redistribution permissions.

Do not pin a kernel commit based only on the generic KitKat-to-3.4 mapping. First inspect a compatible guest package that can legally be used, then match its kernel config and drivers to the classic Goldfish QEMU source.

## Next acceptance step

Establish a legally usable API 20 Wear ARM guest package, inspect its boot image and kernel configuration, and record exact source revisions and hashes. Only then pin the emulator source and implement the QEMU ARM board against that guest contract.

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

The package metadata identifies Android SDK Platform 4.4W.2, revision 4, API 20, ABI `armeabi-v7a`, tag `android-wear`. Its build properties identify build `KDX23C`, Android release `4.4W.2`, SDK `20`, and `ro.build.characteristics=nosdcard,watch`. The device definitions contain Android Wear Square (280 x 280) and Android Wear Round (320 x 320), both with 512 MiB RAM.

The ramdisk's `fstab.goldfish` explicitly expects:
- `/dev/block/mtdblock0` -> `/system` (ext4, read-only)
- `/dev/block/mtdblock1` -> `/data` (ext4)
- `/dev/block/mtdblock2` -> `/cache` (ext4)
- `/devices/platform/goldfish_mmc.0` -> auto-mounted VFAT removable storage

This is concrete evidence that the guest expects three MTD-backed ext4 volumes plus a Goldfish MMC device. It does not by itself prove the current QEMU NAND model matches the kernel driver's exact geometry/protocol, nor that the guest will boot.

The kernel is a standalone ARM zImage, but no embedded IKCONFIG marker was found by a simple signature check. Its exact source revision, config, boot arguments, and enabled Goldfish drivers therefore remain unverified. Next compatibility work must prioritize matching the NAND driver's geometry/partition presentation and implementing the Goldfish MMC device; then test the kernel/ramdisk boot protocol under QEMU. Do not claim a successful boot until the actual guest reaches Android userspace.

## Legacy Goldfish qemu_pipe transport (experimental)

The Android 4.4-era QEMU source `hw/goldfish_pipe.c` and its matching `hw/goldfish_pipe.h` define a 0x2000-byte MMIO device with registers at offsets 0x00-0x20, commands OPEN/CLOSE/POLL/WRITE_BUFFER/WAKE_ON_WRITE/READ_BUFFER/WAKE_ON_READ, per-channel identifiers, and an IRQ-driven wake queue. The implementation in this repository follows those 32-bit register offsets and command values and advertises the device as `qemu_pipe` on the legacy Goldfish bus.

The device is mapped provisionally at `0xff015000`, IRQ 15. It resolves guest virtual buffer addresses through QEMU's CPU debug-memory access helper and supports the batch access-parameters register. The first host services are intentionally limited to `pipe:zero`, `pipe:pingpong`, and `pipe:echo` for protocol testing. The connector rejects other service names.

This does **not** implement the Android Emulator's host service registry. In particular, qemud, sensors, camera, graphics, location, and other emulator-specific pipe services are absent. Therefore the device-level pipe protocol can be tested, but this alone is not sufficient to claim a complete Android Wear boot. The exact API 20 kernel's register expectations, bus allocation, interrupt behavior, and use of pipe services still need confirmation from the supplied guest kernel and a real boot attempt.

Host qtest coverage exercises bus enumeration, channel open/close, connector negotiation, pingpong data round-trip, poll, EAGAIN/read wake signaling, zero service, and rejection of an unknown service.


## QEMUD over Goldfish pipe (experimental, Android 4.4 protocol)

The Android 4.4 external/QEMU source documents a second QEMUD transport over the Goldfish pipe service named `qemud`. Guest pipe names take the form `pipe:qemud:<service>`; QEMUD payloads use a four-character hexadecimal length prefix. The implementation in `goldfish_legacy_pipe.c` now parses fragmented QEMUD frames and supports these initial service endpoints:

- `boot-properties`: accepts `list` and returns the protocol's one-byte NUL terminator. No host-injected boot properties are configured yet.
- `sensors`: answers `list-sensors` with mask `0` because no sensor device backend is connected; echoes the documented `wake` request.
- `hw-control`: accepts framed control requests but performs no hardware action because no backlight/vibrator model is connected.

Other QEMUD service names, including ADB/GPS/GSM, are rejected rather than simulated. This is a minimal service subset, not the complete Android Emulator QEMUD implementation. Qtest coverage verifies framing, the boot-properties terminator, the empty sensor mask, no-op control handling, and unknown-service rejection. The exact guest init path and full API 20 boot still require an actual boot test.
