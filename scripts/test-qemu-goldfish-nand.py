#!/usr/bin/env python3
"""Exercise Goldfish NAND discovery and data commands through QEMU qtest."""
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

PAGE = 2048
OOB = 64
ERASE_RAW = (PAGE + OOB) * 64
IMAGE_SIZE = ERASE_RAW * 2
BUS = 0xFF001000
NAND = 0xFF013000


def main() -> int:
    if len(sys.argv) != 2:
        raise SystemExit("usage: test-qemu-goldfish-nand.py PATH_TO_QEMU_SYSTEM_ARM")
    qemu = str(Path(sys.argv[1]).resolve())

    with tempfile.TemporaryDirectory(prefix="wearcore-nand-") as temp_dir:
        image = Path(temp_dir) / "system.nand"
        socket_path = str(Path(temp_dir) / "qtest.sock")
        image.write_bytes(bytes((i % 251 for i in range(IMAGE_SIZE))))

        process = subprocess.Popen(
            [
                qemu, "-machine", "goldfish-wear", "-accel", "qtest",
                "-m", "64M", "-display", "none", "-serial", "null",
                "-monitor", "none", "-S",
                "-drive", f"if=none,id=wear-system,file={image},format=raw",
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
                fields = response.split()
                if len(fields) != 2:
                    raise RuntimeError(f"unexpected qtest read response: {response!r}")
                raw = int(fields[1], 0).to_bytes(size, byteorder="big")
                return int.from_bytes(raw, byteorder="little")

            def write(address: int, value: int, size: int = 4) -> None:
                raw = value.to_bytes(size, byteorder="little")
                command(f"write 0x{address:x} {size} 0x{raw.hex()}")

            # The NAND device is registered after the fixed RTC slot.
            write(BUS, 0)
            found = False
            for _ in range(16):
                op = read(BUS)
                if op == 0:
                    break
                if op != 8:
                    raise AssertionError(f"unexpected Goldfish bus operation {op}")
                if read(BUS + 0x10) == NAND:
                    found = True
                    break
            if not found:
                raise AssertionError("Goldfish NAND was not enumerated at 0xff013000")

            assert read(NAND + 0x00) == 1, "NAND protocol version mismatch"
            assert read(NAND + 0x04) == 1, "expected one configured NAND bank"
            assert read(NAND + 0x18) == PAGE
            assert read(NAND + 0x1c) == OOB
            assert read(NAND + 0x20) == ERASE_RAW
            assert read(NAND + 0x28) == IMAGE_SIZE

            # GET_DEV_NAME copies the bank name into guest physical memory.
            write(NAND + 0x48, 0x1000)
            write(NAND + 0x44, 0)
            assert read(NAND + 0x40) == len("system")
            name = bytes(read(0x1000 + i, 1) for i in range(len("system")))
            assert name == b"system", f"bank name mismatch: {name!r}"

            # Main-area reads spanning a page must skip the intervening OOB.
            write(NAND + 0x50, PAGE - 8)
            write(NAND + 0x4c, 24)
            write(NAND + 0x48, 0x2000)
            write(NAND + 0x44, 1)
            assert read(NAND + 0x40) == 24
            observed = bytes(read(0x2000 + i, 1) for i in range(24))
            expected = bytes((i % 251 for i in range(PAGE - 8, PAGE))) + bytes(
                (i % 251 for i in range(PAGE + OOB, PAGE + OOB + 16))
            )
            assert observed == expected, f"page-crossing NAND read included OOB: {observed!r}"

            # OOB reads address the spare area directly and do not page-skip.
            write(NAND + 0x50, PAGE)
            write(NAND + 0x4c, 8)
            write(NAND + 0x48, 0x2100)
            write(NAND + 0x44, 1)
            assert read(NAND + 0x40) == 8
            oob = bytes(read(0x2100 + i, 1) for i in range(8))
            assert oob == bytes((i % 251 for i in range(PAGE, PAGE + 8)))

            # Mark both erase blocks bad, then verify multi-block erase retains
            # each block's first-page OOB marker.
            for block_offset in (0, ERASE_RAW):
                write(NAND + 0x50, block_offset)
                write(NAND + 0x4c, 0)
                write(NAND + 0x44, 5)
                assert read(NAND + 0x40) == 1
                write(NAND + 0x44, 4)
                assert read(NAND + 0x40) == 1

            # Erase both blocks using NAND 0xff semantics.
            write(NAND + 0x50, 0)
            write(NAND + 0x4c, IMAGE_SIZE)
            write(NAND + 0x44, 3)
            assert read(NAND + 0x40) == IMAGE_SIZE
            for block_offset in (0, ERASE_RAW):
                write(NAND + 0x50, block_offset)
                write(NAND + 0x4c, 0)
                write(NAND + 0x44, 4)
                assert read(NAND + 0x40) == 1, "erase cleared a bad-block marker"

            write(NAND + 0x50, 0)
            write(NAND + 0x4c, 16)
            write(NAND + 0x48, 0x2200)
            write(NAND + 0x44, 1)
            assert read(NAND + 0x40) == 16
            erased = bytes(read(0x2200 + i, 1) for i in range(16))
            assert erased == b"\\xff" * 16, f"NAND erase did not fill main data with 0xff: {erased!r}"

            # Write four bytes to a later page, then confirm the backend after exit.
            payload = b"WEAR"
            write(0x3000, int.from_bytes(payload, "little"))
            write(NAND + 0x50, PAGE + OOB)
            write(NAND + 0x4c, len(payload))
            write(NAND + 0x48, 0x3000)
            write(NAND + 0x44, 2)
            assert read(NAND + 0x40) == len(payload)

            print("PASS: Goldfish NAND discovery, geometry, name, read, bad-block, erase and write commands.")
        finally:
            client.close()
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)

        with image.open("rb") as backing:
            backing.seek(PAGE + OOB)
            actual = backing.read(4)
        if actual != b"WEAR":
            raise AssertionError(f"NAND write did not persist to backing file: {actual!r}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
