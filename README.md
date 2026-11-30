# HrustachkeAI

A native SwiftUI multi-model AI assistant for iPhone, powered by OpenRouter.

## Features

- Multi-model chat through OpenRouter (bring your own API key).
- Model catalogue loaded from OpenRouter.
- Agent workspace with explicit tool approval and execution history.
- Embedded web browser using WKWebView.
- Sandboxed app-workspace terminal (not a device-wide shell).
- File manager for the app's workspace and user-selected documents.
- GitHub Actions workflow that builds an unsigned IPA artifact on macOS.

## Build locally

This repository uses XcodeGen. Install it (`brew install xcodegen`), then run:

```sh
xcodegen generate
xcodebuild -project HrustachkeAI.xcodeproj -scheme HrustachkeAI -sdk iphonesimulator -configuration Debug build
```

OpenRouter API keys are entered in Settings and stored in the iOS Keychain. Do not commit secrets.

## GitHub Actions

Push to `main` or run **Actions → iOS Build → Run workflow**. Download the `HrustachkeAI-unsigned-ipa` artifact from the workflow run. The unsigned IPA is a build artifact, not directly installable on a normal iPhone until it is signed with an appropriate certificate and provisioning profile.

## iOS security boundaries

The app cannot obtain unrestricted access to other apps, private app data, or the iOS system shell. Browser, terminal, and file operations are limited to capabilities provided by iOS and user-authorized documents. Terminal commands execute only in the app's sandboxed workspace.