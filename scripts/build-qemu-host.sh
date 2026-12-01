#!/usr/bin/env bash
set -euo pipefail

# The 256 MiB smoke boot guards against regressing the Wear board RAM ceiling.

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

set +e
timeout 5 "$QEMU" -machine goldfish-wear -m 256M -display none \
  -serial null -monitor none -S -no-reboot >"$OUT/goldfish-machine-smoke.log" 2>&1
smoke_status=$?
set -e
if [[ "$smoke_status" -ne 124 && "$smoke_status" -ne 0 ]]; then
  cat "$OUT/goldfish-machine-smoke.log"
  echo "FAIL: goldfish-wear machine failed to initialize (status $smoke_status)." >&2
  exit 1
fi

python3 "$ROOT/scripts/test-qemu-goldfish-bus.py" "$QEMU"
WEARCORE_TEST_TTY1=1 python3 "$ROOT/scripts/test-qemu-goldfish-bus.py" "$QEMU"
python3 "$ROOT/scripts/test-qemu-goldfish-nand.py" "$QEMU"
WEARCORE_NAND_PAGE_SIZE=2048 \
WEARCORE_NAND_OOB_SIZE=64 \
WEARCORE_NAND_ERASE_SIZE=131072 \
  python3 "$ROOT/scripts/test-qemu-goldfish-nand.py" "$QEMU"
python3 "$ROOT/scripts/test-qemu-goldfish-mmc.py" "$QEMU"
python3 "$ROOT/scripts/test-qemu-goldfish-pipe.py" "$QEMU"

echo "PASS: upstream QEMU ARM builds, starts the Goldfish machine with 256 MiB RAM, passes NAND qtests with default and alternate geometry, MMC sector I/O, and pipe qtests."
echo "LIMITATION: MMC and the basic Goldfish pipe controller have host qtest coverage; qemud/sensor/graphics host services, exact API20 kernel integration, guest compatibility and Wear OS boot remain unverified."
