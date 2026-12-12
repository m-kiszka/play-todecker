import os
import tempfile
import unittest
import urllib.parse

import conftest  # noqa: F401
from playtogedeck import sunshine_config
from playtogedeck.direct import NO_ROUTER, NOT_PUBLIC, PORTS_CLOSED, DirectChecker
from playtogedeck.invites import MAX_PAIRING_FAILURES, InviteManager, InviteStore
from playtogedeck.upnp import Mapping, Router, UpnpError, is_public_ipv4

from test_invites import FakeHost, FakeSetup, FakeTailscale

LOCATION = "http://192.168.31.1:5351/rootDesc.xml"
DESC = """<root><device><serviceList>
<service><serviceType>urn:schemas-upnp-org:service:Layer3Forwarding:1</serviceType><controlURL>/L3F</controlURL></service>
<service><serviceType>urn:schemas-upnp-org:service:WANIPConnection:1</serviceType><controlURL>/ctl/IPConn</controlURL></service>
</serviceList></device></root>"""


class RouterTransport:
    def __init__(self, wan="185.131.163.4", mappings=()):
        self.wan = wan
        self.mappings = list(mappings)
        self.calls = []

    def __call__(self, method, url, headers, body):
        self.calls.append((method, url, headers.get("SOAPAction", "")))
        if method == "GET":
            return 200, DESC
        action = headers["SOAPAction"]
        if action.endswith('#GetExternalIPAddress"'):
            return 200, f"<s:Envelope><u:R><NewExternalIPAddress>{self.wan}</NewExternalIPAddress></u:R></s:Envelope>"
        index = int(body.decode().split("<NewPortMappingIndex>")[1].split("<")[0])
        if index >= len(self.mappings):
            return 500, "<errorCode>713</errorCode>"
        proto, port, client = self.mappings[index]
        return 200, (
            f"<NewProtocol>{proto}</NewProtocol><NewExternalPort>{port}</NewExternalPort>"
            f"<NewInternalClient>{client}</NewInternalClient><NewInternalPort>{port}</NewInternalPort>"
            f"<NewPortMappingDescription>Sunshine</NewPortMappingDescription>"
        )


SUNSHINE = [("TCP", 47984), ("TCP", 47989), ("TCP", 48010), ("UDP", 47998), ("UDP", 47999), ("UDP", 48000)]


class UpnpTest(unittest.TestCase):
    def test_router_reads_wan_ip_and_mappings(self):
        t = RouterTransport(mappings=[("TCP", 28979, "192.168.31.234"), ("UDP", 47998, "192.168.31.14")])
        router = Router(LOCATION, t)
        self.assertEqual(router.external_ip(), "185.131.163.4")
        self.assertEqual(router.mappings(), [
            Mapping("TCP", 28979, "192.168.31.234", 28979, "Sunshine"),
            Mapping("UDP", 47998, "192.168.31.14", 47998, "Sunshine"),
        ])
        self.assertEqual(t.calls[1][1], "http://192.168.31.1:5351/ctl/IPConn")

    def test_router_without_wan_service(self):
        with self.assertRaises(UpnpError):
            Router(LOCATION, lambda *a: (200, "<root><service><serviceType>x</serviceType></service></root>"))

    def test_public_ip_check(self):
        self.assertTrue(is_public_ipv4("185.131.163.4"))
        for address in ("192.168.31.1", "10.1.2.3", "100.71.149.85", "127.0.0.1", "", "nope", "2001:db8::1"):
            self.assertFalse(is_public_ipv4(address), address)


class DirectCheckerTest(unittest.TestCase):
    def checker(self, transport, location=LOCATION):
        self.now = 0.0
        return DirectChecker(discover=lambda: location, router_factory=lambda loc: Router(loc, transport),
                             clock=lambda: self.now)

    def test_ready_when_all_sunshine_ports_point_at_the_deck(self):
        c = self.checker(RouterTransport(mappings=[(p, n, "192.168.31.14") for p, n in SUNSHINE]))
        self.assertEqual(c.check("192.168.31.14", hosting=True),
                         {"public_ip": "185.131.163.4", "ports_open": True, "ready": True, "problem": ""})

    def test_ports_missing_or_pointing_elsewhere(self):
        mappings = [(p, n, "192.168.31.14") for p, n in SUNSHINE[:-1]] + [("UDP", 48000, "192.168.31.99")]
        result = self.checker(RouterTransport(mappings=mappings)).check("192.168.31.14", hosting=True)
        self.assertEqual((result["ready"], result["problem"]), (False, PORTS_CLOSED))

    def test_not_hosting_only_reports_the_address(self):
        result = self.checker(RouterTransport()).check("192.168.31.14", hosting=False)
        self.assertEqual((result["public_ip"], result["ready"], result["problem"]), ("185.131.163.4", False, ""))

    def test_cgnat_and_no_router(self):
        self.assertEqual(self.checker(RouterTransport(wan="100.70.1.2")).check("x", True)["problem"], NOT_PUBLIC)
        self.assertEqual(self.checker(RouterTransport(), location=None).check("x", True)["problem"], NO_ROUTER)

    def test_results_are_cached_briefly(self):
        t = RouterTransport()
        c = self.checker(t)
        c.check("192.168.31.14", hosting=False)
        calls = len(t.calls)
        c.check("192.168.31.14", hosting=False)
        self.assertEqual(len(t.calls), calls)
        self.now += 60
        c.check("192.168.31.14", hosting=False)
        self.assertGreater(len(t.calls), calls)


class SunshineConfigTest(unittest.TestCase):
    def test_upnp_follows_the_mode(self):
        self.assertEqual(sunshine_config.managed_settings("/a")["upnp"], "off")
        self.assertEqual(sunshine_config.managed_settings("/a", upnp=True)["upnp"], "on")
        # A line added by hand during testing is taken over by the managed value.
        merged = sunshine_config.merge("upnp = on\n", sunshine_config.managed_settings("/a"))
        self.assertEqual(sunshine_config.parse(merged)["upnp"], "off")


class FakeDirect:
    def __init__(self):
        self.result = {"public_ip": "185.131.163.4", "ports_open": True, "ready": True, "problem": ""}

    def check(self, lan_ip, hosting, fresh=False):
        return dict(self.result, ready=self.result["ready"] and hosting)


class DirectInviteTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = InviteStore(os.path.join(self.tmp.name, "invites.json"))
        self.host = FakeHost()
        self.host.mode = "direct"
        self.direct = FakeDirect()
        self.now = 1000.0
        self.mgr = InviteManager(
            self.store, os.path.join(self.tmp.name, "oauth.json"), FakeTailscale(), self.host, "steamdeck",
            setup_server=FakeSetup(), clock=lambda: self.now, direct=self.direct,
        )

    def tearDown(self):
        self.tmp.cleanup()

    async def test_invite_needs_no_tailscale_and_carries_the_public_ip(self):
        self.assertTrue((await self.mgr.create_invite())["ok"])
        status = await self.mgr.status("192.168.31.14")
        self.assertEqual((status["mode"], status["can_invite"]), ("direct", True))
        q = urllib.parse.parse_qs(urllib.parse.urlparse(status["invites"][0]["link"]).query)
        self.assertEqual(q, {"v": ["2"], "mode": ["direct"], "host": ["185.131.163.4"],
                             "pin": [self.store.load()[0].pin], "name": ["steamdeck"]})

    async def test_no_invite_while_the_router_is_not_ready(self):
        self.direct.result = {"public_ip": "", "ports_open": False, "ready": False, "problem": NOT_PUBLIC}
        result = await self.mgr.create_invite()
        self.assertEqual((result["ok"], result["message"]), (False, NOT_PUBLIC))
        self.host.running = False
        self.assertFalse((await self.mgr.create_invite())["ok"])

    async def test_pairs_a_guest_from_the_internet_but_not_lan_devices(self):
        await self.mgr.create_invite()
        invite = self.store.load()[0]
        self.host.sunshine.pending = [
            {"id": "a" * 32, "address": "192.168.31.66"},
            {"id": "b" * 32, "address": "::ffff:83.20.1.2"},
        ]
        self.assertTrue(await self.mgr.approve_pending())
        self.assertEqual(self.host.sunshine.answers, [("b" * 32, invite.pin, f"Guest {invite.id}")])
        self.assertEqual(self.mgr._pairings.load(), {"NEW1"})
        self.assertEqual(self.store.load(), [])

    async def test_cancelled_after_too_many_wrong_pins(self):
        await self.mgr.create_invite()
        self.host.sunshine.result = (False, "Wrong PIN.")
        self.host.sunshine.pending = [{"id": "b" * 32, "address": "83.20.1.2"}]
        for _ in range(MAX_PAIRING_FAILURES - 1):
            self.assertFalse(await self.mgr.approve_pending())
            self.assertEqual(len(self.store.load()), 1)
        self.assertFalse(await self.mgr.approve_pending())
        self.assertEqual(self.store.load(), [])
        self.assertIn("cancelled", self.mgr.last_event)
        self.assertEqual(len(self.host.sunshine.answers), MAX_PAIRING_FAILURES)

    async def test_no_pairing_after_the_link_expired(self):
        await self.mgr.create_invite()
        self.host.sunshine.pending = [{"id": "b" * 32, "address": "83.20.1.2"}]
        self.now += 15 * 60 + 1
        self.assertFalse(await self.mgr.approve_pending())
        self.assertEqual(self.host.sunshine.answers, [])

    async def test_switching_mode_drops_open_invites(self):
        await self.mgr.create_invite()
        await self.mgr.cancel_all()
        self.assertEqual(self.store.load(), [])
