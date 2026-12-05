"""Build the PlayTodecker Decky plugin zip.

Usage (from the repository root):
    python scripts/build_plugin.py            # tests + frontend build + zip
    python scripts/build_plugin.py --skip-tests

Output: out/PlayTodecker/ (staged plugin folder) and out/PlayTodecker-<version>.zip
The zip is written with Python's zipfile so entries use '/' separators (PowerShell's
Compress-Archive writes '\\', which breaks extraction on Linux).
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, "plugin")
OUT = os.path.join(ROOT, "out")
STAGE = os.path.join(OUT, "PlayTodecker")

FILES = ["main.py", "plugin.json", "package.json", "LICENSE", "THIRD_PARTY_NOTICES.md"]
DIRS = ["py_modules"]


def run(cmd, cwd):
    print("+", " ".join(cmd))
    subprocess.run(cmd, cwd=cwd, check=True, shell=(os.name == "nt"))


def ignore_junk(_dir, names):
    return [n for n in names if n == "__pycache__" or n.endswith((".pyc", ".pyo"))]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-tests", action="store_true")
    args = parser.parse_args()

    if not args.skip_tests:
        run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], PLUGIN)
    run(["npx", "-y", "pnpm@9", "install", "--frozen-lockfile"], PLUGIN)
    run(["npx", "-y", "pnpm@9", "run", "build"], PLUGIN)

    shutil.rmtree(STAGE, ignore_errors=True)
    os.makedirs(os.path.join(STAGE, "dist"))
    shutil.copy2(os.path.join(PLUGIN, "dist", "index.js"), os.path.join(STAGE, "dist", "index.js"))
    for name in FILES:
        shutil.copy2(os.path.join(PLUGIN, name), os.path.join(STAGE, name))
    shutil.copy2(os.path.join(ROOT, "README.md"), os.path.join(STAGE, "README.md"))
    for name in DIRS:
        shutil.copytree(os.path.join(PLUGIN, name), os.path.join(STAGE, name), ignore=ignore_junk)

    with open(os.path.join(PLUGIN, "package.json"), encoding="utf-8") as fh:
        version = json.load(fh)["version"]
    zip_path = os.path.join(OUT, f"PlayTodecker-{version}.zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for folder, _dirs, files in os.walk(STAGE):
            for name in files:
                full = os.path.join(folder, name)
                arc = os.path.relpath(full, OUT).replace(os.sep, "/")
                zf.write(full, arc)
    print(f"Built {zip_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
