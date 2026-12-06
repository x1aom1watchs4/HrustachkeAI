#!/usr/bin/env python3
"""Boot the QEMU Ranchu machine and verify its core MMIO topology over QMP."""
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
    try:
        return json.loads(line)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"invalid QMP JSON: {line!r}") from exc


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

    with tempfile.TemporaryDirectory(prefix="wearcore-ranchu-") as temp_dir:
        qmp_path = Path(temp_dir) / "qmp.sock"
        log_path = Path(temp_dir) / "qemu.log"
        command = [
            str(qemu),
            "-accel", "tcg",
            "-machine", "ranchu",
            "-cpu", "cortex-a53",
            "-m", "512M",
            "-smp", "1",
            "-nodefaults",
            "-display", "none",
            "-serial", "none",
            "-monitor", "none",
            "-S",
            "-qmp", f"unix:{qmp_path},server=on,wait=off",
        ]

        with log_path.open("w", encoding="utf-8") as log:
            process = subprocess.Popen(
                command, stdout=log, stderr=subprocess.STDOUT
            )
            connection: socket.socket | None = None
            try:
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline:
                    if process.poll() is not None:
                        raise RuntimeError(
                            f"QEMU exited early with status {process.returncode}"
                        )
                    try:
                        connection = socket.socket(
                            socket.AF_UNIX, socket.SOCK_STREAM
                        )
                        connection.settimeout(4)
                        connection.connect(str(qmp_path))
                        break
                    except (FileNotFoundError, ConnectionRefusedError, socket.timeout):
                        if connection is not None:
                            connection.close()
                            connection = None
                        time.sleep(0.1)
                if connection is None:
                    raise RuntimeError("timed out waiting for the Ranchu QMP socket")

                reader = connection.makefile(
                    "r", encoding="utf-8", newline="\n"
                )
                greeting = read_qmp(reader)
                if "QMP" not in greeting:
                    raise RuntimeError(f"unexpected QMP greeting: {greeting!r}")
                execute(connection, reader, "qmp_capabilities")

                status = execute(connection, reader, "query-status")
                # QEMU reports "prelaunch" for a machine started with -S;
                # some versions report "paused". Both are stopped states.
                if (
                    not isinstance(status, dict)
                    or status.get("status") not in ("prelaunch", "paused")
                    or status.get("running") is not False
                ):
                    raise RuntimeError(
                        f"Ranchu did not remain stopped after initialization: {status!r}"
                    )

                cpus = execute(connection, reader, "query-cpus-fast")
                if not isinstance(cpus, list) or len(cpus) != 1:
                    raise RuntimeError(
                        f"expected one initialized AArch64 CPU, got {cpus!r}"
                    )

                tree = execute(
                    connection,
                    reader,
                    "human-monitor-command",
                    {"command-line": "info mtree"},
                )
                if not isinstance(tree, str):
                    raise RuntimeError(f"info mtree returned {tree!r}")

                expected = {
                    "GIC distributor": "0000000008000000",
                    "GIC CPU interface": "0000000008010000",
                    "PL011": "0000000009000000",
                    "Goldfish framebuffer": "0000000009010000",
                    "Goldfish battery": "0000000009020000",
                    "Goldfish events": "0000000009040000",
                    "virtio-mmio window": "000000000a000000",
                    "Goldfish pipe": "000000000a010000",
                }
                missing = [
                    name for name, address in expected.items()
                    if address not in tree.lower()
                ]
                if missing:
                    raise RuntimeError(
                        "Ranchu memory map is missing expected regions: "
                        + ", ".join(missing)
                        + "\nQEMU info mtree:\n"
                        + tree
                    )

                execute(connection, reader, "quit")
                process.wait(timeout=10)
                if process.returncode not in (0, None):
                    raise RuntimeError(
                        f"QEMU quit with status {process.returncode}"
                    )

                print(
                    "PASS: QEMU AArch64 ranchu machine initializes one Cortex-A53, "
                    "GICv2, PL011, Goldfish framebuffer/battery/events/pipe and "
                    "the virtio-mmio region."
                )
                print(
                    "LIMITATION: this is a board initialization/MMIO smoke test; "
                    "it does not yet boot the Wear OS 3 kernel or Android userspace."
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
                    print(
                        "QEMU Ranchu log:\n"
                        + log_path.read_text(
                            encoding="utf-8", errors="replace"
                        ),
                        file=sys.stderr,
                    )
                raise
            finally:
                if connection is not None:
                    connection.close()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (
        OSError, RuntimeError, subprocess.SubprocessError,
        TimeoutError, ValueError
    ) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        raise SystemExit(1)
