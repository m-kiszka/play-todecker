"""Read-only UPnP queries to the home router for direct mode: its WAN address and the open port mappings.

Sunshine itself opens and closes the ports (`upnp = on`); the plugin only checks the result so the host
sees whether guests can reach the Deck. Nothing here changes the router.
"""

from __future__ import annotations

import ipaddress
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Callable, List, Optional, Tuple

SSDP_ADDR = ("239.255.255.250", 1900)
SEARCH_TARGETS = (
    "urn:schemas-upnp-org:device:InternetGatewayDevice:1",
    "urn:schemas-upnp-org:device:InternetGatewayDevice:2",
)
TIMEOUT = 4.0

# (method, url, headers, body) -> (status, text)
Transport = Callable[[str, str, dict, Optional[bytes]], Tuple[int, str]]


class UpnpError(Exception):
    pass


@dataclass(frozen=True)
class Mapping:
    protocol: str
    external_port: int
    client: str
    internal_port: int
    description: str


def http_transport(method: str, url: str, headers: dict, body: Optional[bytes]) -> Tuple[int, str]:
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")


def ssdp_discover(timeout: float = TIMEOUT) -> Optional[str]:
    """LOCATION URL of the router's UPnP description, or None when no router answers."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP) as s:
        s.settimeout(timeout)
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
        for target in SEARCH_TARGETS:
            message = (
                "M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\n"
                f"MX: 2\r\nST: {target}\r\n\r\n"
            )
            s.sendto(message.encode(), SSDP_ADDR)
        try:
            while True:
                data, _addr = s.recvfrom(4096)
                match = re.search(r"(?im)^location:\s*(\S+)", data.decode("utf-8", "replace"))
                if match:
                    return match.group(1)
        except OSError:
            return None


def _tag(xml: str, name: str) -> str:
    match = re.search(rf"<(?:\w+:)?{name}>(.*?)</(?:\w+:)?{name}>", xml, re.S)
    return match.group(1).strip() if match else ""


class Router:
    """The WANIPConnection (or WANPPPConnection) service of the router at `location`."""

    def __init__(self, location: str, transport: Transport = http_transport) -> None:
        self._transport = transport
        status, desc = transport("GET", location, {}, None)
        if status != 200:
            raise UpnpError(f"router description returned HTTP {status}")
        for block in re.findall(r"<service>(.*?)</service>", desc, re.S):
            service = _tag(block, "serviceType")
            if "WANIPConnection" in service or "WANPPPConnection" in service:
                self._service = service
                self._control = urllib.parse.urljoin(location, _tag(block, "controlURL"))
                return
        raise UpnpError("the router offers no WAN connection service")

    def _soap(self, action: str, args: str = "") -> Tuple[int, str]:
        body = (
            '<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
            's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
            f'<u:{action} xmlns:u="{self._service}">{args}</u:{action}></s:Body></s:Envelope>'
        ).encode()
        headers = {"Content-Type": 'text/xml; charset="utf-8"', "SOAPAction": f'"{self._service}#{action}"'}
        return self._transport("POST", self._control, headers, body)

    def external_ip(self) -> str:
        status, text = self._soap("GetExternalIPAddress")
        if status != 200:
            raise UpnpError(f"GetExternalIPAddress returned HTTP {status}")
        return _tag(text, "NewExternalIPAddress")

    def mappings(self, limit: int = 256) -> List[Mapping]:
        result = []
        for index in range(limit):
            status, text = self._soap(
                "GetGenericPortMappingEntry", f"<NewPortMappingIndex>{index}</NewPortMappingIndex>"
            )
            if status != 200:
                break  # the router answers with an error past the last entry
            try:
                result.append(
                    Mapping(
                        protocol=_tag(text, "NewProtocol").upper(),
                        external_port=int(_tag(text, "NewExternalPort") or 0),
                        client=_tag(text, "NewInternalClient"),
                        internal_port=int(_tag(text, "NewInternalPort") or 0),
                        description=_tag(text, "NewPortMappingDescription"),
                    )
                )
            except ValueError:
                continue
        return result


def is_public_ipv4(address: str) -> bool:
    """False for private, shared (CGNAT 100.64.0.0/10), loopback, link-local and malformed addresses."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return ip.version == 4 and ip.is_global
