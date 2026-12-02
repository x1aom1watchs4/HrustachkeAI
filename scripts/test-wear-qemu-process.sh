#!/usr/bin/env bash
set -euo pipefail

if [ "$(uname -s)" != "Darwin" ]; then
  echo "test-wear-qemu-process: this integration test requires macOS (Darwin)." >&2
  exit 2
fi

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

clang -std=c11 -Wall -Wextra -Werror -pedantic -dynamiclib \
  "$ROOT/scripts/wear-qemu-process-stub.c" \
  -o "$TMP/libqemu-process-init-stub.dylib"

clang -std=c11 -Wall -Wextra -Werror -pedantic -dynamiclib \
  -DWEAR_QEMU_TEST_MAIN \
  "$ROOT/scripts/wear-qemu-process-stub.c" \
  -o "$TMP/libqemu-process-main-stub.dylib"

clang -std=c11 -Wall -Wextra -Werror -pedantic \
  -I"$ROOT/Sources" \
  "$ROOT/Sources/WearQemuProcess.c" \
  "$ROOT/scripts/test-wear-qemu-process.c" \
  -ldl -lpthread \
  -o "$TMP/test-wear-qemu-process"

"$TMP/test-wear-qemu-process" \
  "$TMP/libqemu-process-init-stub.dylib" \
  "$TMP/libqemu-process-main-stub.dylib"
