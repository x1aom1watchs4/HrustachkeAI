# Wear OS 3 API 30 ARM64 package inventory

Status: package metadata and files inspected; guest boot is not implemented.

## Confirmed package identity

The imported SDK package reports:

- `Pkg.Desc=Android SDK Platform 11`
- `Pkg.Revision=12`
- `AndroidVersion.ApiLevel=30`
- `SystemImage.Abi=arm64-v8a`
- `SystemImage.TagId=android-wear`
- `SystemImage.TagDisplay=Wear OS 3`

The image build properties identify Android 11 / API 30 and an ARM64 Wear emulator build.

## Files found in the extracted image

| File | Size |
|---|---:|
| `kernel-ranchu` | 13,443,801 bytes |
| `ramdisk.img` | 1,557,337 bytes |
| `system.img` | 3,232,759,808 bytes |
| `userdata.img` | 1,048,576 bytes |
| `vendor.img` | 48,234,496 bytes |
| `encryptionkey.img` | 18,874,368 bytes |
| `advancedFeatures.ini` | 370 bytes |
| `build.prop` | 3,970 bytes |
| `source.properties` | 212 bytes |
| `VerifiedBootParams.textproto` | 356 bytes |
| `NOTICE.txt` | 2,402,599 bytes |

The package also contains a separate `data/` directory. It is not interchangeable with `userdata.img`. The app imports it as a recursive directory tree and preserves relative paths.

## Selected data/ entries inspected

- `local.prop`: `ro.logd.size=2M`, `ro.test_harness=1`, `ro.monkey=1`.
- `system/display_settings_freeform.xml`: display port 0 uses freeform windowing mode.
- `misc/emulator/config/radioconfig.xml`: ADB commands for toggling the emulator's metered-mobile-data service.
- `misc/wifi/WifiConfigStore.xml`: an `AndroidWifi` open network profile with DHCP and no proxy.
- `nativetest64/net_test_bluetooth/net_test_bluetooth`: a native test executable; this is not a Bluetooth driver.
- `misc/apns/` exists; its contents have not yet been inventoried.

## Runtime separation implemented

`Sources/WearOS3RuntimeProfile.swift` now describes API 30 / ARM64 as a distinct profile and centralizes its package manifest and identity check. `WearOS3GuestPackageStore` uses that manifest and validator.

This is intentionally a profile/validation change, not a boot implementation. The existing app QEMU path is the legacy ARM32 Goldfish runtime. It must not be used to launch these API 30 ARM64 files.

## Remaining engineering gates

1. Inspect the package's complete AVD hardware configuration and determine the exact Ranchu machine/device requirements.
2. Identify a QEMU build that includes the required ARM64 machine and iOS-compatible dependencies.
3. Determine the correct boot arguments, partition mapping, verified-boot handling and storage controller contract for this exact image.
4. Boot on a desktop host and verify Android init, zygote, system_server and a real framebuffer.
5. Only then integrate the separate profile into the iOS app and measure memory/performance on iPhone 7.

No successful guest boot or iPhone 7 performance is claimed by this change.
