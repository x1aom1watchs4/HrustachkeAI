#!/usr/bin/env python3
"""Boot a pre-created Wear OS 3 API 30 ARM64 AVD and collect proof artifacts.

The script uses the Android Emulator frontend rather than constructing raw
QEMU arguments. It records kernel/emulator output, boot properties, process
milestones and a framebuffer screenshot. It never changes or wipes AVD data.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import platform
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

EXPECTED_IMAGE_PROPERTIES = {
    "AndroidVersion.ApiLevel": "30",
    "SystemImage.Abi": "arm64-v8a",
    "SystemImage.TagId": "android-wear",
    "SystemImage.TagDisplay": "Wear OS 3",
}
REQUIRED_IMAGE_FILES = (
    "kernel-ranchu",
    "ramdisk.img",
    "system.img",
    "vendor.img",
    "userdata.img",
    "encryptionkey.img",
)


def stock_launcher_blocks_arm64_guest(
    host_arch: str, api_level: str | int, guest_abi: str
) -> bool:
    """Return whether upstream Android Emulator rejects this host/guest pair."""
    try:
        level = int(api_level)
    except (TypeError, ValueError):
        return False
    return (
        host_arch.strip().lower() in {"x86_64", "amd64"}
        and guest_abi == "arm64-v8a"
        and level >= 28
    )


def requires_experimental_arm64_opt_in(
    host_arch: str, api_level: str | int, guest_abi: str, opt_in: bool
) -> bool:
    """Return whether this host/guest pair must be stopped before launch."""
    return stock_launcher_blocks_arm64_guest(host_arch, api_level, guest_abi) and not opt_in


def parse_properties(path: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        result[key.strip()] = value.strip()
    return result


def validate_avd_config(config_path: Path, sdk_root: Path) -> dict[str, Any]:
    if not config_path.is_file():
        raise ValueError(f"AVD config not found: {config_path}")

    config = parse_properties(config_path)
    if config.get("abi.type") != "arm64-v8a":
        raise ValueError(
            f"AVD ABI must be arm64-v8a, found {config.get('abi.type')!r}"
        )
    if config.get("tag.id") != "android-wear":
        raise ValueError(
            f"AVD tag.id must be android-wear, found {config.get('tag.id')!r}"
        )

    image_value = config.get("image.sysdir.1")
    if not image_value:
        raise ValueError("AVD config has no image.sysdir.1 entry")

    image_dir = Path(image_value.replace("\\", os.sep))
    if not image_dir.is_absolute():
        image_dir = sdk_root / image_dir
    image_dir = image_dir.resolve()

    source_properties = image_dir / "source.properties"
    if not source_properties.is_file():
        raise ValueError(f"AVD image source.properties not found: {source_properties}")

    identity = parse_properties(source_properties)
    for key, expected in EXPECTED_IMAGE_PROPERTIES.items():
        actual = identity.get(key)
        if actual != expected:
            raise ValueError(
                f"AVD image mismatch: {key} must be {expected!r}, found {actual!r}"
            )

    missing = [
        name for name in REQUIRED_IMAGE_FILES
        if not (image_dir / name).is_file() or (image_dir / name).stat().st_size == 0
    ]
    if missing:
        raise ValueError("AVD image is missing required assets: " + ", ".join(missing))

    return {
        "config_path": str(config_path),
        "image_directory": str(image_dir),
        "api_level": identity["AndroidVersion.ApiLevel"],
        "abi": identity["SystemImage.Abi"],
        "tag": identity["SystemImage.TagDisplay"],
        "required_files": list(REQUIRED_IMAGE_FILES),
    }


def discover_sdk_root(explicit: str | None) -> Path:
    candidates = [
        explicit,
        os.environ.get("ANDROID_SDK_ROOT"),
        os.environ.get("ANDROID_HOME"),
        str(Path.home() / "AppData" / "Local" / "Android" / "Sdk"),
        str(Path.home() / "Library" / "Android" / "sdk"),
        str(Path.home() / "Android" / "Sdk"),
    ]
    for candidate in candidates:
        if candidate:
            path = Path(candidate).expanduser()
            if path.is_dir() and (path / "platform-tools").is_dir():
                return path.resolve()
    raise ValueError(
        "Android SDK not found. Pass --sdk-root or set ANDROID_SDK_ROOT."
    )


def resolve_tool(explicit: str | None, sdk_root: Path, subdir: str, name: str) -> Path:
    if explicit:
        path = Path(explicit).expanduser()
        if path.is_file():
            return path.resolve()
        raise ValueError(f"tool not found: {path}")

    suffix = ".exe" if os.name == "nt" else ""
    candidate = sdk_root / subdir / f"{name}{suffix}"
    if candidate.is_file():
        return candidate.resolve()

    from_path = shutil_which(name)
    if from_path:
        return Path(from_path).resolve()
    raise ValueError(f"{name} not found under {sdk_root / subdir} or PATH")


def shutil_which(name: str) -> str | None:
    # Small local wrapper keeps imports limited to the Python standard library.
    import shutil
    return shutil.which(name)


def run_command(
    command: list[str], timeout: int = 20, binary: bool = False
) -> subprocess.CompletedProcess[Any]:
    return subprocess.run(
        command,
        capture_output=True,
        text=not binary,
        timeout=timeout,
        check=False,
    )


def choose_emulator_port(adb: Path) -> int:
    result = run_command([str(adb), "devices"], timeout=15)
    used: set[int] = set()
    for line in (result.stdout or "").splitlines()[1:]:
        match = re.match(r"emulator-(\d+)\s", line.strip())
        if match:
            used.add(int(match.group(1)))
    for port in range(5554, 5684, 2):
        if port not in used:
            return port
    raise RuntimeError("no free emulator console port in the supported probe range")


def adb_text(adb: Path, serial: str, *arguments: str, timeout: int = 20) -> str:
    result = run_command(
        [str(adb), "-s", serial, *arguments],
        timeout=timeout,
    )
    if result.returncode != 0:
        return ""
    return (result.stdout or "").strip()


def collect_artifacts(
    adb: Path, serial: str, output_dir: Path, report: dict[str, Any]
) -> None:
    logcat = run_command(
        [str(adb), "-s", serial, "logcat", "-d", "-b", "all", "-v", "threadtime"],
        timeout=90,
    )
    if logcat.returncode == 0 and logcat.stdout:
        (output_dir / "guest-logcat.txt").write_text(logcat.stdout, encoding="utf-8")
        report["logcat_file"] = "guest-logcat.txt"

    ps_output = adb_text(adb, serial, "shell", "ps", "-A", timeout=30)
    (output_dir / "guest-processes.txt").write_text(ps_output, encoding="utf-8")
    report["zygote_seen"] = bool(re.search(r"\bzygote(?:64)?\b", ps_output))
    report["system_server_seen"] = bool(re.search(r"\bsystem_server\b", ps_output))

    screenshot = run_command(
        [str(adb), "-s", serial, "exec-out", "screencap", "-p"],
        timeout=30,
        binary=True,
    )
    screenshot_bytes = screenshot.stdout if screenshot.returncode == 0 else b""
    valid_png = isinstance(screenshot_bytes, bytes) and screenshot_bytes.startswith(
        b"\x89PNG\r\n\x1a\n"
    )
    report["framebuffer_capture"] = valid_png
    if valid_png:
        (output_dir / "wearos3-framebuffer.png").write_bytes(screenshot_bytes)
        report["framebuffer_file"] = "wearos3-framebuffer.png"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--avd", required=True, help="Name shown by emulator -list-avds")
    parser.add_argument("--sdk-root", help="Android SDK root (or ANDROID_SDK_ROOT)")
    parser.add_argument("--emulator", help="Path to emulator executable")
    parser.add_argument(
        "--experimental-arm64-on-x86_64",
        action="store_true",
        help="Allow the API 28+ ARM64/x86_64 combination with a separately patched custom launcher",
    )
    parser.add_argument("--adb", help="Path to adb executable")
    parser.add_argument("--avd-dir", type=Path, help="Directory containing AVD .ini/.avd files")
    parser.add_argument("--timeout", type=int, default=900, help="Boot timeout in seconds (default: 900)")
    parser.add_argument("--output-dir", type=Path, help="Directory for logs and screenshot")
    parser.add_argument("--show-window", action="store_true", help="Show the emulator window")
    parser.add_argument("--keep-running", action="store_true", help="Leave the emulator running after capture")
    args = parser.parse_args()

    process: subprocess.Popen[bytes] | None = None
    serial = ""
    output_dir: Path | None = None

    try:
        if args.timeout < 30 or args.timeout > 7200:
            raise ValueError("--timeout must be between 30 and 7200 seconds")
        sdk_root = discover_sdk_root(args.sdk_root)
        os.environ["ANDROID_SDK_ROOT"] = str(sdk_root)
        os.environ["ANDROID_HOME"] = str(sdk_root)
        emulator = resolve_tool(args.emulator, sdk_root, "emulator", "emulator")
        adb = resolve_tool(args.adb, sdk_root, "platform-tools", "adb")

        avd_dir = (
            args.avd_dir.expanduser()
            if args.avd_dir
            else Path(os.environ.get("ANDROID_AVD_HOME", str(Path.home() / ".android" / "avd"))).expanduser()
        ).resolve()
        os.environ["ANDROID_AVD_HOME"] = str(avd_dir)
        avd_config = avd_dir / f"{args.avd}.avd" / "config.ini"
        avd_identity = validate_avd_config(avd_config, sdk_root)

        # An explicit binary path does not prove that the launcher was patched.
        # Require a separate, deliberate opt-in for the experimental host pair.
        if requires_experimental_arm64_opt_in(
            platform.machine(),
            avd_identity["api_level"],
            avd_identity["abi"],
            args.experimental_arm64_on_x86_64,
        ):
            raise ValueError(
                "The stock Android Emulator launcher rejects ARM64 system images "
                "at API 28+ on x86_64 hosts. This Wear OS 3 API 30 AVD cannot boot "
                "with the installed stock launcher; no emulator process was started. "
                "A custom AOSP launcher/engine build is required for this experiment."
            )

        listed = run_command([str(emulator), "-list-avds"], timeout=30)
        if listed.returncode != 0:
            raise RuntimeError("emulator -list-avds failed: " + (listed.stderr or ""))
        avd_names = {line.strip() for line in (listed.stdout or "").splitlines() if line.strip()}
        if args.avd not in avd_names:
            raise ValueError(
                f"AVD {args.avd!r} is not listed by this emulator. "
                f"Available AVDs: {', '.join(sorted(avd_names)) or '(none)'}"
            )

        timestamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        output_dir = args.output_dir or Path.cwd() / f"wearos3-boot-probe-{timestamp}"
        output_dir.mkdir(parents=True, exist_ok=True)

        adb_start = run_command([str(adb), "start-server"], timeout=30)
        if adb_start.returncode != 0:
            raise RuntimeError("adb start-server failed: " + (adb_start.stderr or ""))

        port = choose_emulator_port(adb)
        serial = f"emulator-{port}"
        command = [
            str(emulator), "-avd", args.avd, "-port", str(port),
            "-no-snapshot", "-no-audio", "-show-kernel", "-verbose",
        ]
        if not args.show_window:
            command.append("-no-window")

        emulator_log_path = output_dir / "emulator-console.log"
        emulator_log = emulator_log_path.open("wb")
        try:
            process = subprocess.Popen(
                command, stdout=emulator_log, stderr=subprocess.STDOUT
            )
        finally:
            emulator_log.close()

        report: dict[str, Any] = {
            "avd": args.avd,
            "sdk_root": str(sdk_root),
            "avd_identity": avd_identity,
            "emulator": str(emulator),
            "adb": str(adb),
            "command": command,
            "serial": serial,
            "timeout_seconds": args.timeout,
            "boot_completed": False,
            "zygote_seen": False,
            "system_server_seen": False,
            "framebuffer_capture": False,
            "emulator_exit_code": None,
        }

        deadline = time.monotonic() + args.timeout
        device_ready = False
        while time.monotonic() < deadline:
            if process.poll() is not None:
                report["emulator_exit_code"] = process.returncode
                break
            state = adb_text(adb, serial, "get-state", timeout=8)
            if state == "device":
                device_ready = True
                completed = adb_text(adb, serial, "shell", "getprop", "sys.boot_completed")
                if completed == "1":
                    report["boot_completed"] = True
                    report["sys_boot_completed"] = completed
                    report["boot_completed_at"] = dt.datetime.now().isoformat()
                    break
            time.sleep(3)

        report["adb_device_ready"] = device_ready
        if device_ready:
            for prop in (
                "ro.build.version.release",
                "ro.build.version.sdk",
                "ro.product.cpu.abi",
                "ro.build.fingerprint",
                "init.svc.zygote",
                "init.svc.bootanim",
            ):
                report.setdefault("properties", {})[prop] = adb_text(
                    adb, serial, "shell", "getprop", prop
                )
            collect_artifacts(adb, serial, output_dir, report)
        else:
            report["diagnostic_note"] = "ADB never reported the selected emulator as a device."

        report["emulator_log_file"] = "emulator-console.log"
        report["output_directory"] = str(output_dir)
        report["userland_ready"] = bool(
            report["boot_completed"]
            and report.get("zygote_seen")
            and report.get("system_server_seen")
        )
        report["boot_acceptance_passed"] = bool(
            report["userland_ready"] and report.get("framebuffer_capture")
        )
        (output_dir / "report.json").write_text(
            json.dumps(report, indent=2, sort_keys=True), encoding="utf-8"
        )

        print(f"AVD: {args.avd}")
        print(f"API 30 ARM64 Wear image: validated")
        print(f"ADB device ready: {'yes' if device_ready else 'no'}")
        print(f"sys.boot_completed: {'1' if report['boot_completed'] else 'not reached'}")
        print(f"zygote: {'seen' if report.get('zygote_seen') else 'not confirmed'}")
        print(f"system_server: {'seen' if report.get('system_server_seen') else 'not confirmed'}")
        print(f"framebuffer screenshot: {'captured' if report.get('framebuffer_capture') else 'not captured'}")
        print(f"Artifacts: {output_dir}")
        print(f"Boot acceptance: {'PASS' if report['boot_acceptance_passed'] else 'NOT PASSED'}")

        if not args.keep_running and process.poll() is None:
            run_command([str(adb), "-s", serial, "emu", "kill"], timeout=15)
            try:
                process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
        return 0 if report["boot_acceptance_passed"] else 1

    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        if output_dir:
            (output_dir / "probe-error.txt").write_text(str(exc), encoding="utf-8")
        return 2
    finally:
        if process is not None and not args.keep_running and process.poll() is None:
            process.terminate()
