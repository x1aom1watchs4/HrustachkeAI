# Android Wear API 20 guest import

The iOS app needs the real API 20 guest OS package. QEMU is only the virtual hardware; it does not contain Android itself. The guest package consists of:

- \`kernel-qemu\`
- \`ramdisk.img\`
- \`system.img\`
- \`userdata.img\`

The runtime packaging workflow generates and bundles \`cache.img\`, so the user does not need to supply that file.

## Import on iPhone

1. Obtain the Android Wear API 20 ARM system-image ZIP from a source you are authorized to use.
2. Save the ZIP in Files.
3. In WearCore, select **Import Android Wear ZIP (one file)** and choose the archive. The app extracts only the four recognized regular files into a temporary directory, validates them, and copies them into Application Support/WearGuest.
4. The imported files are kept in the app container and restored on the next launch. You should not need to import them again unless the app is removed or its data is cleared.
5. Tap **Start Android** after all four images are marked validated.

The already-extracted-folder import remains available as a fallback. The individual-file picker is now under Advanced import.

The ZIP importer ignores unrelated entries, rejects duplicate recognized filenames, rejects symlinks, and limits the uncompressed size of recognized files before extracting. Extraction destinations use fixed filenames rather than paths supplied by the ZIP archive.

The importer checks the ARM zImage marker, gzip ramdisk header, ext4 superblock signatures, image size alignment, and regular-file status. These checks do not prove that the kernel can boot on the integrated Goldfish machine.

## Verified archive identity

Expected archive SHA-256 for the previously inspected SDK package:

\`a2508341b88478a2885dae0e1af123a44b5be1c9a70e7d41a3fa6f18f305e994\`

A successful import is not a successful Android boot. Confirm Android userspace readiness from guest serial output and a real guest framebuffer before calling the emulator operational.
