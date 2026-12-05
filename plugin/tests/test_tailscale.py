import asyncio
import hashlib
import io
import json
import os
import tarfile
import tempfile
import unittest

import conftest  # noqa: F401
from fakes import FakeLauncher, FakeRunner
from playtodecker.system import CommandResult
from playtodecker.tailscale import (
    TailscaleError,
    TailscaleInstaller,
    TailscaleManager,
    TailscalePaths,
    TailscaleRelease,
    classify_peer,
    parse_status,
    parse_up_output,
)

STATUS = {
    "BackendState": "Running",
    "AuthURL": "",
    "TailscaleIPs": ["100.71.149.85", "fd7a:115c:a1e0::762c:9556"],
    "Self": {"DNSName": "steamdeck.tail61606f.ts.net."},
    "Peer": {
        "k1": {"DNSName": "friend-pc.tail99.ts.net.", "Online": True, "Active": True, "CurAddr": "185.1.2.3:41641", "Relay": "waw"},
        "k2": {"HostName": "phone", "DNSName": "", "Online": True, "Active": False, "CurAddr": "", "Relay": "fra"},
        "k3": {"DNSName": "laptop.x.ts.net.", "Online": True, "Active": True, "CurAddr": "", "Relay": "waw"},
        "k4": {"DNSName": "old.x.ts.net.", "Online": False},
    },
}


def make_tgz(names=("tailscale", "tailscaled"), extra=()):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name in list(names) + list(extra):
            data = f"binary {name}".encode()
            info = tarfile.TarInfo(f"tailscale_1.0_amd64/{name}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def fake_download(payload):
    def download(url, dest, progress):
        with open(dest, "wb") as fh:
            fh.write(payload)
        if progress:
            progress(1.0)
        return hashlib.sha256(payload).hexdigest()

    return download


class ParsingTest(unittest.TestCase):
    def test_parse_status(self):
        st = parse_status(json.dumps(STATUS))
        self.assertEqual(st["backend_state"], "Running")
        self.assertEqual(st["ipv4"], "100.71.149.85")
        self.assertEqual(st["dns_name"], "steamdeck.tail61606f.ts.net")
        self.assertEqual(
            [(p["name"], p["connection"]) for p in st["peers"]],
            [("friend-pc", "direct"), ("laptop", "relay"), ("phone", "idle")],
        )

    def test_classify_peer(self):
        self.assertEqual(classify_peer({"Online": True, "PeerRelay": "1.2.3.4:5:6"}), "peer-relay")
        self.assertEqual(classify_peer({"Online": False, "CurAddr": "x"}), "offline")

    def test_parse_up_output_merges_blocks(self):
        text = '{\n\t"AuthURL": "https://login.tailscale.com/a/1",\n\t"QR": "data:image/png;base64,AA",\n\t"BackendState": "NeedsLogin"\n}\nnoise\n{\n  "BackendState": "Running"\n}\n'
        out = parse_up_output(text)
        self.assertEqual(out["AuthURL"], "https://login.tailscale.com/a/1")
        self.assertEqual(out["QR"], "data:image/png;base64,AA")
        self.assertEqual(out["BackendState"], "Running")
        self.assertEqual(parse_up_output("garbage {"), {})


class InstallerTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def installer(self, payload, sha=None):
        release = TailscaleRelease("1.0", "https://example.invalid/t.tgz", sha or hashlib.sha256(payload).hexdigest())
        return TailscaleInstaller(self.tmp.name, release, fake_download(payload))

    async def test_installs_only_the_binaries(self):
        inst = self.installer(make_tgz(extra=("systemd/tailscaled.service",)))
        old = os.path.join(self.tmp.name, "tailscale-0.9")
        os.makedirs(old)
        await inst.install()
        self.assertTrue(inst.is_installed())
        self.assertEqual(sorted(os.listdir(inst.install_dir)), [".installed", "tailscale", "tailscaled"])
        self.assertFalse(os.path.exists(old))

    async def test_checksum_mismatch(self):
        inst = self.installer(make_tgz(), sha="0" * 64)
        with self.assertRaises(TailscaleError):
            await inst.install()
        self.assertFalse(os.path.exists(inst.install_dir))

    async def test_archive_without_daemon(self):
        inst = self.installer(make_tgz(names=("tailscale",)))
        with self.assertRaises(TailscaleError):
            await inst.install()
        self.assertFalse(inst.is_installed())


class FakeTsInstaller:
    def __init__(self, installed=True):
        self.installed = installed
        self.release = TailscaleRelease("1.0", "u", "s")
        self.cli = "/ts/tailscale"
        self.daemon = "/ts/tailscaled"

    def is_installed(self):
        return self.installed

    async def install(self, progress=None):
        self.installed = True


async def no_sleep(_s):
    await asyncio.sleep(0)


class ManagerTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.paths = TailscalePaths(os.path.join(self.tmp.name, "state"), os.path.join(self.tmp.name, "run"))
        self.system_cli = os.path.join(self.tmp.name, "opt-tailscale")
        self.alive = set()
        self.runner = FakeRunner(lambda argv: CommandResult(0, json.dumps(STATUS), "") if "status" in argv else CommandResult(0, "", ""))
        self.launcher = FakeLauncher()

    def tearDown(self):
        self.tmp.cleanup()

    def make(self, installed=True, system=False):
        if system:
            open(self.system_cli, "w").close()
            self.alive.add("/run/tailscale/tailscaled.sock")
        launcher = self.launcher
        alive = self.alive
        paths = self.paths
        original_spawn = launcher.spawn

        async def spawn(argv, env, log_path):
            if any(a.startswith("--socket=") for a in argv):
                alive.add(paths.socket)  # the daemon creates its socket
            return await original_spawn(argv, env, log_path)

        launcher.spawn = spawn
        self.now = 0.0
        self.strays = []

        async def fake_kill_strays(marker):
            self.strays.append(marker)
            return 0

        return TailscaleManager(
            FakeTsInstaller(installed),
            self.runner,
            launcher,
            self.paths,
            system_cli_candidates=(self.system_cli,),
            is_socket_alive=lambda p: p in alive,
            sleep=no_sleep,
            clock=lambda: self.now,
            kill_strays_fn=fake_kill_strays,
        )

    async def test_system_mode_reads_status_and_never_starts_a_daemon(self):
        ts = self.make(installed=False, system=True)
        await ts.start()
        st = await ts.status()
        self.assertEqual(st["mode"], "system")
        self.assertEqual(st["ipv4"], "100.71.149.85")
        self.assertEqual(self.launcher.spawned, [])
        self.assertEqual(self.runner.calls[-1]["argv"][:3], [self.system_cli, "--socket", "/run/tailscale/tailscaled.sock"])
        self.assertFalse((await ts.login())["ok"])
        self.assertFalse((await ts.logout())["ok"])
        await ts.stop()
        self.assertFalse(any("--cleanup" in c for c in self.runner.commands()))

    async def test_managed_start_spawns_daemon_with_own_state_and_stop_cleans_up(self):
        ts = self.make()
        await ts.start()
        argv = self.launcher.spawned[0]["argv"]
        self.assertEqual(argv[0], "/ts/tailscaled")
        self.assertIn(f"--state={self.paths.state_file}", argv)
        self.assertIn(f"--socket={self.paths.socket}", argv)
        st = await ts.status()
        self.assertEqual(st["mode"], "managed")
        self.assertTrue(st["running"])
        proc = self.launcher.processes[0]
        await ts.stop()
        self.assertTrue(proc.stopped)
        self.assertTrue(self.runner.commands()[-1].endswith("tailscaled --cleanup"))
        self.now += 10
        self.assertFalse((await ts.status())["running"])

    async def test_managed_start_stops_leftover_daemon_before_cleanup(self):
        ts = self.make()
        await ts.start()
        self.assertEqual(self.strays, [f"--socket={self.paths.socket}"])

    async def test_daemon_that_exits_right_away_is_an_error(self):
        ts = self.make()
        launcher = self.launcher
        original = launcher.spawn

        async def spawn_and_die(argv, env, log_path):
            proc = await original(argv, env, log_path)
            if argv[0].endswith("tailscaled"):
                self.alive.discard(self.paths.socket)
                proc.crash(1)  # e.g. "address already in use"
            return proc

        launcher.spawn = spawn_and_die
        await ts.start()
        self.assertIn("exited with code 1", ts.error)
        self.assertFalse((await ts.status())["running"])

    async def test_managed_without_binaries_does_nothing(self):
        ts = self.make(installed=False)
        await ts.start()
        self.assertEqual(self.launcher.spawned, [])
        st = await ts.status()
        self.assertFalse(st["installed"])
        self.assertTrue((await ts.install())["ok"])

    async def test_login_shows_link_and_qr_from_up_output(self):
        logged_out = dict(STATUS, BackendState="NeedsLogin", Peer={})
        self.runner._responder = lambda argv: CommandResult(1, json.dumps(logged_out), "") if "status" in argv else CommandResult(0, "", "")
        ts = self.make()
        self.assertFalse((await ts.login())["ok"])  # daemon not running yet
        await ts.start()
        self.assertTrue((await ts.login())["ok"])
        up = self.launcher.spawned[-1]["argv"]
        self.assertEqual(up[:4], ["/ts/tailscale", "--socket", self.paths.socket, "up"])
        self.assertIn("--json", up)
        os.makedirs(self.paths.run_dir, exist_ok=True)
        with open(self.paths.login_log, "w") as fh:
            fh.write('{"AuthURL": "https://login.tailscale.com/a/x", "QR": "data:image/png;base64,AA"}')
        self.now += 10
        st = await ts.status()
        self.assertEqual(st["login_url"], "https://login.tailscale.com/a/x")
        self.assertEqual(st["login_qr"], "data:image/png;base64,AA")

    async def test_status_is_cached(self):
        ts = self.make(system=True)
        await ts.status()
        await ts.status()
        self.assertEqual(sum("status" in c for c in self.runner.commands()), 1)


if __name__ == "__main__":
    unittest.main()
