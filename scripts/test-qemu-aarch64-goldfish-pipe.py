#!/usr/bin/env python3
"""Verify the Goldfish pipe device is registered and realizable in AArch64 QEMU."""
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


def read_qmp(reader: Any) -> dict[str, Any]:
    line = reader.readline()
    if not line:
        raise RuntimeError("QMP closed unexpectedly")
    return json.loads(line)


def execute(sock: socket.socket, reader: Any, name: str, arguments=None):
    request = {"execute": name, "id": name}
    if arguments is not None:
        request["arguments"] = arguments
    sock.sendall((json.dumps(request) + "\r\n").encode())
    while True:
        response = read_qmp(reader)
        if response.get("id") == name:
            if "error" in response:
                raise RuntimeError(f"QMP {name} failed: {response['error']}")
            return response.get("return")


def main() -> int:
    if len(sys.argv) != 2:
        print(
            f"Usage: {Path(sys.argv[0]).name} /path/to/qemu-system-aarch64",
            file=sys.stderr,
        )
        return 2
    qemu = Path(sys.argv[1]).resolve()
    if not qemu.is_file() or not os.access(qemu, os.X_OK):
        print(f"ERROR: QEMU executable not found: {qemu}", file=sys.stderr)
        return 2

    with tempfile.TemporaryDirectory(prefix="wearcore-aarch64-pipe-") as temp_dir:
        qmp_path = Path(temp_dir) / "qmp.sock"
        log_path = Path(temp_dir) / "qemu.log"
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
            "-device", "goldfish_legacy_pipe,id=ranchu-pipe",
            "-qmp", f"unix:{qmp_path},server=on,wait=off",
        ]
        with log_path.open("w", encoding="utf-8") as log:
            process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
            connection = None
            try:
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    if process.poll() is not None:
                        raise RuntimeError(
                            f"QEMU exited early with status {process.returncode}"
                        )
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
                    raise RuntimeError("timed out waiting for QMP socket")
                reader = connection.makefile("r", encoding="utf-8", newline="\n")
                if "QMP" not in read_qmp(reader):
                    raise RuntimeError("unexpected QMP greeting")
                execute(connection, reader, "qmp_capabilities")

                found = False
                inspected = {}
                for parent in ("/machine/peripheral", "/machine/unattached"):
                    children = execute(
                        connection, reader, "qom-list", {"path": parent}
                    )
                    inspected[parent] = children
                    if isinstance(children, list) and any(
                        item.get("name") == "ranchu-pipe" for item in children
                    ):
                        properties = execute(
                            connection,
                            reader,
                            "qom-list",
                            {"path": parent + "/ranchu-pipe"},
                        )
                        if not isinstance(properties, list):
                            raise RuntimeError("pipe object QOM properties unavailable")
                        found = True
                        break
                if not found:
                    raise RuntimeError(
                        f"AArch64 QEMU did not realize the Goldfish pipe: {inspected!r}"
                    )

                execute(connection, reader, "quit")
                process.wait(timeout=10)
                if process.returncode not in (0, None):
                    raise RuntimeError(
                        f"QEMU quit with status {process.returncode}"
                    )
                print(
                    "PASS: AArch64 QEMU registers and realizes the Goldfish pipe "
                    "SysBus device on the generic virt machine."
                )
                print(
                    "LIMITATION: this checks device availability only; guest MMIO "
                    "protocol is separately qtested on the ARM32 Goldfish machine."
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
                if log_path.is_file():
                    print(log_path.read_text(encoding="utf-8", errors="replace"), file=sys.stderr)
                raise
            finally:
                if connection is not None:
                    connection.close()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, subprocess.SubprocessError, TimeoutError, ValueError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        raise SystemExit(1)
