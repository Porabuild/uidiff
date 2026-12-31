#!/usr/bin/env python3
"""Install the pinned Blood 0.0.28 compiler with SHA-256 verification on GitHub-hosted runners."""

import os
import platform
import shutil
import subprocess as sp
import tarfile
import time
import zipfile
from hashlib import sha256
from pathlib import Path
from urllib.request import urlopen

BLOOD = "0.0.28"
DIGESTS = {
    "blood-0.0.28-linux-arm64.tar.gz": "657610f36a2c0b04148a651f2f1308f58ef304e11f2991a4b7e0ad2207db1bce",
    "blood-0.0.28-linux-x86_64.tar.gz": "6722f48ec0407017595c0539682077132385607710f1657e3766884a6483365b",
    "blood-0.0.28-macos-arm64.tar.gz": "67037f4b13d6e8eacfd9f320dac2a02f9f6fe393263bed06d02ba281db2d9ee1",
    "blood-0.0.28-windows-x86_64.zip": "096ab95093b94792736121437f43f5eed7a240d14030196c126db79dd1f6aa0b",
}


def download(root: Path, name: str, dest: Path) -> None:
    url = f"https://github.com/anomalyco/blood/releases/download/v{BLOOD}/{name}"
    archive = root / name
    for attempt in range(3):
        try:
            with urlopen(url, timeout=90) as resp, archive.open("wb") as out:
                shutil.copyfileobj(resp, out)
            break
        except OSError:
            if attempt == 2:
                raise
            time.sleep(2**attempt)
    if sha256(archive.read_bytes()).hexdigest() != DIGESTS[name]:
        raise RuntimeError(f"Digest mismatch for {name}")
    dest.mkdir(parents=True, exist_ok=True)
    if name.endswith(".zip"):
        with zipfile.ZipFile(archive) as zf:
            zf.extractall(dest)
    else:
        with tarfile.open(archive) as tf:
            tf.extractall(dest, filter="data")
    print(f"Verified {name}")


def main() -> None:
    if os.environ.get("GITHUB_ACTIONS") != "true":
        raise SystemExit("For GitHub Actions CI only.")
    root = Path(os.environ["RUNNER_TEMP"]) / "uidiff-ci"
    root.mkdir(parents=True, exist_ok=True)
    tool = root / "compiler"
    system = {"Linux": "linux", "Windows": "windows", "Darwin": "macos"}[platform.system()]
    arch = {"arm64": "arm64", "aarch64": "arm64", "amd64": "x86_64", "x86_64": "x86_64"}[
        platform.machine().lower()
    ]
    ext = "zip" if system == "windows" else "tar.gz"
    download(root, f"blood-{BLOOD}-{system}-{arch}.{ext}", tool)
    env = {
        "BLOOD_DB": str(root / "db"),
        "BLOOD_PKG_CACHE": str(root / "pkgs"),
        "BLOOD_JOBS": "3",
        "BLOOD_THREADS": "3",
        "PYTHONUTF8": "1",
    }
    path = [tool]
    if system == "windows":
        path = [tool / "bin", Path("C:/Program Files/LLVM/bin")]
        env["BLOOD_CC"] = str(path[1] / "clang.exe")
    elif system == "macos":
        env["BLOOD_CC"] = sp.check_output(["xcrun", "--find", "clang"], text=True).strip()
    elif system == "linux":
        path.insert(0, Path("/usr/lib/llvm-19/bin"))
        env["BLOOD_CC"] = "/usr/lib/llvm-19/bin/clang"
    with Path(os.environ["GITHUB_ENV"]).open("a", encoding="utf-8") as out:
        for k, v in env.items():
            print(f"{k}={v}", file=out)
    with Path(os.environ["GITHUB_PATH"]).open("a", encoding="utf-8") as out:
        for folder in path:
            print(folder, file=out)


if __name__ == "__main__":
    main()
