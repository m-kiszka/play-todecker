"""Build the PlayTodecker guest package for Windows.

Usage (from the repository root):
    python scripts/build_guest.py             # go test + build + out/PlayTodecker-Guest-<version>.zip
    python scripts/build_guest.py --skip-tests

Output: out/PlayTodecker-Guest/ with PlayTodecker.exe, a portable Moonlight in moonlight\\ and the
license notices, zipped as out/PlayTodecker-Guest-<version>.zip. The Moonlight download is pinned
and checked by SHA-256, then cached in out/cache/.
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUEST = os.path.join(ROOT, "guest")
OUT = os.path.join(ROOT, "out")
CACHE = os.path.join(OUT, "cache")
STAGE = os.path.join(OUT, "PlayTodecker-Guest")

MOONLIGHT_VERSION = "6.2.0"
MOONLIGHT_ZIP = f"MoonlightPortable-x64-{MOONLIGHT_VERSION}.zip"
MOONLIGHT_URL = (
    f"https://github.com/moonlight-stream/moonlight-qt/releases/download/v{MOONLIGHT_VERSION}/{MOONLIGHT_ZIP}"
)
MOONLIGHT_SHA256 = "6f91d268b41ed5ca8066d9d7578dc403b8db190991ff48f00b1700465f8f7ebf"

# Embeds the icon (resource 32512, which Wails uses for the window too), the version info and the DPI manifest.
GO_WINRES = "github.com/tc-hib/go-winres@v0.3.3"


def find_go() -> str:
    go = shutil.which("go")
    if go:
        return go
    fallback = r"C:\Program Files\Go\bin\go.exe"
    if os.path.exists(fallback):
        return fallback
    sys.exit("Go not found: winget install GoLang.Go")


def run(cmd, cwd, env=None):
    print("+", " ".join(cmd))
    subprocess.run(cmd, cwd=cwd, check=True, env=env)


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def moonlight_zip() -> str:
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, MOONLIGHT_ZIP)
    if os.path.exists(path) and sha256(path) == MOONLIGHT_SHA256:
        return path
    print(f"Downloading {MOONLIGHT_URL}")
    tmp = path + ".part"
    with urllib.request.urlopen(MOONLIGHT_URL, timeout=120) as resp, open(tmp, "wb") as fh:
        shutil.copyfileobj(resp, fh)
    digest = sha256(tmp)
    if digest != MOONLIGHT_SHA256:
        os.remove(tmp)
        sys.exit(f"Moonlight checksum mismatch: got {digest}")
    os.replace(tmp, path)
    return path


def extract_moonlight(zip_path: str, dest: str) -> None:
    """Extract the portable zip so Moonlight.exe ends up directly in dest."""
    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(zip_path) as zf:
            for member in zf.namelist():
                target = os.path.realpath(os.path.join(tmp, member))
                if not target.startswith(os.path.realpath(tmp) + os.sep):
                    sys.exit(f"Unsafe path in Moonlight zip: {member}")
            zf.extractall(tmp)
        for folder, _dirs, files in os.walk(tmp):
            if "Moonlight.exe" in files:
                shutil.copytree(folder, dest)
                return
    sys.exit("Moonlight.exe not found in the portable zip")


def in_use(folder: str) -> str:
    """Path of the first exe/dll under folder that a running process holds open, or ""."""
    for root, _dirs, files in os.walk(folder):
        for name in files:
            if name.lower().endswith((".exe", ".dll")):
                path = os.path.join(root, name)
                try:
                    with open(path, "r+b"):
                        pass
                except PermissionError:
                    return path
    return ""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-tests", action="store_true")
    args = parser.parse_args()

    go = find_go()
    with open(os.path.join(ROOT, "plugin", "package.json"), encoding="utf-8") as fh:
        version = json.load(fh)["version"]
    if not args.skip_tests:
        run([go, "vet", "./..."], GUEST)
        run([go, "test", "./..."], GUEST)
    app_dir = os.path.join(GUEST, "cmd", "playtodecker")
    run([go, "run", GO_WINRES, "make", "--in", os.path.join("winres", "winres.json"), "--out", "rsrc",
         "--arch", "amd64", "--product-version", version, "--file-version", version], app_dir)
    exe = os.path.join(GUEST, "bin", "PlayTodecker.exe")
    run([go, "build", "-tags", "desktop,production", "-trimpath", "-ldflags", "-H windowsgui -s -w",
         "-o", exe, "./cmd/playtodecker"], GUEST, env={**os.environ, "GOOS": "windows", "GOARCH": "amd64"})

    # A running PlayTodecker or Moonlight keeps its exe/dll files open: refuse before deleting anything,
    # otherwise the app would keep running from a half-deleted folder.
    busy = in_use(STAGE)
    if busy:
        sys.exit(f"Cannot replace {STAGE}: close PlayTodecker and Moonlight first ({busy} is in use)")
    shutil.rmtree(STAGE, ignore_errors=True)
    os.makedirs(STAGE)
    shutil.copy2(exe, os.path.join(STAGE, "PlayTodecker.exe"))
    extract_moonlight(moonlight_zip(), os.path.join(STAGE, "moonlight"))
    shutil.copy2(os.path.join(GUEST, "README.txt"), os.path.join(STAGE, "README.txt"))
    shutil.copy2(os.path.join(ROOT, "LICENSE"), os.path.join(STAGE, "LICENSE.txt"))
    shutil.copy2(os.path.join(GUEST, "THIRD_PARTY_NOTICES.md"), os.path.join(STAGE, "THIRD_PARTY_NOTICES.md"))

    zip_path = os.path.join(OUT, f"PlayTodecker-Guest-{version}.zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for folder, _dirs, files in os.walk(STAGE):
            for name in files:
                full = os.path.join(folder, name)
                zf.write(full, os.path.relpath(full, OUT).replace(os.sep, "/"))
    print(f"Built {zip_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
