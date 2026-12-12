"""Build the PlayTogedeck guest package for the system it runs on (Windows or Linux x86-64).

Usage (from the repository root):
    python scripts/build_guest.py             # go test + build + package
    python scripts/build_guest.py --skip-tests

Output: out/PlayTogedeck-Guest/ with the app, Moonlight in moonlight/ and the license notices, packed as
    Windows: out/PlayTogedeck-Guest-<version>-windows-x64.zip (PlayTogedeck.exe, portable Moonlight)
    Linux:   out/PlayTogedeck-Guest-<version>-linux-x64.tar.gz (playtogedeck, the extracted Moonlight
             AppImage, so it needs no FUSE)
The Moonlight download is pinned and checked by SHA-256, then cached in out/cache/.
The Linux build needs gcc and the GTK 3 / WebKitGTK 4.1 headers (libgtk-3-dev libwebkit2gtk-4.1-dev).
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUEST = os.path.join(ROOT, "guest")
OUT = os.path.join(ROOT, "out")
CACHE = os.path.join(OUT, "cache")
STAGE = os.path.join(OUT, "PlayTogedeck-Guest")

MOONLIGHT_VERSION = "6.2.0"
MOONLIGHT_RELEASE = f"https://github.com/moonlight-stream/moonlight-qt/releases/download/v{MOONLIGHT_VERSION}"
# Release asset name -> SHA-256.
MOONLIGHT_WINDOWS = (f"MoonlightPortable-x64-{MOONLIGHT_VERSION}.zip",
                     "6f91d268b41ed5ca8066d9d7578dc403b8db190991ff48f00b1700465f8f7ebf")
MOONLIGHT_LINUX = (f"Moonlight-{MOONLIGHT_VERSION}-x86_64.AppImage",
                   "787b0dcbd42ae90620e76fb8d77d7c441ba6473a91c2d7fc3a0fc2466f992437")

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


def download_moonlight(asset) -> str:
    name, expected = asset
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, name)
    if os.path.exists(path) and sha256(path) == expected:
        return path
    url = f"{MOONLIGHT_RELEASE}/{name}"
    print(f"Downloading {url}")
    tmp = path + ".part"
    with urllib.request.urlopen(url, timeout=120) as resp, open(tmp, "wb") as fh:
        shutil.copyfileobj(resp, fh)
    digest = sha256(tmp)
    if digest != expected:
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


def extract_appimage(appimage: str, dest: str) -> None:
    """Unpack the AppImage (its own --appimage-extract, no FUSE needed) so AppRun ends up directly in dest."""
    with tempfile.TemporaryDirectory() as tmp:
        copy = os.path.join(tmp, "Moonlight.AppImage")
        shutil.copy2(appimage, copy)
        os.chmod(copy, 0o755)
        subprocess.run([copy, "--appimage-extract"], cwd=tmp, check=True, stdout=subprocess.DEVNULL)
        root = os.path.join(tmp, "squashfs-root")
        if not os.path.isfile(os.path.join(root, "AppRun")):
            sys.exit("AppRun not found in the Moonlight AppImage")
        os.chmod(root, 0o755)  # squashfs-root comes out as 0700
        shutil.move(root, dest)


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


def build_windows(go: str, version: str) -> str:
    app_dir = os.path.join(GUEST, "cmd", "playtogedeck")
    run([go, "run", GO_WINRES, "make", "--in", os.path.join("winres", "winres.json"), "--out", "rsrc",
         "--arch", "amd64", "--product-version", version, "--file-version", version], app_dir)
    exe = os.path.join(GUEST, "bin", "PlayTogedeck.exe")
    run([go, "build", "-tags", "desktop,production", "-trimpath", "-ldflags", "-H windowsgui -s -w",
         "-o", exe, "./cmd/playtogedeck"], GUEST, env={**os.environ, "GOOS": "windows", "GOARCH": "amd64"})

    # A running PlayTogedeck or Moonlight keeps its exe/dll files open: refuse before deleting anything,
    # otherwise the app would keep running from a half-deleted folder.
    busy = in_use(STAGE)
    if busy:
        sys.exit(f"Cannot replace {STAGE}: close PlayTogedeck and Moonlight first ({busy} is in use)")
    stage_common("README.txt")
    shutil.copy2(exe, os.path.join(STAGE, "PlayTogedeck.exe"))
    extract_moonlight(download_moonlight(MOONLIGHT_WINDOWS), os.path.join(STAGE, "moonlight"))

    zip_path = os.path.join(OUT, f"PlayTogedeck-Guest-{version}-windows-x64.zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for folder, _dirs, files in os.walk(STAGE):
            for name in files:
                full = os.path.join(folder, name)
                zf.write(full, os.path.relpath(full, OUT).replace(os.sep, "/"))
    return zip_path


def build_linux(go: str, version: str) -> str:
    exe = os.path.join(GUEST, "bin", "playtogedeck")
    run([go, "build", "-tags", "desktop,production,webkit2_41", "-trimpath", "-ldflags", "-s -w",
         "-o", exe, "./cmd/playtogedeck"], GUEST, env={**os.environ, "CGO_ENABLED": "1"})
    stage_common("README-linux.txt")
    shutil.copy2(exe, os.path.join(STAGE, "playtogedeck"))
    extract_appimage(download_moonlight(MOONLIGHT_LINUX), os.path.join(STAGE, "moonlight"))

    tar_path = os.path.join(OUT, f"PlayTogedeck-Guest-{version}-linux-x64.tar.gz")
    with tarfile.open(tar_path, "w:gz") as tf:  # keeps the AppImage's symlinks and executable bits
        tf.add(STAGE, arcname=os.path.basename(STAGE))
    return tar_path


def stage_common(readme: str) -> None:
    """A fresh STAGE with the README and the license notices."""
    shutil.rmtree(STAGE, ignore_errors=True)
    os.makedirs(STAGE)
    shutil.copy2(os.path.join(GUEST, readme), os.path.join(STAGE, "README.txt"))
    shutil.copy2(os.path.join(ROOT, "LICENSE"), os.path.join(STAGE, "LICENSE.txt"))
    shutil.copy2(os.path.join(GUEST, "THIRD_PARTY_NOTICES.md"), os.path.join(STAGE, "THIRD_PARTY_NOTICES.md"))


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
    if sys.platform == "win32":
        package = build_windows(go, version)
    elif sys.platform.startswith("linux"):
        package = build_linux(go, version)
    else:
        sys.exit(f"Unsupported system: {sys.platform}")
    print(f"Built {package}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
