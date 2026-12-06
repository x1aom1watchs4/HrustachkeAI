#!/usr/bin/env bash
# Bootstrap and build the Android Emulator QEMU2/Ranchu host runtime.
# This is a desktop-host bring-up tool, not an iOS build script.
set -Eeuo pipefail

usage() {
  cat <<'USAGE'
Usage:
  scripts/bootstrap-aosp-ranchu-host.sh [AOSP_CHECKOUT_DIR] [SYNC_JOBS]

Example:
  scripts/bootstrap-aosp-ranchu-host.sh "$HOME/aosp-emu-main-dev" 8

The checkout and build are large and require network access, substantial free
disk space, and the host prerequisites documented by AOSP. The script does not
download or redistribute Wear OS system-image files.

The script:
  1. Initializes/synchronizes the emu-main-dev AOSP manifest.
  2. Optionally applies an experimental ARM64-guest-on-x86_64 launcher patch
     when WEARCORE_EXPERIMENTAL_ARM64_X86_64=1 is set.
  3. Builds external/qemu with android/rebuild.sh.
  4. Locates qemu-system-aarch64 and checks its advertised machine list.
  5. Records the source revision and verified engine path.

A successful engine check does not prove that the Wear OS guest boots.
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

require_command() {
  if ! command -v "$1" >/dev/null 2>&1; then
    echo "ERROR: required command not found: $1" >&2
    return 1
  fi
}

require_command repo
require_command git
require_command python3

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
  (
    cd "$AOSP_DIR"
    repo init -u "$MANIFEST_URL" -b "$MANIFEST_BRANCH"
  )
fi

# repo commands must run from the checkout root. Keep this in a subshell
# so the caller's working directory is never changed.
(
  cd "$AOSP_DIR"
  repo sync -c -j"$SYNC_JOBS"
)

QEMU_DIR="$AOSP_DIR/external/qemu"
if [[ "${WEARCORE_EXPERIMENTAL_ARM64_X86_64:-0}" == "1" ]]; then
  SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
  PATCHER="$SCRIPT_DIR/patch-aosp-ranchu-arm64-x86_64.py"
  if [[ ! -f "$PATCHER" ]]; then
    echo "ERROR: experimental AOSP patcher not found: $PATCHER" >&2
    exit 3
  fi
  echo "WARNING: applying EXPERIMENTAL ARM64 guest support to the x86_64 launcher."
  python3 "$PATCHER" "$QEMU_DIR" --apply
fi

REBUILD_SCRIPT="$QEMU_DIR/android/rebuild.sh"
if [[ ! -x "$REBUILD_SCRIPT" ]]; then
  echo "ERROR: AOSP sync did not provide executable $REBUILD_SCRIPT." >&2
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

if [[ ! -x "$DIST/emulator" ]]; then
  echo "WARNING: emulator frontend not found at $DIST/emulator." >&2
  echo "         The QEMU engine will still be checked independently." >&2
fi

FOUND_ENGINE=""
FOUND_MACHINE_LIST=""

# Match the shared-library search path normally configured by the emulator
# launcher before invoking the QEMU engine directly.
RUNTIME_LIB_DIRS=(
  "$DIST/lib64"
  "$DIST/lib64/qt/lib"
  "$DIST/lib64/gles_swiftshader"
  "$DIST/lib64/vulkan"
)
export LD_LIBRARY_PATH="$DIST/lib64"
for LIB_DIR in "${RUNTIME_LIB_DIRS[@]}"; do
  if [[ -d "$LIB_DIR" ]]; then
    LD_LIBRARY_PATH="$LIB_DIR${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
  fi
done

while IFS= read -r -d '' ENGINE; do
  [[ -x "$ENGINE" ]] || continue
  echo "Checking engine: $ENGINE"
  ENGINE_DIR="$(dirname "$ENGINE")"
  MACHINE_LIST="$(LD_LIBRARY_PATH="$ENGINE_DIR:$LD_LIBRARY_PATH" "$ENGINE" -machine help 2>&1 || true)"
  if grep -qi 'ranchu' <<<"$MACHINE_LIST"; then
    FOUND_ENGINE="$ENGINE"
    FOUND_MACHINE_LIST="$MACHINE_LIST"
    break
  fi
done < <(find "$DIST" \( -type f -o -type l \) -name 'qemu-system-aarch64' -print0)

if [[ -z "$FOUND_ENGINE" ]]; then
  echo "ERROR: no executable qemu-system-aarch64 advertising Ranchu was found." >&2
  echo "The build may have omitted Android-specific QEMU prebuilts or Ranchu support." >&2
  echo "No guest boot was attempted." >&2
  exit 5
fi

QEMU_REVISION="$(git -C "$QEMU_DIR" rev-parse HEAD 2>/dev/null || echo unknown)"
ENGINE_PATH="$FOUND_ENGINE"
BUILD_INFO="$AOSP_DIR/ranchu-build-info.txt"
ENGINE_PATH_FILE="$AOSP_DIR/ranchu-qemu-system-aarch64.path"

printf '%s\n' "$ENGINE_PATH" > "$ENGINE_PATH_FILE"
{
  printf 'manifest_branch=%s\n' "$MANIFEST_BRANCH"
  printf 'external_qemu_revision=%s\n' "$QEMU_REVISION"
  printf 'engine_path=%s\n' "$ENGINE_PATH"
  printf 'verified_machine=ranchu\n'
  printf '\n[machine_list]\n%s\n' "$FOUND_MACHINE_LIST"
} > "$BUILD_INFO"

echo
echo "Ranchu ARM64 host engine verified:"
echo "  $ENGINE_PATH"
echo "Build metadata:"
echo "  $BUILD_INFO"
echo
echo "Next: use the built emulator frontend with an AVD configured for this exact"
echo "Wear OS 3 API 30 image, then verify init, zygote, system_server and framebuffer."
echo "This result does NOT prove guest boot or iOS compatibility."
