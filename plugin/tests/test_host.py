import asyncio
import os
import tempfile
import unittest

import conftest  # noqa: F401
from fakes import FakeInstaller, FakeLauncher, FakeRunner
from playtogedeck import host as host_mod
from playtogedeck import sunshine_config
from playtogedeck.audio import AudioGuard
from playtogedeck.composite import CompositeForcer
from playtogedeck.engine import EngineError
from playtogedeck.host import HostController, HostPaths
from playtogedeck.system import CommandResult


def deck_responder(argv):
    if argv[:2] == ["pactl", "get-default-sink"]:
        return CommandResult(0, "alsa_speaker\n", "")
    if "xprop" in argv and "-set" not in argv:
        return CommandResult(0, "GAMESCOPE_COMPOSITE_FORCE:  not found.", "")
    return CommandResult(0, "", "")


async def no_sleep(_seconds):
    await asyncio.sleep(0)


class HostControllerTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = self.tmp.name
        self.paths = HostPaths(
            config_home=os.path.join(root, "config"),
            credentials_file=os.path.join(root, "settings", "credentials.json"),
            stdout_log=os.path.join(root, "sunshine-stdout.log"),
        )
        self.runner = FakeRunner(deck_responder)
        self.launcher = FakeLauncher()
        self.installer = FakeInstaller()
        self.port_busy = False
        self.now = 0.0

    def tearDown(self):
        self.tmp.cleanup()

    def make(self):
        def creds_side_effect(argv):
            # `AppRun --creds` makes Sunshine write its state file.
            if "--creds" in argv:
                os.makedirs(self.paths.sunshine_dir, exist_ok=True)
                open(self.paths.state_file, "w").close()
            return deck_responder(argv)

        self.runner._responder = creds_side_effect
        return HostController(
            installer=self.installer,
            runner=self.runner,
            launcher=self.launcher,
            composite=CompositeForcer(self.runner, "deck"),
            audio=AudioGuard(self.runner, "deck", "/run/user/1000"),
            paths=self.paths,
            user_runtime_dir="/run/user/1000",
            get_lan_ip=lambda: "192.168.31.14",
            is_port_in_use=lambda: self.port_busy,
            sleep=no_sleep,
            clock=lambda: self.now,
        )

    async def settle(self):
        for _ in range(10):
            await asyncio.sleep(0)

    async def test_start_configures_and_launches_sunshine(self):
        host = self.make()
        status = await host.start()
        self.assertEqual(status["state"], host_mod.RUNNING, status["error"])
        self.assertEqual(status["web_ui_url"], "https://192.168.31.14:47990")

        spawned = self.launcher.spawned[0]
        self.assertEqual(spawned["argv"], ["/engine/squashfs-root/AppRun", self.paths.conf_file])
        env = spawned["env"]
        self.assertEqual(env["XDG_CONFIG_HOME"], self.paths.config_home)
        self.assertEqual(env["LIBVA_DRIVERS_PATH"], "/usr/lib/dri")
        self.assertEqual(env["LIBVA_DRIVER_NAME"], "radeonsi")
        self.assertEqual(env["PULSE_SERVER"], "unix:/run/user/1000/pulse/native")
        self.assertNotIn("LD_LIBRARY_PATH", env)

        with open(self.paths.conf_file) as fh:
            conf = sunshine_config.parse(fh.read())
        self.assertEqual(conf["encoder"], "vaapi")
        self.assertEqual(conf["hevc_mode"], "1")
        self.assertEqual(conf["file_apps"], self.paths.apps_file)
        self.assertEqual(conf["csrf_allowed_origins"], "https://192.168.31.14:47990")
        self.assertTrue(os.path.exists(self.paths.apps_file))

        self.assertTrue(any("-set GAMESCOPE_COMPOSITE_FORCE 1" in c for c in self.runner.commands()))
        self.assertIsNotNone(host.credentials())

    async def test_credentials_are_created_once(self):
        host = self.make()
        await host.start()
        await host.stop()
        await host.start()
        creds_calls = [c for c in self.runner.commands() if "--creds" in c]
        self.assertEqual(len(creds_calls), 1)

    async def test_user_settings_in_conf_survive_start(self):
        os.makedirs(self.paths.sunshine_dir)
        with open(self.paths.conf_file, "w") as fh:
            fh.write("min_log_level = debug\nencoder = vulkan\n")
        await self.make().start()
        with open(self.paths.conf_file) as fh:
            conf = sunshine_config.parse(fh.read())
        self.assertEqual(conf["min_log_level"], "debug")
        self.assertEqual(conf["encoder"], "vaapi")

    async def test_start_refuses_without_engine_and_does_not_download(self):
        self.installer.installed = False
        host = self.make()
        status = await host.start()
        self.assertEqual(status["state"], host_mod.ERROR)
        self.assertIn("Download Sunshine first", status["error"])
        self.assertEqual(self.installer.install_calls, 0)
        self.assertEqual(self.launcher.spawned, [])
        self.assertEqual(self.runner.calls, [])

    async def test_install_engine_downloads_and_returns_to_idle(self):
        self.installer.installed = False
        host = self.make()
        status = await host.install_engine()
        self.assertEqual(self.installer.install_calls, 1)
        self.assertEqual(status["state"], host_mod.IDLE)
        self.assertTrue(status["engine_installed"])
        self.assertEqual(status["install_progress"], 1.0)
        self.assertEqual(self.launcher.spawned, [])
        await host.install_engine()
        self.assertEqual(self.installer.install_calls, 1)
        self.assertEqual((await host.start())["state"], host_mod.RUNNING)

    async def test_install_failure_reports_error_and_changes_nothing(self):
        self.installer.installed = False
        self.installer.fail_with = EngineError("Download failed: offline")
        host = self.make()
        status = await host.install_engine()
        self.assertEqual(status["state"], host_mod.ERROR)
        self.assertIn("offline", status["error"])
        self.assertEqual(self.launcher.spawned, [])
        self.assertEqual(self.runner.calls, [])
        self.installer.fail_with = None
        self.assertEqual((await host.install_engine())["state"], host_mod.IDLE)

    async def test_refuses_to_start_when_another_sunshine_runs(self):
        self.port_busy = True
        status = await self.make().start()
        self.assertEqual(status["state"], host_mod.ERROR)
        self.assertIn("Another Sunshine", status["error"])
        self.assertEqual(self.launcher.spawned, [])

    async def test_stop_kills_sunshine_and_restores_deck(self):
        host = self.make()
        await host.start()
        proc = self.launcher.processes[0]
        status = await host.stop()
        self.assertEqual(status["state"], host_mod.IDLE)
        self.assertTrue(proc.stopped)
        self.assertTrue(self.runner.commands()[-2].endswith("-set GAMESCOPE_COMPOSITE_FORCE 0"))
        self.assertEqual(self.runner.calls[-1]["argv"], ["pactl", "get-default-sink"])

    async def test_start_twice_launches_once(self):
        host = self.make()
        await host.start()
        await host.start()
        self.assertEqual(len(self.launcher.spawned), 1)

    async def test_restarts_after_a_crash(self):
        host = self.make()
        await host.start()
        self.launcher.processes[0].crash(11)
        await self.settle()
        self.assertEqual(len(self.launcher.spawned), 2)
        self.assertEqual(host.state, host_mod.RUNNING)

    async def test_gives_up_after_repeated_crashes_and_cleans_up(self):
        host = self.make()
        await host.start()
        for i in range(host_mod.MAX_RESTARTS + 1):
            self.launcher.processes[-1].crash(11)
            await self.settle()
        self.assertEqual(host.state, host_mod.ERROR)
        self.assertIn("keeps crashing", host.error)
        self.assertEqual(len(self.launcher.spawned), host_mod.MAX_RESTARTS + 1)
        self.assertTrue(self.runner.commands()[-2].endswith("-set GAMESCOPE_COMPOSITE_FORCE 0"))

    async def test_crashes_outside_the_window_do_not_accumulate(self):
        host = self.make()
        await host.start()
        for i in range(host_mod.MAX_RESTARTS + 2):
            self.now += host_mod.RESTART_WINDOW_SECONDS + 1
            self.launcher.processes[-1].crash(11)
            await self.settle()
        self.assertEqual(host.state, host_mod.RUNNING)

    async def test_set_credentials_rejects_invalid_input(self):
        host = self.make()
        result = await host.set_credentials("deck", "12")
        self.assertFalse(result["ok"])
        self.assertIsNone(host.credentials())

    async def test_set_credentials_while_idle_is_applied_on_next_start(self):
        host = self.make()
        await host.start()
        await host.stop()
        result = await host.set_credentials("marcin", "secret1")
        self.assertTrue(result["ok"])
        self.assertFalse(host.credentials().applied)
        await host.start()
        creds_calls = [c for c in self.runner.commands() if "--creds" in c]
        self.assertEqual(len(creds_calls), 2)
        self.assertTrue(creds_calls[-1].endswith("--creds marcin secret1"))
        self.assertTrue(host.credentials().applied)

    async def test_set_credentials_while_running_restarts_only_sunshine(self):
        host = self.make()
        await host.start()
        first = self.launcher.processes[0]
        composite_calls = sum("GAMESCOPE_COMPOSITE_FORCE" in c for c in self.runner.commands())
        result = await host.set_credentials("marcin", "secret1")
        await self.settle()
        self.assertTrue(result["ok"], result["message"])
        self.assertTrue(first.stopped)
        self.assertEqual(len(self.launcher.spawned), 2)  # restarted once, not by the crash watcher
        self.assertEqual(host.state, host_mod.RUNNING)
        self.assertTrue(self.runner.commands()[-1].endswith("--creds marcin secret1"))
        # Force Composite / audio untouched apart from the --creds call.
        self.assertEqual(sum("GAMESCOPE_COMPOSITE_FORCE" in c for c in self.runner.commands()), composite_calls)
        self.assertEqual(host.credentials().username, "marcin")
        self.assertTrue(host.credentials().applied)

    def conf(self):
        with open(self.paths.conf_file, encoding="utf-8") as fh:
            return fh.read()

    async def test_max_bitrate_defaults_to_no_cap(self):
        host = self.make()
        self.assertEqual(host.status()["max_bitrate_mbps"], 0)
        await host.start()
        self.assertIn("max_bitrate = 0", self.conf().splitlines())

    async def test_set_max_bitrate_while_idle_is_used_on_start(self):
        host = self.make()
        result = await host.set_max_bitrate(10)
        self.assertTrue(result["ok"])
        self.assertEqual(host.status()["max_bitrate_mbps"], 10)
        await host.start()
        self.assertIn("max_bitrate = 10000", self.conf().splitlines())

    async def test_set_max_bitrate_while_running_restarts_sunshine_with_new_config(self):
        host = self.make()
        await host.start()
        first = self.launcher.processes[0]
        result = await host.set_max_bitrate(20)
        await self.settle()
        self.assertTrue(result["ok"], result["message"])
        self.assertTrue(first.stopped)
        self.assertEqual(len(self.launcher.spawned), 2)
        self.assertEqual(host.state, host_mod.RUNNING)
        self.assertIn("max_bitrate = 20000", self.conf().splitlines())

    async def test_connection_mode_defaults_to_tailscale_and_direct_turns_upnp_on(self):
        host = self.make()
        self.assertEqual(host.status()["connection_mode"], "tailscale")
        await host.start()
        self.assertIn("upnp = off", self.conf().splitlines())
        first = self.launcher.processes[0]
        result = await host.set_connection_mode("direct")
        await self.settle()
        self.assertTrue(result["ok"], result["message"])
        self.assertTrue(first.stopped)
        self.assertEqual(host.connection_mode(), "direct")
        self.assertIn("upnp = on", self.conf().splitlines())
        self.assertFalse((await host.set_connection_mode("magic"))["ok"])
        self.assertEqual(host.connection_mode(), "direct")

    async def test_set_max_bitrate_rejects_unknown_values(self):
        host = self.make()
        self.assertFalse((await host.set_max_bitrate(7))["ok"])
        self.assertFalse((await host.set_max_bitrate("x"))["ok"])
        self.assertEqual(host.max_bitrate_mbps(), 0)

    async def test_pair_requires_running_host(self):
        result = await self.make().pair("1234", "Laptop")
        self.assertFalse(result["ok"])
        self.assertIn("Start hosting", result["message"])

    async def test_pair_uses_stored_credentials(self):
        seen = {}

        class FakeApi:
            def __init__(self, creds):
                seen["creds"] = creds

            def pair(self, pin, name):
                seen["args"] = (pin, name)
                return True, "Paired."

        host = self.make()
        host._api_factory = FakeApi
        await host.start()
        result = await host.pair(" 1234 ", "Laptop")
        self.assertEqual(result, {"ok": True, "message": "Paired."})
        self.assertEqual(seen["args"], ("1234", "Laptop"))
        self.assertEqual(seen["creds"].username, host.credentials().username)

    async def test_guest_status_follows_sunshine_log_and_resets_on_restart(self):
        host = self.make()
        self.assertEqual(host.status()["guests_connected"], 0)
        await host.start()
        with open(self.paths.stdout_log, "w") as fh:
            fh.write("Info: CLIENT CONNECTED\n")
        self.assertEqual(host.status()["guests_connected"], 1)
        with open(self.paths.stdout_log, "w") as fh:
            fh.write("")  # the real launcher truncates the log on restart
        self.launcher.processes[0].crash(11)
        await self.settle()
        self.assertEqual(host.status()["guests_connected"], 0)
        await host.stop()
        self.assertEqual(host.status()["guests_connected"], 0)

    async def test_api_actions_need_running_host(self):
        host = self.make()
        self.assertFalse((await host.cancel_pairing())["ok"])
        self.assertFalse((await host.unpair("u1"))["ok"])
        result = await host.clients()
        self.assertFalse(result["ok"])
        self.assertEqual(result["clients"], [])

    async def test_api_actions_are_forwarded(self):
        calls = []

        class FakeApi:
            def __init__(self, creds):
                pass

            def cancel_pending(self):
                calls.append("cancel")
                return True, "Cancelled."

            def unpair(self, uuid):
                calls.append(("unpair", uuid))
                return True, "Removed."

            def list_clients(self):
                return [{"uuid": "u1", "name": "Laptop", "enabled": True}], ""

        host = self.make()
        host._api_factory = FakeApi
        await host.start()
        self.assertEqual(await host.cancel_pairing(), {"ok": True, "message": "Cancelled."})
        self.assertEqual(await host.unpair("u1"), {"ok": True, "message": "Removed."})
        self.assertEqual((await host.clients())["clients"][0]["name"], "Laptop")
        self.assertEqual(calls, ["cancel", ("unpair", "u1")])

    async def test_start_stops_leftover_sunshine_first(self):
        host = self.make()
        markers = []

        async def fake_kill(marker):
            markers.append(marker)
            return 1

        host._kill_strays = fake_kill
        status = await host.start()
        self.assertEqual(status["state"], host_mod.RUNNING)
        self.assertEqual(markers, [self.paths.conf_file])

    async def test_stop_after_error_returns_to_idle(self):
        self.port_busy = True
        host = self.make()
        await host.start()
        self.assertEqual((await host.stop())["state"], host_mod.IDLE)


if __name__ == "__main__":
    unittest.main()
