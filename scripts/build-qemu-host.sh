#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORK="$ROOT/build/qemu-host"
SRC="$WORK/src"
OUT="$WORK/build"
QEMU_TAG="${QEMU_TAG:-v9.2.0}"
QEMU="$OUT/qemu-system-arm"

if ! command -v git >/dev/null 2>&1 || ! command -v ninja >/dev/null 2>&1; then
  echo "Missing build tools. Install git, ninja-build, make, gcc, pkg-config, Python 3, libglib2.0-dev and libpixman-1-dev." >&2
  exit 2
fi

mkdir -p "$WORK"
if [[ ! -d "$SRC/.git" ]]; then
  git clone --depth 1 --branch "$QEMU_TAG" https://github.com/qemu/qemu.git "$SRC"
else
  git -C "$SRC" fetch --depth 1 origin "refs/tags/$QEMU_TAG:refs/tags/$QEMU_TAG"
  git -C "$SRC" checkout --detach "$QEMU_TAG"
fi

mkdir -p "$OUT"
cd "$OUT"
"$SRC/configure" \
  --target-list=arm-softmmu \
  -Dtcg_interpreter=true \
  --disable-werror \
  --extra-cflags=-Wno-error=discarded-qualifiers \
  --disable-docs \
  --disable-gtk \
  --disable-sdl \
  --disable-vnc \
  --disable-curses \
  --disable-spice

ninja qemu-system-arm
"$QEMU" --version
"$QEMU" -machine help >/dev/null

DEVICE_LIST="$("$QEMU" -device help)"
for device in goldfish_pic goldfish_tty goldfish_rtc; do
  if ! grep -Fq "$device" <<<"$DEVICE_LIST"; then
    echo "Missing expected upstream Goldfish device: $device" >&2
    exit 1
  fi
done

echo "PASS: upstream QEMU ARM emulator builds and registers Goldfish PIC, TTY and RTC devices."
echo "NOTE: no Goldfish ARM board, framebuffer device or Android Wear guest boot is proven by this smoke test."
