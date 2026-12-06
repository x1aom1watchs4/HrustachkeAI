#!/usr/bin/env python3
"""Verify the Goldfish battery device is registered and realizable in AArch64 QEMU."""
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


def qmp_execute(sock: socket.socket, reader: Any, name: str, arguments=None):
    request = {"execute": name, "id": name}
    if arguments is not None:
        request["arguments"] = arguments
    sock.sendall((json.dumps(request) + "\r\n").encode())
    while True:
        response = qmp_read(reader)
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
        print(f"ERROR: QEMU executable not found or not executable: {qemu}", file=sys.stderr)
        return 2

    with tempfile.TemporaryDirectory(prefix="wearcore-aarch64-battery-") as temp_name:
        temp = Path(temp_name)
        qmp_path = temp / "qmp.sock"
        log_path = temp / "qemu.log"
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
            "-device", "goldfish-ranchu-battery,id=ranchu-battery",
            "-qmp", f"unix:{qmp_path},server=on,wait=off",
        ]

        with log_path.open("w", encoding="utf-8") as log:
            process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
            connection: socket.socket | None = None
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
                    raise RuntimeError("timed out waiting for the QMP socket")

                reader = connection.makefile("r", encoding="utf-8", newline="\n")
                greeting = qmp_read(reader)
                if "QMP" not in greeting:
                    raise RuntimeError(f"unexpected QMP greeting: {greeting!r}")
                qmp_execute(connection, reader, "qmp_capabilities")

                battery_path = None
                inspected = {}
                # QEMU may place command-line sysbus devices under either the
                # machine's peripheral container or its unattached container.
                for parent_path in ("/machine/peripheral", "/machine/unattached"):
                    try:
                        children = qmp_execute(
                            connection,
                            reader,
                            "qom-list",
                            {"path": parent_path},
                        )
                    except RuntimeError as exc:
                        inspected[parent_path] = str(exc)
                        continue
                    if not isinstance(children, list):
                        raise RuntimeError(
                            f"qom-list returned an unexpected value for "
                            f"{parent_path}: {children!r}"
                        )
                    inspected[parent_path] = children
                    battery = next(
                        (
                            item for item in children
                            if item.get("name") == "ranchu-battery"
                            or item.get("type") == "child<goldfish-ranchu-battery>"
                        ),
                        None,
                    )
                    if battery is not None:
                        battery_path = f"{parent_path}/{battery['name']}"
                        # Querying the object itself verifies that the named
                        # QOM child exists, rather than only checking the type
                        # registry or command-line parser.
                        device_properties = qmp_execute(
                            connection,
                            reader,
                            "qom-list",
                            {"path": battery_path},
                        )
                        if not isinstance(device_properties, list):
                            raise RuntimeError(
                                f"battery QOM object returned unexpected properties: "
                                f"{device_properties!r}"
                            )
                        break

                if battery_path is None:
                    raise RuntimeError(
                        "AArch64 QEMU did not expose a realized Goldfish battery "
                        f"device under /machine/peripheral or /machine/unattached: "
                        f"{inspected!r}"
                    )

                qmp_execute(connection, reader, "quit")
                process.wait(timeout=10)
                if process.returncode not in (0, None):
                    raise RuntimeError(
                        f"QEMU quit with status {process.returncode}"
                    )

                print(
                    "PASS: AArch64 QEMU registered and realized "
                    "goldfish-ranchu-battery on the generic virt machine."
                )
                print(
                    "LIMITATION: this is a device registration/realize test only; "
                    "it does not map Ranchu MMIO/IRQ addresses or boot Android."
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
                print(
                    f"ERROR: AArch64 Goldfish battery device test failed. "
                    f"QEMU log: {log_path}",
                    file=sys.stderr,
                )
                if log_path.is_file():
                    print(
                        log_path.read_text(encoding="utf-8", errors="replace"),
                        file=sys.stderr,
                    )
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
