#!/usr/bin/env python3
"""Exercise the legacy Goldfish SD/MMC controller through QEMU qtest."""
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

BUS = 0xFF001000
MMC = 0xFF005000
MMC1 = 0xFF007000
IMAGE_SIZE = 16 * 1024 * 1024


def main() -> int:
    if len(sys.argv) != 2:
        raise SystemExit("usage: test-qemu-goldfish-mmc.py PATH_TO_QEMU_SYSTEM_ARM")
    qemu = str(Path(sys.argv[1]).resolve())
    with tempfile.TemporaryDirectory(prefix="wearcore-mmc-") as temp_dir:
        image = Path(temp_dir) / "sdcard.img"
        socket_path = str(Path(temp_dir) / "qtest.sock")
        image.write_bytes(bytes(IMAGE_SIZE))
        process = subprocess.Popen(
            [
                qemu, "-machine", "goldfish-wear", "-accel", "qtest",
                "-m", "64M", "-display", "none", "-serial", "null",
                "-monitor", "none", "-S",
                "-drive", f"if=none,id=wear-sdcard,file={image},format=raw",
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
                raw = int(response.split()[1], 0).to_bytes(size, byteorder="big")
                return int.from_bytes(raw, byteorder="little")

            def write(address: int, value: int, size: int = 4) -> None:
                raw = value.to_bytes(size, byteorder="little")
                command(f"write 0x{address:x} {size} 0x{raw.hex()}")

            # The classic ARM board exposes two fixed MMC slots. Slot 0 has
            # media here; slot 1 is still enumerated with no card inserted.
            write(BUS, 0)
            found0 = False
            found1 = False
            for _ in range(16):
                op = read(BUS)
                if op == 0:
                    break
                if op != 8:
                    raise AssertionError(f"unexpected Goldfish bus operation {op}")
                device_id = read(BUS + 0x0c)
                base = read(BUS + 0x10)
                irq = read(BUS + 0x18)
                irq_count = read(BUS + 0x1c)
                if base == MMC:
                    assert device_id == 0, "MMC slot 0 ID mismatch"
                    assert irq == 12 and irq_count == 1, "MMC slot 0 IRQ metadata mismatch"
                    found0 = True
                elif base == MMC1:
                    assert device_id == 1, "MMC slot 1 ID mismatch"
                    assert irq == 13 and irq_count == 1, "MMC slot 1 IRQ metadata mismatch"
                    found1 = True
            if not found0 or not found1:
                raise AssertionError("both fixed Goldfish MMC slots must be enumerated")

            assert read(MMC + 0x2c) == 1, "SD card should be inserted and writable"
            assert read(MMC1 + 0x2c) == 0, "empty second slot must report no inserted card"
            write(MMC + 0x04, 0x3)  # enable end-of-command and end-of-data IRQs

            # Record the current controller behavior for SDIO probe opcodes
            # seen in API 20 boot logs. This is diagnostic coverage, not SDIO.
            for opcode, argument in ((5, 0), (52, 0x00000c00),
                                     (52, 0x80000c08)):
                write(MMC + 0x10, argument)
                write(MMC + 0x0c, opcode)
                assert read(MMC + 0x00) == 1, (
                    f"CMD{opcode} completion interrupt missing"
                )
                assert read(MMC + 0x14) == 0, (
                    f"CMD{opcode} unexpected response for unsupported SDIO probe"
                )
                write(MMC + 0x00, 1)

            write(MMC + 0x10, 0x1aa)
            write(MMC + 0x0c, 8)  # SEND_IF_COND
            assert read(MMC + 0x14) == 0x1aa, "SEND_IF_COND response mismatch"
            assert read(MMC + 0x00) == 1, "command completion interrupt missing"
            write(MMC + 0x00, 1)

            # Configure a 512-byte block and write sector 1 using SDSC byte addressing.
            write(MMC + 0x24, 511)
            write(MMC + 0x28, 0)
            payload = b"WEARCORE-MMC-TEST" + bytes(512 - len(b"WEARCORE-MMC-TEST"))
            for offset in range(0, len(payload), 4):
                write(0x4000 + offset,
                      int.from_bytes(payload[offset:offset + 4], "little"))
            write(MMC + 0x08, 0x4000)
            write(MMC + 0x10, 512)
            write(MMC + 0x0c, 24)  # WRITE_BLOCK
            assert read(MMC + 0x00) == 3, "write command/data completion missing"
            write(MMC + 0x00, 3)

            write(MMC + 0x10, 512)
            write(MMC + 0x0c, 17)  # READ_SINGLE_BLOCK
            assert read(MMC + 0x00) == 3, "read command/data completion missing"
            observed = bytes(read(0x4000 + i, 1) for i in range(len(payload)))
            assert observed == payload, "MMC read data differs from written sector"

            print("PASS: fixed Goldfish MMC slot 0/1 enumeration, absent-card state, slot 0 command response, IRQs, and sector read/write.")
        finally:
            client.close()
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

        with image.open("rb") as backing:
            backing.seek(512)
            persisted = backing.read(512)
        if persisted != payload:
            raise AssertionError("MMC sector write was not persisted to the backing image")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
