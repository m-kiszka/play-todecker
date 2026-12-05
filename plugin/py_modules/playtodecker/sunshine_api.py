"""Minimal client for the local Sunshine REST API (web UI port, HTTPS with a self-signed certificate)."""

from __future__ import annotations

import base64
import json
import re
import ssl
import urllib.error
import urllib.request
from typing import Callable, Optional, Tuple

from .credentials import Credentials
from .sunshine_config import WEB_UI_PORT

BASE_URL = f"https://localhost:{WEB_UI_PORT}"
_PIN_RE = re.compile(r"^\d{4}$")

# (method, url, headers, body) -> (http_status, body_text)
Transport = Callable[[str, str, dict, Optional[bytes]], Tuple[int, str]]


def _local_tls_context() -> ssl.SSLContext:
    # Sunshine serves a self-signed certificate; we only ever talk to our own process on localhost.
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def urllib_transport(method: str, url: str, headers: dict, body: Optional[bytes]) -> Tuple[int, str]:
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=10, context=_local_tls_context()) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")


def validate_pin(pin: str) -> Optional[str]:
    return None if _PIN_RE.match(pin or "") else "The PIN has 4 digits (shown in Moonlight on the guest's PC)."


class SunshineApi:
    def __init__(self, creds: Credentials, transport: Transport = urllib_transport) -> None:
        self._creds = creds
        self._transport = transport

    def _headers(self) -> dict:
        token = base64.b64encode(f"{self._creds.username}:{self._creds.password}".encode()).decode()
        return {
            "Authorization": f"Basic {token}",
            "Content-Type": "application/json",
            # localhost origins are allowed by Sunshine's CSRF protection by default.
            "Origin": BASE_URL,
            "Referer": BASE_URL + "/",
        }

    def pair(self, pin: str, device_name: str) -> Tuple[bool, str]:
        """Submit the PIN Moonlight shows. Returns (ok, message for the user)."""
        error = validate_pin(pin)
        if error:
            return False, error
        body = json.dumps({"pin": pin, "name": (device_name or "Guest").strip()[:32] or "Guest"}).encode()
        try:
            status, text = self._transport("POST", f"{BASE_URL}/api/pin", self._headers(), body)
        except OSError as exc:
            return False, f"Sunshine is not reachable: {exc}"
        if status == 401:
            return False, "Sunshine rejected the plugin's login. Set the login again in the plugin."
        if status != 200:
            return False, f"Sunshine answered HTTP {status}."
        try:
            ok = json.loads(text).get("status") in (True, "true")
        except (ValueError, AttributeError):
            ok = False
        if ok:
            return True, "Paired. The guest can now start the stream."
        return False, "Pairing failed: check the PIN and that Moonlight is still showing it."
