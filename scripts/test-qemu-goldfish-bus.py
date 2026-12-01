#!/usr/bin/env python3
"""Exercise legacy Goldfish bus enumeration through QEMU's qtest interface."""
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

KEY_HOME = 102
BTN_TOUCH = 330


def main() -> int:
    if len(sys.argv) != 2:
        raise SystemExit("usage: test-qemu-goldfish-bus.py PATH_TO_QEMU_SYSTEM_ARM")

    qemu = str(Path(sys.argv[1]).resolve())
    with tempfile.TemporaryDirectory(prefix="wearcore-qtest-") as temp_dir:
        socket_path = str(Path(temp_dir) / "qtest.sock")
        process = subprocess.Popen(
            [
                qemu,
                "-machine", "goldfish-wear",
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
            greeting = stream.readline().decode("utf-8", errors="replace").strip()
            if not greeting.startswith("OK"):
                raise RuntimeError(f"unexpected qtest greeting: {greeting!r}")

            def command(text: str) -> str:
                stream.write((text + "\n").encode("ascii"))
                response = stream.readline().decode("utf-8", errors="replace").strip()
                if not response.startswith("OK"):
                    raise RuntimeError(f"qtest command failed: {text!r}: {response!r}")
                return response

            def read(address: int, size: int = 4) -> int:
                response = command(f"read 0x{address:x} {size}")
                fields = response.split()
                if len(fields) != 2:
                    raise RuntimeError(f"unexpected qtest read response: {response!r}")
                return int(fields[1], 0)

            def write(address: int, value: int, size: int = 4) -> None:
                command(f"write 0x{address:x} 0x{value:x} {size}")

            bus = 0xFF001000
            write(bus, 0)  # BUS_OP: start enumeration
            expected = [
                ("goldfish_device_bus", 0xFFFFFFFF, 0xFF001000, 0x1000, 1, 1),
                ("goldfish_tty", 0, 0xFF002000, 0x1000, 4, 1),
                ("goldfish_timer", 0xFFFFFFFF, 0xFF003000, 0x1000, 3, 1),
                ("goldfish_fb", 0, 0xFF010000, 0x1000, 10, 1),
                ("goldfish_events", 0, 0xFF011000, 0x1000, 11, 1),
            ]

            for name, device_id, io_base, io_size, irq_base, irq_count in expected:
                if read(bus) != 8:
                    raise AssertionError(f"expected ADD_DEVICE while reading {name}")
                name_len = read(bus + 0x08)
                actual = (
                    read(bus + 0x0C),
                    read(bus + 0x10),
                    read(bus + 0x14),
                    read(bus + 0x18),
                    read(bus + 0x1C),
                )
                wanted = (device_id, io_base, io_size, irq_base, irq_count)
                if actual != wanted:
                    raise AssertionError(
                        f"{name} metadata mismatch: got {actual!r}, expected {wanted!r}"
                    )
                if name_len != len(name):
                    raise AssertionError(
                        f"{name} length mismatch: got {name_len}, expected {len(name)}"
                    )
                name_buffer = 0x1000
                write(bus + 0x04, name_buffer)
                actual_name = bytes(read(name_buffer + i, 1) for i in range(name_len)).decode("ascii")
                if actual_name != name:
                    raise AssertionError(
                        f"device name copy mismatch: got {actual_name!r}, expected {name!r}"
                    )

            fb = 0xFF010000
            registers = {
                0x00: 320,
                0x04: 320,
                0x1C: 32,
                0x20: 32,
                0x24: 4,  # HAL_PIXEL_FORMAT_RGB_565
            }
            for offset, expected_value in registers.items():
                actual_value = read(fb + offset)
                if actual_value != expected_value:
                    raise AssertionError(
                        f"framebuffer register 0x{offset:x}: got {actual_value}, expected {expected_value}"
                    )

            write(fb + 0x0C, 3)  # Enable VSYNC and BASE_FLUSHED status bits.
            write(fb + 0x10, 0x00200000)
            if read(fb + 0x10) != 0x00200000:
                raise AssertionError("framebuffer SET_BASE register did not retain guest address")
            write(fb + 0x14, 1)
            if read(fb + 0x14) != 1:
                raise AssertionError("framebuffer rotation register did not retain value")
            write(fb + 0x18, 1)
            if read(fb + 0x18) != 1:
                raise AssertionError("framebuffer blank register did not retain value")
            write(fb + 0x18, 0)
            write(0x00200000, 0xF800, 2)  # One red RGB565 pixel in guest RAM.
            command("clock_step 40000000")
            fb_status = read(fb + 0x08)
            if (fb_status & 3) != 3:
                raise AssertionError(
                    f"framebuffer did not report VSYNC and BASE_FLUSHED after refresh: 0x{fb_status:x}"
                )
            if read(fb + 0x08) != 0:
                raise AssertionError("framebuffer INT_STATUS read did not clear pending flags")
            if read(bus) != 0:
                raise AssertionError("expected OP_DONE after the final platform device")
            if read(bus + 0x08) != 0 or read(bus + 0x0C) != 0:
                raise AssertionError("metadata reads after OP_DONE must be safe and return zero")

            events = 0xFF011000
            write(events, 0x00000)  # PAGE_NAME
            name_len = read(events + 0x04)
            name = bytes(read(events + 0x08 + i, 1) for i in range(name_len)).decode("ascii")
            if name != "qwerty2":
                raise AssertionError(f"unexpected Goldfish input device name: {name!r}")

            write(events, 0x10000 + 0)  # PAGE_EVBITS + EV_SYN (event types)
            syn_len = read(events + 0x04)
            syn_bits = bytes(read(events + 0x08 + i, 1) for i in range(syn_len))
            for event_type in (1, 2, 3):  # EV_KEY, EV_REL, EV_ABS
                if not (syn_bits[event_type // 8] & (1 << (event_type & 7))):
                    raise AssertionError(f"Goldfish input device does not advertise event type {event_type}")

            write(events, 0x10000 + 1)  # PAGE_EVBITS + EV_KEY
            key_len = read(events + 0x04)
            key_bits = bytes(read(events + 0x08 + i, 1) for i in range(key_len))
            if not (key_bits[KEY_HOME // 8] & (1 << (KEY_HOME & 7))):
                raise AssertionError("Goldfish input device does not advertise KEY_HOME")
            if not (key_bits[BTN_TOUCH // 8] & (1 << (BTN_TOUCH & 7))):
                raise AssertionError("Goldfish input device does not advertise BTN_TOUCH")

            write(events, 0x10000 + 2)  # PAGE_EVBITS + EV_REL
            rel_len = read(events + 0x04)
            rel_bits = bytes(read(events + 0x08 + i, 1) for i in range(rel_len))
            if not (rel_bits[8 // 8] & (1 << (8 & 7))):
                raise AssertionError("Goldfish input device does not advertise REL_WHEEL")

            write(events, 0x20000 | 3)  # PAGE_ABSDATA; completes input init.
            if read(events + 0x04) != 48:
                raise AssertionError("Goldfish input ABS metadata must contain three four-word tuples")
            abs_data = bytes(read(events + 0x08 + i, 1) for i in range(48))
            abs_x_max = int.from_bytes(abs_data[4:8], "little")
            abs_y_max = int.from_bytes(abs_data[20:24], "little")
            if abs_x_max != 0x7fff or abs_y_max != 0x7fff:
                raise AssertionError("Goldfish touchscreen ABS ranges are incorrect")

            print("PASS: Goldfish bus enumerates bus, TTY, timer, framebuffer and events; framebuffer MMIO/refresh works; input device exposes legacy name, key/touch capability bits and ABS axis metadata; guest-memory name copies and end-of-list reads are safe.")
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


if __name__ == "__main__":
    raise SystemExit(main())
