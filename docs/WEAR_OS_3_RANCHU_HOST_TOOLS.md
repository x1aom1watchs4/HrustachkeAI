# Wear OS 3 API 30 ARM64: host bring-up tools

This toolset moves the API 30 work beyond a design note, while keeping the legacy API 20 ARM32 runtime separate.

## 1. Validate the extracted SDK image

Run this on the directory containing `source.properties`, `build.prop`, and the image files:

```bash
python3 scripts/inspect-wearos3-package.py /path/to/android-wear
```

To list every regular file below the separate `data/` folder:

```bash
python3 scripts/inspect-wearos3-package.py /path/to/android-wear --list-data
```

To calculate SHA-256 for all required assets (including the multi-gigabyte `system.img`):

```bash
python3 scripts/inspect-wearos3-package.py /path/to/android-wear --hash
```

The validator checks Android API 30, ARM64 ABI, Wear OS tag, the required image/metadata files, empty files, and symlinks under `data/`. It does not prove that the image is bootable.

## 2. Build the AOSP Android Emulator host engine

On a supported desktop Linux/macOS build host, install the AOSP `repo` launcher and the platform build prerequisites described in the official emulator guide. Then run:

```bash
bash scripts/bootstrap-aosp-ranchu-host.sh "$HOME/aosp-emu-main-dev" 8
```

The script initializes the AOSP `emu-main-dev` manifest, synchronizes it from the checkout root, invokes `external/qemu/android/rebuild.sh`, locates the ARM64 QEMU engine, and verifies that `-machine help` advertises Ranchu.

On success it writes:

- `ranchu-qemu-system-aarch64.path` — verified engine path.
- `ranchu-build-info.txt` — QEMU source revision and machine list.

The first sync/build is large and may take a long time. Keep sufficient free disk space and do not point this script at a valuable non-empty directory that is not already an AOSP checkout.

## 3. What is and is not proven

The host-tools CI tests shell syntax, validates package metadata against a synthetic package, and simulates the AOSP sync/build command flow. It does not download the full AOSP tree or compile QEMU in GitHub Actions.

A verified engine reporting Ranchu is only a build capability check. A successful Wear OS boot still requires a matching AVD configuration and verification of Android init, zygote, system_server, and a real guest framebuffer. An Android desktop boot would still not prove that the same runtime is practical on an iPhone 7.


## 4. Run and capture a desktop Wear OS 3 boot attempt

Use an existing AVD definition configured for the **Wear OS 3 / API 30 / ARM64** system image. Android Studio is not needed to launch an already-created AVD. The AVD config must resolve to the image directory containing `source.properties` and the Ranchu image files.

Run the diagnostic probe:

```bash
python3 scripts/probe-wearos3-avd.py --avd WearOS3_API30_ARM64
```

On Windows, the same Python command works in PowerShell:

```powershell
py scripts\probe-wearos3-avd.py --avd WearOS3_API30_ARM64
```

To use the locally built AOSP emulator frontend instead of the SDK-installed one, pass its path:

```bash
python3 scripts/probe-wearos3-avd.py \
  --avd WearOS3_API30_ARM64 \
  --emulator /path/to/external/qemu/objs/distribution/emulator/emulator
```

Add `--show-window` to display the emulator, or `--keep-running` to leave it running after capture. The default run is headless and shuts it down after diagnostics. It does not wipe the AVD.

The probe checks that the AVD points to the exact API 30 ARM64 Wear OS image, starts the emulator without loading a snapshot, waits for `sys.boot_completed=1`, checks for zygote and system_server, and captures an ADB framebuffer screenshot. It saves `emulator-console.log`, `guest-logcat.txt`, `guest-processes.txt`, `wearos3-framebuffer.png` (when available), and `report.json` in the output directory.

The Android Emulator command-line options used for the diagnostic launch (`-avd`, `-no-snapshot`, `-no-window`, `-show-kernel`, and `-verbose`) are documented by Android Developers: https://developer.android.com/studio/run/emulator-commandline

A PASS requires the boot-completed property, visible zygote and system_server processes, and a valid PNG framebuffer capture. Any missing milestone is reported separately for diagnosis.


## 5. Native Windows host build

For Windows, use the PowerShell bootstrap instead of the Bash script:

```powershell
.\scripts\bootstrap-aosp-ranchu-host.ps1 -AospDir "$HOME\aosp-emu-main-dev" -SyncJobs 8
```

The native Windows build requires the Android Emulator development toolchain, including Visual Studio 2022 with the C++ build tools, ATL, MFC and Windows SDK, as well as Git, Python and the `repo.cmd` launcher on PATH. The script runs `repo sync` from the AOSP checkout root and calls `external\qemu\android\rebuild.cmd`.

Official AOSP Windows setup instructions: https://android.googlesource.com/platform/external/qemu/+/refs/heads/emu-main-dev/android/docs/WINDOWS-DEV.md

With the existing AVD registered, run the probe from PowerShell; Android Studio does not need to be open:

```powershell
py scripts\probe-wearos3-avd.py --avd WearOS3_API30_ARM64
```

To test the AOSP-built frontend, add `--emulator "$HOME\aosp-emu-main-dev\external\qemu\objs\distribution\emulator\emulator.exe"`. The AVD still uses the local SDK image, so also supply `--sdk-root "$env:LOCALAPPDATA\Android\Sdk"` when it is not already set in the environment.

## 6. Running without Android Studio: what the research confirms

Android Studio is only a front end for creating and managing AVD definitions. The emulator itself can be started from the command line with an existing AVD. The current user's AVD is already registered when `ANDROID_AVD_HOME` points to its directory, so Studio is not needed just to list or launch that existing AVD.

However, the observed error:

```text
Avd's CPU Architecture 'arm64' is not supported by the QEMU2 emulator on x86_64 host.
```

is an explicit host/guest architecture rejection by the installed Android Emulator launcher. Changing the AVD name, screen size, RAM, or image folder cannot remove that restriction. The ARM64 image itself is not thereby shown to be corrupt.

The AOSP emulator source documentation confirms that the Android Emulator is more than a standalone QEMU executable: the launcher translates AVD settings into arguments for a QEMU2 engine, and the distribution includes host libraries, graphics backends, launchers, and architecture-specific engines. Therefore, simply copying a random `qemu-system-aarch64.exe` into the SDK is not a valid fix.

Official references reviewed:

- AOSP emulator architecture and build pipeline: https://android.googlesource.com/platform/external/qemu/+/refs/heads/emu-main-dev/android/docs/DEVELOPMENT.md
- AOSP Windows build prerequisites and source checkout: https://android.googlesource.com/platform/external/qemu/+/emu-master-dev/android/docs/WINDOWS-DEV.md
- Android Emulator command-line and AVD image layout: https://developer.android.com/studio/run/emulator-commandline
- AOSP source layout notes describing the Ranchu QEMU engine and its integration: https://android.googlesource.com/platform/external/qemu/+/main/docs/DEVELOPMENT.TXT

A YouTube search did not surface a verified walkthrough for this exact combination (Wear OS 3 API 30 ARM64 guest on a Windows x86_64 host). Generic Android emulator videos usually assume a guest ABI supported by the host and do not address this cross-architecture blocker.

### Verified source-level blocker

The exact fatal is emitted by the AOSP launcher itself. In `android/emulator/main-emulator.cpp`, the `__x86_64__` build has a guard that rejects `arm64` guests when the AVD API level is 28 or higher. In the same file, the `getQemuArch()` table maps ARM64 to `aarch64` only in the `__aarch64__` host section, not in the `__x86_64__` section. That is why changing AVD settings or adding launcher flags cannot fix the user's API 30 / ARM64 / x86_64 combination.

Source locations:
- [ARM64/API 28+ host rejection](https://android.googlesource.com/platform/external/qemu/+/emu-master-dev/android/emulator/main-emulator.cpp#1054)
- [Host-specific QEMU architecture mapping](https://android.googlesource.com/platform/external/qemu/+/emu-master-dev/android/emulator/main-emulator.cpp#1252)
- [AOSP emulator build and distribution layout](https://android.googlesource.com/platform/external/qemu/+/refs/heads/emu-main-dev/android/docs/DEVELOPMENT.md)

### Experimental launcher patch

This repository now contains `scripts/patch-aosp-ranchu-arm64-x86_64.py`. It makes two narrowly scoped changes to the AOSP launcher source:

1. Removes the x86_64-only fatal guard for ARM64 guests at API 28+.
2. Adds the `arm64 → aarch64` QEMU target mapping to the x86_64 build's architecture table.

The patcher is deliberately conservative: it checks that the source has the expected structure, refuses ambiguous or partially patched layouts, defaults to a non-mutating dry run, and saves the original source as `main-emulator.cpp.wearcore-original` when `--apply` is used. It must be applied to the AOSP `external/qemu` checkout before rebuilding the emulator frontend and engine.

Dry-run and apply directly:
```bash
python3 scripts/patch-aosp-ranchu-arm64-x86_64.py /path/to/aosp/external/qemu
python3 scripts/patch-aosp-ranchu-arm64-x86_64.py /path/to/aosp/external/qemu --apply
```

The existing host build scripts expose this as an explicit opt-in:
- Windows: add `-ExperimentalArm64OnX86_64` to `bootstrap-aosp-ranchu-host.ps1`.
- Linux/macOS: set `WEARCORE_EXPERIMENTAL_ARM64_X86_64=1` when invoking `bootstrap-aosp-ranchu-host.sh`.

For example, after all AOSP prerequisites and storage are available:
```powershell
.\scripts\bootstrap-aosp-ranchu-host.ps1 -AospDir "$HOME\aosp-emu-main-dev" -ExperimentalArm64OnX86_64
```
```bash
WEARCORE_EXPERIMENTAL_ARM64_X86_64=1 bash scripts/bootstrap-aosp-ranchu-host.sh "$HOME/aosp-emu-main-dev" 8
```

The opt-in patch is experimental and may uncover additional AOSP build or runtime blockers. The first goal is only to build a desktop x86_64 Android Emulator distribution containing a working `qemu-system-aarch64` Ranchu engine and matching launcher. Then use the already-existing AVD with the custom frontend:
```bash
python3 scripts/probe-wearos3-avd.py --avd WearOS3_API30_ARM64 \
  --emulator /path/to/custom/emulator \
  --experimental-arm64-on-x86_64
```

The experimental opt-in is required separately from `--emulator`: supplying an arbitrary executable path does not prove that the launcher was patched. Only set `--experimental-arm64-on-x86_64` when the selected binary is your separately rebuilt experimental launcher. A PASS still requires `sys.boot_completed=1`, zygote, system_server, and a valid captured framebuffer. Removing the guard alone is not proof that the engine, graphics, Android services, or guest image will work.

The experiment is not yet built against a full AOSP checkout and no Wear OS guest boot has been confirmed. GitHub CI can validate the patcher against synthetic source fixtures, but that is not equivalent to compiling Android Emulator or booting the guest.

The native Windows build needs Visual Studio 2022 C++ components and a full AOSP sync. The user's previously reported host had about 25 GB free on D: and no Visual Studio Installer, below the repository's 40 GB preflight threshold and missing required toolchain. Therefore, a native build was not attempted there. Do not run a large source sync on that machine in its current state.

