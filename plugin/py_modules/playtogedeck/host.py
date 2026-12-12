"""Hosting state machine: install engine, configure, start/supervise Sunshine, clean up."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import socket
import time
from dataclasses import dataclass, replace
from typing import Awaitable, Callable, Dict, List, Optional

from . import credentials as creds_mod
from . import sunshine_config
from .audio import AudioGuard
from .composite import CompositeForcer
from .engine import EngineInstaller
from .guest_status import GuestLogWatcher
from .sunshine_api import SunshineApi
from .system import Launcher, ProcessHandle, Runner, clean_env, kill_strays

IDLE = "idle"
INSTALLING = "installing"
STARTING = "starting"
RUNNING = "running"
STOPPING = "stopping"
ERROR = "error"

SUNSHINE_PORT = 47989
MAX_RESTARTS = 3
RESTART_WINDOW_SECONDS = 60.0
RESTART_DELAY_SECONDS = 2.0

# Choices offered in the Quick Access Menu; 0 = no cap (Moonlight's own setting decides).
BITRATE_CHOICES_MBPS = (0, 5, 10, 15, 20, 30)

# How guests reach the host: through Tailscale (default) or straight to the public IP (Sunshine UPnP).
TAILSCALE = "tailscale"
DIRECT = "direct"
CONNECTION_MODES = (TAILSCALE, DIRECT)

log = logging.getLogger("playtogedeck")


@dataclass
class HostPaths:
    config_home: str  # passed as XDG_CONFIG_HOME; Sunshine's data lives in <config_home>/sunshine
    credentials_file: str
    stdout_log: str

    @property
    def sunshine_dir(self) -> str:
        return os.path.join(self.config_home, "sunshine")

    @property
    def conf_file(self) -> str:
        return os.path.join(self.sunshine_dir, "sunshine.conf")

    @property
    def apps_file(self) -> str:
        return os.path.join(self.sunshine_dir, "apps.json")

    @property
    def settings_file(self) -> str:
        """Plugin-side hosting options (next to the stored login)."""
        return os.path.join(os.path.dirname(self.credentials_file), "host-settings.json")

    @property
    def state_file(self) -> str:
        return os.path.join(self.sunshine_dir, "sunshine_state.json")


def lan_ip() -> str:
    """Address of the interface used for outbound traffic (no packet is sent)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))  # TEST-NET-1, never routed anywhere
            return s.getsockname()[0]
    except OSError:
        return ""


def port_in_use(port: int = SUNSHINE_PORT) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.3):
            return True
    except OSError:
        return False


class HostController:
    def __init__(
        self,
        installer: EngineInstaller,
        runner: Runner,
        launcher: Launcher,
        composite: CompositeForcer,
        audio: AudioGuard,
        paths: HostPaths,
        user_runtime_dir: str,
        get_lan_ip: Callable[[], str] = lan_ip,
        is_port_in_use: Callable[[], bool] = port_in_use,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
        api_factory: Callable[[creds_mod.Credentials], SunshineApi] = SunshineApi,
        kill_strays_fn: Callable[[str], Awaitable[int]] = kill_strays,
    ) -> None:
        self._kill_strays = kill_strays_fn
        self._installer = installer
        self._runner = runner
        self._launcher = launcher
        self._composite = composite
        self._audio = audio
        self._paths = paths
        self._user_runtime_dir = user_runtime_dir
        self._get_lan_ip = get_lan_ip
        self._is_port_in_use = is_port_in_use
        self._sleep = sleep
        self._clock = clock
        self._api_factory = api_factory

        self.state = IDLE
        self.error = ""
        self.install_progress = 0.0
        self._proc: Optional[ProcessHandle] = None
        self._monitor: Optional[asyncio.Task] = None
        self._crash_times: List[float] = []
        self._lock = asyncio.Lock()
        self._lan_ip = ""
        self._guests = GuestLogWatcher(paths.stdout_log)

    # ------------------------------------------------------------------ public API

    def status(self) -> Dict[str, object]:
        ip = self._lan_ip or self._get_lan_ip()
        return {
            "state": self.state,
            "error": self.error,
            "engine_installed": self._installer.is_installed(),
            "engine_version": self._installer.release.version,
            "install_progress": round(self.install_progress, 3),
            "lan_ip": ip,
            "web_ui_url": f"https://{ip}:{sunshine_config.WEB_UI_PORT}" if ip else "",
            "guests_connected": self._guests.poll() if self.state == RUNNING else 0,
            "max_bitrate_mbps": self.max_bitrate_mbps(),
            "bitrate_choices_mbps": list(BITRATE_CHOICES_MBPS),
            "connection_mode": self.connection_mode(),
        }

    @property
    def lan_ip(self) -> str:
        return self._lan_ip or self._get_lan_ip()

    def _load_settings(self) -> Dict[str, object]:
        try:
            with open(self._paths.settings_file, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def max_bitrate_mbps(self) -> int:
        value = self._load_settings().get("max_bitrate_mbps", 0)
        return value if value in BITRATE_CHOICES_MBPS else 0

    async def set_max_bitrate(self, mbps: int) -> Dict[str, object]:
        """Cap the stream bitrate; applied right away when Sunshine runs (restarts it), otherwise on start."""
        try:
            mbps = int(mbps)
        except (TypeError, ValueError):
            mbps = -1
        if mbps not in BITRATE_CHOICES_MBPS:
            return {"ok": False, "message": "Unsupported bitrate."}
        return await self._change_setting("max_bitrate_mbps", mbps)

    def connection_mode(self) -> str:
        value = self._load_settings().get("connection_mode", TAILSCALE)
        return value if value in CONNECTION_MODES else TAILSCALE

    async def set_connection_mode(self, mode: str) -> Dict[str, object]:
        """Tailscale or direct; applied right away when Sunshine runs (UPnP on/off restarts it)."""
        if mode not in CONNECTION_MODES:
            return {"ok": False, "message": "Unsupported connection mode."}
        if mode == self.connection_mode():
            return {"ok": True, "message": "Nothing changed."}
        return await self._change_setting("connection_mode", mode)

    async def _change_setting(self, key: str, value) -> Dict[str, object]:
        async with self._lock:
            data = self._load_settings()
            data[key] = value
            os.makedirs(os.path.dirname(self._paths.settings_file), exist_ok=True)
            with open(self._paths.settings_file, "w", encoding="utf-8") as fh:
                json.dump(data, fh)
            if self.state != RUNNING:
                return {"ok": True, "message": "Saved. Used when hosting starts."}
            error = await self._restart_sunshine_locked(write_config=True)
            if error:
                return {"ok": False, "message": error}
            return {"ok": True, "message": "Saved and applied. Sunshine restarted - A guest who was playing presses Play again."}

    def credentials(self) -> Optional[creds_mod.Credentials]:
        return creds_mod.load(self._paths.credentials_file)

    async def install_engine(self) -> Dict[str, object]:
        """Download and unpack Sunshine (separate from starting, so the user decides when ~40 MB is fetched)."""
        async with self._lock:
            if self.state not in (IDLE, ERROR) or self._installer.is_installed():
                return self.status()
            self.error = ""
            self.state = INSTALLING
            self.install_progress = 0.0
            try:
                await self._installer.install(self._on_progress)
                self.install_progress = 1.0
                self.state = IDLE
            except Exception as exc:
                log.exception("Installing Sunshine failed")
                self._set_error(str(exc) or exc.__class__.__name__)
            return self.status()

    async def start(self) -> Dict[str, object]:
        async with self._lock:
            if self.state in (RUNNING, STARTING, INSTALLING):
                return self.status()
            self.error = ""
            if not self._installer.is_installed():
                self._set_error("Download Sunshine first.")
                return self.status()
            try:
                await self._start_locked()
            except Exception as exc:  # report any failure to the UI and leave the Deck clean
                log.exception("Starting hosting failed")
                await self._cleanup()
                self._set_error(str(exc) or exc.__class__.__name__)
            return self.status()

    async def stop(self) -> Dict[str, object]:
        async with self._lock:
            if self.state in (IDLE,):
                return self.status()
            self.state = STOPPING
            await self._cleanup()
            self.state = IDLE
            self.error = ""
            return self.status()

    async def set_credentials(self, username: str, password: str) -> Dict[str, object]:
        """Store a new web UI login; applied right away when Sunshine runs, otherwise on the next start."""
        username, password = (username or "").strip(), password or ""
        error = creds_mod.validate(username, password)
        if error:
            return {"ok": False, "message": error}
        async with self._lock:
            creds_mod.save(self._paths.credentials_file, creds_mod.Credentials(username, password, applied=False))
            if self.state != RUNNING:
                return {"ok": True, "message": "Saved. Used when hosting starts."}
            # Sunshine reads credentials only at startup.
            error = await self._restart_sunshine_locked(write_config=False)
            if error:
                return {"ok": False, "message": error}
            return {"ok": True, "message": "Saved and applied (Sunshine restarted)."}

    async def _restart_sunshine_locked(self, write_config: bool) -> str:
        """Restart only the Sunshine process, keeping Force Composite and the audio sink. Returns an error or ""."""
        try:
            await self._stop_process()
            await self._ensure_credentials()
            if write_config:
                self._write_config()
            self._crash_times = []
            await self._spawn()
        except Exception as exc:
            log.exception("Restarting Sunshine failed")
            await self._cleanup()
            self._set_error(f"Could not restart Sunshine: {exc}")
            return self.error
        return ""

    def _api(self) -> Optional[SunshineApi]:
        creds = self.credentials()
        return self._api_factory(creds) if creds is not None else None

    def sunshine_api(self) -> Optional[SunshineApi]:
        """Client for the running Sunshine, or None when not hosting."""
        return self._api() if self.state == RUNNING else None

    async def _api_call(self, name: str, *args) -> Dict[str, object]:
        if self.state != RUNNING:
            return {"ok": False, "message": "Start hosting first."}
        api = self._api()
        if api is None:
            return {"ok": False, "message": "No login stored. Restart hosting."}
        ok, message = await asyncio.to_thread(getattr(api, name), *args)
        return {"ok": ok, "message": message}

    async def pair(self, pin: str, device_name: str) -> Dict[str, object]:
        """Enter the PIN Moonlight shows on the guest's PC."""
        return await self._api_call("pair", (pin or "").strip(), device_name)

    async def cancel_pairing(self) -> Dict[str, object]:
        return await self._api_call("cancel_pending")

    async def unpair(self, uuid: str) -> Dict[str, object]:
        return await self._api_call("unpair", uuid or "")

    async def clients(self) -> Dict[str, object]:
        if self.state != RUNNING:
            return {"ok": False, "message": "Start hosting to see paired devices.", "clients": []}
        api = self._api()
        if api is None:
            return {"ok": False, "message": "No login stored. Restart hosting.", "clients": []}
        clients, problem = await asyncio.to_thread(api.list_clients)
        if clients is None:
            return {"ok": False, "message": problem, "clients": []}
        return {"ok": True, "message": "", "clients": clients}

    # ------------------------------------------------------------------ internals

    async def _start_locked(self) -> None:
        # Our own Sunshine may have survived a plugin restart (Decky can kill us before _unload ends).
        strays = await self._kill_strays(self._paths.conf_file)
        if strays:
            log.warning("Stopped %d leftover Sunshine process(es)", strays)
        if self._is_port_in_use():
            raise RuntimeError(
                "Another Sunshine is already running (for example the Decky Sunshine plugin). Stop it first."
            )

        self.state = STARTING
        self._lan_ip = self._get_lan_ip()
        await self._ensure_credentials()
        self._write_config()
        await self._audio.remember()
        await self._composite.enable()
        self._crash_times = []
        await self._spawn()
        self.state = RUNNING

    def _on_progress(self, fraction: float) -> None:
        self.install_progress = fraction

    def _sunshine_env(self) -> Dict[str, str]:
        return clean_env(
            XDG_CONFIG_HOME=self._paths.config_home,
            XDG_RUNTIME_DIR=self._user_runtime_dir,
            PULSE_SERVER=f"unix:{self._user_runtime_dir}/pulse/native",
            # The AppImage bundles libva but no driver: point it at SteamOS's Mesa driver.
            LIBVA_DRIVERS_PATH="/usr/lib/dri",
            LIBVA_DRIVER_NAME="radeonsi",
        )

    async def _ensure_credentials(self) -> None:
        creds = creds_mod.load(self._paths.credentials_file)
        if creds is not None and creds.applied and os.path.exists(self._paths.state_file):
            return
        creds = creds or creds_mod.generate()
        os.makedirs(self._paths.sunshine_dir, exist_ok=True)
        result = await self._runner.run(
            [self._installer.apprun, "--creds", creds.username, creds.password],
            env=self._sunshine_env(),
            timeout=60,
        )
        if not result.ok:
            raise RuntimeError(f"Could not set Sunshine credentials: {result.stderr.strip()[-300:]}")
        creds_mod.save(self._paths.credentials_file, replace(creds, applied=True))

    def _write_config(self) -> None:
        os.makedirs(self._paths.sunshine_dir, exist_ok=True)
        with open(self._paths.apps_file, "w", encoding="utf-8") as fh:
            fh.write(sunshine_config.apps_json())
        try:
            with open(self._paths.conf_file, "r", encoding="utf-8") as fh:
                existing = fh.read()
        except OSError:
            existing = ""
        managed = sunshine_config.managed_settings(
            self._paths.apps_file,
            sunshine_config.web_ui_origins(self._lan_ip),
            self.max_bitrate_mbps(),
            upnp=self.connection_mode() == DIRECT,
        )
        with open(self._paths.conf_file, "w", encoding="utf-8") as fh:
            fh.write(sunshine_config.merge(existing, managed))

    async def _spawn(self) -> None:
        self._guests.reset()  # the launcher truncates the log on every start
        self._proc = await self._launcher.spawn(
            [self._installer.apprun, self._paths.conf_file], self._sunshine_env(), self._paths.stdout_log
        )
        log.info("Sunshine started (pid %s)", self._proc.pid)
        self._monitor = asyncio.ensure_future(self._watch(self._proc))

    async def _watch(self, proc: ProcessHandle) -> None:
        rc = await proc.wait()
        if self.state != RUNNING or proc is not self._proc:
            return  # stopped on purpose
        log.warning("Sunshine exited unexpectedly (code %s)", rc)
        now = self._clock()
        self._crash_times = [t for t in self._crash_times if now - t < RESTART_WINDOW_SECONDS] + [now]
        if len(self._crash_times) > MAX_RESTARTS:
            self._proc = None
            await self._cleanup(stop_process=False)
            self._set_error(f"Sunshine keeps crashing (last exit code {rc}). See the plugin logs.")
            return
        await self._sleep(RESTART_DELAY_SECONDS)
        if self.state != RUNNING:
            return
        try:
            await self._spawn()
        except Exception as exc:
            await self._cleanup(stop_process=False)
            self._set_error(f"Could not restart Sunshine: {exc}")

    async def _stop_process(self) -> None:
        monitor, self._monitor = self._monitor, None
        current = asyncio.current_task()
        if monitor is not None and monitor is not current and not monitor.done():
            monitor.cancel()
        proc, self._proc = self._proc, None
        if proc is not None:
            try:
                await proc.stop()
            except Exception:
                log.exception("Stopping Sunshine failed")

    async def _cleanup(self, stop_process: bool = True) -> None:
        """Leave Game Mode exactly as we found it. Safe to call more than once."""
        if stop_process:
            await self._stop_process()
        else:
            monitor, self._monitor = self._monitor, None
            if monitor is not None and monitor is not asyncio.current_task() and not monitor.done():
                monitor.cancel()
            self._proc = None
        for step in (self._composite.restore, self._audio.restore):
            try:
                await step()
            except Exception:
                log.exception("Cleanup step failed")

    def _set_error(self, message: str) -> None:
        self.state = ERROR
        self.error = message
        log.error(message)
