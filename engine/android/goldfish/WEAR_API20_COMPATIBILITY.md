# Wear API 20 guest compatibility evidence

This file separates facts supported by AOSP/Android documentation from assumptions that still require an actual guest image. It is not a claim that a compatible Wear image has been booted.

## Confirmed target properties

- The historical Android Wear emulator target is **Android 4.4W / API 20**.
- The documented Wear AVD CPU/ABI is **ARM / armeabi-v7a**.
- The documented virtual device shapes are round and square; the round device is the intended first display target for this project.
- Android's emulator documentation maps Android 4.4.x (KitKat) to the **Goldfish 3.4 kernel family**. This is a version-family clue, not proof that every Wear API 20 image uses a particular 3.4 branch or config.
- The matching legacy emulator architecture is the **classic QEMU1 Goldfish** platform. The newer Ranchu board is a different virtual hardware contract.

## Evidence

1. Android Wear API 20 setup guide:
   https://android.googlesource.com/platform/frameworks/base/+/3f7dac5a1ccf5d464070c1a067d1d50741bdbd0e/docs/html/training/wearables/apps/creating.jd
   Documents Android 4.4W/API 20, Android Wear ARM (armeabi-v7a), and round/square device types.

2. AOSP emulator kernel guidance:
   https://android.googlesource.com/platform/external/qemu/+/master/docs/ANDROID-KERNEL.TXT
   Maps KitKat 4.4.x to the Goldfish 3.4 kernel family and explains that the exact kernel branch and config must match the system image and virtual board.

3. AOSP classic emulator architecture:
   https://android.googlesource.com/platform/external/qemu/+/emu-master-dev/android/docs/DEVELOPMENT.md
   Describes classic QEMU1 (1.10-derived) as the emulator line for legacy images through Lollipop, with Goldfish devices and ARM board implementations under android/qemu1.

4. AOSP Goldfish hardware documentation:
   https://android.googlesource.com/platform/external/qemu/+/master/docs/GOLDFISH-VIRTUAL-HARDWARE.TXT
   Describes the legacy Goldfish virtual hardware and its corresponding guest drivers.

## Not yet verified

The repository does not yet have a legally redistributable, known-good Wear API 20 guest package whose kernel, ramdisk, system image, board config, and boot arguments have been inspected together. Therefore these values remain deliberately unset:

- exact kernel repository branch and commit;
- exact ARM defconfig/config fragment;
- exact kernel image format and boot protocol;
- RAM size and kernel command line;
- exact Goldfish device set and dynamic device-bus allocation;
- exact system image provenance and redistribution permissions.

Do not pin a kernel commit based only on the generic KitKat-to-3.4 mapping. First inspect a real, legally obtained API 20 Wear guest package, then match its kernel config and drivers to the classic Goldfish QEMU source.

## Next acceptance step

Obtain or build a legally usable API 20 Wear ARM guest package, inspect its boot image and kernel configuration, and record the exact source revisions and hashes. Only then pin the emulator source and implement the QEMU ARM board against that guest contract.
