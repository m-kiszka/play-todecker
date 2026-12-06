"""Tailscale control-plane API (api.tailscale.com) through an OAuth client the host creates once.

Scopes the client needs: `auth_keys` (write) and `devices:core` (write), both limited to the guest tag.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Callable, Optional, Tuple

from .engine import system_ssl_context

API_BASE = "https://api.tailscale.com"

# (method, url, headers, body) -> (http_status, body_text)
Transport = Callable[[str, str, dict, Optional[bytes]], Tuple[int, str]]


class TailscaleApiError(Exception):
    pass


def https_transport(method: str, url: str, headers: dict, body: Optional[bytes]) -> Tuple[int, str]:
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=20, context=system_ssl_context()) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")


@dataclass(frozen=True)
class OAuthClient:
    client_id: str
    client_secret: str


def load_client(path: str) -> Optional[OAuthClient]:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return OAuthClient(str(data["client_id"]), str(data["client_secret"]))
    except (OSError, ValueError, KeyError, TypeError):
        return None


def save_client(path: str, client: OAuthClient) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump({"client_id": client.client_id, "client_secret": client.client_secret}, fh)
    os.replace(tmp, path)


def _error_text(status: int, text: str) -> str:
    try:
        message = json.loads(text).get("message") or ""
    except (ValueError, AttributeError):
        message = ""
    return f"Tailscale API answered HTTP {status}" + (f": {message}" if message else ".")


class TailscaleApi:
    def __init__(
        self,
        client: OAuthClient,
        transport: Transport = https_transport,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._client = client
        self._transport = transport
        self._clock = clock
        self._token = ""
        self._token_expires = 0.0

    def _access_token(self) -> str:
        if self._token and self._clock() < self._token_expires - 60:
            return self._token
        body = urllib.parse.urlencode(
            {"client_id": self._client.client_id, "client_secret": self._client.client_secret}
        ).encode()
        try:
            status, text = self._transport(
                "POST",
                f"{API_BASE}/api/v2/oauth/token",
                {"Content-Type": "application/x-www-form-urlencoded"},
                body,
            )
        except OSError as exc:
            raise TailscaleApiError(f"Tailscale API is not reachable: {exc}") from exc
        if status in (400, 401, 403):
            raise TailscaleApiError("Tailscale rejected the OAuth client ID or secret.")
        if status != 200:
            raise TailscaleApiError(_error_text(status, text))
        try:
            data = json.loads(text)
            self._token = str(data["access_token"])
            self._token_expires = self._clock() + float(data.get("expires_in", 3600))
        except (ValueError, KeyError, TypeError) as exc:
            raise TailscaleApiError("Unexpected answer from the Tailscale API.") from exc
        return self._token

    def _request(self, method: str, path: str, body: Optional[dict] = None) -> dict:
        headers = {"Authorization": f"Bearer {self._access_token()}"}
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body).encode()
        try:
            status, text = self._transport(method, f"{API_BASE}{path}", headers, data)
        except OSError as exc:
            raise TailscaleApiError(f"Tailscale API is not reachable: {exc}") from exc
        if status == 404 and method == "DELETE":
            return {}  # already gone
        if not 200 <= status < 300:
            raise TailscaleApiError(_error_text(status, text))
        try:
            parsed = json.loads(text) if text.strip() else {}
        except ValueError:
            parsed = {}
        return parsed if isinstance(parsed, dict) else {}

    def verify(self) -> None:
        """Raises TailscaleApiError when the client credentials do not work."""
        self._token = ""
        self._access_token()

    def create_auth_key(self, tag: str, expiry_seconds: int, description: str) -> dict:
        """Single-use, pre-approved key that tags the new device. Returns {"id", "key", "expires"}."""
        data = self._request(
            "POST",
            "/api/v2/tailnet/-/keys",
            {
                "capabilities": {
                    "devices": {
                        "create": {
                            "reusable": False,
                            # The guest stays in the tailnet so the friend can reconnect without a new invite.
                            "ephemeral": False,
                            "preauthorized": True,
                            "tags": [tag],
                        }
                    }
                },
                "expirySeconds": int(expiry_seconds),
                "description": description,
            },
        )
        if not data.get("key") or not data.get("id"):
            raise TailscaleApiError("The Tailscale API did not return a key.")
        return {"id": str(data["id"]), "key": str(data["key"]), "expires": str(data.get("expires", ""))}

    def delete_key(self, key_id: str) -> None:
        self._request("DELETE", f"/api/v2/tailnet/-/keys/{urllib.parse.quote(key_id, safe='')}")

    def delete_device(self, device_id: str) -> None:
        self._request("DELETE", f"/api/v2/device/{urllib.parse.quote(device_id, safe='')}")
