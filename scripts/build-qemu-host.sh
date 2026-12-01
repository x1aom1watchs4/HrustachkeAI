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

python3 "$ROOT/scripts/integrate-qemu-goldfish.py" "$SRC" "$ROOT"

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
MACHINES="$("$QEMU" -machine help)"
grep -q "versatilepb" <<<"$MACHINES"
grep -q "goldfish-wear" <<<"$MACHINES"
"$QEMU" -cpu help >/dev/null

echo "PASS: upstream QEMU ARM builds with the WearCore legacy Goldfish PIC/timer and goldfish-wear machine registered."
echo "LIMITATION: the board is an initial CPU/RAM/PIC/TTY/timer bring-up; dynamic platform bus, framebuffer, input and a matching guest image are not integrated yet."
