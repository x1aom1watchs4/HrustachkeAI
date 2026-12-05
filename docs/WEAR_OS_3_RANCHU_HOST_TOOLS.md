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

First create an AVD in Android Studio Device Manager using the installed **Wear OS 3 / API 30 / ARM64** system image. The AVD config must resolve to the image directory containing `source.properties` and the Ranchu image files.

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

After the AVD is created in Android Studio Device Manager, run the probe from PowerShell:

```powershell
py scripts\probe-wearos3-avd.py --avd WearOS3_API30_ARM64
```

To test the AOSP-built frontend, add `--emulator "$HOME\aosp-emu-main-dev\external\qemu\objs\distribution\emulator\emulator.exe"`. The AVD still uses the local SDK image, so also supply `--sdk-root "$env:LOCALAPPDATA\Android\Sdk"` when it is not already set in the environment.
