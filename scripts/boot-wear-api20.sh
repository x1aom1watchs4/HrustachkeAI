#!/usr/bin/env bash
set -euo pipefail

usage() {
  echo "Usage: boot-wear-api20.sh GUEST_DIR [--qemu PATH] [--cache-image PATH] [--sdcard PATH] [--log-dir PATH] [--append STRING] [--dry-run]"
}
die() { echo "boot-wear-api20: error: $*" >&2; exit 2; }

if [ "$#" -lt 1 ]; then usage >&2; exit 2; fi
guest_dir=$1
shift
qemu=${QEMU_SYSTEM_ARM:-qemu-system-arm}
cache_image=""
sdcard=""
log_dir="wear-api20-boot"
kernel_append="console=ttyS0,115200 androidboot.hardware=goldfish qemu=1"
dry_run=0

while [ "$#" -gt 0 ]; do
  case "$1" in
    --qemu) [ "$#" -ge 2 ] || die "--qemu needs a path"; qemu=$2; shift 2 ;;
    --cache-image) [ "$#" -ge 2 ] || die "--cache-image needs a path"; cache_image=$2; shift 2 ;;
    --sdcard) [ "$#" -ge 2 ] || die "--sdcard needs a path"; sdcard=$2; shift 2 ;;
    --log-dir) [ "$#" -ge 2 ] || die "--log-dir needs a path"; log_dir=$2; shift 2 ;;
    --append) [ "$#" -ge 2 ] || die "--append needs a command line"; kernel_append=$2; shift 2 ;;
    --dry-run) dry_run=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) die "unknown option: $1" ;;
  esac
done

[ -d "$guest_dir" ] || die "guest directory not found: $guest_dir"
guest_dir=$(cd "$guest_dir" && pwd)
if [ ! -f "$guest_dir/kernel-qemu" ] && [ -d "$guest_dir/armeabi-v7a" ]; then
  guest_dir="$guest_dir/armeabi-v7a"
fi
for asset in kernel-qemu ramdisk.img system.img userdata.img; do
  [ -s "$guest_dir/$asset" ] || die "required guest asset missing or empty: $guest_dir/$asset"
done

# Validate the actual package formats before touching QEMU. The ARM zImage
# magic is stored at offset 0x24; ramdisk.img is gzip-compressed newc cpio.
python3 - "$guest_dir/kernel-qemu" "$guest_dir/ramdisk.img" <<'PY'
from pathlib import Path
import sys
kernel, ramdisk = map(Path, sys.argv[1:])
with kernel.open("rb") as stream:
    stream.seek(0x24)
    if stream.read(4) != b"\x18\x28\x6f\x01":
        raise SystemExit(f"{kernel}: expected an ARM zImage signature at offset 0x24")
with ramdisk.open("rb") as stream:
    if stream.read(2) != b"\x1f\x8b":
        raise SystemExit(f"{ramdisk}: expected a gzip-compressed ramdisk")
PY

# API 20 ext4-backed pseudo-NAND is flat (512-byte pages, no OOB).
python3 - "$guest_dir/system.img" "$guest_dir/userdata.img" <<'PY'
from pathlib import Path
import sys
for name in sys.argv[1:]:
    path = Path(name)
    if path.stat().st_size % 32768:
        raise SystemExit(f"{path}: size must align to the current 32 KiB internal erase granularity")
    with path.open("rb") as stream:
        stream.seek(1080)
        if stream.read(2) != b"\x53\xef":
            raise SystemExit(f"{path}: expected a raw ext4 image (superblock magic 0x53ef)")
PY

if [[ "$qemu" == */* ]]; then
  [ -x "$qemu" ] || die "QEMU executable not found or not executable: $qemu"
  qemu=$(cd "$(dirname "$qemu")" && pwd)/$(basename "$qemu")
else
  command -v "$qemu" >/dev/null 2>&1 || die "QEMU executable not found in PATH: $qemu"
  qemu=$(command -v "$qemu")
fi

mkdir -p "$log_dir"
log_dir=$(cd "$log_dir" && pwd)
if [ -z "$cache_image" ]; then cache_image="$log_dir/cache.img"; fi
case "$cache_image" in /*) ;; *) cache_image="$(pwd)/$cache_image" ;; esac
case "$sdcard" in ""|/*) ;; *) sdcard="$(pwd)/$sdcard" ;; esac

if [ ! -e "$cache_image" ] && [ "$dry_run" -eq 0 ]; then
  command -v truncate >/dev/null 2>&1 || die "truncate is required to create cache.img"
  command -v mkfs.ext4 >/dev/null 2>&1 || die "mkfs.ext4 is required to create cache.img"
  mkdir -p "$(dirname "$cache_image")"
  truncate -s 64M "$cache_image"
  mkfs.ext4 -F -L cache "$cache_image" >/dev/null
fi
if [ -e "$cache_image" ]; then
  [ -s "$cache_image" ] || die "cache image is empty"
  python3 - "$cache_image" <<'PY'
from pathlib import Path
import sys
path = Path(sys.argv[1])
if path.stat().st_size % 32768:
    raise SystemExit("cache image size must align to the current 32 KiB internal erase granularity")
with path.open("rb") as stream:
    stream.seek(1080)
    if stream.read(2) != b"\x53\xef":
        raise SystemExit("cache image must be raw ext4")
PY
elif [ "$dry_run" -eq 1 ]; then
  echo "NOTE: a 64 MiB ext4 cache image will be created before QEMU starts." >&2
fi
if [ -n "$sdcard" ]; then
  [ -s "$sdcard" ] || die "SD-card image is missing or empty"
  python3 - "$sdcard" <<'PY'
from pathlib import Path
import sys
path = Path(sys.argv[1])
size = path.stat().st_size
if size < 9 * 1024 * 1024 or size % 512:
    raise SystemExit("SD-card image must be at least 9 MiB and aligned to 512-byte sectors")
PY
fi

if [ "$dry_run" -eq 1 ]; then
  printf 'BOOT COMMAND:'
  printf ' %q' "$qemu" -machine goldfish-wear -m 512M \
    -kernel "$guest_dir/kernel-qemu" -initrd "$guest_dir/ramdisk.img" \
    -append "$kernel_append" \
    -drive "if=none,id=wear-system,file=$guest_dir/system.img,format=raw,readonly=on" \
    -drive "if=none,id=wear-data,file=$guest_dir/userdata.img,format=raw" \
    -drive "if=none,id=wear-cache,file=$cache_image,format=raw" \
    -display none -serial stdio -monitor none -no-reboot \
    -d guest_errors,unimp -D "$log_dir/qemu-debug.log"
  if [ -n "$sdcard" ]; then
    printf ' %q' -drive "if=none,id=wear-sdcard,file=$sdcard,format=raw"
  fi
  printf '\n'
  echo "NOTE: kernel command line is provisional; exact API 20 boot arguments remain to be confirmed."
  exit 0
fi

echo "Starting an unverified Android Wear API 20 boot attempt."
echo "Guest UART: $log_dir/guest-serial.log"
echo "QEMU diagnostics: $log_dir/qemu-debug.log"
set -o pipefail
if [ -n "$sdcard" ]; then
  "$qemu" -machine goldfish-wear -m 512M \
    -kernel "$guest_dir/kernel-qemu" -initrd "$guest_dir/ramdisk.img" \
    -append "$kernel_append" \
    -drive "if=none,id=wear-system,file=$guest_dir/system.img,format=raw,readonly=on" \
    -drive "if=none,id=wear-data,file=$guest_dir/userdata.img,format=raw" \
    -drive "if=none,id=wear-cache,file=$cache_image,format=raw" \
    -drive "if=none,id=wear-sdcard,file=$sdcard,format=raw" \
    -display none -serial stdio -monitor none -no-reboot \
    -d guest_errors,unimp -D "$log_dir/qemu-debug.log" 2>&1 | tee "$log_dir/guest-serial.log"
else
  "$qemu" -machine goldfish-wear -m 512M \
    -kernel "$guest_dir/kernel-qemu" -initrd "$guest_dir/ramdisk.img" \
    -append "$kernel_append" \
    -drive "if=none,id=wear-system,file=$guest_dir/system.img,format=raw,readonly=on" \
    -drive "if=none,id=wear-data,file=$guest_dir/userdata.img,format=raw" \
    -drive "if=none,id=wear-cache,file=$cache_image,format=raw" \
    -display none -serial stdio -monitor none -no-reboot \
    -d guest_errors,unimp -D "$log_dir/qemu-debug.log" 2>&1 | tee "$log_dir/guest-serial.log"
fi
