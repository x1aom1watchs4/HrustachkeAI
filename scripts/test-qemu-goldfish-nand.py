#!/usr/bin/env python3
"""Exercise Goldfish NAND discovery and data commands through QEMU qtest."""
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

PAGE = 512
OOB = 0
ERASE_RAW = PAGE * 64
IMAGE_SIZE = ERASE_RAW * 2
BUS = 0xFF001000
NAND = 0xFF013000


def main() -> int:
    if len(sys.argv) != 2:
        raise SystemExit("usage: test-qemu-goldfish-nand.py PATH_TO_QEMU_SYSTEM_ARM")
    qemu = str(Path(sys.argv[1]).resolve())

    with tempfile.TemporaryDirectory(prefix="wearcore-nand-") as temp_dir:
        image = Path(temp_dir) / "system.nand"
        userdata_image = Path(temp_dir) / "userdata.nand"
        cache_image = Path(temp_dir) / "cache.nand"
        socket_path = str(Path(temp_dir) / "qtest.sock")
        qemu_log = Path(temp_dir) / "qemu.log"
        image.write_bytes(bytes((i % 251 for i in range(IMAGE_SIZE))))
        userdata_image.write_bytes(bytes([0x5a]) * IMAGE_SIZE)
        cache_image.write_bytes(bytes([0xff]) * IMAGE_SIZE)

        process = subprocess.Popen(
            [
                qemu, "-machine", "goldfish-wear", "-accel", "qtest",
                "-m", "64M", "-display", "none", "-serial", "null",
                "-monitor", "none", "-S",
                "-drive", f"if=none,id=wear-system,file={image},format=raw",
                "-drive", f"if=none,id=wear-data,file={userdata_image},format=raw,readonly=on",
                "-drive", f"if=none,id=wear-cache,file={cache_image},format=raw",
                "-qtest", f"unix:{socket_path},server=on,wait=off",
                "-d", "guest_errors", "-D", str(qemu_log),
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
                    assert read(BUS + 0x0c) == 0, "classic ARM board NAND device ID must be 0"
                    assert read(BUS + 0x18) == 0, "NAND must not advertise an IRQ on classic ARM board"
                    assert read(BUS + 0x1c) == 0, "NAND IRQ count must be zero on classic ARM board"
                    found = True
                    break
            if not found:
                raise AssertionError("Goldfish NAND was not enumerated at 0xff013000")

            assert read(NAND + 0x00) == 1, "NAND protocol version mismatch"
            assert read(NAND + 0x04) == 3, "expected system, userdata and cache NAND banks"
            assert read(NAND + 0x18) == PAGE
            assert read(NAND + 0x1c) == OOB
            assert read(NAND + 0x20) == 0, "EXT4 pseudo-NAND must report zero MTD erase size"
            assert read(NAND + 0x28) == IMAGE_SIZE
            assert read(NAND + 0x10) == 0, "writable system bank incorrectly reports READ_ONLY"

            # GET_DEV_NAME copies the bank name into guest physical memory.
            write(NAND + 0x48, 0x1000)
            write(NAND + 0x44, 0)
            assert read(NAND + 0x40) == len("system")
            name = bytes(read(0x1000 + i, 1) for i in range(len("system")))
            assert name == b"system", f"bank name mismatch: {name!r}"

            # The second bank must retain its stable ID and read-only flag.
            write(NAND + 0x08, 1)
            assert read(NAND + 0x10) == 1, "userdata bank did not report READ_ONLY"
            assert read(NAND + 0x14) == len("userdata")
            write(NAND + 0x48, 0x1100)
            write(NAND + 0x44, 0)
            assert read(NAND + 0x40) == len("userdata")
            userdata_name = bytes(read(0x1100 + i, 1) for i in range(len("userdata")))
            assert userdata_name == b"userdata"
            write(NAND + 0x50, 0)
            write(NAND + 0x4c, 4)
            write(NAND + 0x48, 0x1200)
            write(NAND + 0x44, 2)
            assert read(NAND + 0x40) == 0xffffffff, "read-only NAND accepted a write"
            # The third bank must be named cache and writable, matching
            # the supplied ramdisk's mtdblock2 -> /cache entry.
            write(NAND + 0x08, 2)
            assert read(NAND + 0x10) == 0, "cache bank should be writable"
            assert read(NAND + 0x14) == len("cache")
            write(NAND + 0x48, 0x1180)
            write(NAND + 0x44, 0)
            assert read(NAND + 0x40) == len("cache")
            cache_name = bytes(read(0x1180 + i, 1) for i in range(len("cache")))
            assert cache_name == b"cache"
            write(NAND + 0x08, 0)

            # Invalid oversized transfers must fail before touching the backend.
            write(NAND + 0x50, 0)
            write(NAND + 0x4c, IMAGE_SIZE + 1)
            write(NAND + 0x48, 0x1300)
            write(NAND + 0x44, 1)
            assert read(NAND + 0x40) == 0xffffffff, "out-of-range NAND read was accepted"
            write(NAND + 0x4c, 0)

            # EXT4-backed API 20 banks use 512-byte pages with no OOB.
            # Reads crossing a page boundary must therefore be contiguous.
            write(NAND + 0x50, PAGE - 8)
            write(NAND + 0x4c, 24)
            write(NAND + 0x48, 0x2000)
            write(NAND + 0x44, 1)
            assert read(NAND + 0x40) == 24
            observed = bytes(read(0x2000 + i, 1) for i in range(24))
            expected = bytes((i % 251 for i in range(PAGE - 8, PAGE - 8 + 24)))
            assert observed == expected, f"flat EXT4 NAND read mismatch: {observed!r}"

            # This emulation mode has no OOB or bad-block markers. The legacy
            # commands are accepted as no-op success, as in historical QEMU.
            for block_offset in (0, ERASE_RAW):
                write(NAND + 0x50, block_offset)
                write(NAND + 0x4c, 0)
                write(NAND + 0x44, 5)
                assert read(NAND + 0x40) == 0, "BLOCK_BAD_SET should be a no-op without OOB"
                write(NAND + 0x44, 4)
                assert read(NAND + 0x40) == 0, "BLOCK_BAD_GET should be a no-op without OOB"

            # Erase both flat data blocks using the EXT4-mode erase geometry.
            write(NAND + 0x50, 0)
            write(NAND + 0x4c, IMAGE_SIZE)
            write(NAND + 0x44, 3)
            assert read(NAND + 0x40) == IMAGE_SIZE

            write(NAND + 0x50, 0)
            write(NAND + 0x4c, 16)
            write(NAND + 0x48, 0x2200)
            write(NAND + 0x44, 1)
            assert read(NAND + 0x40) == 16
            erased = bytes(read(0x2200 + i, 1) for i in range(16))
            assert erased == b"\xff" * 16, f"NAND erase did not fill main data with 0xff: {erased!r}"

            # A flat ext4 data write crossing a page boundary remains contiguous.
            cross_page = b"PAGEBOUNDARYTEST"
            for index in range(0, len(cross_page), 4):
                write(0x3000 + index,
                      int.from_bytes(cross_page[index:index + 4], "little"))
            write(NAND + 0x50, PAGE - 8)
            write(NAND + 0x4c, len(cross_page))
            write(NAND + 0x48, 0x3000)
            write(NAND + 0x44, 2)
            assert read(NAND + 0x40) == len(cross_page)

            # A normal flat-data write is also persisted to the backing file.
            payload = b"WEAR"
            write(0x3200, int.from_bytes(payload, "little"))
            write(NAND + 0x50, 2 * PAGE)
            write(NAND + 0x4c, len(payload))
            write(NAND + 0x48, 0x3200)
            write(NAND + 0x44, 2)
            assert read(NAND + 0x40) == len(payload)

            print("PASS: Goldfish NAND discovery, API 20 EXT4 512/0 geometry, flat page-crossing reads/writes, no-OOB bad-block commands, read-only bank, and erase.")
        finally:
            client.close()
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
            if qemu_log.exists():
                diagnostics = qemu_log.read_text(errors="replace")
                if diagnostics:
                    print("QEMU diagnostic log:\\n" + diagnostics, file=sys.stderr)
            if process.stderr:
                stderr = process.stderr.read()
                if stderr:
                    print("QEMU stderr:\\n" + stderr, file=sys.stderr)

        with image.open("rb") as backing:
            backing.seek(PAGE - 8)
            first_page_tail = backing.read(8)
            backing.seek(PAGE)
            second_page_head = backing.read(8)
            backing.seek(2 * PAGE)
            normal_page_write = backing.read(4)
        if first_page_tail != b"PAGEBOUN":
            raise AssertionError(f"first page tail mismatch: {first_page_tail!r}")
        if second_page_head != b"DARYTEST":
            raise AssertionError(f"second page head mismatch: {second_page_head!r}")
        if normal_page_write != b"WEAR":
            raise AssertionError(f"NAND write did not persist to backing file: {normal_page_write!r}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
