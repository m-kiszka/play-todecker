"""PlayTodecker Decky backend: thin glue between Decky Loader and `py_modules/playtodecker`."""

import asyncio
import os
import pwd
import shutil

import decky  # provided by Decky Loader at run time

from playtodecker.audio import AudioGuard
from playtodecker.composite import CompositeForcer
from playtodecker.engine import EngineInstaller
from playtodecker.host import HostController, HostPaths
from playtodecker.system import SubprocessLauncher, SubprocessRunner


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

    async def _main(self):
        self.host = _build_controller()
        decky.logger.info("PlayTodecker loaded")

    async def _unload(self):
        # Never leave Sunshine running or gamescope forced into composition after the plugin goes away.
        if getattr(self, "host", None) is not None:
            await self.host.stop()
        decky.logger.info("PlayTodecker unloaded")

    async def _uninstall(self):
        if getattr(self, "host", None) is not None:
            await self.host.stop()
        shutil.rmtree(os.path.join(decky.DECKY_PLUGIN_RUNTIME_DIR, "engine"), ignore_errors=True)
        decky.logger.info("PlayTodecker uninstalled; engine removed")

    # ---- methods callable from the frontend -------------------------------------------

    async def get_status(self) -> dict:
        return self.host.status()

    async def download_engine(self) -> dict:
        # ~40 MB download: run it in the background and let the UI poll get_status for progress.
        self._install_task = asyncio.ensure_future(self.host.install_engine())
        await asyncio.sleep(0)
        return self.host.status()

    async def start_hosting(self) -> dict:
        self._start_task = asyncio.ensure_future(self.host.start())
        await asyncio.sleep(0)
        return self.host.status()

    async def stop_hosting(self) -> dict:
        return await self.host.stop()

    async def get_credentials(self) -> dict:
        creds = self.host.credentials()
        if creds is None:
            return {"username": "", "password": ""}
        return {"username": creds.username, "password": creds.password}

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
