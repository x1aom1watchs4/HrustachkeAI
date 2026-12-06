#!/usr/bin/env bash
set -euo pipefail

UTM_COMMIT="3d4b8d8cb1ce93a8b1a9610695c12487685f0c15"
UTM_URL="https://github.com/utmapp/UTM.git"

usage() {
  cat <<'EOF'
Usage:
  bash scripts/build-qemu-ios-utm.sh [UTM_CHECKOUT_DIR]

Build the UTM-patched QEMU shared-library sysroot for iOS arm64 using the
threaded TCG interpreter (ios-tci). Requires macOS, Xcode command line tools,
Homebrew, and the dependencies documented by UTM.

The pinned UTM checkout is stored in UTM_CHECKOUT_DIR (default: ../UTM).
No files are copied into the app and no IPA is produced by this script.
EOF
}

die() { echo "build-qemu-ios-utm: error: $*" >&2; exit 2; }

case "${1:-}" in
  -h|--help) usage; exit 0 ;;
  "") ;;
  *) ;;
esac
[ "$#" -le 1 ] || die "accepts at most one UTM checkout directory"

[ "$(uname -s)" = "Darwin" ] || die "this build requires macOS and the iOS SDK"
command -v git >/dev/null 2>&1 || die "git is required"
command -v xcodebuild >/dev/null 2>&1 || die "Xcode command line tools are required"
command -v xcrun >/dev/null 2>&1 || die "xcrun is required"
command -v brew >/dev/null 2>&1 || die "Homebrew is required"
# Homebrew marks bison as keg-only on macOS, so its binary may not be
# visible to UTM's dependency checks even after `brew install bison`.
bison_prefix="$(brew --prefix bison 2>/dev/null || true)"
if [ -n "$bison_prefix" ] && [ -x "$bison_prefix/bin/bison" ]; then
  export PATH="$bison_prefix/bin:$PATH"
fi
command -v bison >/dev/null 2>&1 || die "bison >= 2.4 is required; install it with Homebrew"

xcrun --sdk iphoneos --show-sdk-path >/dev/null 2>&1 ||
  die "the iPhoneOS SDK is not installed"

checkout="${1:-../UTM}"
if [ ! -d "$checkout/.git" ]; then
  if [ -e "$checkout" ]; then
    die "checkout path exists but is not a Git repository: $checkout"
  fi
  mkdir -p "$(dirname "$checkout")"
  git clone --filter=blob:none --no-checkout "$UTM_URL" "$checkout"
fi

checkout=$(cd "$checkout" && pwd)
repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
actual=$(git -C "$checkout" rev-parse HEAD 2>/dev/null || true)
if [ "$actual" != "$UTM_COMMIT" ]; then
  if [ -n "$actual" ]; then
    die "UTM checkout is at $actual; expected pinned commit $UTM_COMMIT (refusing to reset it)"
  fi
  git -C "$checkout" fetch --filter=blob:none origin "$UTM_COMMIT"
fi
# A clone created with --no-checkout can already have the pinned commit at
# HEAD while its working tree is still empty. Always materialize the checkout.
git -C "$checkout" checkout --detach "$UTM_COMMIT"

[ -f "$checkout/scripts/build_dependencies.sh" ] ||
  die "pinned UTM build script was not found"

python3 "$repo_root/scripts/patch-utm-build.py" "$checkout/scripts/build_dependencies.sh" ||
  die "could not patch UTM to preserve AArch64, add ARM32 softmmu, and integrate the Goldfish machine"

echo "Building UTM QEMU fork at $UTM_COMMIT for iOS arm64 TCI, including aarch64-softmmu and arm-softmmu."
echo "The pinned UTM build script will integrate this repository's Goldfish devices before compiling QEMU."
echo "UTM's build_dependencies.sh installs/builds a substantial third-party dependency set."

# Meson needs a native compiler for build-machine probes and helper tools.
# The iOS SDK selected by UTM can leak through SDKROOT into the default host
# clang, causing Meson to try to execute an iOS binary on the macOS runner.
host_clang="$(xcrun --sdk macosx --find clang)"
[ -x "$host_clang" ] || die "could not locate the native macOS Clang compiler"
# Native build helpers must use the macOS SDK explicitly after SDKROOT is
# cleared; otherwise Clang cannot find standard headers such as stdio.h.
host_sdk="$(xcrun --sdk macosx --show-sdk-path)"
[ -d "$host_sdk" ] || die "could not locate the macOS SDK"

(
  cd "$checkout"
  export CC_FOR_BUILD="env -u SDKROOT $host_clang -isysroot $host_sdk"
  export WEARCORE_QEMU_SOURCE_ROOT="$repo_root"
  build_args=(-p ios-tci -a arm64)
  if [ "${WEARCORE_RESUME_BUILD:-0}" = "1" ]; then
    echo "Resuming the cached UTM dependency build instead of rebuilding from scratch."
    build_args+=(-r)
  fi
  bash ./scripts/build_dependencies.sh "${build_args[@]}"
)

build_dir="$checkout/build-iOS-TCI-arm64"
sysroot_dir="$checkout/sysroot-iOS-TCI-arm64"
qemu_source="$build_dir/qemu-10.0.12-utm"
[ -f "$build_dir/BUILD_SUCCESS" ] ||
  die "UTM did not write BUILD_SUCCESS; inspect its build output"
[ -f "$qemu_source/hw/arm/goldfish_wear.c" ] ||
  die "the UTM QEMU source tree is missing the integrated goldfish-wear machine"
[ -f "$qemu_source/hw/misc/goldfish_legacy_pipe.c" ] ||
  die "the UTM QEMU source tree is missing the integrated Goldfish qemu_pipe device"
[ -d "$sysroot_dir/lib" ] ||
  die "expected UTM iOS sysroot library directory is missing: $sysroot_dir/lib"

arm_qemu_library=$(find "$build_dir" "$sysroot_dir" -type f \
  -name 'libqemu-arm-softmmu.dylib' -print -quit)
[ -n "$arm_qemu_library" ] ||
  die "UTM completed without producing libqemu-arm-softmmu.dylib; arm-softmmu was not built"

aarch64_qemu_library=$(find "$build_dir" "$sysroot_dir" -type f \
  -name 'libqemu-aarch64-softmmu.dylib' -print -quit)
[ -n "$aarch64_qemu_library" ] ||
  die "UTM completed without producing libqemu-aarch64-softmmu.dylib; the configured AArch64 guest target did not link"
lipo -archs "$aarch64_qemu_library" | grep -qw arm64 ||
  die "AArch64 guest library is not built for the iOS arm64 host"

echo "ARM32 QEMU shared library: $arm_qemu_library"
file "$arm_qemu_library"
echo "AArch64 QEMU shared library: $aarch64_qemu_library"
file "$aarch64_qemu_library"

artifact_dir="$repo_root/build/utm-ios-qemu-arm64"
python3 "$repo_root/scripts/package-qemu-ios-runtime.py" \
  "$arm_qemu_library" "$sysroot_dir/lib" "$artifact_dir"
python3 "$repo_root/scripts/package-qemu-ios-runtime.py" \
  "$aarch64_qemu_library" "$sysroot_dir/lib" "$artifact_dir/aarch64-runtime"
mkdir -p "$artifact_dir/aarch64-probe"
cp "$aarch64_qemu_library" "$artifact_dir/aarch64-probe/libqemu-aarch64-softmmu.dylib"
test -s "$artifact_dir/aarch64-runtime/libqemu-aarch64-softmmu.dylib"
otool -L "$artifact_dir/libqemu-arm-softmmu.dylib" > "$artifact_dir/qemu-dependencies.txt"
otool -L "$artifact_dir/aarch64-probe/libqemu-aarch64-softmmu.dylib" > "$artifact_dir/aarch64-probe/qemu-dependencies.txt"
shasum -a 256 "$artifact_dir/libqemu-arm-softmmu.dylib" > "$artifact_dir/SHA256SUMS"
shasum -a 256 "$artifact_dir/aarch64-probe/libqemu-aarch64-softmmu.dylib" > "$artifact_dir/aarch64-probe/SHA256SUMS"
printf 'UTM commit: %s\nQEMU targets: arm-softmmu,aarch64-softmmu\nHost architecture: arm64\nAArch64 status: linked and packaged with its dependency closure; app runtime selection not yet integrated\n' "$UTM_COMMIT" > "$artifact_dir/BUILD-MANIFEST.txt"

echo "Build completed. Shared libraries in the iOS sysroot:"
find "$sysroot_dir/lib" -maxdepth 1 -type f -name '*.dylib' -print | sort
echo
echo "QEMU-related files:"
find "$sysroot_dir" -type f -iname '*qemu*' -print | sort || true
echo
echo "Sysroot: $sysroot_dir"
echo "Build dir: $build_dir"
echo "The Goldfish machine sources were injected into UTM QEMU 10.0.12. ARM32 is packaged for API 20; AArch64 is packaged separately for the Ranchu runtime, but Swift runtime selection and API 30 boot are not yet integrated."
