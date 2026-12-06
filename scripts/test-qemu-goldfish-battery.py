#!/usr/bin/env python3
"""Exercise the static Goldfish battery register model through QEMU qtest."""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path


BASE = 0xFF015000


def main() -> int:
    if len(sys.argv) != 2:
        print(f"Usage: {Path(sys.argv[0]).name} /path/to/qemu-system-arm", file=sys.stderr)
        return 2

    qemu = str(Path(sys.argv[1]).resolve())
    if not Path(qemu).is_file():
        print(f"ERROR: QEMU executable not found: {qemu}", file=sys.stderr)
        return 2

    with tempfile.TemporaryDirectory(prefix="wearcore-battery-qtest-") as temp_dir:
        socket_path = str(Path(temp_dir) / "qtest.sock")
        process = subprocess.Popen(
            [
                qemu,
                "-machine", "goldfish-wear",
                "-accel", "qtest",
                "-m", "64M",
                "-display", "none",
                "-serial", "null",
                "-monitor", "none",
                "-S",
                "-qtest", f"unix:{socket_path},server=on,wait=off",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            env=os.environ.copy(),
        )
        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            deadline = time.monotonic() + 15
            while True:
                if process.poll() is not None:
                    details = process.stderr.read() if process.stderr else ""
                    raise RuntimeError(
                        f"QEMU exited before qtest connected (status {process.returncode}): {details}"
                    )
                try:
                    client.connect(socket_path)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError("timed out waiting for QEMU qtest socket")
                    time.sleep(0.05)

            client.settimeout(5)
            stream = client.makefile("rwb", buffering=0)

            def command(text: str) -> str:
                stream.write((text + "\n").encode("ascii"))
                response = stream.readline().decode("utf-8", errors="replace").strip()
                if not response.startswith("OK"):
                    raise RuntimeError(f"qtest command failed: {text!r}: {response!r}")
                return response

            def read(address: int) -> int:
                response = command(f"read 0x{address:x} 4")
                fields = response.split()
                if len(fields) != 2:
                    raise RuntimeError(f"unexpected qtest read response: {response!r}")
                wire_value = int(fields[1], 0)
                raw = wire_value.to_bytes(4, byteorder="big")
                return int.from_bytes(raw, byteorder="little")

            def write(address: int, value: int) -> None:
                raw = value.to_bytes(4, byteorder="little")
                command(f"write 0x{address:x} 4 0x{raw.hex()}")

            expected = {
                0x08: 1,          # AC online
                0x0C: 1,          # charging
                0x10: 1,          # health good
                0x14: 1,          # battery present
                0x18: 100,        # capacity percent
                0x1C: 5000000,    # voltage in microvolts
                0x20: 250,        # temperature in tenths of a degree C
                0x24: 10000,      # charge counter in microamp-hours
                0x28: 5000000,    # maximum voltage in microvolts
                0x2C: 0,          # maximum current (not modelled)
                0x30: 0,          # current now (not modelled)
                0x34: 0,          # average current (not modelled)
                0x38: 3000000,    # full charge in microamp-hours
                0x40: 10,         # cycle count
            }
            if read(BASE + 0x00) != 0:
                raise AssertionError("interrupt status should reset to zero")
            if read(BASE + 0x04) != 0:
                raise AssertionError("interrupt enable should reset to zero")

            for offset, value in expected.items():
                actual = read(BASE + offset)
                if actual != value:
                    raise AssertionError(
                        f"battery register 0x{offset:02x}: got {actual}, expected {value}"
                    )

            write(BASE + 0x04, 0x3)
            if read(BASE + 0x04) != 0x3:
                raise AssertionError("interrupt enable mask did not retain the two valid bits")
            write(BASE + 0x04, 0xFFFFFFFF)
            if read(BASE + 0x04) != 0x3:
                raise AssertionError("interrupt enable accepted unsupported bits")
            if read(BASE + 0x00) != 0:
                raise AssertionError("static battery model unexpectedly raised an interrupt")

            print(
                "PASS: Goldfish battery MMIO registers, static power-supply values, "
                "reset state and interrupt-enable mask."
            )
            print(
                "LIMITATION: battery values are static test defaults; there is no host "
                "battery service or dynamic status-change interrupt."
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
            raise
        finally:
            client.close()
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, subprocess.SubprocessError, TimeoutError, AssertionError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        raise SystemExit(1)
