"""Direct mode: guests connect to the host's public IP; Sunshine opens the ports on the router with UPnP.

This module only answers "can a guest reach this host from the internet, and at which address?".
It has no Decky dependency so a desktop host app can reuse it.
"""

from __future__ import annotations

import logging
import time
from typing import Callable, Dict, Optional

from .upnp import Router, UpnpError, is_public_ipv4, ssdp_discover

log = logging.getLogger("playtogedeck")

# Ports Sunshine maps with `upnp = on` (verified on the Deck 2026-12-12); a guest needs all of them.
STREAM_PORTS = {("TCP", 47984), ("TCP", 47989), ("TCP", 48010), ("UDP", 47998), ("UDP", 47999), ("UDP", 48000)}
CACHE_SECONDS = 20.0

# Problems, shown in the Quick Access Menu.
NO_ROUTER = "Your router does not answer UPnP requests. Turn on UPnP in its settings, or use Tailscale."
NOT_PUBLIC = (
    "Your internet provider does not give you a public IP address (CGNAT), so friends cannot reach the Deck "
    "directly. Use Tailscale."
)
PORTS_CLOSED = "Sunshine has not opened its ports on your router yet. Wait a moment or restart hosting."


class DirectChecker:
    def __init__(
        self,
        discover: Callable[[], Optional[str]] = ssdp_discover,
        router_factory: Callable[[str], Router] = Router,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._discover = discover
        self._router_factory = router_factory
        self._clock = clock
        self._location: Optional[str] = None
        self._cached: Optional[Dict[str, object]] = None
        self._cached_at = 0.0
        self._cached_key = ""

    def check(self, lan_ip: str, hosting: bool, fresh: bool = False) -> Dict[str, object]:
        """{"public_ip", "ports_open", "ready", "problem"} for a host at lan_ip. Blocking (network), cached."""
        key = f"{lan_ip}|{hosting}"
        now = self._clock()
        if not fresh and self._cached is not None and key == self._cached_key and now - self._cached_at < CACHE_SECONDS:
            return self._cached
        result = self._check(lan_ip, hosting)
        self._cached, self._cached_at, self._cached_key = result, now, key
        return result

    def _router(self) -> Optional[Router]:
        for attempt in range(2):
            if self._location is None:
                self._location = self._discover()
            if self._location is None:
                return None
            try:
                return self._router_factory(self._location)
            except (OSError, UpnpError) as exc:
                log.info("UPnP router at %s unusable: %s", self._location, exc)
                self._location = None  # rediscover once (the router may have restarted)
        return None

    def _check(self, lan_ip: str, hosting: bool) -> Dict[str, object]:
        result: Dict[str, object] = {"public_ip": "", "ports_open": False, "ready": False, "problem": ""}
        try:
            router = self._router()
            if router is None:
                result["problem"] = NO_ROUTER
                return result
            wan = router.external_ip()
            if not is_public_ipv4(wan):
                result["problem"] = NOT_PUBLIC
                return result
            result["public_ip"] = wan
            if not hosting:
                return result
            mapped = {(m.protocol, m.external_port) for m in router.mappings() if m.client == lan_ip and m.external_port == m.internal_port}
            result["ports_open"] = STREAM_PORTS <= mapped
            if not result["ports_open"]:
                result["problem"] = PORTS_CLOSED
            result["ready"] = bool(result["ports_open"])
        except (OSError, UpnpError) as exc:
            log.info("UPnP check failed: %s", exc)
            self._location = None
            result["problem"] = NO_ROUTER
        return result
