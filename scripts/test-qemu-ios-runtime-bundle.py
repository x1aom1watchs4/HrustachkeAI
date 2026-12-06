#!/usr/bin/env python3
"""Verify a runtime-enabled unsigned iOS app contains a closed arm64 QEMU dylib bundle."""

from __future__ import annotations

import argparse
from pathlib import Path
import re
import subprocess
import sys


SYSTEM_PREFIXES = ("/System/Library/", "/usr/lib/")
ROOT_DYLIB = "libqemu-arm-softmmu.dylib"


def run(*args: str) -> str:
    result = subprocess.run(args, check=True, text=True, capture_output=True)
    return result.stdout


def load_names(binary: Path) -> list[str]:
    lines = run("otool", "-L", str(binary)).splitlines()[1:]
    return [line.strip().split(" (", 1)[0] for line in lines if line.strip()]


def rpaths(binary: Path) -> set[str]:
    output = run("otool", "-l", str(binary))
    found: set[str] = set()
    for line in output.splitlines():
        stripped = line.strip()
        if stripped.startswith("path "):
            found.add(stripped.split()[1])
    return found


def verify_arm64(binary: Path) -> None:
    archs = set(run("lipo", "-archs", str(binary)).strip().split())
    if "arm64" not in archs:
        raise RuntimeError(f"{binary} does not contain arm64 (found {sorted(archs)})")


def verify_qemu_entrypoints(binary: Path) -> None:
    symbols = run("nm", "-gU", str(binary))
    exported = {
        line.split()[-1].lstrip("_")
        for line in symbols.splitlines()
        if line.split()
    }
    # The in-process C bridge calls these three entrypoints directly;
    # exporting main() alone is not sufficient for this runtime.
    required = {"qemu_init", "qemu_main_loop", "qemu_cleanup"}
    missing = required - exported
    if missing:
        raise RuntimeError(
            f"{binary.name} has no main() and is missing QEMU entrypoints: {sorted(missing)}"
        )


def resolve(load_name: str, current: Path, app: Path, frameworks: Path) -> Path:
    if load_name.startswith("@rpath/"):
        name = Path(load_name[len("@rpath/"):]).name
        # The ARM32 runtime lives directly in Frameworks/, while Ranchu's
        # AArch64 dependency closure is isolated in Frameworks/AArch64/.
        candidates = (current.parent / name, frameworks / name)
        for candidate in candidates:
            if candidate.is_file():
                return candidate
        return candidates[0]
    if load_name.startswith("@loader_path/"):
        return current.parent / load_name[len("@loader_path/"):]
    if load_name.startswith("@executable_path/"):
        return app / load_name[len("@executable_path/"):]
    if load_name.startswith(SYSTEM_PREFIXES):
        raise LookupError("system")
    if load_name.startswith("@"):
        raise RuntimeError(f"unsupported dyld load name {load_name!r} in {current}")
    absolute = Path(load_name)
    if absolute.is_absolute() and any(
        absolute == Path(prefix.rstrip("/")) or str(absolute).startswith(prefix)
        for prefix in SYSTEM_PREFIXES
    ):
        raise LookupError("system")
    raise RuntimeError(f"non-system absolute dependency was not rewritten: {load_name!r} in {current}")


def _verify_runtime(
    root: Path,
    runtime_dir: Path,
    app: Path,
    frameworks: Path,
    label: str,
) -> tuple[int, int]:
    if not root.is_file():
        raise FileNotFoundError(f"{label} QEMU runtime is missing: {root}")

    verify_arm64(root)
    verify_qemu_entrypoints(root)
    if "@loader_path" not in rpaths(root):
        raise RuntimeError(f"{label} QEMU runtime is missing @loader_path rpath")

    libraries = [root] + sorted(runtime_dir.glob("*.dylib"))
    seen: set[Path] = set()
    checked = 0
    for library in libraries:
        resolved = library.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        verify_arm64(library)
        if "@loader_path" not in rpaths(library):
            raise RuntimeError(f"{library.name} is missing @loader_path rpath")
        for load_name in load_names(library):
            try:
                dependency = resolve(load_name, library, app, frameworks)
            except LookupError:
                continue
            if not dependency.is_file():
                raise RuntimeError(
                    f"unresolved bundled dependency {load_name!r} from {library.name}; "
                    f"expected {dependency}"
                )
            checked += 1
    return len(seen), checked


def verify_bundle(app: Path) -> int:
    executable = app / "HrustachkeAI"
    frameworks = app / "Frameworks"
    arm32_dir = frameworks
    aarch64_dir = frameworks / "AArch64"
    arm32_qemu = arm32_dir / ROOT_DYLIB
    aarch64_qemu = aarch64_dir / "libqemu-aarch64-softmmu.dylib"
    cache = app / "cache.img"

    for path in (executable, frameworks, arm32_qemu, aarch64_dir, aarch64_qemu, cache):
        if not path.exists():
            raise FileNotFoundError(f"required app bundle item is missing: {path}")

    verify_arm64(executable)
    if "@executable_path/Frameworks" not in rpaths(executable):
        raise RuntimeError("main app executable is missing @executable_path/Frameworks rpath")

    with cache.open("rb") as stream:
        stream.seek(1080)
        if stream.read(2) != bytes((0x53, 0xEF)):
            raise RuntimeError("bundled cache.img does not contain an ext4 superblock")
    if cache.stat().st_size != 64 * 1024 * 1024:
        raise RuntimeError("bundled cache.img must be exactly 64 MiB")

    arm32_count, arm32_edges = _verify_runtime(
        arm32_qemu, arm32_dir, app, frameworks, "ARM32"
    )
    aarch64_count, aarch64_edges = _verify_runtime(
        aarch64_qemu, aarch64_dir, app, frameworks, "AArch64"
    )

    print(
        "PASS: arm64 app, ARM32 QEMU and AArch64 QEMU runtimes, "
        f"{arm32_count + aarch64_count} dylib(s), "
        f"{arm32_edges + aarch64_edges} bundled dependency edge(s), "
        "loader rpaths and ext4 cache."
    )
    print(
        "LIMITATION: AArch64 runtime is embedded and loadable, but the app's "
        "Wear OS 3 start path is not yet enabled by this bundle check."
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app_bundle", type=Path)
    args = parser.parse_args()
    try:
        return verify_bundle(args.app_bundle.resolve())
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        print(f"test-qemu-ios-runtime-bundle: FAIL: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
