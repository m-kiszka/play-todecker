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
        # POST /api/pin stays open while Moonlight finishes the handshake, so allow plenty of time.
        with urllib.request.urlopen(request, timeout=45, context=_local_tls_context()) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")


def validate_pin(pin: str) -> Optional[str]:
    return None if _PIN_RE.match(pin or "") else "The PIN has 4 digits (shown in Moonlight on the guest's PC)."


class SunshineApi:
    """Talks to Sunshine >= 2026.9 (pairing requests are listed and answered by `pairing_id`)."""

    def __init__(self, creds: Credentials, transport: Transport = urllib_transport) -> None:
        self._creds = creds
        self._transport = transport

    def _headers(self) -> dict:
        # No Origin/Referer on purpose: Sunshine lets non-browser clients through without a CSRF token.
        token = base64.b64encode(f"{self._creds.username}:{self._creds.password}".encode()).decode()
        return {"Authorization": f"Basic {token}", "Content-Type": "application/json"}

    def _call(self, method: str, body: Optional[dict] = None, path: str = "/api/pin") -> Tuple[int, dict]:
        data = json.dumps(body).encode() if body is not None else None
        status, text = self._transport(method, f"{BASE_URL}{path}", self._headers(), data)
        try:
            parsed = json.loads(text)
        except ValueError:
            parsed = {}
        return status, parsed if isinstance(parsed, dict) else {}

    @staticmethod
    def _http_problem(status: int, data: dict) -> str:
        if status == 401:
            return "Sunshine rejected the plugin's login. Set the login again in the plugin."
        detail = data.get("error")
        return f"Sunshine answered HTTP {status}" + (f": {detail}" if detail else ".")

    def pending_pairings(self) -> Tuple[Optional[list], str]:
        """Pairing requests waiting for a PIN, oldest first. Returns (list or None, error message)."""
        try:
            status, data = self._call("GET")
        except OSError as exc:
            return None, f"Sunshine is not reachable: {exc}"
        if status != 200:
            return None, self._http_problem(status, data)
        pairings = data.get("pairings")
        return (pairings if isinstance(pairings, list) else []), ""

    def pair(self, pin: str, device_name: str) -> Tuple[bool, str]:
        """Submit the PIN Moonlight shows. Returns (ok, message for the user)."""
        error = validate_pin(pin)
        if error:
            return False, error
        pairings, problem = self.pending_pairings()
        if pairings is None:
            return False, problem
        ids = [p.get("id") for p in pairings if isinstance(p, dict) and p.get("id")]
        if not ids:
            return False, "No guest is waiting. In Moonlight, open this Deck so it shows a PIN, then try again."
        # The newest request is last (Sunshine sorts by expiry).
        return self.answer_pairing(ids[-1], pin, device_name)

    def answer_pairing(self, pairing_id: str, pin: str, device_name: str) -> Tuple[bool, str]:
        """Submit `pin` for one pending request. Blocks while Moonlight finishes the handshake."""
        error = validate_pin(pin)
        if error:
            return False, error
        name = (device_name or "").strip()[:32] or "Guest"
        try:
            status, data = self._call("POST", {"pairing_id": pairing_id, "pin": pin, "name": name})
        except OSError as exc:
            return False, f"Sunshine is not reachable: {exc}"
        if status != 200:
            return False, self._http_problem(status, data)
        if data.get("status") in (True, "true"):
            return True, "Paired. The guest can now start the stream."
        return False, (
            "Pairing failed: check the PIN and that Moonlight is still showing it. "
            "If this device was paired before, remove it from Paired devices and try again."
        )

    def cancel_pending(self) -> Tuple[bool, str]:
        """Drop every pairing request waiting for a PIN (fixes Moonlight's error 409)."""
        pairings, problem = self.pending_pairings()
        if pairings is None:
            return False, problem
        ids = [p.get("id") for p in pairings if isinstance(p, dict) and p.get("id")]
        if not ids:
            return True, "No pairing was waiting."
        try:
            for pairing_id in ids:
                status, data = self._call("DELETE", {"pairing_id": pairing_id})
                if status != 200:
                    return False, self._http_problem(status, data)
        except OSError as exc:
            return False, f"Sunshine is not reachable: {exc}"
        return True, f"Cancelled {len(ids)} waiting pairing{'s' if len(ids) > 1 else ''}. The guest can try again."

    def list_clients(self) -> Tuple[Optional[list], str]:
        """Paired devices as [{"uuid", "name", "enabled"}]. Returns (list or None, error message)."""
        try:
            status, data = self._call("GET", path="/api/clients/list")
        except OSError as exc:
            return None, f"Sunshine is not reachable: {exc}"
        if status != 200:
            return None, self._http_problem(status, data)
        clients = []
        for item in data.get("named_certs") or []:
            if isinstance(item, dict) and item.get("uuid"):
                clients.append(
                    {
                        "uuid": str(item["uuid"]),
                        "name": str(item.get("name") or "Unnamed device"),
                        "enabled": item.get("enabled", True) not in (False, "false"),
                    }
                )
        return clients, ""

    def unpair(self, uuid: str) -> Tuple[bool, str]:
        if not uuid:
            return False, "No device selected."
        try:
            status, data = self._call("POST", {"uuid": uuid}, path="/api/clients/unpair")
        except OSError as exc:
            return False, f"Sunshine is not reachable: {exc}"
        if status != 200:
            return False, self._http_problem(status, data)
        if data.get("status") in (True, "true"):
            return True, "Device removed. It has to pair again to connect."
        return False, "Sunshine did not find that device."
