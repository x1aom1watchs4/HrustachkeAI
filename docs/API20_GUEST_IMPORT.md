# Android Wear API 20 guest import

The app accepts the four guest files from an extracted Android Wear SDK image package:

- `kernel-qemu`
- `ramdisk.img`
- `system.img`
- `userdata.img`

The runtime packaging workflow generates and bundles `cache.img`; it is not part of the SDK archive.

## Import on iPhone

1. Save `sysimg_wear_arm-20_r04.zip` in the Files app.
2. Extract the ZIP in Files.
3. Open WearCore and choose **Import extracted Android Wear folder**.
4. Select the extracted `armeabi-v7a` folder. The importer searches nested folders for the four required files.
5. Wait for the app to validate and copy the images into its Application Support/WearGuest directory.
6. When all four images and the bundled cache are marked ready, tap **Start Android**.

The importer checks the ARM zImage marker, gzip ramdisk header, ext4 superblock signatures, image size alignment, and regular-file status. It does not prove that the kernel can boot on the integrated Goldfish machine.

## Verified archive identity

Expected archive SHA-256 for the inspected SDK package:

`a2508341b88478a2885dae0e1af123a44b5be1c9a70e7d41a3fa6f18f305e994`

A successful import is not a successful Android boot. Confirm Android userspace readiness from guest serial output and a real guest framebuffer before calling the emulator operational.
