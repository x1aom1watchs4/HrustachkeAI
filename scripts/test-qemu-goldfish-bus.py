#!/usr/bin/env python3
"""Exercise legacy Goldfish bus enumeration through QEMU's qtest interface."""
from pathlib import Path
import os
import socket
import json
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
    has_tty1 = os.environ.get("WEARCORE_TEST_TTY1") == "1"
    with tempfile.TemporaryDirectory(prefix="wearcore-qtest-") as temp_dir:
        socket_path = str(Path(temp_dir) / "qtest.sock")
        qmp_path = str(Path(temp_dir) / "qmp.sock")
        process = subprocess.Popen(
            [
                qemu,
                "-machine", "goldfish-wear",
                "-accel", "qtest",
                "-m", "64M",
                "-display", "none",
                "-serial", "null",
                *(["-serial", "null"] if has_tty1 else []),
                "-monitor", "none",
                "-S",
                "-qtest", f"unix:{socket_path},server=on,wait=off",
                "-qmp", f"unix:{qmp_path},server=on,wait=off",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
        )
        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        qmp = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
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
            qmp.settimeout(5)
            qmp_deadline = time.monotonic() + 15
            while True:
                try:
                    qmp.connect(qmp_path)
                    break
                except OSError:
                    if time.monotonic() >= qmp_deadline:
                        raise TimeoutError("timed out waiting for QEMU QMP socket")
                    time.sleep(0.05)
            qmp_stream = qmp.makefile("rwb", buffering=0)
            qmp_greeting = json.loads(qmp_stream.readline())
            if "QMP" not in qmp_greeting:
                raise RuntimeError(f"unexpected QMP greeting: {qmp_greeting!r}")

            def qmp_execute(name: str, arguments=None):
                request = {"execute": name}
                if arguments is not None:
                    request["arguments"] = arguments
                qmp_stream.write((json.dumps(request) + "\r\n").encode("utf-8"))
                while True:
                    response = json.loads(qmp_stream.readline())
                    if "return" in response:
                        return response["return"]
                    if "error" in response:
                        raise RuntimeError(f"QMP {name} failed: {response['error']!r}")

            qmp_execute("qmp_capabilities")

            stream = client.makefile("rwb", buffering=0)
            # QTest has no unsolicited greeting on this transport; the first
            # protocol response belongs to the first command below.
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
                # QTest serializes raw memory bytes as a big-endian integer.
                # The Goldfish ARM guest is little-endian, so translate the
                # wire representation before comparing register values.
                wire_value = int(fields[1], 0)
                raw = wire_value.to_bytes(size, byteorder="big")
                return int.from_bytes(raw, byteorder="little")

            def write(address: int, value: int, size: int = 4) -> None:
                # Mirror read(): send little-endian guest bytes through the
                # QTest protocol's big-endian integer representation.
                raw = value.to_bytes(size, byteorder="little")
                # QEMU QTest's write parser consumes exactly two hex digits
                # per byte. Formatting the byte array as an integer drops
                # leading zero bytes (e.g. 0x1000 becomes 0x100000 and is
                # interpreted as bytes 10 00 00 00 instead of 00 10 00 00).
                command(f"write 0x{address:x} {size} 0x{raw.hex()}")

            bus = 0xFF001000
            write(bus, 0)  # BUS_OP: start enumeration
            rtc_base = 0xFF010000
            tty1_base = 0xFF011000 if has_tty1 else 0
            fb_base = 0xFF012000 if has_tty1 else 0xFF011000
            battery_base = 0xFF013000 if has_tty1 else 0xFF012000
            events_base = 0xFF014000 if has_tty1 else 0xFF013000
            pipe_base = 0xFF015000 if has_tty1 else 0xFF014000
            fb_irq = 12 if has_tty1 else 11
            battery_irq = 13 if has_tty1 else 12
            events_irq = 14 if has_tty1 else 13
            pipe_irq = 15 if has_tty1 else 14
            expected = [
                ("goldfish_device_bus", 0xFFFFFFFF, 0xFF001000, 0x1000, 1, 1),
                ("goldfish_timer", 0xFFFFFFFF, 0xFF003000, 0x1000, 3, 1),
                ("goldfish_rtc", 0xFFFFFFFF, rtc_base, 0x1000, 10, 1),
                ("goldfish_tty", 0, 0xFF002000, 0x1000, 4, 1),
                *([("goldfish_tty", 1, tty1_base, 0x1000, 11, 1)] if has_tty1 else []),
                ("goldfish_fb", 0, fb_base, 0x1000, fb_irq, 1),
                ("goldfish-battery", 0, battery_base, 0x1000, battery_irq, 1),
                ("goldfish_events", 0, events_base, 0x1000, events_irq, 1),
                ("qemu_pipe", 0xFFFFFFFF, pipe_base, 0x2000, pipe_irq, 1),
            ]

            for name, device_id, io_base, io_size, irq_base, irq_count in expected:
                op = read(bus)
                if op != 8:
                    raise AssertionError(
                        f"expected ADD_DEVICE (8) while reading {name}; "
                        f"got OP={op}, device_count/state may not be initialized"
                    )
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
                    if process.poll() is None:
                        process.terminate()
                        process.wait(timeout=5)
                    qemu_logs = process.stderr.read() if process.stderr else ""
                    raise AssertionError(
                        f"device name copy mismatch: got {actual_name!r}, expected {name!r}; "
                        f"QEMU diagnostics:\\n{qemu_logs}"
                    )

            rtc = rtc_base
            rtc_low = read(rtc + 0x00)
            rtc_high = read(rtc + 0x04)
            rtc_time_ns = (rtc_high << 32) | rtc_low
            if rtc_time_ns % 1_000_000_000 != 0:
                raise AssertionError("Goldfish RTC time must have whole-second granularity")
            if not (1_577_836_800_000_000_000 <= rtc_time_ns <= 4_102_444_800_000_000_000):
                raise AssertionError(f"Goldfish RTC returned implausible Unix time: {rtc_time_ns}")
            # The legacy RTC accepts alarm writes for compatibility but does
            # not arm an alarm; CLEAR_INTERRUPT remains a valid register.
            write(rtc + 0x0C, 0)
            write(rtc + 0x08, 0)
            write(rtc + 0x10, 0)

            fb = fb_base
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
            # QEMU_CLOCK_VIRTUAL is disabled while the VM is paused (-S).
            # Start the qtest VM before advancing time so the framebuffer's
            # virtual refresh timer can actually expire.
            qmp_execute("cont")
            command("clock_step 40000000")
            fb_status = read(fb + 0x08)
            if (fb_status & 3) != 3:
                raise AssertionError(
                    f"framebuffer did not report VSYNC and BASE_FLUSHED after refresh: 0x{fb_status:x}"
                )
            if read(fb + 0x08) != 0:
                raise AssertionError("framebuffer INT_STATUS read did not clear pending flags")

            # Exercise the legacy timer alarm through the actual PIC wiring.
            pic = 0xFF000000
            timer = 0xFF003000
            write(pic + 0x10, 3)  # Enable timer IRQ.
            timer_low = read(timer + 0x00)
            timer_high = read(timer + 0x04)
            timer_now = (timer_high << 32) | timer_low
            alarm_ns = timer_now + 10_000_000
            write(timer + 0x0C, alarm_ns >> 32)  # Alarm high must be written first.
            write(timer + 0x08, alarm_ns & 0xFFFFFFFF)
            command("clock_step 20000000")
            if read(pic + 0x00) != 1 or read(pic + 0x04) != 3:
                raise AssertionError("Goldfish timer alarm did not assert PIC IRQ 3")
            write(timer + 0x10, 0)  # CLEAR_INTERRUPT
            if read(pic + 0x00) != 0:
                raise AssertionError("Goldfish timer CLEAR_INTERRUPT did not deassert PIC IRQ")
            write(timer + 0x14, 0)  # CLEAR_ALARM

            if read(bus) != 0:
                raise AssertionError("expected OP_DONE after the final platform device")
            if read(bus + 0x08) != 0 or read(bus + 0x0C) != 0:
                raise AssertionError("metadata reads after OP_DONE must be safe and return zero")

            events = events_base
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

            battery = battery_base
            if (read(battery + 0x08) != 1 or
                    read(battery + 0x0C) != 1 or
                    read(battery + 0x10) != 1 or
                    read(battery + 0x14) != 1 or
                    read(battery + 0x18) != 50):
                raise AssertionError("Goldfish battery did not expose expected charging-watch state")

            # Enable and verify the input IRQ through the legacy PIC.
            write(pic + 0x10, events_irq)

            # Inject host input through QMP. The legacy device must receive
            # Linux input triplets and assert/deassert its IRQ.
            qmp_execute("input-send-event", {"events": [
                {"type": "abs", "data": {"axis": "x", "value": 20000}},
                {"type": "abs", "data": {"axis": "y", "value": 40000}},
                {"type": "btn", "data": {"button": "left", "down": True}},
                {"type": "btn", "data": {"button": "wheel-up", "down": True}},
            ]})

            expected_events = [
                (3, 0, None),       # EV_ABS / ABS_X
                (3, 1, None),       # EV_ABS / ABS_Y
                (1, BTN_TOUCH, 1),  # EV_KEY / BTN_TOUCH down
                (2, 8, 1),          # EV_REL / REL_WHEEL
                (0, 0, 0),          # EV_SYN / SYN_REPORT
            ]
            if read(pic + 0x00) != 1 or read(pic + 0x04) != events_irq:
                raise AssertionError("Goldfish input queue did not assert PIC IRQ")
            write(pic + 0x0C, events_irq)  # Disable IRQ without clearing its asserted level.
            if read(pic + 0x00) != 0:
                raise AssertionError("Goldfish PIC DISABLE did not mask IRQ 13")
            write(pic + 0x10, events_irq)
            if read(pic + 0x00) != 1 or read(pic + 0x04) != events_irq:
                raise AssertionError("Goldfish PIC ENABLE did not restore pending input IRQ")

            delivered = []
            for _ in expected_events:
                delivered.append((read(events), read(events), read(events)))
            for index, (actual, expected_event) in enumerate(zip(delivered, expected_events)):
                if actual[0] != expected_event[0] or actual[1] != expected_event[1]:
                    raise AssertionError(
                        f"input event {index}: got type/code {actual[:2]}, "
                        f"expected {expected_event[:2]}"
                    )
                if expected_event[2] is not None and actual[2] != expected_event[2]:
                    raise AssertionError(
                        f"input event {index}: got value {actual[2]}, expected {expected_event[2]}"
                    )
            if read(events) != 0 or read(events) != 0 or read(events) != 0:
                raise AssertionError("Goldfish input queue should be empty after five events")
            if read(pic + 0x00) != 0:
                raise AssertionError("Goldfish input IRQ did not deassert when its FIFO became empty")

            print("PASS: Goldfish bus enumerates bus, timer/RTC, TTY0/optional TTY1, framebuffer, battery, events and qemu_pipe; RTC reports whole-second host time; framebuffer MMIO/refresh works; timer alarm and PIC IRQ enable/disable work; input device exposes EV_SYN event-type, key/touch and rotary capabilities; QMP-injected touch/ABS/REL events and SYN_REPORT are delivered in order with PIC IRQ signaling; guest-memory name copies and end-of-list reads are safe.")
            return 0
        finally:
            client.close()
            qmp.close()
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
