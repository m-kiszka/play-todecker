import asyncio
import json
import os
import tempfile
import unittest
import urllib.parse

import conftest  # noqa: F401
from playtogedeck import tailscale_api
from playtogedeck.invites import InviteManager, InviteStore, build_link, normalize_ip, pairing_name
from playtogedeck.setup_server import SetupServer
from playtogedeck.tailscale import GUEST_TAG, parse_status
from playtogedeck.tailscale_api import OAuthClient, TailscaleApi, TailscaleApiError


class ApiTransport:
    def __init__(self, token_status=200):
        self.token_status = token_status
        self.calls = []
        self.keys = {}

    def __call__(self, method, url, headers, body):
        self.calls.append((method, url, headers, body))
        if url.endswith("/oauth/token"):
            if self.token_status != 200:
                return self.token_status, '{"message":"invalid client"}'
            return 200, json.dumps({"access_token": "tok", "expires_in": 3600})
        if method == "POST" and url.endswith("/tailnet/-/keys"):
            n = len(self.keys) + 1
            self.keys[f"k{n}"] = json.loads(body)
            return 200, json.dumps({"id": f"k{n}", "key": f"tskey-auth-k{n}-secret", "expires": "2026-12-07T00:00:00Z"})
        if method == "DELETE":
            return 200, ""
        return 404, ""


class TailscaleApiTest(unittest.TestCase):
    def test_token_is_fetched_once_and_key_request_is_correct(self):
        t = ApiTransport()
        api = TailscaleApi(OAuthClient("id1", "sec1"), t, clock=lambda: 1000.0)
        key = api.create_auth_key(GUEST_TAG, 86400, "PlayTogedeck invite")
        api.delete_key(key["id"])
        api.delete_device("nABCCNTRL")
        token_calls = [c for c in t.calls if c[1].endswith("/oauth/token")]
        self.assertEqual(len(token_calls), 1)
        self.assertEqual(urllib.parse.parse_qs(token_calls[0][3].decode()), {"client_id": ["id1"], "client_secret": ["sec1"]})
        create = t.keys["k1"]["capabilities"]["devices"]["create"]
        self.assertEqual(create, {"reusable": False, "ephemeral": False, "preauthorized": True, "tags": [GUEST_TAG]})
        self.assertEqual(t.keys["k1"]["expirySeconds"], 86400)
        self.assertEqual(key["key"], "tskey-auth-k1-secret")
        self.assertEqual(t.calls[-1][0:2], ("DELETE", "https://api.tailscale.com/api/v2/device/nABCCNTRL"))
        self.assertEqual(t.calls[-1][2]["Authorization"], "Bearer tok")

    def test_bad_credentials(self):
        api = TailscaleApi(OAuthClient("id", "bad"), ApiTransport(token_status=401))
        with self.assertRaises(TailscaleApiError) as ctx:
            api.verify()
        self.assertIn("rejected", str(ctx.exception))

    def test_client_file_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "o.json")
            self.assertIsNone(tailscale_api.load_client(path))
            tailscale_api.save_client(path, OAuthClient("a", "b"))
            self.assertEqual(tailscale_api.load_client(path), OAuthClient("a", "b"))


class HelpersTest(unittest.TestCase):
    def test_build_link(self):
        link = build_link("tskey-auth-x", "100.71.149.85", "0042", "steamdeck")
        self.assertTrue(link.startswith("playtogedeck://join?"))
        q = urllib.parse.parse_qs(urllib.parse.urlparse(link).query)
        self.assertEqual(q, {"v": ["1"], "host": ["100.71.149.85"], "pin": ["0042"], "name": ["steamdeck"], "key": ["tskey-auth-x"]})

    def test_normalize_ip(self):
        self.assertEqual(normalize_ip("::ffff:100.1.2.3"), "100.1.2.3")
        self.assertEqual(normalize_ip("[fd7a::1]"), "fd7a::1")

    def test_parse_status_lists_guests(self):
        status = {
            "BackendState": "Running",
            "TailscaleIPs": ["100.71.149.85"],
            "Peer": {
                "a": {"ID": "nG1", "DNSName": "ptd-guest-v16-1.tail.ts.net.", "HostName": "ptd-guest-v16", "Tags": [GUEST_TAG], "TailscaleIPs": ["100.123.153.48"], "Online": True, "CurAddr": "1.2.3.4:41641"},
                "b": {"ID": "nG2", "HostName": "old-guest", "Tags": [GUEST_TAG], "Online": False},
                "c": {"ID": "nL", "DNSName": "v16.tail.ts.net.", "Online": True},
            },
        }
        guests = parse_status(json.dumps(status))["guests"]
        self.assertEqual([(g["id"], g["name"], g["online"], g["connection"]) for g in guests],
                         [("nG1", "ptd-guest-v16-1", True, "direct"), ("nG2", "old-guest", False, "offline")])
        self.assertEqual(pairing_name(guests[0]), "ptd-guest-v16")  # same PC rejoined: suffix ignored
        self.assertEqual(guests[0]["ips"], ["100.123.153.48"])


class FakeTailscale:
    def __init__(self):
        self.st = {"ipv4": "100.71.149.85", "backend_state": "Running", "guests": []}

    async def status(self):
        return self.st


class FakeSunshine:
    def __init__(self):
        self.pending = []
        self.answers = []
        self.result = (True, "Paired.")
        self.clients = []
        self.unpaired = []

    def list_clients(self):
        return list(self.clients), ""

    def unpair(self, uuid):
        self.unpaired.append(uuid)
        self.clients = [c for c in self.clients if c["uuid"] != uuid]
        return True, "Device removed."

    def pending_pairings(self):
        return self.pending, ""

    def answer_pairing(self, pairing_id, pin, name):
        self.answers.append((pairing_id, pin, name))
        if self.result[0]:
            self.clients.append({"uuid": f"NEW{len(self.answers)}", "name": name, "enabled": True})
        return self.result


class FakeHost:
    def __init__(self):
        self.sunshine = FakeSunshine()
        self.running = True
        self.mode = "tailscale"
        self.lan_ip = "192.168.31.14"

    @property
    def state(self):
        return "running" if self.running else "idle"

    def connection_mode(self):
        return self.mode

    def sunshine_api(self):
        return self.sunshine if self.running else None


class FakeSetup:
    active = False
    port = 47970
    code = ""

    def seconds_left(self):
        return 0

    async def stop(self):
        pass


class InviteManagerTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.oauth = os.path.join(self.tmp.name, "oauth.json")
        self.store = InviteStore(os.path.join(self.tmp.name, "invites.json"))
        self.transport = ApiTransport()
        self.ts = FakeTailscale()
        self.host = FakeHost()
        self.now = 1000.0
        self.mgr = InviteManager(
            self.store, self.oauth, self.ts, self.host, "steamdeck",
            api_factory=lambda c: TailscaleApi(c, self.transport, clock=lambda: self.now),
            setup_server=FakeSetup(),
            clock=lambda: self.now,
        )

    def tearDown(self):
        self.tmp.cleanup()

    async def test_needs_setup_first(self):
        self.assertFalse((await self.mgr.create_invite())["ok"])
        self.assertFalse((await self.mgr.status("192.168.31.14"))["configured"])

    async def test_save_oauth_verifies_before_storing(self):
        self.transport.token_status = 401
        ok, _ = await self.mgr._save_oauth("id", "bad")
        self.assertFalse(ok)
        self.assertFalse(self.mgr.configured())
        self.transport.token_status = 200
        ok, _ = await self.mgr._save_oauth("id", "good")
        self.assertTrue(ok)
        self.assertTrue(self.mgr.configured())

    async def test_create_replaces_previous_invite_and_cancel_revokes(self):
        tailscale_api.save_client(self.oauth, OAuthClient("id", "s"))
        self.assertTrue((await self.mgr.create_invite())["ok"])
        self.assertTrue((await self.mgr.create_invite())["ok"])
        invites = (await self.mgr.status(""))["invites"]
        self.assertEqual(len(invites), 1)
        self.assertIn("key=tskey-auth-k2-secret", invites[0]["link"])
        self.assertIn("host=100.71.149.85", invites[0]["link"])
        deletes = [c[1] for c in self.transport.calls if c[0] == "DELETE"]
        self.assertEqual(deletes, ["https://api.tailscale.com/api/v2/tailnet/-/keys/k1"])
        await self.mgr.cancel_invite(invites[0]["id"])
        self.assertEqual((await self.mgr.status(""))["invites"], [])
        self.assertTrue(self.transport.calls[-1][1].endswith("/keys/k2"))

    async def test_expired_invites_disappear(self):
        tailscale_api.save_client(self.oauth, OAuthClient("id", "s"))
        await self.mgr.create_invite()
        self.now += 15 * 60 + 1
        self.assertEqual((await self.mgr.status(""))["invites"], [])

    async def test_guest_that_joined_in_time_can_pair_a_bit_later(self):
        tailscale_api.save_client(self.oauth, OAuthClient("id", "s"))
        await self.mgr.create_invite()
        self.ts.st["guests"] = [{"id": "nG1", "host_name": "ptd-guest-v16", "ips": ["100.1.1.2"], "online": True}]
        self.host.sunshine.pending = [{"id": "b" * 32, "address": "100.1.1.2"}]
        self.now += 15 * 60 + 60 * 60 + 1  # link and grace period over
        self.assertFalse(await self.mgr.approve_pending())
        await self.mgr.create_invite()
        self.now += 15 * 60 + 30 * 60  # link expired, still within the grace period
        self.assertEqual((await self.mgr.status(""))["invites"], [])
        self.assertTrue(await self.mgr.approve_pending())

    async def test_cannot_invite_when_tailscale_is_down(self):
        tailscale_api.save_client(self.oauth, OAuthClient("id", "s"))
        self.ts.st = {"ipv4": "", "backend_state": "NeedsLogin", "guests": []}
        self.assertFalse((await self.mgr.create_invite())["ok"])

    async def test_auto_approves_only_guest_devices_with_the_invite_pin(self):
        tailscale_api.save_client(self.oauth, OAuthClient("id", "s"))
        await self.mgr.create_invite()
        pin = self.store.load()[0].pin
        self.ts.st["guests"] = [{"id": "nG1", "name": "ptd-guest-v16-1", "host_name": "ptd-guest-v16", "ips": ["100.123.153.48"], "online": True}]
        self.host.sunshine.pending = [
            {"id": "a" * 32, "address": "192.168.31.66"},  # LAN device paired by hand: not ours
            {"id": "b" * 32, "address": "::ffff:100.123.153.48"},
        ]
        self.host.sunshine.clients = [
            {"uuid": "OLD", "name": "ptd-guest-v16", "enabled": True},  # stale pairing of the same PC
            {"uuid": "TV", "name": "Living room", "enabled": True},
        ]
        self.mgr._pairings.add({"OLD"})  # made by the plugin for this guest earlier
        self.assertTrue(await self.mgr.approve_pending())
        self.assertEqual(self.host.sunshine.answers, [("b" * 32, pin, "ptd-guest-v16")])
        self.assertEqual(self.host.sunshine.unpaired, ["OLD"])
        self.assertEqual(self.mgr._pairings.load(), {"NEW1"})  # the new pairing is remembered, the old one dropped
        self.assertEqual(self.store.load(), [])  # invite consumed
        self.assertIn("paired", self.mgr.last_event)
        self.assertFalse(await self.mgr.approve_pending())  # nothing open any more

    async def test_guest_cannot_unpair_devices_it_is_named_after(self):
        tailscale_api.save_client(self.oauth, OAuthClient("id", "s"))
        await self.mgr.create_invite()
        # A guest that calls itself like the host's own Moonlight device.
        self.ts.st["guests"] = [{"id": "nG1", "name": "Living room", "host_name": "Living room", "ips": ["100.1.1.9"], "online": True}]
        self.host.sunshine.pending = [{"id": "b" * 32, "address": "100.1.1.9"}]
        self.host.sunshine.clients = [{"uuid": "TV", "name": "Living room", "enabled": True}]
        self.host.sunshine.result = (False, "Wrong PIN.")
        self.assertFalse(await self.mgr.approve_pending())
        self.assertEqual(self.host.sunshine.unpaired, [])
        self.assertTrue((await self.mgr.remove_guest("nG1"))["ok"])
        self.assertEqual(self.host.sunshine.unpaired, [])

    async def test_failed_auto_pairing_keeps_invite(self):
        tailscale_api.save_client(self.oauth, OAuthClient("id", "s"))
        await self.mgr.create_invite()
        self.ts.st["guests"] = [{"id": "nG1", "ips": ["100.123.153.48"], "online": True}]
        self.host.sunshine.pending = [{"id": "b" * 32, "address": "100.123.153.48"}]
        self.host.sunshine.result = (False, "Pairing failed.")
        self.assertFalse(await self.mgr.approve_pending())
        self.assertEqual(len(self.store.load()), 1)
        self.assertIn("failed", self.mgr.last_event)

    async def test_no_approval_without_invite_or_hosting(self):
        self.host.sunshine.pending = [{"id": "b" * 32, "address": "100.123.153.48"}]
        self.assertFalse(await self.mgr.approve_pending())
        self.assertEqual(self.host.sunshine.answers, [])

    async def test_remove_guest_also_unpairs_it(self):
        tailscale_api.save_client(self.oauth, OAuthClient("id", "s"))
        self.ts.st["guests"] = [{"id": "nG1", "name": "ptd-guest-v16", "ips": ["100.123.153.48"], "online": True}]
        self.host.sunshine.clients = [
            {"uuid": "G", "name": "ptd-guest-v16", "enabled": True},
            {"uuid": "TV", "name": "Living room", "enabled": True},
        ]
        self.mgr._pairings.add({"G"})
        self.assertTrue((await self.mgr.remove_guest("nG1"))["ok"])
        self.assertTrue(self.transport.calls[-1][1].endswith("/device/nG1"))
        self.assertEqual(self.host.sunshine.unpaired, ["G"])
        self.assertEqual(self.mgr._pairings.load(), set())

    async def test_removing_old_node_of_rejoined_pc_keeps_its_pairing(self):
        tailscale_api.save_client(self.oauth, OAuthClient("id", "s"))
        self.ts.st["guests"] = [
            {"id": "nOld", "name": "ptd-guest-v16", "host_name": "ptd-guest-v16", "ips": ["100.1.1.1"], "online": False},
            {"id": "nNew", "name": "ptd-guest-v16-1", "host_name": "ptd-guest-v16", "ips": ["100.1.1.2"], "online": True},
        ]
        self.host.sunshine.clients = [{"uuid": "G", "name": "ptd-guest-v16", "enabled": True}]
        self.mgr._pairings.add({"G"})
        self.assertTrue((await self.mgr.remove_guest("nOld"))["ok"])
        self.assertEqual(self.host.sunshine.unpaired, [])

    async def test_remove_guest_while_not_hosting(self):
        tailscale_api.save_client(self.oauth, OAuthClient("id", "s"))
        self.host.running = False
        self.assertTrue((await self.mgr.remove_guest("nG1"))["ok"])


class SetupServerTest(unittest.IsolatedAsyncioTestCase):
    async def request(self, port, method="GET", form=None):
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        body = urllib.parse.urlencode(form or {}).encode()
        head = f"{method} / HTTP/1.1\r\nHost: x\r\n"
        if method == "POST":
            head += f"Content-Type: application/x-www-form-urlencoded\r\nContent-Length: {len(body)}\r\n"
        writer.write(head.encode() + b"\r\n" + (body if method == "POST" else b""))
        await writer.drain()
        data = await reader.read()
        writer.close()
        return data.decode()

    async def test_form_flow(self):
        received = []

        async def on_submit(cid, secret):
            received.append((cid, secret))
            return True, "Saved."

        server = SetupServer(on_submit, port=0, bind="127.0.0.1")
        code = await server.start()
        port = server.port
        self.assertIn("OAuth client ID", await self.request(port))
        wrong = await self.request(port, "POST", {"code": "000000" if code != "000000" else "111111", "client_id": "a", "client_secret": "b"})
        self.assertIn("Wrong code", wrong)
        ok = await self.request(port, "POST", {"code": code, "client_id": "cid", "client_secret": "sec"})
        self.assertIn("Saved.", ok)
        self.assertEqual(received, [("cid", "sec")])
        self.assertFalse(server.active)  # closes after success

    async def test_closes_after_too_many_wrong_codes(self):
        async def on_submit(cid, secret):
            return True, "Saved."

        server = SetupServer(on_submit, port=0, bind="127.0.0.1")
        code = await server.start()
        port = server.port
        bad = "000000" if code != "000000" else "111111"
        for _ in range(5):
            await self.request(port, "POST", {"code": bad, "client_id": "a", "client_secret": "b"})
        self.assertFalse(server.active)

    async def test_expires(self):
        now = [0.0]

        async def on_submit(cid, secret):
            return True, ""

        server = SetupServer(on_submit, port=0, bind="127.0.0.1", ttl_seconds=10, clock=lambda: now[0])
        await server.start()
        self.assertTrue(server.active)
        now[0] = 11
        self.assertFalse(server.active)


if __name__ == "__main__":
    unittest.main()
