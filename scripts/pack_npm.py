#!/usr/bin/env python3
"""Validate npm package versions and stage cross-compiled native binaries for release."""

import argparse
import hashlib
import json
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLATFORMS = {
    "darwin-arm64": ("uidiff-darwin-arm64", "uidiff"),
    "linux-x64": ("uidiff-linux-x64", "uidiff"),
    "linux-arm64": ("uidiff-linux-arm64", "uidiff"),
    "win32-x64": ("uidiff-win32-x64.exe", "uidiff.exe"),
}


def blood_version() -> str:
    m = re.search(r'version:\s*"([^"]+)"', (ROOT / "package.blood").read_text(encoding="utf-8"))
    if not m:
        raise RuntimeError("Could not parse version from package.blood")
    return m.group(1)


def check_manifests() -> str:
    ver = blood_version()
    main_pkg = json.loads((ROOT / "npm/uidiff/package.json").read_text(encoding="utf-8"))
    if main_pkg["name"] != "@porabuild/uidiff":
        raise RuntimeError(f"npm/uidiff name {main_pkg['name']} != @porabuild/uidiff")
    if main_pkg["version"] != ver:
        raise RuntimeError(f"npm/uidiff version {main_pkg['version']} != package.blood {ver}")
    opt = main_pkg.get("optionalDependencies", {})
    for plat in PLATFORMS:
        pkg_name = f"@porabuild/uidiff-{plat}"
        if opt.get(pkg_name) != ver:
            raise RuntimeError(f"optionalDependencies[{pkg_name}] != {ver}")
        pjson = json.loads((ROOT / f"npm/platforms/{plat}/package.json").read_text(encoding="utf-8"))
        if pjson["name"] != pkg_name or pjson["version"] != ver:
            raise RuntimeError(f"npm/platforms/{plat}/package.json mismatch")
    main_src = (ROOT / "src/main.blood").read_text(encoding="utf-8")
    if f"uidiff (ui-diff) v{ver} " not in main_src:
        raise RuntimeError(f"src/main.blood usage banner does not match v{ver}")
    mcp_src = (ROOT / "src/mcp.blood").read_text(encoding="utf-8")
    if f'\\"serverInfo\\":{{\\"name\\":\\"uidiff\\",\\"version\\":\\"{ver}\\"}}' not in mcp_src:
        raise RuntimeError(f"src/mcp.blood serverInfo version does not match {ver}")
    print(f"All 5 npm manifests, src/main.blood, and src/mcp.blood match version {ver}")
    return ver


def stage(dist_dir: Path) -> None:
    ver = check_manifests()
    shutil.copy2(ROOT / "README.md", ROOT / "npm/uidiff/README.md")
    shutil.copy2(ROOT / "LICENSE", ROOT / "npm/uidiff/LICENSE")
    checksums = []
    for plat, (dist_name, bin_name) in PLATFORMS.items():
        src = dist_dir / dist_name
        if not src.is_file():
            raise RuntimeError(f"Missing release artifact {src}")
        digest = hashlib.sha256(src.read_bytes()).hexdigest()
        checksums.append(f"{digest}  {dist_name}")
        dest = ROOT / f"npm/platforms/{plat}/bin/{bin_name}"
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        if not bin_name.endswith(".exe"):
            dest.chmod(0o755)
        shutil.copy2(ROOT / "LICENSE", ROOT / f"npm/platforms/{plat}/LICENSE")
    shutil.copy2(ROOT / "LICENSE", dist_dir / "LICENSE")
    checksums.append(f"{hashlib.sha256((dist_dir / 'LICENSE').read_bytes()).hexdigest()}  LICENSE")
    (dist_dir / "SHA256SUMS.txt").write_text("\n".join(sorted(checksums)) + "\n", encoding="utf-8")
    print(f"Staged {len(PLATFORMS)} binaries and SHA256SUMS.txt for v{ver}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--stage", type=Path)
    args = parser.parse_args()
    if args.stage:
        stage(args.stage)
    else:
        check_manifests()


if __name__ == "__main__":
    main()
