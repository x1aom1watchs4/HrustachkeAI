#!/usr/bin/env python3
"""Exercise the Android 11 Goldfish pipe v2 MMIO/shared-buffer protocol."""
from __future__ import annotations

from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import time


PIPE = 0xFF014000
RAM = 0x10000
SIGNALLED_BUFFER = RAM + 0x1000
OPEN_PARAMS = RAM + 0x2000
COMMAND_BUFFER = RAM + 0x3000
CONNECTOR_BUFFER = RAM + 0x5000
SEND_BUFFER = RAM + 0x5100
READ_BUFFER = RAM + 0x5200
CALL_SEND_BUFFER = RAM + 0x5300
CALL_READ_BUFFER = RAM + 0x5400
MAX_BUFFERS = 336

PIPE_CMD_OPEN = 1
PIPE_CMD_CLOSE = 2
PIPE_CMD_POLL = 3
PIPE_CMD_WRITE = 4
PIPE_CMD_READ = 6
PIPE_CMD_CALL = 11
PIPE_WAKE_READ = 2


def main() -> int:
    if len(sys.argv) != 2:
        print(
            f"Usage: {Path(sys.argv[0]).name} /path/to/qemu-system-arm",
            file=sys.stderr,
        )
        return 2

    qemu = str(Path(sys.argv[1]).resolve())
    if not Path(qemu).is_file():
        print(f"ERROR: QEMU executable not found: {qemu}", file=sys.stderr)
        return 2

    with tempfile.TemporaryDirectory(prefix="wearcore-pipe-v2-") as temp_dir:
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
                "-qtest", f"unix:{socket_path},server=on,wait=off",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
        )
        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            deadline = time.monotonic() + 15
            while True:
                if process.poll() is not None:
                    details = process.stderr.read() if process.stderr else ""
                    raise RuntimeError(
                        f"QEMU exited before qtest connected: {details}"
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
                    raise RuntimeError(
                        f"qtest command failed: {text!r}: {response!r}"
                    )
                return response

            def read(address: int, size: int = 4) -> int:
                response = command(f"read 0x{address:x} {size}")
                wire = int(response.split()[1], 0).to_bytes(size, "big")
                return int.from_bytes(wire, "little")

            def write(address: int, value: int, size: int = 4) -> None:
                raw = value.to_bytes(size, "little")
                command(f"write 0x{address:x} {size} 0x{raw.hex()}")

            def put_bytes(address: int, data: bytes) -> None:
                for offset, value in enumerate(data):
                    write(address + offset, value, 1)

            def get_bytes(address: int, length: int) -> bytes:
                return bytes(read(address + offset, 1) for offset in range(length))

            def reg(offset: int) -> int:
                return PIPE + offset

            def write_header(cmd: int, pipe_id: int, buffers_count: int = 0) -> None:
                header = struct.pack(
                    "<IIIIII",
                    cmd,
                    pipe_id,
                    0xFFFFFFFF,
                    0,
                    buffers_count,
                    0,
                )
                put_bytes(COMMAND_BUFFER, header)

            def set_buffers(items: list[tuple[int, bytes]]) -> None:
                pointers = b"".join(struct.pack("<Q", address) for address, _ in items)
                sizes = b"".join(struct.pack("<I", len(data)) for _, data in items)
                put_bytes(COMMAND_BUFFER + 24, pointers)
                put_bytes(COMMAND_BUFFER + 24 + MAX_BUFFERS * 8, sizes)
                for address, data in items:
                    put_bytes(address, data)

            def command_status() -> tuple[int, int]:
                status = read(COMMAND_BUFFER + 8)
                consumed = read(COMMAND_BUFFER + 20)
                if status & 0x80000000:
                    status -= 1 << 32
                return status, consumed

            # Negotiate v2 and install the two guest-owned shared buffers.
            write(reg(0x24), 2)
            device_version = read(reg(0x24))
            if device_version != 2:
                raise AssertionError(
                    f"Goldfish pipe returned device version {device_version}, expected 2"
                )

            write(reg(0x04), 0)  # signal buffer address high word
            write(reg(0x08), SIGNALLED_BUFFER)
            write(reg(0x0C), 16)
            write(reg(0x14), 0)  # open-command params address high word
            write(reg(0x18), OPEN_PARAMS)

            # The open buffer describes the command page and the maximum
            # scatter/gather count. The command header is a shared page.
            put_bytes(
                OPEN_PARAMS,
                struct.pack("<QII", COMMAND_BUFFER, MAX_BUFFERS, 0),
            )
            pipe_id = 7
            write_header(PIPE_CMD_OPEN, pipe_id)
            write(reg(0x00), pipe_id)
            status, _ = command_status()
            if status != 0:
                raise AssertionError(f"v2 pipe open failed with status {status}")

            # Connect a channel through the v2 command buffer, then send data.
            connector = b"pipe:pingpong\0"
            write_header(PIPE_CMD_WRITE, pipe_id, 1)
            set_buffers([(CONNECTOR_BUFFER, connector)])
            write(reg(0x00), pipe_id)
            status, consumed = command_status()
            if (status, consumed) != (0, len(connector)):
                raise AssertionError(
                    f"connector write returned status/bytes {(status, consumed)}"
                )

            # Ask the host to signal readable data before writing.
            write_header(7, pipe_id)  # PIPE_CMD_WAKE_ON_READ
            write(reg(0x00), pipe_id)
            if command_status()[0] != 0:
                raise AssertionError("WAKE_ON_READ failed")

            payload = b"v2-pipe!"
            write_header(PIPE_CMD_WRITE, pipe_id, 1)
            set_buffers([(SEND_BUFFER, payload)])
            write(reg(0x00), pipe_id)
            status, consumed = command_status()
            if (status, consumed) != (0, len(payload)):
                raise AssertionError(
                    f"v2 write returned status/bytes {(status, consumed)}"
                )

            # The host-side write wakes the guest reader. GET_SIGNALLED writes
            # the (pipe id, wake flags) pair into the shared buffer.
            signalled = read(reg(0x30))
            if signalled != 1:
                raise AssertionError(f"GET_SIGNALLED returned {signalled}, expected 1")
            signal_id, signal_flags = struct.unpack(
                "<II", get_bytes(SIGNALLED_BUFFER, 8)
            )
            if (signal_id, signal_flags) != (pipe_id, PIPE_WAKE_READ):
                raise AssertionError(
                    f"unexpected signalled entry {(signal_id, signal_flags)}"
                )
            if read(reg(0x30)) != 0:
                raise AssertionError("GET_SIGNALLED did not drain the wake queue")

            # Read back the sent payload through a v2 guest buffer.
            write_header(PIPE_CMD_READ, pipe_id, 1)
            set_buffers([(READ_BUFFER, bytes(len(payload)))])
            write(reg(0x00), pipe_id)
            status, consumed = command_status()
            if (status, consumed) != (0, len(payload)):
                raise AssertionError(
                    f"v2 read returned status/bytes {(status, consumed)}"
                )
            if get_bytes(READ_BUFFER, len(payload)) != payload:
                raise AssertionError("v2 read data mismatch")

            # Request both wake types before a combined send/receive call.
            write_header(7, pipe_id)  # PIPE_CMD_WAKE_ON_READ
            write(reg(0x00), pipe_id)
            if command_status()[0] != 0:
                raise AssertionError("CALL WAKE_ON_READ failed")
            write_header(5, pipe_id)  # PIPE_CMD_WAKE_ON_WRITE
            write(reg(0x00), pipe_id)
            if command_status()[0] != 0:
                raise AssertionError("CALL WAKE_ON_WRITE failed")

            # CALL sends the buffers before read_index and receives into the
            # buffers after it, using one command-buffer transaction.
            call_input = b"call"
            write_header(PIPE_CMD_CALL, pipe_id, 2)
            set_buffers([
                (CALL_SEND_BUFFER, call_input),
                (CALL_READ_BUFFER, bytes(len(call_input))),
            ])
            read_index = 1
            read_index_address = (
                COMMAND_BUFFER + 24 + MAX_BUFFERS * 8 + MAX_BUFFERS * 4
            )
            put_bytes(read_index_address, struct.pack("<I", read_index))
            write(reg(0x00), pipe_id)
            status, consumed = command_status()
            if (status, consumed) != (0, len(call_input) * 2):
                raise AssertionError(
                    f"v2 CALL returned status/bytes {(status, consumed)}"
                )
            if get_bytes(CALL_READ_BUFFER, len(call_input)) != call_input:
                raise AssertionError("v2 CALL receive buffer mismatch")

            # The CALL write also produces one readable wake.
            if read(reg(0x30)) != 1:
                raise AssertionError("CALL did not publish its readable wake")
            signal_id, signal_flags = struct.unpack(
                "<II", get_bytes(SIGNALLED_BUFFER, 8)
            )
            if (signal_id, signal_flags) != (pipe_id, PIPE_WAKE_READ | 4):
                raise AssertionError(
                    f"CALL wake mismatch: {(signal_id, signal_flags)}"
                )

            write_header(PIPE_CMD_POLL, pipe_id)
            write(reg(0x00), pipe_id)
            status, _ = command_status()
            if status != 2:
                raise AssertionError(f"v2 pingpong POLL returned {status}, expected OUT=2")

            # Commands that require the not-yet-implemented host DMA/deferred
            # completion services must fail explicitly instead of succeeding.
            for unsupported_command in (8, 9, 10):
                write_header(unsupported_command, pipe_id)
                write(reg(0x00), pipe_id)
                status, _ = command_status()
                if status != -1:
                    raise AssertionError(
                        f"unsupported v2 command {unsupported_command} "
                        f"returned {status}, expected PIPE_ERROR_INVAL=-1"
                    )

            write_header(PIPE_CMD_CLOSE, pipe_id)
            write(reg(0x00), pipe_id)
            status, _ = command_status()
            if status != 0:
                raise AssertionError(f"v2 pipe close failed with status {status}")

            print(
                "PASS: Android 11 Goldfish pipe v2 version negotiation, guest-owned "
                "open/signalled buffers, channel open, connector write, scatter/gather "
                "read/write, CALL and wake delivery."
            )
            print(
                "LIMITATION: DMA_MAPHOST/UNMAPHOST return an explicit unsupported "
                "status; host DMA services and full Android qemud service parity "
                "are not implemented."
            )
            return 0
        finally:
            client.close()
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
            if process.stderr:
                stderr = process.stderr.read()
                if stderr:
                    print("QEMU stderr:\n" + stderr, file=sys.stderr)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, subprocess.SubprocessError, TimeoutError, AssertionError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        raise SystemExit(1)
