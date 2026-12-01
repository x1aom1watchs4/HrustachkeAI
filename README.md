# WearOS Emulator (iPhone)

An iOS 15-compatible Wear OS-style interface prototype for iPhone 7, accompanied by an actively developed native C device model and a host-side QEMU Goldfish bring-up.

## Current implementation

- SwiftUI round watch interface with live time/date, app drawer, quick settings and simulated controls.
- Native C device/event model bridged into the iOS app.
- Host-side QEMU 9.2 ARM machine bring-up for the legacy Goldfish board, including PIC, bus, TTY, timer, framebuffer, input-event and experimental NAND adapters. The board now accepts up to 512 MiB RAM; CI smoke-tests a 256 MiB configuration.
- CI tests for the standalone C models, QEMU host integration and iOS ARM64 C-core compilation.

## Important: emulator status

The iOS app **does not yet boot genuine Wear OS, run Wear OS APKs, or execute the QEMU CPU/device loop**. The QEMU integration currently builds and passes host-side smoke tests, but no matching Android Wear 4.4W / API 20 ARM guest has been booted.

The next major milestone is to establish a legally usable guest package whose kernel, ramdisk, system image and boot parameters are verified together, then boot it on the host-side QEMU machine. The board's 512 MiB RAM default/ceiling is provisional until the exact API 20 AVD profile is inspected. After that, the CPU emulator and device loop would still need to be integrated into the iOS app and measured on iPhone 7. Hardware virtualization is not available to an ordinary iOS app on iPhone 7, so any guest execution there would require software CPU emulation and may be slow.

## Build

The project uses XcodeGen:

```sh
brew install xcodegen
xcodegen generate
xcodebuild -project HrustachkeAI.xcodeproj -scheme HrustachkeAI -sdk iphoneos -configuration Release CODE_SIGNING_ALLOWED=NO build
```

## GitHub Actions

Push to `main` or run **Actions → iOS Build → Run workflow**. The workflow uploads an unsigned IPA artifact named `WearOSEmulator-unsigned-ipa`.

The IPA is unsigned and must be signed through a compatible installation workflow. A successful CI build confirms compilation; it does not prove that the app runs correctly on an iPhone 7 or boots Wear OS.
