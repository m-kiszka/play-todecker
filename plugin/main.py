"""PlayTogedeck Decky backend: thin glue between Decky Loader and `py_modules/playtogedeck`."""

import asyncio
import os
import pwd
import shutil
import socket

import decky  # provided by Decky Loader at run time

from playtogedeck.audio import AudioGuard
from playtogedeck.composite import CompositeForcer
from playtogedeck.engine import EngineInstaller
from playtogedeck.host import TAILSCALE, HostController, HostPaths
from playtogedeck.invites import InviteManager, InviteStore
from playtogedeck.system import SubprocessLauncher, SubprocessRunner
from playtogedeck.tailscale import TailscaleInstaller, TailscaleManager, TailscalePaths


def _build_tailscale() -> TailscaleManager:
    runtime = decky.DECKY_PLUGIN_RUNTIME_DIR
    return TailscaleManager(
        installer=TailscaleInstaller(os.path.join(runtime, "engine")),
        runner=SubprocessRunner(),
        launcher=SubprocessLauncher(),
        paths=TailscalePaths(
            state_dir=os.path.join(decky.DECKY_PLUGIN_SETTINGS_DIR, "tailscale"),
            run_dir=os.path.join(runtime, "tailscale-run"),
        ),
    )


def _build_controller() -> HostController:
    user = decky.DECKY_USER
    uid = pwd.getpwnam(user).pw_uid
    user_runtime_dir = f"/run/user/{uid}"
    runner = SubprocessRunner()
    runtime = decky.DECKY_PLUGIN_RUNTIME_DIR
    paths = HostPaths(
        config_home=os.path.join(runtime, "config"),
        credentials_file=os.path.join(decky.DECKY_PLUGIN_SETTINGS_DIR, "credentials.json"),
        stdout_log=os.path.join(decky.DECKY_PLUGIN_LOG_DIR, "sunshine-stdout.log"),
    )
    return HostController(
        installer=EngineInstaller(os.path.join(runtime, "engine"), runner),
        runner=runner,
        launcher=SubprocessLauncher(),
        composite=CompositeForcer(runner, user),
        audio=AudioGuard(runner, user, user_runtime_dir),
        paths=paths,
        user_runtime_dir=user_runtime_dir,
    )


class Plugin:
    host: HostController
    tailscale: TailscaleManager
    invites: InviteManager

    async def _main(self):
        self.host = _build_controller()
        self.tailscale = _build_tailscale()
        settings = decky.DECKY_PLUGIN_SETTINGS_DIR
        self.invites = InviteManager(
            store=InviteStore(os.path.join(settings, "invites.json")),
            oauth_path=os.path.join(settings, "tailscale-oauth.json"),
            tailscale=self.tailscale,
            host=self.host,
            deck_name=socket.gethostname() or "steamdeck",
        )
        decky.logger.info("PlayTogedeck loaded")

    async def _unload(self):
        # Never leave Sunshine running or gamescope forced into composition after the plugin goes away.
        await self._stop_all()
        decky.logger.info("PlayTogedeck unloaded")

    async def _uninstall(self):
        await self._stop_all()
        shutil.rmtree(os.path.join(decky.DECKY_PLUGIN_RUNTIME_DIR, "engine"), ignore_errors=True)
        decky.logger.info("PlayTogedeck uninstalled; engine removed")

    async def _stop_all(self):
        # In parallel: Decky may not wait long for _unload.
        steps = [
            obj.stop()
            for obj in (
                getattr(self, "invites", None),
                getattr(self, "tailscale", None),
                getattr(self, "host", None),
            )
            if obj is not None
        ]
        await asyncio.gather(*steps, return_exceptions=True)

    async def _start_all(self):
        try:
            status = await self.host.start()
            if status.get("state") == "running":
                if self.host.connection_mode() == TAILSCALE:
                    await self.tailscale.start()
                self.invites.start()
            else:
                decky.logger.info("Hosting not running after start (%s): invites stay off", status.get("state"))
        except Exception:
            decky.logger.exception("Starting hosting failed")

    # ---- methods callable from the frontend -------------------------------------------

    async def get_status(self) -> dict:
        return self.host.status()

    async def download_engine(self) -> dict:
        # ~40 MB download: run it in the background and let the UI poll get_status for progress.
        self._install_task = asyncio.ensure_future(self.host.install_engine())
        await asyncio.sleep(0)
        return self.host.status()

    async def start_hosting(self) -> dict:
        self._start_task = asyncio.ensure_future(self._start_all())
        await asyncio.sleep(0)
        return self.host.status()

    async def stop_hosting(self) -> dict:
        await self.invites.stop()
        await self.tailscale.stop()
        return await self.host.stop()

    async def set_connection_mode(self, mode: str) -> dict:
        changed = mode != self.host.connection_mode()
        result = await self.host.set_connection_mode(mode)
        decky.logger.info("set_connection_mode(%s): %s", mode, result)
        if result.get("ok") and changed:
            # An open invite was made for the other mode.
            await self.invites.cancel_all()
            if self.host.status().get("state") == "running":
                if mode == TAILSCALE:
                    await self.tailscale.start()
                else:
                    await self.tailscale.stop()
        return result

    async def get_credentials(self) -> dict:
        creds = self.host.credentials()
        if creds is None:
            return {"username": "", "password": ""}
        return {"username": creds.username, "password": creds.password}

    async def set_max_bitrate(self, mbps: int) -> dict:
        result = await self.host.set_max_bitrate(mbps)
        decky.logger.info("set_max_bitrate(%s): %s", mbps, result)
        return result

    async def set_credentials(self, username: str, password: str) -> dict:
        result = await self.host.set_credentials(username, password)
        decky.logger.info("set_credentials(%s): %s", username, result)
        return result

    async def pair_guest(self, pin: str, name: str) -> dict:
        decky.logger.info("pair_guest called (name=%r, pin length %d)", name, len(pin or ""))
        try:
            result = await self.host.pair(pin, name)
        except Exception:
            decky.logger.exception("pair_guest failed")
            return {"ok": False, "message": "Pairing crashed, see the plugin log."}
        decky.logger.info("pair_guest result: %s", result)
        return result

    async def cancel_pairing(self) -> dict:
        result = await self.host.cancel_pairing()
        decky.logger.info("cancel_pairing: %s", result)
        return result

    async def list_clients(self) -> dict:
        return await self.host.clients()

    async def unpair_client(self, uuid: str) -> dict:
        result = await self.host.unpair(uuid)
        decky.logger.info("unpair_client(%s): %s", uuid, result)
        return result

    async def get_tailscale_status(self) -> dict:
        try:
            return await self.tailscale.status()
        except Exception as exc:
            decky.logger.exception("get_tailscale_status failed")
            return {"mode": "unknown", "error": f"{exc.__class__.__name__}: {exc}"}

    async def download_tailscale(self) -> dict:
        self._ts_install_task = asyncio.ensure_future(self.tailscale.install())
        await asyncio.sleep(0)
        return await self.tailscale.status()

    async def tailscale_login(self) -> dict:
        result = await self.tailscale.login()
        decky.logger.info("tailscale_login: %s", result)
        return result

    async def tailscale_logout(self) -> dict:
        result = await self.tailscale.logout()
        decky.logger.info("tailscale_logout: %s", result)
        return result

    # ---- guest invites ---------------------------------------------------------------

    async def get_invites_status(self) -> dict:
        try:
            return await self.invites.status(self.host.status().get("lan_ip", ""))
        except Exception as exc:
            decky.logger.exception("get_invites_status failed")
            return {"error": f"{exc.__class__.__name__}: {exc}"}

    async def start_invite_setup(self) -> dict:
        return await self.invites.start_setup()

    async def stop_invite_setup(self) -> dict:
        return await self.invites.stop_setup()

    async def forget_invite_setup(self) -> dict:
        return await self.invites.forget_oauth()

    async def create_invite(self) -> dict:
        result = await self.invites.create_invite()
        decky.logger.info("create_invite: %s", result)
        return result

    async def cancel_invite(self, invite_id: str) -> dict:
        result = await self.invites.cancel_invite(invite_id)
        decky.logger.info("cancel_invite(%s): %s", invite_id, result)
        return result

    async def remove_guest(self, device_id: str) -> dict:
        result = await self.invites.remove_guest(device_id)
        decky.logger.info("remove_guest(%s): %s", device_id, result)
        return result
