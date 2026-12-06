#!/usr/bin/env python3
"""Exercise an AArch64 virt machine with a virtio-mmio block device via QMP."""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any


def qmp_read(reader: Any) -> dict[str, Any]:
    line = reader.readline()
    if not line:
        raise RuntimeError("QMP closed the connection unexpectedly")
    try:
        return json.loads(line)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"invalid QMP JSON: {line!r}") from exc


def qmp_execute(sock: socket.socket, reader: Any, command: str) -> dict[str, Any]:
    sock.sendall((json.dumps({"execute": command, "id": command}) + "\r\n").encode())
    while True:
        response = qmp_read(reader)
        if response.get("id") == command:
            if "error" in response:
                raise RuntimeError(f"QMP {command} failed: {response['error']}")
            return response.get("return", {})


def main() -> int:
    if len(sys.argv) != 2:
        print(f"Usage: {Path(sys.argv[0]).name} /path/to/qemu-system-aarch64", file=sys.stderr)
        return 2

    qemu = Path(sys.argv[1]).resolve()
    if not qemu.is_file() or not os.access(qemu, os.X_OK):
        print(f"ERROR: QEMU executable not found or not executable: {qemu}", file=sys.stderr)
        return 2

    with tempfile.TemporaryDirectory(prefix="wq-") as temp_name:
        temp = Path(temp_name)
        disk = temp / "wear-system.raw"
        qmp_path = temp / "qmp.sock"
        log_path = temp / "qemu.log"
        disk.write_bytes(bytes(8 * 1024 * 1024))

        command = [
            str(qemu),
            "-accel", "tcg",
            "-machine", "virt,gic-version=2",
            "-cpu", "cortex-a53",
            "-m", "256M",
            "-nodefaults",
            "-display", "none",
            "-serial", "none",
            "-monitor", "none",
            "-S",
            "-drive", f"if=none,id=wear-system,file={disk},format=raw,cache=unsafe",
            "-device", "virtio-blk-device,drive=wear-system,id=wear-system0",
            "-qmp", f"unix:{qmp_path},server=on,wait=off",
        ]

        with log_path.open("w", encoding="utf-8") as log:
            process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
            connection: socket.socket | None = None
            try:
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    if process.poll() is not None:
                        raise RuntimeError(f"QEMU exited early with status {process.returncode}")
                    try:
                        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                        connection.settimeout(3)
                        connection.connect(str(qmp_path))
                        break
                    except (FileNotFoundError, ConnectionRefusedError, socket.timeout):
                        if connection is not None:
                            connection.close()
                            connection = None
                        time.sleep(0.1)
                if connection is None:
                    raise RuntimeError("timed out waiting for the QMP socket")

                reader = connection.makefile("r", encoding="utf-8", newline="\n")
                greeting = qmp_read(reader)
                if "QMP" not in greeting:
                    raise RuntimeError(f"unexpected QMP greeting: {greeting!r}")
                qmp_execute(connection, reader, "qmp_capabilities")
                blocks = qmp_execute(connection, reader, "query-block")
                if not isinstance(blocks, list):
                    raise RuntimeError(f"query-block returned an unexpected value: {blocks!r}")

                system_block = next(
                    (item for item in blocks if item.get("device") == "wear-system"),
                    None,
                )
                if system_block is None or not isinstance(system_block.get("inserted"), dict):
                    raise RuntimeError(f"virtio block backend was not registered: {blocks!r}")
                if system_block["inserted"].get("drv") != "raw":
                    raise RuntimeError(
                        f"virtio block backend has unexpected format: {system_block!r}"
                    )

                qmp_execute(connection, reader, "quit")
                process.wait(timeout=10)
                if process.returncode not in (0, None):
                    raise RuntimeError(f"QEMU quit with status {process.returncode}")
                print(
                    "PASS: AArch64 virt machine initialized and exposed a raw "
                    "virtio-mmio block backend through QMP."
                )
                print(
                    "LIMITATION: this validates generic QEMU virt/virtio plumbing, "
                    "not the Android Ranchu board, FDT, or guest boot."
                )
                return 0
            except Exception:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)
                log.flush()
                print(f"ERROR: AArch64 virtio-blk smoke test failed. QEMU log: {log_path}", file=sys.stderr)
                if log_path.is_file():
                    print(log_path.read_text(encoding="utf-8", errors="replace"), file=sys.stderr)
                raise
            finally:
                if connection is not None:
                    connection.close()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        raise SystemExit(1)
