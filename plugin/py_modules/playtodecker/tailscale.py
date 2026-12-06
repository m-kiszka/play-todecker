"""Tailscale on the Deck: reuse a system install (e.g. deck-tailscale) or run a plugin-managed copy.

* system mode  - a tailscaled is already listening on SYSTEM_SOCKET. The plugin only reads its status;
                 it never changes its settings or stops it.
* managed mode - nothing installed. The plugin downloads a pinned static build, runs tailscaled only
                 while hosting, and logs in with `tailscale up --json` (link + QR code shown in the QAM).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import socket
import tarfile
import time
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence

from .engine import ProgressCallback, default_download
from .system import Launcher, ProcessHandle, Runner, clean_env, kill_strays

log = logging.getLogger("playtodecker")

SYSTEM_SOCKET = "/run/tailscale/tailscaled.sock"
SYSTEM_CLI_CANDIDATES = ("/opt/tailscale/tailscale", "/usr/bin/tailscale", "/usr/sbin/tailscale")
STATUS_CACHE_SECONDS = 2.0
GUEST_TAG = "tag:playtodecker-guest"
LOGIN_TIMEOUT = "15m"


@dataclass(frozen=True)
class TailscaleRelease:
    version: str
    url: str
    sha256: str


# Same version the user's deck-tailscale install runs; checksum from pkgs.tailscale.com.
TAILSCALE = TailscaleRelease(
    version="1.106.4",
    url="https://pkgs.tailscale.com/stable/tailscale_1.106.4_amd64.tgz",
    sha256="b2ed0c7b6109669d690ceef57e9112a0fc24f45c5cafacdc2ae999a91d1050f1",
)


class TailscaleError(Exception):
    pass


# ---------------------------------------------------------------------------- parsing


def classify_peer(peer: dict) -> str:
    """direct / peer-relay / relay / idle / offline: only 'direct' is good enough for streaming."""
    if not peer.get("Online"):
        return "offline"
    if peer.get("CurAddr"):
        return "direct"
    if peer.get("PeerRelay"):
        return "peer-relay"
    if peer.get("Active") and peer.get("Relay"):
        return "relay"
    return "idle"


def parse_status(text: str) -> dict:
    """Subset of `tailscale status --json` the UI needs."""
    data = json.loads(text)
    peers: List[dict] = []
    guests: List[dict] = []
    for peer in (data.get("Peer") or {}).values():
        if not isinstance(peer, dict):
            continue
        connection = classify_peer(peer)
        tags = peer.get("Tags") or []
        if isinstance(tags, list) and GUEST_TAG in tags:
            guests.append(
                {
                    "id": str(peer.get("ID") or ""),
                    "name": (peer.get("DNSName") or "").split(".")[0] or peer.get("HostName") or "guest",
                    # The name the PC asked for; DNSName gets a "-1" suffix when an older node of the same PC exists.
                    "host_name": str(peer.get("HostName") or ""),
                    "ips": [ip for ip in (peer.get("TailscaleIPs") or []) if isinstance(ip, str)],
                    "online": bool(peer.get("Online")),
                    "connection": connection,
                }
            )
        if connection == "offline":
            continue
        name = (peer.get("DNSName") or "").split(".")[0] or peer.get("HostName") or "unknown"
        peers.append(
            {
                "name": name,
                "connection": connection,
                "address": peer.get("CurAddr") or peer.get("PeerRelay") or "",
                "relay": peer.get("Relay") or "",
                "active": bool(peer.get("Active")),
            }
        )
    order = {"direct": 0, "peer-relay": 1, "relay": 2, "idle": 3}
    peers.sort(key=lambda p: (not p["active"], order.get(p["connection"], 9), p["name"]))
    ips = [ip for ip in (data.get("TailscaleIPs") or []) if isinstance(ip, str)]
    self_node = data.get("Self") or {}
    return {
        "backend_state": data.get("BackendState") or "",
        "ipv4": next((ip for ip in ips if "." in ip), ""),
        "dns_name": (self_node.get("DNSName") or "").rstrip("."),
        "auth_url": data.get("AuthURL") or "",
        "peers": peers,
        "guests": sorted(guests, key=lambda g: (not g["online"], g["name"])),
    }


def parse_up_output(text: str) -> dict:
    """Merge the JSON blocks `tailscale up --json` prints (first AuthURL+QR, later BackendState/Error)."""
    decoder = json.JSONDecoder()
    merged: dict = {}
    index = 0
    while True:
        start = text.find("{", index)
        if start < 0:
            break
        try:
            obj, end = decoder.raw_decode(text, start)
        except ValueError:
            index = start + 1
            continue
        if isinstance(obj, dict):
            merged.update(obj)
        index = end
    return merged


# ---------------------------------------------------------------------------- installer


class TailscaleInstaller:
    MARKER = ".installed"
    BINARIES = ("tailscale", "tailscaled")

    def __init__(
        self,
        base_dir: str,
        release: TailscaleRelease = TAILSCALE,
        download: Callable[[str, str, Optional[ProgressCallback]], str] = default_download,
    ) -> None:
        self._base_dir = base_dir
        self.release = release
        self._download = download

    @property
    def install_dir(self) -> str:
        return os.path.join(self._base_dir, f"tailscale-{self.release.version}")

    @property
    def cli(self) -> str:
        return os.path.join(self.install_dir, "tailscale")

    @property
    def daemon(self) -> str:
        return os.path.join(self.install_dir, "tailscaled")

    def is_installed(self) -> bool:
        try:
            with open(os.path.join(self.install_dir, self.MARKER), "r", encoding="utf-8") as fh:
                ok = fh.read().strip() == self.release.sha256
        except OSError:
            return False
        return ok and os.path.exists(self.cli) and os.path.exists(self.daemon)

    async def install(self, progress: Optional[ProgressCallback] = None) -> None:
        if self.is_installed():
            return
        shutil.rmtree(self.install_dir, ignore_errors=True)
        os.makedirs(self.install_dir, exist_ok=True)
        archive = os.path.join(self.install_dir, "tailscale.tgz")
        try:
            sha = await asyncio.to_thread(self._download, self.release.url, archive, progress)
        except Exception as exc:
            shutil.rmtree(self.install_dir, ignore_errors=True)
            raise TailscaleError(f"Download failed: {exc}") from exc
        if sha.lower() != self.release.sha256.lower():
            shutil.rmtree(self.install_dir, ignore_errors=True)
            raise TailscaleError("Downloaded Tailscale does not match the expected checksum.")
        try:
            await asyncio.to_thread(self._extract, archive)
        except Exception as exc:
            shutil.rmtree(self.install_dir, ignore_errors=True)
            raise TailscaleError(f"Unpacking Tailscale failed: {exc}") from exc
        os.remove(archive)
        with open(os.path.join(self.install_dir, self.MARKER), "w", encoding="utf-8") as fh:
            fh.write(self.release.sha256)
        self._remove_other_versions()

    def _extract(self, archive: str) -> None:
        """Copy only the two binaries out of the archive (no path from the archive is trusted)."""
        found = set()
        with tarfile.open(archive, "r:gz") as tar:
            for member in tar.getmembers():
                name = os.path.basename(member.name)
                if member.isfile() and name in self.BINARIES and name not in found:
                    source = tar.extractfile(member)
                    if source is None:
                        continue
                    target = os.path.join(self.install_dir, name)
                    with source, open(target, "wb") as out:
                        shutil.copyfileobj(source, out)
                    os.chmod(target, 0o755)
                    found.add(name)
        missing = set(self.BINARIES) - found
        if missing:
            raise TailscaleError(f"archive is missing {', '.join(sorted(missing))}")

    def _remove_other_versions(self) -> None:
        current = os.path.basename(self.install_dir)
        try:
            entries = os.listdir(self._base_dir)
        except OSError:
            return
        for name in entries:
            if name.startswith("tailscale-") and name != current:
                shutil.rmtree(os.path.join(self._base_dir, name), ignore_errors=True)


# ---------------------------------------------------------------------------- manager


def socket_alive(path: str) -> bool:
    if not os.path.exists(path):
        return False
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(0.5)
            s.connect(path)
        return True
    except OSError:
        return False


@dataclass
class TailscalePaths:
    state_dir: str  # persistent: login survives plugin updates (settings dir)
    run_dir: str  # socket + logs of the managed daemon

    @property
    def socket(self) -> str:
        return os.path.join(self.run_dir, "tailscaled.sock")

    @property
    def state_file(self) -> str:
        return os.path.join(self.state_dir, "tailscaled.state")

    @property
    def daemon_log(self) -> str:
        return os.path.join(self.run_dir, "tailscaled.log")

    @property
    def login_log(self) -> str:
        return os.path.join(self.run_dir, "login.log")


class TailscaleManager:
    def __init__(
        self,
        installer: TailscaleInstaller,
        runner: Runner,
        launcher: Launcher,
        paths: TailscalePaths,
        system_socket: str = SYSTEM_SOCKET,
        system_cli_candidates: Sequence[str] = SYSTEM_CLI_CANDIDATES,
        is_socket_alive: Callable[[str], bool] = socket_alive,
        sleep: Callable[[float], "asyncio.Future"] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
        kill_strays_fn: Callable[[str], "asyncio.Future"] = kill_strays,
    ) -> None:
        self._installer = installer
        self._kill_strays = kill_strays_fn
        self._runner = runner
        self._launcher = launcher
        self._paths = paths
        self._system_socket = system_socket
        self._system_cli_candidates = system_cli_candidates
        self._is_socket_alive = is_socket_alive
        self._sleep = sleep
        self._clock = clock

        self.installing = False
        self.install_progress = 0.0
        self.error = ""
        self._daemon: Optional[ProcessHandle] = None
        self._login: Optional[ProcessHandle] = None
        self._cache: Optional[dict] = None
        self._cache_time = 0.0
        self._lock = asyncio.Lock()

    # ---------------------------------------------------------------- mode / paths

    def _system_cli(self) -> Optional[str]:
        return next((p for p in self._system_cli_candidates if os.path.exists(p)), None)

    def mode(self) -> str:
        if self._daemon is None and self._system_cli() and self._is_socket_alive(self._system_socket):
            return "system"
        return "managed"

    def _cli_argv(self) -> Optional[List[str]]:
        if self.mode() == "system":
            return [self._system_cli(), "--socket", self._system_socket]
        if not self._installer.is_installed():
            return None
        return [self._installer.cli, "--socket", self._paths.socket]

    def _daemon_running(self) -> bool:
        return self._daemon is not None

    # ---------------------------------------------------------------- status

    async def status(self) -> Dict[str, object]:
        now = self._clock()
        if self._cache is not None and now - self._cache_time < STATUS_CACHE_SECONDS:
            return self._cache
        mode = self.mode()
        result: Dict[str, object] = {
            "mode": mode,
            "installed": mode == "system" or self._installer.is_installed(),
            "version": self._installer.release.version,
            "installing": self.installing,
            "install_progress": round(self.install_progress, 3),
            "running": mode == "system" or self._daemon_running(),
            "backend_state": "",
            "ipv4": "",
            "dns_name": "",
            "peers": [],
            "guests": [],
            "login_url": "",
            "login_qr": "",
            "error": self.error,
        }
        argv = self._cli_argv()
        if argv is not None and result["running"]:
            res = await self._runner.run(argv + ["status", "--json"], env=clean_env(), timeout=5)
            # `status` exits 1 while logged out but still prints JSON.
            try:
                result.update(parse_status(res.stdout))
            except ValueError:
                if not result["error"]:
                    result["error"] = (res.stderr or res.stdout).strip()[-200:]
        if mode == "managed":
            login = self._login_output()
            if result["backend_state"] in ("NeedsLogin", "NoState", "") and login.get("AuthURL"):
                result["login_url"] = login["AuthURL"]
                result["login_qr"] = login.get("QR", "")
            if login.get("Error") and not result["error"]:
                result["error"] = login["Error"]
        self._cache, self._cache_time = result, now
        return result

    def _invalidate(self) -> None:
        self._cache = None

    def _login_output(self) -> dict:
        try:
            with open(self._paths.login_log, "r", encoding="utf-8", errors="replace") as fh:
                return parse_up_output(fh.read())
        except OSError:
            return {}

    # ---------------------------------------------------------------- actions

    async def install(self) -> Dict[str, object]:
        async with self._lock:
            if self.installing or self._installer.is_installed():
                return {"ok": True, "message": "Tailscale is ready."}
            self.installing, self.install_progress, self.error = True, 0.0, ""
            self._invalidate()
            try:
                await self._installer.install(self._on_progress)
                self.install_progress = 1.0
                return {"ok": True, "message": "Tailscale downloaded."}
            except Exception as exc:
                log.exception("Installing Tailscale failed")
                self.error = str(exc) or exc.__class__.__name__
                return {"ok": False, "message": self.error}
            finally:
                self.installing = False
                self._invalidate()

    def _on_progress(self, fraction: float) -> None:
        self.install_progress = fraction
        self._invalidate()

    async def start(self) -> None:
        """Called when hosting starts. Managed mode only; never raises (hosting works on the LAN without it)."""
        async with self._lock:
            self._invalidate()
            if self.mode() == "system" or self._daemon is not None or not self._installer.is_installed():
                return
            self.error = ""
            try:
                os.makedirs(self._paths.state_dir, exist_ok=True)
                os.makedirs(self._paths.run_dir, exist_ok=True)
                # A tailscaled we started before a plugin restart would hold our socket, and the
                # --cleanup below would strip its address: stop it first.
                strays = await self._kill_strays(f"--socket={self._paths.socket}")
                if strays:
                    log.warning("Stopped %d leftover tailscaled process(es)", strays)
                await self._runner.run([self._installer.daemon, "--cleanup"], env=clean_env(), timeout=30)
                self._daemon = await self._launcher.spawn(
                    [
                        self._installer.daemon,
                        f"--state={self._paths.state_file}",
                        f"--socket={self._paths.socket}",
                        f"--statedir={self._paths.state_dir}",
                    ],
                    clean_env(),
                    self._paths.daemon_log,
                )
                exited = asyncio.ensure_future(self._daemon.wait())
                try:
                    for _ in range(50):  # up to ~10 s for the socket to appear
                        await asyncio.sleep(0)
                        if exited.done():
                            raise TailscaleError(f"tailscaled exited with code {exited.result()} (see tailscaled.log).")
                        if self._is_socket_alive(self._paths.socket):
                            break
                        await self._sleep(0.2)
                    else:
                        raise TailscaleError("tailscaled did not start (see tailscaled.log).")
                finally:
                    exited.cancel()
                log.info("Managed tailscaled started (pid %s)", self._daemon.pid)
            except Exception as exc:
                log.exception("Starting Tailscale failed")
                self.error = f"Tailscale: {exc}"
                await self._stop_locked()

    async def stop(self) -> None:
        async with self._lock:
            await self._stop_locked()

    async def _stop_locked(self) -> None:
        self._invalidate()
        for attr in ("_login", "_daemon"):
            proc = getattr(self, attr)
            setattr(self, attr, None)
            if proc is not None:
                try:
                    await proc.stop()
                except Exception:
                    log.exception("Stopping %s failed", attr)
        if self._installer.is_installed() and self.mode() == "managed":
            try:
                await self._runner.run([self._installer.daemon, "--cleanup"], env=clean_env(), timeout=30)
            except Exception:
                log.exception("tailscaled --cleanup failed")

    async def login(self) -> Dict[str, object]:
        """Start `tailscale up --json`; the UI polls status() for the link / QR code."""
        if self.mode() == "system":
            return {"ok": False, "message": "Tailscale is managed outside the plugin. Log in there."}
        if self._daemon is None:
            return {"ok": False, "message": "Start hosting first."}
        async with self._lock:
            if self._login is not None:
                await self._login.stop()
            try:
                os.remove(self._paths.login_log)
            except OSError:
                pass
            self._login = await self._launcher.spawn(
                [self._installer.cli, "--socket", self._paths.socket, "up", "--json", f"--timeout={LOGIN_TIMEOUT}"],
                clean_env(),
                self._paths.login_log,
            )
            self._invalidate()
        return {"ok": True, "message": "Scan the QR code with your phone to log in."}

    async def logout(self) -> Dict[str, object]:
        argv = self._cli_argv()
        if self.mode() == "system":
            return {"ok": False, "message": "Tailscale is managed outside the plugin."}
        if argv is None or self._daemon is None:
            return {"ok": False, "message": "Start hosting first."}
        res = await self._runner.run(argv + ["logout"], env=clean_env(), timeout=30)
        self._invalidate()
        if not res.ok:
            return {"ok": False, "message": (res.stderr or res.stdout).strip()[-200:] or "Logout failed."}
        return {"ok": True, "message": "Logged out of Tailscale."}
