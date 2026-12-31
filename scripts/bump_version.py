#!/usr/bin/env python3
"""Set the uidiff version everywhere it is written. Prints the new version."""

import argparse
import re

from pack_npm import PLATFORMS, ROOT, blood_version

# Files where every occurrence of the current version is the package version.
FILES = [
    "package.blood",
    "src/main.blood",
    "src/mcp.blood",
    "src/trend.blood",
    "src/regions_tests.blood",
    "SKILL.md",
    "npm/uidiff/package.json",
    *(f"npm/platforms/{plat}/package.json" for plat in PLATFORMS),
]


def next_version(current: str, bump: str) -> str:
    major, minor, patch = map(int, current.split("."))
    if bump == "major":
        return f"{major + 1}.0.0"
    if bump == "minor":
        return f"{major}.{minor + 1}.0"
    if bump == "patch":
        return f"{major}.{minor}.{patch + 1}"
    if not re.fullmatch(r"\d+\.\d+\.\d+", bump):
        raise SystemExit(f"Expected major, minor, patch or X.Y.Z, got {bump!r}")
    if tuple(map(int, bump.split("."))) <= (major, minor, patch):
        raise SystemExit(f"{bump} is not newer than {current}")
    return bump


def replace(path: str, pattern: str, new: str) -> None:
    # Bytes keep line endings as they are on Windows checkouts.
    file = ROOT / path
    data, count = re.subn(pattern.encode(), new.encode(), file.read_bytes())
    if not count:
        raise SystemExit(f"{path}: version not found")
    file.write_bytes(data)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bump", help="major, minor, patch or an exact X.Y.Z")
    parser.add_argument("--print", action="store_true", help="Print the new version without changing files")
    args = parser.parse_args()
    current = blood_version()
    new = next_version(current, args.bump)
    if not args.print:
        old = rf"(?<![\d.]){re.escape(current)}(?![\d.])"
        for path in FILES:
            replace(path, old, new)
        # The README also has release history, so only its build line changes.
        replace("README.md", rf"\(`uidiff` `v{re.escape(current)}`\)", f"(`uidiff` `v{new}`)")
    print(new)


if __name__ == "__main__":
    main()
