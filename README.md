# WearOS Emulator (iPhone)

An iOS 15-compatible interactive watch-interface prototype for iPhone 7.

## Current implementation

- Round virtual watch body with a simulated display.
- Side power, volume-up, volume-down and digital-crown controls.
- Watch face with live time and date.
- App drawer with selectable preview screens.
- Quick settings for Wi-Fi, Bluetooth and battery-saver state.
- Brightness control and a simulated volume indicator.
- Built with SwiftUI and targeted at iOS 15.0 or later.

## Important: emulator status

This version is an interactive Wear OS-style interface prototype. It does **not** boot the genuine Wear OS operating system, run Wear OS APKs, or include a QEMU/Android virtualization core yet.

A genuine system emulator is a separate engineering stage. On iPhone 7, hardware virtualization is not available; any Android/Wear OS guest would need software CPU emulation, and performance, graphics, device drivers and compatibility would need to be validated. The current iOS app should not be described as a full Wear OS emulator until that guest system can actually boot and be used.

## Build

The project uses XcodeGen:

```sh
brew install xcodegen
xcodegen generate
xcodebuild -project HrustachkeAI.xcodeproj -scheme HrustachkeAI -sdk iphoneos -configuration Release CODE_SIGNING_ALLOWED=NO build
```

## GitHub Actions

Push to `main` or run **Actions → iOS Build → Run workflow**. The workflow uploads an unsigned IPA artifact named `WearOSEmulator-unsigned-ipa`.

The IPA is unsigned and must be installed using a compatible signing/installation workflow. A successful CI build only confirms compilation; it does not prove that the app runs correctly on an iPhone 7.
