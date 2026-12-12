"""Guest invites, over Tailscale or direct to the host's public IP.

Tailscale: the link carries a single-use Tailscale auth key (tags the guest's device), the Deck's
Tailscale address and a random 4-digit pairing PIN. The guest app joins the tailnet with the key and
runs `moonlight pair 127.0.0.1 --pin <PIN>`; while an invite is open the plugin answers that pairing
request with the same PIN - but only when it comes from a guest-tagged device.

Direct: the link carries the host's public IP and the PIN; Moonlight pairs with the public IP. Anyone on
the internet can start a pairing then, so a direct invite is answered only while its link is valid and is
cancelled after MAX_PAIRING_FAILURES wrong attempts (the PIN has only 4 digits).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
import time
import urllib.parse
from dataclasses import asdict, dataclass
from typing import Awaitable, Callable, Dict, List, Optional

from .direct import DirectChecker
from .host import DIRECT, RUNNING, TAILSCALE, HostController
from .setup_server import SetupServer
from .tailscale import GUEST_TAG, TailscaleManager
from .tailscale_api import OAuthClient, TailscaleApi, TailscaleApiError, load_client, save_client
from .upnp import is_public_ipv4

log = logging.getLogger("playtogedeck")

# The link (its Tailscale auth key) works for 15 minutes; a guest that joined in time can still be
# auto-paired for a while after that. Only guest-tagged devices that know the PIN can use that window.
INVITE_TTL_SECONDS = 15 * 60
PAIRING_GRACE_SECONDS = 60 * 60
APPROVE_POLL_SECONDS = 2.0
MAX_PAIRING_FAILURES = 3
LINK_SCHEME = "playtogedeck"


@dataclass
class Invite:
    id: str
    key_id: str
    link: str
    pin: str
    created: float
    expires: float
    used: bool = False
    mode: str = TAILSCALE
    failures: int = 0  # wrong-PIN pairing attempts (direct invites are cancelled after a few)


def new_pin() -> str:
    return f"{secrets.randbelow(10_000):04d}"


def build_link(auth_key: str, host_ip: str, pin: str, deck_name: str) -> str:
    query = urllib.parse.urlencode({"v": "1", "host": host_ip, "pin": pin, "name": deck_name, "key": auth_key})
    return f"{LINK_SCHEME}://join?{query}"


def build_direct_link(host_ip: str, pin: str, deck_name: str) -> str:
    """Version 2 link: older guest apps reject it with "update the app" instead of misreading it."""
    query = urllib.parse.urlencode({"v": "2", "mode": DIRECT, "host": host_ip, "pin": pin, "name": deck_name})
    return f"{LINK_SCHEME}://join?{query}"


def pairing_name(guest: dict) -> str:
    """Sunshine device name for a guest: stable per PC, even when it rejoined as a new Tailscale node."""
    return guest.get("host_name") or guest.get("name") or "Guest"


def sunshine_device_name(name: str) -> str:
    """The name Sunshine stores for a pairing (see SunshineApi.answer_pairing)."""
    return (name or "").strip()[:32] or "Guest"


def client_uuids(sunshine) -> set:
    clients, _problem = sunshine.list_clients()
    return {c["uuid"] for c in clients or []}


def unpair_named(sunshine, name: str, allowed) -> List[str]:
    """Remove Sunshine's paired devices called name, but only those in allowed (pairings the plugin made
    for guests): a guest picks its own Tailscale name and must not be able to drop anybody else's pairing.
    Returns the removed UUIDs."""
    clients, _problem = sunshine.list_clients()
    removed = []
    for client in clients or []:
        if client.get("name") == sunshine_device_name(name) and client["uuid"] in allowed:
            ok, _message = sunshine.unpair(client["uuid"])
            if ok:
                removed.append(client["uuid"])
                log.info("Removed old pairing of %s", name)
    return removed


class GuestPairings:
    """UUIDs of the Sunshine pairings the plugin created for invited guests (root-only JSON file)."""

    def __init__(self, path: str) -> None:
        self._path = path

    def load(self) -> set:
        try:
            with open(self._path, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
            return {str(u) for u in raw if isinstance(u, str)}
        except (OSError, ValueError, TypeError):
            return set()

    def _save(self, uuids: set) -> None:
        os.makedirs(os.path.dirname(self._path) or ".", exist_ok=True)
        tmp = self._path + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(sorted(uuids), fh)
        os.replace(tmp, self._path)

    def add(self, uuids) -> None:
        uuids = set(uuids)
        if uuids:
            self._save(self.load() | uuids)

    def discard(self, uuids) -> None:
        uuids = set(uuids)
        if uuids:
            self._save(self.load() - uuids)


def normalize_ip(address: str) -> str:
    address = (address or "").strip()
    if address.startswith("::ffff:"):
        address = address[len("::ffff:"):]
    return address.strip("[]")


class InviteStore:
    """Open invites in a root-only JSON file (they contain auth keys until used or expired)."""

    def __init__(self, path: str) -> None:
        self._path = path

    @property
    def path(self) -> str:
        return self._path

    def load(self) -> List[Invite]:
        try:
            with open(self._path, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
            return [Invite(**item) for item in raw if isinstance(item, dict)]
        except (OSError, ValueError, TypeError):
            return []

    def save(self, invites: List[Invite]) -> None:
        os.makedirs(os.path.dirname(self._path) or ".", exist_ok=True)
        tmp = self._path + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump([asdict(i) for i in invites], fh)
        os.replace(tmp, self._path)


class InviteManager:
    def __init__(
        self,
        store: InviteStore,
        oauth_path: str,
        tailscale: TailscaleManager,
        host: HostController,
        deck_name: str = "steamdeck",
        api_factory: Callable[[OAuthClient], TailscaleApi] = TailscaleApi,
        setup_server: Optional[SetupServer] = None,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        pairings: Optional[GuestPairings] = None,
        direct: Optional[DirectChecker] = None,
    ) -> None:
        self._direct = direct or DirectChecker()
        self._store = store
        self._pairings = pairings or GuestPairings(
            os.path.join(os.path.dirname(store.path), "guest-pairings.json")
        )
        self._oauth_path = oauth_path
        self._tailscale = tailscale
        self._host = host
        self._deck_name = deck_name
        self._api_factory = api_factory
        self._setup = setup_server or SetupServer(self._save_oauth)
        self._clock = clock
        self._sleep = sleep
        self._loop_task: Optional[asyncio.Task] = None
        self._skipped: set = set()  # pairing requests already logged as "not a guest"
        self._lock = asyncio.Lock()
        self.last_event = ""

    # ---------------------------------------------------------------- helpers

    def _api(self) -> Optional[TailscaleApi]:
        client = load_client(self._oauth_path)
        return self._api_factory(client) if client else None

    def configured(self) -> bool:
        return load_client(self._oauth_path) is not None

    def _open_invites(self, pairing: bool = False) -> List[Invite]:
        """Invites whose link still works; with pairing=True also those whose link expired less than
        PAIRING_GRACE_SECONDS ago (a guest that joined in time may press Play a bit later)."""
        now = self._clock()
        invites = self._store.load()
        kept = [i for i in invites if not i.used and i.expires + self._grace(i) > now]
        if len(kept) != len(invites):
            self._store.save(kept)  # drop used/expired ones (and their auth keys) from disk
        return kept if pairing else [i for i in kept if i.expires > now]

    @staticmethod
    def _grace(invite: Invite) -> float:
        # Only guest-tagged devices can pair over Tailscale; a direct invite is open to the whole internet.
        return PAIRING_GRACE_SECONDS if invite.mode == TAILSCALE else 0

    def _hosting(self) -> bool:
        return self._host.state == RUNNING

    async def _direct_status(self, fresh: bool = False) -> Dict[str, object]:
        return await asyncio.to_thread(self._direct.check, self._host.lan_ip, self._hosting(), fresh)

    async def _save_oauth(self, client_id: str, client_secret: str) -> tuple:
        client = OAuthClient(client_id, client_secret)
        try:
            await asyncio.to_thread(self._api_factory(client).verify)
        except TailscaleApiError as exc:
            return False, str(exc)
        save_client(self._oauth_path, client)
        log.info("Tailscale OAuth client saved")
        return True, "Saved. Invites are ready on the Deck."

    # ---------------------------------------------------------------- status

    async def status(self, lan_ip: str) -> Dict[str, object]:
        mode = self._host.connection_mode()
        if mode == DIRECT:
            ts: Dict[str, object] = {}
            direct = await self._direct_status()
            can_invite = bool(direct["ready"])
        else:
            ts = await self._tailscale.status()
            direct = None
            can_invite = bool(ts.get("ipv4")) and ts.get("backend_state") == "Running"
        now = self._clock()
        setup_active = self._setup.active
        return {
            "mode": mode,
            "direct": direct,
            "configured": self.configured(),
            "setup": {
                "active": setup_active,
                "url": f"http://{lan_ip}:{self._setup.port}" if setup_active and lan_ip else "",
                "code": self._setup.code if setup_active else "",
                "seconds_left": self._setup.seconds_left(),
            },
            "invites": [
                {"id": i.id, "link": i.link, "expires_in": int(i.expires - now)} for i in self._open_invites()
            ],
            "guests": ts.get("guests", []),
            "can_invite": can_invite,
            "last_event": self.last_event,
        }

    # ---------------------------------------------------------------- setup

    async def start_setup(self) -> Dict[str, object]:
        try:
            await self._setup.start()
        except OSError as exc:
            return {"ok": False, "message": f"Could not open the setup page: {exc}"}
        return {"ok": True, "message": "Open the address on a PC in your home network."}

    async def stop_setup(self) -> Dict[str, object]:
        await self._setup.stop()
        return {"ok": True, "message": "Setup closed."}

    async def forget_oauth(self) -> Dict[str, object]:
        try:
            os.remove(self._oauth_path)
        except OSError:
            pass
        return {"ok": True, "message": "Tailscale API access removed from the Deck."}

    # ---------------------------------------------------------------- invites

    async def create_invite(self) -> Dict[str, object]:
        if self._host.connection_mode() == DIRECT:
            return await self._create_direct_invite()
        api = self._api()
        if api is None:
            return {"ok": False, "message": "Set up Tailscale API access first."}
        ts = await self._tailscale.status()
        host_ip = ts.get("ipv4") or ""
        if not host_ip or ts.get("backend_state") != "Running":
            return {"ok": False, "message": "Tailscale on the Deck is not connected."}
        async with self._lock:
            # One open invite at a time: a pairing request is answered with exactly one PIN.
            await self._cancel_all_locked(api)
            try:
                key = await asyncio.to_thread(api.create_auth_key, GUEST_TAG, INVITE_TTL_SECONDS, "PlayTogedeck invite")
            except TailscaleApiError as exc:
                return {"ok": False, "message": str(exc)}
            pin = new_pin()
            now = self._clock()
            invite = Invite(
                id=secrets.token_hex(4),
                key_id=key["id"],
                link=build_link(key["key"], host_ip, pin, self._deck_name),
                pin=pin,
                created=now,
                expires=now + INVITE_TTL_SECONDS,
            )
            self._store.save([invite])
        self.last_event = ""
        log.info("Invite %s created (key %s)", invite.id, invite.key_id)
        return {"ok": True, "message": "Invite ready. Send the link to your friend."}

    async def _create_direct_invite(self) -> Dict[str, object]:
        if not self._hosting():
            return {"ok": False, "message": "Start hosting first."}
        direct = await self._direct_status(fresh=True)
        if not direct["ready"]:
            return {"ok": False, "message": str(direct["problem"])}
        async with self._lock:
            await self._cancel_all_locked(self._api())
            pin = new_pin()
            now = self._clock()
            invite = Invite(
                id=secrets.token_hex(4),
                key_id="",
                link=build_direct_link(str(direct["public_ip"]), pin, self._deck_name),
                pin=pin,
                created=now,
                expires=now + INVITE_TTL_SECONDS,
                mode=DIRECT,
            )
            self._store.save([invite])
        self.last_event = ""
        log.info("Direct invite %s created", invite.id)
        return {"ok": True, "message": "Invite ready. Send the link to your friend."}

    async def cancel_all(self) -> None:
        """Drop every open invite (used when the connection mode changes)."""
        async with self._lock:
            await self._cancel_all_locked(self._api())

    async def cancel_invite(self, invite_id: str) -> Dict[str, object]:
        api = self._api()
        async with self._lock:
            invites = self._store.load()
            target = next((i for i in invites if i.id == invite_id), None)
            if target is None:
                return {"ok": True, "message": "Invite already gone."}
            if api is not None and target.key_id:
                try:
                    await asyncio.to_thread(api.delete_key, target.key_id)
                except TailscaleApiError as exc:
                    return {"ok": False, "message": str(exc)}
            self._store.save([i for i in invites if i.id != invite_id])
        return {"ok": True, "message": "Invite cancelled. The link no longer works."}

    async def _cancel_all_locked(self, api: Optional[TailscaleApi]) -> None:
        for invite in self._store.load():
            if not invite.used and invite.key_id and api is not None:
                try:
                    await asyncio.to_thread(api.delete_key, invite.key_id)
                except TailscaleApiError:
                    log.warning("Could not revoke key of invite %s", invite.id)
        self._store.save([])

    async def remove_guest(self, device_id: str) -> Dict[str, object]:
        api = self._api()
        if api is None:
            return {"ok": False, "message": "Set up Tailscale API access first."}
        if not device_id:
            return {"ok": False, "message": "No guest selected."}
        ts = await self._tailscale.status()
        guests = ts.get("guests", [])
        name = next((pairing_name(g) for g in guests if g.get("id") == device_id), "")
        if any(pairing_name(g) == name for g in guests if g.get("id") != device_id):
            name = ""  # an older node of a PC that rejoined: its current pairing belongs to the newer node
        try:
            await asyncio.to_thread(api.delete_device, device_id)
        except TailscaleApiError as exc:
            return {"ok": False, "message": str(exc)}
        sunshine = self._host.sunshine_api()
        if name and sunshine is not None:
            removed = await asyncio.to_thread(unpair_named, sunshine, name, self._pairings.load())
            self._pairings.discard(removed)
        return {"ok": True, "message": "Guest removed from your tailnet. A new invite is needed to come back."}

    # ---------------------------------------------------------------- auto-approve pairing

    def start(self) -> None:
        if self._loop_task is None or self._loop_task.done():
            self._loop_task = asyncio.ensure_future(self._approve_loop())
            log.info("Auto-approving guest pairings is on")

    async def stop(self) -> None:
        task, self._loop_task = self._loop_task, None
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        await self._setup.stop()

    async def _approve_loop(self) -> None:
        while True:
            try:
                await self.approve_pending()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("Auto-approving pairing failed")
            await self._sleep(APPROVE_POLL_SECONDS)

    async def approve_pending(self) -> bool:
        """Answer a pairing request from a guest device with the open invite's PIN. True when paired."""
        invites = self._open_invites(pairing=True)
        if not invites:
            return False
        sunshine = self._host.sunshine_api()
        if sunshine is None:
            return False
        pending, _problem = await asyncio.to_thread(sunshine.pending_pairings)
        if not pending:
            return False
        if invites[0].mode == DIRECT:
            return await self._approve_direct(sunshine, pending, invites[0])
        ts = await self._tailscale.status()
        guest_names = {ip: pairing_name(g) for g in ts.get("guests", []) for ip in g.get("ips", [])}
        invite = invites[0]
        for request in pending:
            if not isinstance(request, dict) or not request.get("id"):
                continue
            name = guest_names.get(normalize_ip(str(request.get("address", ""))))
            if name is None:
                # Someone else (e.g. a LAN device being paired by hand): leave it alone.
                if request["id"] not in self._skipped:
                    self._skipped.add(request["id"])
                    log.info("Pairing request from %s is not from a guest device (guests: %s)",
                             request.get("address"), sorted(guest_names) or "none")
                continue
            # A leftover pairing of the same PC (its Moonlight lost the pairing) makes Sunshine reject the new one.
            removed = await asyncio.to_thread(unpair_named, sunshine, name, self._pairings.load())
            self._pairings.discard(removed)
            before = await asyncio.to_thread(client_uuids, sunshine)
            ok, message = await asyncio.to_thread(sunshine.answer_pairing, str(request["id"]), invite.pin, name)
            log.info("Auto-pairing guest %s: %s", request.get("address"), message)
            if ok:
                clients, _problem = await asyncio.to_thread(sunshine.list_clients)
                self._pairings.add(
                    c["uuid"] for c in clients or []
                    if c["uuid"] not in before and c.get("name") == sunshine_device_name(name)
                )
                async with self._lock:
                    self._store.save([i for i in self._store.load() if i.id != invite.id])
                self.last_event = "Your friend is paired and can start playing."
                return True
            self.last_event = f"A guest tried to pair but it failed: {message}"
        return False

    async def _approve_direct(self, sunshine, pending: list, invite: Invite) -> bool:
        """Answer a pairing request from the internet with the direct invite's PIN; give up after a few failures."""
        for request in pending:
            if not isinstance(request, dict) or not request.get("id"):
                continue
            address = normalize_ip(str(request.get("address", "")))
            if not is_public_ipv4(address):
                # A LAN or tailnet device being paired by hand: not this invite's guest.
                if request["id"] not in self._skipped:
                    self._skipped.add(request["id"])
                    log.info("Pairing request from %s is not from the internet: left for manual pairing", address)
                continue
            name = f"Guest {invite.id}"
            before = await asyncio.to_thread(client_uuids, sunshine)
            ok, message = await asyncio.to_thread(sunshine.answer_pairing, str(request["id"]), invite.pin, name)
            log.info("Auto-pairing direct guest %s: %s", address, message)
            async with self._lock:
                invites = self._store.load()
                current = next((i for i in invites if i.id == invite.id), None)
                if ok:
                    clients, _problem = await asyncio.to_thread(sunshine.list_clients)
                    self._pairings.add(
                        c["uuid"] for c in clients or [] if c["uuid"] not in before and c.get("name") == name
                    )
                    self._store.save([i for i in invites if i.id != invite.id])
                    self.last_event = "Your friend is paired and can start playing."
                    return True
                if current is not None:
                    current.failures += 1
                    if current.failures >= MAX_PAIRING_FAILURES:
                        self._store.save([i for i in invites if i.id != invite.id])
                        self.last_event = (
                            f"Invite cancelled after {MAX_PAIRING_FAILURES} failed pairing attempts. Create a new one."
                        )
                        log.warning("Direct invite %s cancelled after %d failed pairings", invite.id, current.failures)
                        return False
                    self._store.save(invites)
            self.last_event = f"A guest tried to pair but it failed: {message}"
        return False
