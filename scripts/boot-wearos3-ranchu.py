#!/usr/bin/env python3
"""Attempt a headless Wear OS 3 API 30 boot on the experimental AArch64 Ranchu board.

The original SDK images are never modified: QEMU is run in snapshot mode.
This is a diagnostic boot attempt, not a claim that Android userspace is ready.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

INSPECTOR_PATH = Path(__file__).with_name("inspect-wearos3-boot-inputs.py")
SPEC = importlib.util.spec_from_file_location("wearos3_boot_inspector", INSPECTOR_PATH)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError(f"cannot load boot-input inspector: {INSPECTOR_PATH}")
INSPECTOR = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(INSPECTOR)


class BootError(RuntimeError):
    pass


def build_kernel_cmdline(
    verified_boot: dict[str, Any],
    *,
    system_as_root: bool,
    serial_console: str = "ttyAMA0",
) -> str:
    """Build the small AOSP Ranchu baseline plus verified-boot arguments."""
    if not serial_console or any(ch.isspace() for ch in serial_console):
        raise ValueError("serial console must be one non-empty token")

    tokens = [
        "qemu=1",
        "androidboot.hardware=ranchu",
        "no_timer_check",
        "loop.max_part=7",
        f"console={serial_console},115200n8",
        "earlycon=pl011,mmio32,0x09000000",
    ]

    if system_as_root:
        tokens.extend(("skip_initramfs", "rootwait", "ro", "init=/init"))

    verified_tokens = verified_boot.get("kernel_cmdline_tokens", [])
    if verified_tokens:
        tokens.extend(verified_tokens)
    elif system_as_root:
        # Match the AOSP fallback only when no dm-verity root is supplied.
        tokens.append("root=/dev/vda1")
    # For an initramfs boot, leave root selection to the initramfs.

    if verified_boot.get("scheme") == "avb-v2":
        # AOSP derives androidboot.boot_devices from the system image's
        # parent, not the metadata partition's parent. With no SD card the
        # system image is the fifth ARM64 image and maps to a003600. The
        # separate encryptionkey.img metadata partition maps to a003c00.
        tokens.append("androidboot.boot_devices=a003600.virtio_mmio")

    return " ".join(tokens)


def _require_supported_disk(name: str, info: dict[str, Any], *, verity: bool) -> None:
    image_format = info.get("format")
    supported = {"raw-ext4", "gpt-raw"}
    if name == "userdata.img":
        supported.add("opaque-raw")
    if image_format not in supported:
        raise BootError(
            f"{name} uses {image_format!r}. This runner accepts raw ext4 or raw GPT "
            "images only; Android sparse images must be expanded to raw first."
        )
    if name == "system.img" and verity and image_format != "gpt-raw":
        raise BootError(
            "VerifiedBootParams references PARTUUID, but system.img is not an "
            "inspectable raw GPT disk. Do not replace dm-verity PARTUUIDs with "
            "guessed device names."
        )



def prepare_cache_image(output_dir: Path, cache_image: Path | None = None) -> Path:
    """Return a validated ext4 cache disk, creating a private diagnostic image if needed."""
    output_dir.mkdir(parents=True, exist_ok=True)
    target = cache_image.resolve() if cache_image is not None else (output_dir / "cache.img")

    def validate(candidate: Path) -> bool:
        try:
            inspected = INSPECTOR.inspect_disk_image(candidate)
        except (OSError, INSPECTOR.InspectionError):
            return False
        return inspected.get("format") == "raw-ext4"

    if cache_image is not None:
        if not target.is_file() or not validate(target):
            raise BootError("--cache-image must be a non-empty raw ext4 filesystem image")
        return target

    if target.exists() and validate(target):
        return target.resolve()
    if target.exists():
        target.unlink()

    formatter = shutil.which("mke2fs") or shutil.which("mkfs.ext4")
    if formatter is None:
        raise BootError(
            "creating the required cache.img needs mke2fs/mkfs.ext4; "
            "install e2fsprogs or pass --cache-image"
        )

    cache_size = 64 * 1024 * 1024
    with target.open("wb") as stream:
        stream.truncate(cache_size)

    version_result = subprocess.run(
        [formatter, "-V"],
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    version_match = re.search(
        r"mke2fs\s+(\d+)\.(\d+)\.(\d+)",
        version_result.stdout or "",
    )
    if version_result.returncode != 0 or version_match is None:
        target.unlink(missing_ok=True)
        raise BootError("could not determine the installed mke2fs version")

    version = tuple(int(part) for part in version_match.groups())
    disabled_features = ["^64bit", "^metadata_csum", "^metadata_csum_seed"]
    # orphan_file was added in e2fsprogs 1.47.0; older mke2fs rejects the
    # name outright. Newer releases enable it by default, so disable it only
    # when the formatter understands the feature.
    if version >= (1, 47, 0):
        disabled_features.append("^orphan_file")

    command = [
        formatter,
        "-t", "ext4",
        "-F",
        "-L", "cache",
        "-O", ",".join(disabled_features),
        "-E", "lazy_itable_init=0,lazy_journal_init=0",
        str(target),
    ]
    try:
        completed = subprocess.run(
            command,
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
    except subprocess.CalledProcessError as exc:
        target.unlink(missing_ok=True)
        detail = (exc.stdout or "").strip()
        raise BootError(f"could not create ext4 cache image: {detail}") from exc

    if not validate(target):
        target.unlink(missing_ok=True)
        raise BootError("mkfs completed but the generated cache.img is not recognized as ext4")
    return target.resolve()



def build_qemu_command(
    qemu: Path,
    package: Path,
    serial_log: Path,
    *,
    memory: str = "1536M",
    system_as_root: bool = True,
    cache_image: Path,
) -> tuple[list[str], dict[str, Any]]:
    """Validate guest inputs and return the QEMU command plus boot metadata."""
    report = INSPECTOR.inspect_package(package)
    if not report.get("boot_preflight_passed"):
        raise BootError(
            "Wear OS 3 boot preflight did not pass: "
            + "; ".join(report.get("blockers", []))
        )

    disks = report["disks"]
    verified_boot = report["verified_boot"]
    has_verity = bool(verified_boot.get("dm_params"))
    cache_info = INSPECTOR.inspect_disk_image(cache_image)
    if cache_info.get("format") != "raw-ext4":
        raise BootError("cache.img must be a valid raw ext4 filesystem image")
    for name in ("system.img", "vendor.img", "userdata.img", "encryptionkey.img"):
        _require_supported_disk(name, disks[name], verity=has_verity)

    command = [
        str(qemu.resolve()),
        "-accel", "tcg",
        "-machine", "ranchu",
        "-cpu", "cortex-a53",
        "-m", memory,
        "-smp", "1",
        "-nodefaults",
        "-display", "none",
        "-monitor", "none",
        "-serial", f"file:{serial_log.resolve()}",
        "-no-reboot",
        "-snapshot",
        "-kernel", str((package / "kernel-ranchu").resolve()),
        "-initrd", str((package / "ramdisk.img").resolve()),
        "-append", build_kernel_cmdline(
            verified_boot, system_as_root=system_as_root
        ),
    ]

    # Match AOSP's ARM64 TargetInfo.imagePartitionTypes command-line order
    # (the optional SD card is absent): vendor, encryption key, userdata,
    # cache, system. AOSP/QEMU enumerates these in reverse guest block order:
    # vda=system, vdb=cache, vdc=userdata, vdd=encryptionkey, vde=vendor.
    # The encryption-key image contains the fstab's metadata partition.
    drives = (
        ("vendor", (package / "vendor.img").resolve(), True, 0),
        ("encryptionkey", (package / "encryptionkey.img").resolve(), True, 1),
        ("userdata", (package / "userdata.img").resolve(), False, 2),
        ("cache", cache_image.resolve(), False, 3),
        ("system", (package / "system.img").resolve(), True, 4),
    )
    for drive_id, image_path, readonly, drive_index in drives:
        command.extend([
            "-drive",
            f"index={drive_index},id={drive_id},if=none,file={image_path},format=raw,readonly={'on' if readonly else 'off'}",
            "-device",
            f"virtio-blk-device,drive={drive_id},serial=WEAR-{drive_id.upper()}",
        ])

    return command, {
        "package": str(package.resolve()),
        "kernel": str((package / "kernel-ranchu").resolve()),
        "ramdisk": str((package / "ramdisk.img").resolve()),
        "system_format": disks["system.img"]["format"],
        "vendor_format": disks["vendor.img"]["format"],
        "userdata_format": disks["userdata.img"]["format"],
        "encryptionkey_format": disks["encryptionkey.img"]["format"],
        "cache_image": str(cache_image.resolve()),
        "cache_format": cache_info["format"],
        "drive_order": ["vendor", "encryptionkey", "userdata", "cache", "system"],
        "guest_block_order": ["system", "cache", "userdata", "encryptionkey", "vendor"],
        "metadata_partition_device": "vdd",
        "metadata_partition_parent": "a003c00.virtio_mmio",
        "system_boot_device": "a003600.virtio_mmio",
        "androidboot_boot_devices": "a003600.virtio_mmio",
        "expected_guest_block_devices": [
            {"image": name, "device": f"vd{chr(ord('a') + index)}"}
            for index, name in enumerate(
                ["system", "cache", "userdata", "encryptionkey", "vendor"]
            )
        ],
        "system_partition": report.get("system_partition"),
        "verified_boot": verified_boot,
        "verified_boot_scheme": verified_boot.get("scheme", "unknown"),
        "dynamic_partitions": report.get("dynamic_partitions"),
        "system_as_root": system_as_root,
        "memory": memory,
        "original_images_protected": True,
    }


def summarize_serial_log(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""
    lower = text.lower()
    block_devices = []
    seen_guest_devices: set[str] = set()
    for match in re.finditer(
        r"virtio_blk\s+virtio(\d+):\s+\[(vd[a-z]+)\]",
        text,
        flags=re.IGNORECASE,
    ):
        guest_device = match.group(2).lower()
        if guest_device in seen_guest_devices:
            continue
        seen_guest_devices.add(guest_device)
        block_devices.append({
            "virtio_index": int(match.group(1)),
            "guest_device": guest_device,
        })
    return {
        "serial_log": str(path),
        "serial_bytes": path.stat().st_size if path.exists() else 0,
        "linux_banner_seen": "linux version " in lower,
        "kernel_cmdline_seen": "kernel command line:" in lower,
        "init_process_seen": "run /init as init process" in lower or "starting init" in lower,
        "android_first_stage_init_seen": (
            "init first stage started" in lower or "first stage init" in lower
        ),
        "virtio_block_devices": block_devices,
        "zygote_seen": "zygote" in lower,
        "system_server_seen": "system_server" in lower,
    }


def run_boot(
    command: list[str],
    serial_log: Path,
    *,
    timeout_seconds: int,
    report_path: Path,
    metadata: dict[str, Any],
) -> dict[str, Any]:
    serial_log.parent.mkdir(parents=True, exist_ok=True)
    report_path.parent.mkdir(parents=True, exist_ok=True)

    started = time.monotonic()
    process = None
    outcome = "not-started"
    exit_code = None
    host_log = serial_log.with_name("qemu-host.log")
    try:
        # QEMU's -serial file backend owns the guest UART file. Capture the
        # emulator's own stdout/stderr separately so the two writers cannot
        # overwrite one another or make boot markers ambiguous.
        with host_log.open("wb") as host_stream:
            process = subprocess.Popen(
                command,
                stdout=host_stream,
                stderr=subprocess.STDOUT,
            )
            try:
                exit_code = process.wait(timeout=timeout_seconds)
                outcome = "process-exited"
            except subprocess.TimeoutExpired:
                outcome = "timeout"
                process.terminate()
                try:
                    exit_code = process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    exit_code = process.wait(timeout=5)
                    outcome = "timeout-killed"
    except OSError as exc:
        raise BootError(f"could not start QEMU: {exc}") from exc

    serial = summarize_serial_log(serial_log)
    expected_devices = metadata.get("expected_guest_block_devices", [])
    observed_devices = [
        item["guest_device"] for item in serial["virtio_block_devices"]
    ]
    expected_device_names = [item["device"] for item in expected_devices]
    result = {
        "block_order_matches_expected": (
            observed_devices == expected_device_names
            and len(observed_devices) == len(expected_device_names)
        ),
        "block_order_complete": (
            len(observed_devices) == len(expected_device_names)
        ),
        "outcome": outcome,
        "exit_code": exit_code,
        "elapsed_seconds": round(time.monotonic() - started, 2),
        "command": command,
        "qemu_host_log": str(host_log),
        "qemu_host_log_bytes": host_log.stat().st_size if host_log.exists() else 0,
        **metadata,
        **serial,
        "android_userspace_boot_confirmed": False,
        "boot_acceptance_passed": False,
        "note": (
            "This run records the kernel/init boot attempt only. Android boot is not "
            "accepted until sys.boot_completed, zygote, system_server and a real "
            "framebuffer are independently confirmed."
        ),
    }
    report_path.write_text(json.dumps(result, indent=2, sort_keys=True), encoding="utf-8")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("qemu", type=Path, help="QEMU 10 qemu-system-aarch64 executable")
    parser.add_argument("package", type=Path, help="Extracted Wear OS 3 API 30 ARM64 package")
    parser.add_argument("--output-dir", type=Path, default=Path("wearos3-ranchu-boot"))
    parser.add_argument("--memory", default="1536M", help="Guest RAM (default: 1536M; Ranchu maximum: 2G)")
    parser.add_argument("--cache-image", type=Path, help="existing ext4 cache image (default: create 64 MiB cache.img in output-dir)")
    parser.add_argument("--timeout", type=int, default=180, help="Boot attempt timeout in seconds")
    parser.add_argument("--legacy-initramfs", action="store_true", help="Do not use the system-as-root kernel arguments")
    parser.add_argument("--dry-run", action="store_true", help="Validate assets and print the command without launching QEMU")
    args = parser.parse_args()

    try:
        if not args.qemu.is_file() or not os.access(args.qemu, os.X_OK):
            raise BootError(f"QEMU executable not found or not executable: {args.qemu}")
        if args.timeout < 10 or args.timeout > 3600:
            raise BootError("--timeout must be between 10 and 3600 seconds")
        memory_text = args.memory.upper()
        if not memory_text.endswith(("M", "G")):
            raise BootError("--memory must end in M or G")
        try:
            memory_value = int(memory_text[:-1])
        except ValueError as exc:
            raise BootError("--memory must be a positive size such as 1536M or 2G") from exc
        memory_bytes = memory_value * (1024 ** 2 if memory_text.endswith("M") else 1024 ** 3)
        if memory_bytes < 512 * 1024 ** 2 or memory_bytes > 2 * 1024 ** 3:
            raise BootError("Ranchu memory must be between 512M and 2G")
        args.output_dir.mkdir(parents=True, exist_ok=True)
        serial_log = args.output_dir / "ranchu-serial.log"
        report_path = args.output_dir / "boot-report.json"
        cache_image = prepare_cache_image(args.output_dir, args.cache_image)
        command, metadata = build_qemu_command(
            args.qemu,
            args.package,
            serial_log,
            memory=args.memory,
            system_as_root=not args.legacy_initramfs,
            cache_image=cache_image,
        )
        if args.dry_run:
            print(json.dumps({"command": command, **metadata}, indent=2, sort_keys=True))
            return 0

        result = run_boot(
            command,
            serial_log,
            timeout_seconds=args.timeout,
            report_path=report_path,
            metadata=metadata,
        )
        print(f"QEMU result: {result['outcome']} (exit={result['exit_code']})")
        print(f"Linux banner: {'seen' if result['linux_banner_seen'] else 'not seen'}")
        print(f"Kernel command line: {'seen' if result['kernel_cmdline_seen'] else 'not seen'}")
        print(f"Init: {'seen' if result['init_process_seen'] else 'not seen'}")
        print(f"Android first-stage init: {'seen' if result['android_first_stage_init_seen'] else 'not seen'}")
        print(f"Serial log: {serial_log}")
        print(f"Report: {report_path}")
        print("Android userspace boot: NOT CONFIRMED")
        return 0 if result["linux_banner_seen"] else 1
    except (OSError, ValueError, BootError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
