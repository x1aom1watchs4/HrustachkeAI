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
