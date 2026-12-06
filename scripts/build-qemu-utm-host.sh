#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORK="$ROOT/build/qemu-utm-host"
SRC="$WORK/src"
OUT="$WORK/build"
QEMU_VERSION="v10.0.12-utm"
ARCHIVE="$WORK/qemu-10.0.12-utm.tar.xz"
URL="https://github.com/utmapp/qemu/releases/download/$QEMU_VERSION/qemu-10.0.12-utm.tar.xz"
QEMU_ARM="$OUT/qemu-system-arm"
QEMU_AARCH64="$OUT/qemu-system-aarch64"

for tool in curl tar ninja pkg-config python3 timeout; do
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
python3 "$ROOT/scripts/audit-qemu-ranchu-port.py" "$SRC"
python3 -m py_compile "$ROOT/scripts/test-qemu-aarch64-ranchu.py"

mkdir -p "$OUT"
cd "$OUT"
"$SRC/configure" \
  --target-list=arm-softmmu,aarch64-softmmu \
  --disable-werror \
  --disable-docs \
  --disable-gtk \
  --disable-sdl \
  --disable-vnc \
  --disable-curses \
  --disable-spice

ninja qemu-system-arm qemu-system-aarch64

"$QEMU_ARM" --version
MACHINES="$("$QEMU_ARM" -machine help)"
grep -q "goldfish-wear" <<<"$MACHINES"

set +e
timeout 5 "$QEMU_ARM" -machine goldfish-wear -m 256M -display none \
  -serial null -monitor none -S -no-reboot >"$OUT/goldfish-machine-smoke.log" 2>&1
smoke_status=$?
set -e
if [[ "$smoke_status" -ne 124 && "$smoke_status" -ne 0 ]]; then
  cat "$OUT/goldfish-machine-smoke.log"
  echo "FAIL: UTM QEMU 10.0.12 goldfish-wear machine failed to initialize (status $smoke_status)." >&2
  exit 1
fi

"$QEMU_AARCH64" --version
AARCH64_MACHINES="$("$QEMU_AARCH64" -machine help)"
grep -qE '(^|[[:space:]])virt([[:space:]]|$)' <<<"$AARCH64_MACHINES"

set +e
timeout 5 "$QEMU_AARCH64" -machine virt,gic-version=2 -cpu cortex-a53 -m 512M \
  -display none -serial null -monitor none -S -no-reboot \
  >"$OUT/aarch64-virt-machine-smoke.log" 2>&1
aarch64_smoke_status=$?
set -e
if [[ "$aarch64_smoke_status" -ne 124 && "$aarch64_smoke_status" -ne 0 ]]; then
  cat "$OUT/aarch64-virt-machine-smoke.log"
  echo "FAIL: QEMU 10.0.12 AArch64 virt baseline failed to initialize (status $aarch64_smoke_status)." >&2
  exit 1
fi

python3 "$ROOT/scripts/test-qemu-aarch64-virtio-blk.py" "$QEMU_AARCH64"
python3 "$ROOT/scripts/test-qemu-aarch64-goldfish-battery.py" "$QEMU_AARCH64"
python3 "$ROOT/scripts/test-qemu-aarch64-goldfish-pipe.py" "$QEMU_AARCH64"
python3 "$ROOT/scripts/test-qemu-aarch64-ranchu.py" "$QEMU_AARCH64"
python3 "$ROOT/scripts/test-qemu-goldfish-pipe-v2.py" "$QEMU_ARM"

python3 "$ROOT/scripts/test-qemu-goldfish-bus.py" "$QEMU_ARM"
python3 "$ROOT/scripts/test-qemu-goldfish-battery.py" "$QEMU_ARM"
python3 "$ROOT/scripts/test-qemu-goldfish-nand.py" "$QEMU_ARM"
python3 "$ROOT/scripts/test-qemu-goldfish-mmc.py" "$QEMU_ARM"
python3 "$ROOT/scripts/test-qemu-goldfish-pipe.py" "$QEMU_ARM"
python3 "$ROOT/scripts/test-qemu-qmp-unix.py" "$QEMU_ARM"

echo "PASS: UTM QEMU 10.0.12 ARM Goldfish qtests and AArch64 Ranchu board initialization smoke test."
echo "LIMITATION: Ranchu board initialization is verified, but audio/sync devices, full Android host services, Wear OS guest boot, iOS dylib link and IPA packaging are not yet verified."
