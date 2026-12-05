#!/usr/bin/env bash
# Bootstrap an AOSP Android Emulator (QEMU2/Ranchu) host build.
# This intentionally builds on a desktop host first; it does not target iOS.
set -euo pipefail

usage() {
  cat <<'USAGE'
Usage:
  scripts/bootstrap-aosp-ranchu-host.sh [AOSP_CHECKOUT_DIR] [SYNC_JOBS]

Example:
  scripts/bootstrap-aosp-ranchu-host.sh "$HOME/aosp-emu-main-dev" 8

The checkout is large and requires substantial free disk space, network access,
and the host build prerequisites documented by AOSP. The script does not
download or redistribute any Wear OS system-image files.
USAGE
}

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  usage
  exit 0
fi

AOSP_DIR="${1:-$HOME/aosp-emu-main-dev}"
SYNC_JOBS="${2:-$(getconf _NPROCESSORS_ONLN 2>/dev/null || echo 4)}"
MANIFEST_URL="https://android.googlesource.com/platform/manifest"
MANIFEST_BRANCH="emu-main-dev"

if ! command -v repo >/dev/null 2>&1; then
  echo "ERROR: Google's repo launcher is required and must be on PATH." >&2
  echo "See the AOSP source setup documentation: https://source.android.com/docs/setup/download" >&2
  exit 2
fi
if ! command -v git >/dev/null 2>&1; then
  echo "ERROR: git is required." >&2
  exit 2
fi
if ! command -v python3 >/dev/null 2>&1; then
  echo "ERROR: python3 is required." >&2
  exit 2
fi
if [[ ! "$SYNC_JOBS" =~ ^[1-9][0-9]*$ ]]; then
  echo "ERROR: SYNC_JOBS must be a positive integer." >&2
  exit 2
fi

mkdir -p "$AOSP_DIR"
AOSP_DIR="$(cd "$AOSP_DIR" && pwd)"

if [[ ! -d "$AOSP_DIR/.repo" ]]; then
  if [[ -n "$(find "$AOSP_DIR" -mindepth 1 -maxdepth 1 -print -quit)" ]]; then
    echo "ERROR: $AOSP_DIR is not empty and is not an initialized repo checkout." >&2
    exit 2
  fi
  (cd "$AOSP_DIR" && repo init -u "$MANIFEST_URL" -b "$MANIFEST_BRANCH")
fi

repo sync -c -j"$SYNC_JOBS" --force-sync

QEMU_DIR="$AOSP_DIR/external/qemu"
if [[ ! -x "$QEMU_DIR/android/rebuild.sh" ]]; then
  echo "ERROR: AOSP sync did not provide external/qemu/android/rebuild.sh." >&2
  exit 3
fi

(
  cd "$QEMU_DIR"
  ./android/rebuild.sh
)

DIST="$QEMU_DIR/objs/distribution/emulator"
if [[ ! -d "$DIST" ]]; then
  echo "ERROR: expected emulator distribution was not created: $DIST" >&2
  exit 4
fi

mapfile -t ENGINES < <(find "$DIST" -type f -name qemu-system-aarch64 -perm -u+x)
if [[ "${#ENGINES[@]}" -eq 0 ]]; then
  echo "ERROR: build finished but no executable qemu-system-aarch64 was found." >&2
  exit 5
fi

FOUND_RANCHU=0
for ENGINE in "${ENGINES[@]}"; do
  echo "Checking engine: $ENGINE"
  if "$ENGINE" -machine help 2>&1 | grep -qi ranchu; then
    FOUND_RANCHU=1
    printf '%s\n' "$ENGINE" > "$AOSP_DIR/ranchu-qemu-system-aarch64.path"
    break
  fi
done

if [[ "$FOUND_RANCHU" -ne 1 ]]; then
  echo "ERROR: ARM64 engine exists, but its machine list did not advertise Ranchu." >&2
  echo "No guest boot was attempted. Inspect the engine output and AOSP build revision." >&2
  exit 6
fi

echo
echo "Ranchu ARM64 host engine verified:"
cat "$AOSP_DIR/ranchu-qemu-system-aarch64.path"
echo
echo "Next: configure an AVD matching the Wear OS 3 API 30 package and test it on this desktop."
echo "This result does NOT prove that the Wear OS guest boots or that the engine can run on iOS."
