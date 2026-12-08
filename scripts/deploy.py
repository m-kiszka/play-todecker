"""Copy the built plugin to a Steam Deck over SSH and restart Decky Loader.

Usage (from the repository root, after `python scripts/build_plugin.py`):
    python scripts/deploy.py 192.168.31.14

You will be asked for the `deck` user's password (once for scp, once for ssh, once for sudo).
"""

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STAGE = os.path.join(ROOT, "out", "PlayTogedeck")
REMOTE_TMP = "/tmp/PlayTogedeck"
REMOTE_PLUGIN = "/home/deck/homebrew/plugins/PlayTogedeck"


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    host = f"deck@{sys.argv[1]}"
    if not os.path.isdir(STAGE):
        print("out/PlayTogedeck not found: run `python scripts/build_plugin.py` first.")
        return 1

    subprocess.run(["ssh", host, f"rm -rf {REMOTE_TMP}"], check=True)
    subprocess.run(["scp", "-r", STAGE, f"{host}:{REMOTE_TMP}"], check=True)
    remote = (
        f"sudo rm -rf {REMOTE_PLUGIN} && "
        f"sudo cp -r {REMOTE_TMP} {REMOTE_PLUGIN} && "
        f"rm -rf {REMOTE_TMP} && "
        "sudo systemctl restart plugin_loader && "
        "echo 'PlayTogedeck deployed, Decky Loader restarted.'"
    )
    subprocess.run(["ssh", "-t", host, remote], check=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
