#!/usr/bin/env python3
"""Exercise the API-20-era Goldfish qemu_pipe MMIO protocol with qtest."""
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

BUS = 0xFF001000
PIPE = 0xFF015000
RAM = 0x1000
CHANNEL = 0x1234
PIPE_ERROR_AGAIN = 0xFFFFFFFE
PIPE_ERROR_INVAL = 0xFFFFFFFF
PIPE_WAKE_READ = 2


def main() -> int:
    if len(sys.argv) != 2:
        raise SystemExit("usage: test-qemu-goldfish-pipe.py PATH_TO_QEMU_SYSTEM_ARM")
    qemu = str(Path(sys.argv[1]).resolve())
    with tempfile.TemporaryDirectory(prefix="wearcore-pipe-") as temp_dir:
        socket_path = str(Path(temp_dir) / "qtest.sock")
        process = subprocess.Popen(
            [
                qemu, "-machine", "goldfish-wear", "-accel", "qtest",
                "-m", "64M", "-display", "none", "-serial", "null",
                "-monitor", "none", "-S",
                "-qtest", f"unix:{socket_path},server=on,wait=off",
            ],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
        )
        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            deadline = time.monotonic() + 15
            while True:
                if process.poll() is not None:
                    details = process.stderr.read() if process.stderr else ""
                    raise RuntimeError(f"QEMU exited before qtest connected: {details}")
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

            # Confirm qemu_pipe is exposed through the legacy device bus.
            write(BUS, 0)
            found = False
            for _ in range(16):
                op = read(BUS)
                if op == 0:
                    break
                if op != 8:
                    raise AssertionError(f"unexpected Goldfish bus operation {op}")
                if read(BUS + 0x10) == PIPE:
                    assert read(BUS + 0x0C) == 0xFFFFFFFF
                    assert read(BUS + 0x14) == 0x2000
                    assert read(BUS + 0x18) == 15
                    assert read(BUS + 0x1C) == 1
                    found = True
                    break
            if not found:
                raise AssertionError("qemu_pipe was not enumerated at 0xff015000")

            # Open a channel and connect it to the built-in pingpong service.
            write(reg(0x08), CHANNEL)
            write(reg(0x00), 1)  # CMD_OPEN
            assert read(reg(0x04)) == 0
            invite = b"pipe:pingpong\0"
            put_bytes(RAM, invite)
            write(reg(0x0C), len(invite))
            write(reg(0x10), RAM)
            write(reg(0x00), 4)  # CMD_WRITE_BUFFER: connector handshake
            assert read(reg(0x04)) == len(invite)

            # An empty pingpong pipe returns EAGAIN. Request a read wakeup,
            # then verify that the subsequent write queues the channel IRQ.
            write(reg(0x0C), 4)
            write(reg(0x10), RAM + 0x100)
            write(reg(0x00), 6)  # CMD_READ_BUFFER
            assert read(reg(0x04)) == PIPE_ERROR_AGAIN
            write(reg(0x00), 7)  # CMD_WAKE_ON_READ
            assert read(reg(0x04)) == 0

            payload = b"wear-pipe-roundtrip"
            put_bytes(RAM + 0x200, payload)
            write(reg(0x0C), len(payload))
            write(reg(0x10), RAM + 0x200)
            write(reg(0x00), 4)
            assert read(reg(0x04)) == len(payload)

            assert read(reg(0x08)) == CHANNEL, "wake queue did not return pipe channel"
            assert read(reg(0x14)) == PIPE_WAKE_READ, "wake flags mismatch"

            write(reg(0x0C), len(payload))
            write(reg(0x10), RAM + 0x300)
            write(reg(0x00), 6)
            assert read(reg(0x04)) == len(payload)
            assert get_bytes(RAM + 0x300, len(payload)) == payload
            write(reg(0x00), 3)  # CMD_POLL
            assert read(reg(0x04)) == 2, "empty pingpong should remain writable only"
            write(reg(0x00), 2)  # CMD_CLOSE
            assert read(reg(0x04)) == 0

            # The zero service consumes writes and returns zero-filled reads.
            zero_channel = CHANNEL + 1
            write(reg(0x08), zero_channel)
            write(reg(0x00), 1)
            invite = b"pipe:zero\0"
            put_bytes(RAM + 0x400, invite)
            write(reg(0x0C), len(invite))
            write(reg(0x10), RAM + 0x400)
            write(reg(0x00), 4)
            assert read(reg(0x04)) == len(invite)
            write(reg(0x0C), 8)
            write(reg(0x10), RAM + 0x500)
            write(reg(0x00), 6)
            assert read(reg(0x04)) == 8
            assert get_bytes(RAM + 0x500, 8) == bytes(8)
            write(reg(0x00), 2)

            # QEMUD's pipe transport uses a four-hex-digit message frame.
            qemud_channel = CHANNEL + 2
            write(reg(0x08), qemud_channel)
            write(reg(0x00), 1)
            invite = b"pipe:qemud:boot-properties\0"
            put_bytes(RAM + 0x700, invite)
            write(reg(0x0C), len(invite))
            write(reg(0x10), RAM + 0x700)
            write(reg(0x00), 4)
            assert read(reg(0x04)) == len(invite)
            # Split the frame across two writes to exercise incremental parsing.
            frame_header = b"0004"
            put_bytes(RAM + 0x800, frame_header)
            write(reg(0x0C), len(frame_header))
            write(reg(0x10), RAM + 0x800)
            write(reg(0x00), 4)
            assert read(reg(0x04)) == len(frame_header)
            write(reg(0x00), 3)
            assert read(reg(0x04)) == 2, "partial QEMUD frame must not produce a response"
            frame_payload = b"list"
            put_bytes(RAM + 0x810, frame_payload)
            write(reg(0x0C), len(frame_payload))
            write(reg(0x10), RAM + 0x810)
            write(reg(0x00), 4)
            assert read(reg(0x04)) == len(frame_payload)
            write(reg(0x00), 3)
            assert read(reg(0x04)) == 3, "boot-properties should queue its framed empty-list terminator"
            write(reg(0x0C), 5)
            write(reg(0x10), RAM + 0x900)
            write(reg(0x00), 6)
            assert read(reg(0x04)) == 5
            assert get_bytes(RAM + 0x900, 5) == b"0001\0"
            write(reg(0x00), 2)

            sensors_channel = CHANNEL + 3
            write(reg(0x08), sensors_channel)
            write(reg(0x00), 1)
            invite = b"pipe:qemud:sensors\0"
            put_bytes(RAM + 0xA00, invite)
            write(reg(0x0C), len(invite))
            write(reg(0x10), RAM + 0xA00)
            write(reg(0x00), 4)
            assert read(reg(0x04)) == len(invite)
            request = b"000clist-sensors"
            put_bytes(RAM + 0xB00, request)
            write(reg(0x0C), len(request))
            write(reg(0x10), RAM + 0xB00)
            write(reg(0x00), 4)
            assert read(reg(0x04)) == len(request)
            write(reg(0x0C), 5)
            write(reg(0x10), RAM + 0xC00)
            write(reg(0x00), 6)
            assert read(reg(0x04)) == 5
            assert get_bytes(RAM + 0xC00, 5) == b"00010"
            write(reg(0x00), 2)

            control_channel = CHANNEL + 4
            write(reg(0x08), control_channel)
            write(reg(0x00), 1)
            invite = b"pipe:qemud:hw-control\0"
            put_bytes(RAM + 0xD00, invite)
            write(reg(0x0C), len(invite))
            write(reg(0x10), RAM + 0xD00)
            write(reg(0x00), 4)
            assert read(reg(0x04)) == len(invite)
            control_message = b"power:light:brightness:backlight:50"
            request = f"{len(control_message):04x}".encode("ascii") + control_message
            put_bytes(RAM + 0xE00, request)
            write(reg(0x0C), len(request))
            write(reg(0x10), RAM + 0xE00)
            write(reg(0x00), 4)
            assert read(reg(0x04)) == len(request)
            write(reg(0x00), 3)
            assert read(reg(0x04)) == 2, "hw-control has no response without a modeled control device"
            write(reg(0x00), 2)

            # Unknown QEMUD service names must fail closed.
            bad_qemud_channel = CHANNEL + 5
            write(reg(0x08), bad_qemud_channel)
            write(reg(0x00), 1)
            invite = b"pipe:qemud:not-registered\0"
            put_bytes(RAM + 0xF00, invite)
            write(reg(0x0C), len(invite))
            write(reg(0x10), RAM + 0xF00)
            write(reg(0x00), 4)
            assert read(reg(0x04)) == PIPE_ERROR_INVAL
            write(reg(0x00), 2)

            # Unknown generic pipe services must fail closed with PIPE_ERROR_INVAL.
            bad_channel = CHANNEL + 6
            write(reg(0x08), bad_channel)
            write(reg(0x00), 1)
            invite = b"pipe:not-registered\0"
            put_bytes(RAM + 0x600, invite)
            write(reg(0x0C), len(invite))
            write(reg(0x10), RAM + 0x600)
            write(reg(0x00), 4)
            assert read(reg(0x04)) == PIPE_ERROR_INVAL
            write(reg(0x00), 2)

            print("PASS: qemu_pipe bus enumeration, pingpong transfer, wake signaling, zero service, QEMUD boot-properties/sensors/hw-control framing, and unknown-service rejection.")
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
    raise SystemExit(main())
