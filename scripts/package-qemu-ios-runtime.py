#!/usr/bin/env python3
"""Package the ARM32 guest QEMU dylib and only its transitive iOS dylib dependencies."""

from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys


SYSTEM_PREFIXES = ("/System/Library/", "/usr/lib/")


def run(*args: str) -> str:
    result = subprocess.run(args, check=True, text=True, capture_output=True)
    return result.stdout


def dependencies(binary: Path) -> list[str]:
    output = run("otool", "-L", str(binary))
    # For a dylib, otool -L prints its own LC_ID_DYLIB immediately after
    # the header. That install ID is not a dependency and must be skipped.
    lines = output.splitlines()[2:]
    result = []
    for line in lines:
        value = line.strip()
        if not value:
            continue
        result.append(value.split(" (", 1)[0])
    return result


def resolve_dependency(load_name: str, current: Path, sysroot: Path) -> Path:
    if load_name.startswith(SYSTEM_PREFIXES):
        raise ValueError("system dependency does not need packaging")
    candidates: list[Path] = []
    if load_name.startswith("@loader_path/"):
        candidates.append(current.parent / load_name[len("@loader_path/"):])
    elif load_name.startswith("@rpath/"):
        candidates.append(sysroot / Path(load_name).name)
        candidates.append(current.parent / Path(load_name).name)
    elif load_name.startswith("@executable_path/"):
        candidates.append(sysroot / Path(load_name).name)
    elif os.path.isabs(load_name):
        candidates.append(Path(load_name))
        candidates.append(sysroot / Path(load_name).name)
    else:
        candidates.append(sysroot / Path(load_name).name)
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    raise FileNotFoundError(f"cannot resolve {load_name!r} referenced by {current}")


def verify_arm64(binary: Path) -> None:
    archs = run("lipo", "-archs", str(binary)).strip().split()
    if "arm64" not in archs:
        raise RuntimeError(f"{binary} is not an arm64 Mach-O binary (architectures: {archs})")


def ensure_loader_rpath(binary: Path) -> None:
    """Let every bundled dylib resolve sibling @rpath dependencies in Frameworks/."""
    load_commands = run("otool", "-l", str(binary))
    for line in load_commands.splitlines():
        stripped = line.strip()
        if stripped.startswith("path @loader_path "):
            return
    run("install_name_tool", "-add_rpath", "@loader_path", str(binary))


def package(source: Path, sysroot: Path, output: Path) -> None:
    for tool in ("otool", "lipo", "install_name_tool"):
        if shutil.which(tool) is None:
            raise RuntimeError(f"required macOS tool not found: {tool}")
    if not source.is_file():
        raise FileNotFoundError(f"QEMU ARM shared library not found: {source}")
    if not sysroot.is_dir():
        raise FileNotFoundError(f"iOS sysroot library directory not found: {sysroot}")

    if output.exists():
        shutil.rmtree(output)
    lib_dir = output / "lib"
    lib_dir.mkdir(parents=True)

    root_name = source.name
    root_copy = output / root_name
    shutil.copy2(source, root_copy)
    run("install_name_tool", "-id", f"@rpath/{root_name}", str(root_copy))
    ensure_loader_rpath(root_copy)
    queue: list[tuple[Path, Path]] = [(source.resolve(), root_copy)]
    visited: set[Path] = set()
    packaged: dict[str, Path] = {root_name: source.resolve()}
    manifest: list[str] = []

    while queue:
        original, bundled = queue.pop(0)
        if original in visited:
            continue
        visited.add(original)
        verify_arm64(original)
        manifest.append(f"{bundled.relative_to(output)} <- {original.name}")

        for load_name in dependencies(original):
            if load_name.startswith(SYSTEM_PREFIXES):
                manifest.append(f"system: {load_name}")
                continue
            dependency = resolve_dependency(load_name, original, sysroot)
            verify_arm64(dependency)
            name = dependency.name
            # Some UTM sysroots contain a byte-for-byte copy of the primary
            # QEMU dylib. Reuse the already packaged root instead of treating
            # that duplicate as a second dependency with the same filename.
            if name == root_name and dependency != source.resolve():
                digest = lambda path: hashlib.sha256(path.read_bytes()).digest()
                if digest(dependency) != digest(source):
                    raise RuntimeError(
                        f"dependency collides with QEMU runtime name: {dependency}"
                    )
                manifest.append(f"deduplicated identical QEMU runtime dependency: {load_name}")
                run("install_name_tool", "-change", load_name, f"@rpath/{root_name}", str(bundled))
                continue
            existing = packaged.get(name)
            if existing is not None and existing != dependency:
                raise RuntimeError(
                    f"dependency filename collision for {name}: {existing} and {dependency}"
                )
            packaged[name] = dependency
            target = root_copy if name == root_name else lib_dir / name
            if not target.exists():
                shutil.copy2(dependency, target)
                run("install_name_tool", "-id", f"@rpath/{name}", str(target))
                ensure_loader_rpath(target)
                queue.append((dependency, target))
            run("install_name_tool", "-change", load_name, f"@rpath/{name}", str(bundled))
            manifest.append(f"{bundled.name}: {load_name} -> @rpath/{name}")

    runtime_label = (
        "QEMU AArch64 Ranchu guest runtime (arm64 iOS host)"
        if root_name == "libqemu-aarch64-softmmu.dylib"
        else "QEMU ARM32 Goldfish guest runtime (arm64 iOS host)"
    )
    (output / "RuntimeManifest.txt").write_text(
        runtime_label + "\\n"
        "Only the transitive non-system dylib dependency closure is included.\\n\\n"
        + "\\n".join(manifest)
        + "\\n",
        encoding="utf-8",
    )
    print(f"Packaged {len(packaged)} dylibs into {output}")
    print(f"Dependency manifest: {output / 'RuntimeManifest.txt'}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("qemu_dylib", type=Path)
    parser.add_argument("sysroot_lib", type=Path)
    parser.add_argument("output_dir", type=Path)
    args = parser.parse_args()
    try:
        package(args.qemu_dylib.resolve(), args.sysroot_lib.resolve(), args.output_dir.resolve())
    except (OSError, RuntimeError, subprocess.CalledProcessError, ValueError) as error:
        print(f"package-qemu-ios-runtime: error: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
