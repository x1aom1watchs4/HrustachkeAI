#!/usr/bin/env python3
"""Exercise QEMU's Unix QMP server and Goldfish input events without a guest image."""

from __future__ import annotations

import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time


def receive_json(reader, description: str) -> dict:
    line = reader.readline()
    if not line:
        raise RuntimeError(f"QMP closed while waiting for {description}")
    try:
        value = json.loads(line)
    except json.JSONDecodeError as error:
        raise RuntimeError(f"invalid QMP JSON while waiting for {description}: {line!r}") from error
    if not isinstance(value, dict):
        raise RuntimeError(f"unexpected QMP message while waiting for {description}: {value!r}")
    return value


def qmp_command(reader, writer, name: str, arguments: dict | None, identifier: str) -> dict:
    request = {"execute": name, "id": identifier}
    if arguments is not None:
        request["arguments"] = arguments
    writer.write(json.dumps(request, separators=(",", ":")) + "\r\n")
    writer.flush()

    while True:
        response = receive_json(reader, f"reply to {name}")
        if response.get("id") != identifier:
            # QMP events may arrive between a command and its reply.
            continue
        if "error" in response:
            raise RuntimeError(f"QMP command {name} failed: {response['error']}")
        if "return" not in response:
            raise RuntimeError(f"QMP command {name} returned no result: {response}")
        return response["return"]


def run_test(qemu: Path) -> int:
    with tempfile.TemporaryDirectory(prefix="wearcore-qmp-") as directory:
        socket_path = Path(directory) / "q.sock"
        command = [
            str(qemu),
            "-machine", "goldfish-wear",
            "-m", "256M",
            "-display", "none",
            "-serial", "null",
            "-monitor", "none",
            "-qmp", f"unix:{socket_path},server=on,wait=off",
            "-S",
            "-no-reboot",
        ]
        process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        connection = None
        try:
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError(f"QEMU exited early with status {process.returncode}")
                if socket_path.exists():
                    try:
                        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                        connection.settimeout(5)
                        connection.connect(str(socket_path))
                        break
                    except OSError:
                        connection.close()
                        connection = None
                time.sleep(0.05)
            if connection is None:
                raise RuntimeError("QEMU did not create an accessible Unix QMP socket")

            reader = connection.makefile("r", encoding="utf-8", newline="\n")
            writer = connection.makefile("w", encoding="utf-8", newline="\n")
            greeting = receive_json(reader, "QMP greeting")
            if "QMP" not in greeting:
                raise RuntimeError(f"missing QMP greeting: {greeting}")

            qmp_command(reader, writer, "qmp_capabilities", None, "wearcore-capabilities")
            status = qmp_command(reader, writer, "query-status", None, "wearcore-status")
            if status.get("status") not in ("paused", "prelaunch"):
                raise RuntimeError(f"expected a paused QEMU without a guest, got {status}")

            # QEMU rejects input-send-event while the VM is still in prelaunch.
            # Start the empty machine before exercising the Goldfish input path.
            qmp_command(reader, writer, "cont", None, "wearcore-cont")

            qmp_command(
                reader,
                writer,
                "input-send-event",
                {
                    "events": [
                        {"type": "abs", "data": {"axis": "x", "value": 16384}},
                        {"type": "abs", "data": {"axis": "y", "value": 16384}},
                        {"type": "btn", "data": {"button": "left", "down": True}},
                        {"type": "btn", "data": {"button": "left", "down": False}},
                        {"type": "key", "data": {"key": {"type": "qcode", "data": "power"}, "down": True}},
                        {"type": "key", "data": {"key": {"type": "qcode", "data": "power"}, "down": False}},
                        {"type": "key", "data": {"key": {"type": "qcode", "data": "volumeup"}, "down": True}},
                        {"type": "key", "data": {"key": {"type": "qcode", "data": "volumeup"}, "down": False}},
                        {"type": "btn", "data": {"button": "wheel-up", "down": True}},
                        {"type": "btn", "data": {"button": "wheel-up", "down": False}},
                    ]
                },
                "wearcore-input",
            )

            qmp_command(reader, writer, "quit", None, "wearcore-quit")
            process.wait(timeout=5)
            if process.returncode not in (0, None):
                raise RuntimeError(f"QEMU exited after QMP quit with status {process.returncode}")
            print("PASS: Unix QMP greeting, capabilities, status, touch, power/volume keys, crown input, and clean quit.")
            return 0
        finally:
            if connection is not None:
                try:
                    connection.close()
                except OSError:
                    pass
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: test-qemu-qmp-unix.py PATH_TO_QEMU_SYSTEM_ARM", file=sys.stderr)
        return 2
    try:
        return run_test(Path(sys.argv[1]).resolve())
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"test-qemu-qmp-unix: FAIL: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
