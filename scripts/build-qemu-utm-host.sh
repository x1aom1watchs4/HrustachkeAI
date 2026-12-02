#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORK="$ROOT/build/qemu-utm-host"
SRC="$WORK/src"
OUT="$WORK/build"
QEMU_VERSION="v10.0.12-utm"
ARCHIVE="$WORK/qemu-10.0.12-utm.tar.xz"
URL="https://github.com/utmapp/qemu/releases/download/$QEMU_VERSION/qemu-10.0.12-utm.tar.xz"
QEMU="$OUT/qemu-system-arm"

for tool in curl tar ninja pkg-config python3; do
  command -v "$tool" >/dev/null 2>&1 || {
    echo "Missing required build tool: $tool" >&2
    exit 2
  }
done

mkdir -p "$WORK"
if [[ ! -s "$ARCHIVE" ]]; then
  curl -fL --retry 3 "$URL" -o "$ARCHIVE"
fi

if [[ ! -f "$SRC/configure" ]]; then
  rm -rf "$SRC"
  mkdir -p "$SRC"
  tar -xf "$ARCHIVE" --strip-components=1 -C "$SRC"
fi

python3 "$ROOT/scripts/integrate-qemu-goldfish.py" "$SRC" "$ROOT"

mkdir -p "$OUT"
cd "$OUT"
"$SRC/configure" \
  --target-list=arm-softmmu \
  --disable-werror \
  --disable-docs \
  --disable-gtk \
  --disable-sdl \
  --disable-vnc \
  --disable-curses \
  --disable-spice

ninja qemu-system-arm

"$QEMU" --version
MACHINES="$("$QEMU" -machine help)"
grep -q "goldfish-wear" <<<"$MACHINES"

set +e
timeout 5 "$QEMU" -machine goldfish-wear -m 256M -display none \
  -serial null -monitor none -S -no-reboot >"$OUT/goldfish-machine-smoke.log" 2>&1
smoke_status=$?
set -e
if [[ "$smoke_status" -ne 124 && "$smoke_status" -ne 0 ]]; then
  cat "$OUT/goldfish-machine-smoke.log"
  echo "FAIL: UTM QEMU 10.0.12 goldfish-wear machine failed to initialize (status $smoke_status)." >&2
  exit 1
fi

python3 "$ROOT/scripts/test-qemu-goldfish-bus.py" "$QEMU"
python3 "$ROOT/scripts/test-qemu-goldfish-nand.py" "$QEMU"
python3 "$ROOT/scripts/test-qemu-goldfish-mmc.py" "$QEMU"
python3 "$ROOT/scripts/test-qemu-goldfish-pipe.py" "$QEMU"
python3 "$ROOT/scripts/test-qemu-qmp-unix.py" "$QEMU"

echo "PASS: Goldfish ARM machine and qtests compile and run against UTM QEMU 10.0.12."
echo "LIMITATION: this is a Linux host compatibility build, not an iOS dylib build, IPA link, or Android guest boot."
