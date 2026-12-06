"""Temporary LAN page for pasting the Tailscale OAuth client ID/secret from a PC browser.

Typing ~70 random characters with the Deck's on-screen keyboard is painful, so the plugin serves a
tiny form on the LAN for a few minutes. A 6-digit code shown in the QAM guards it.
"""

from __future__ import annotations

import asyncio
import hmac
import html
import logging
import secrets
import time
import urllib.parse
from typing import Awaitable, Callable, Optional, Tuple

log = logging.getLogger("playtodecker")

SETUP_PORT = 47970
SETUP_TTL_SECONDS = 15 * 60
MAX_BODY = 8 * 1024
MAX_WRONG_CODES = 5

# (client_id, client_secret) -> (ok, message)
SubmitHandler = Callable[[str, str], Awaitable[Tuple[bool, str]]]

_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>PlayTodecker setup</title>
<style>
body{{font-family:system-ui,sans-serif;max-width:34rem;margin:2rem auto;padding:0 1rem;background:#16181d;color:#e8e8e8}}
h1{{font-size:1.4rem}} label{{display:block;margin-top:1rem}} input{{width:100%;padding:.5rem;margin-top:.3rem;
box-sizing:border-box;background:#22252c;color:#fff;border:1px solid #444;border-radius:4px;font-family:monospace}}
button{{margin-top:1.2rem;padding:.6rem 1.2rem;font-size:1rem;border:0;border-radius:4px;background:#1a9fff;color:#fff}}
.msg{{padding:.8rem;border-radius:4px;margin-top:1rem}} .ok{{background:#1e4620}} .bad{{background:#5a1d1d}}
small{{color:#aaa}}
</style></head><body>
<h1>PlayTodecker: Tailscale API access</h1>
{message}
<form method="post">
<label>Code shown on the Deck<input name="code" inputmode="numeric" autocomplete="off" required></label>
<label>OAuth client ID<input name="client_id" autocomplete="off" required></label>
<label>OAuth client secret<input name="client_secret" type="password" autocomplete="off" required></label>
<button type="submit">Save</button>
</form>
<p><small>Sent only to your Deck in your home network. The secret is stored on the Deck, readable by root only.</small></p>
</body></html>"""


def render(message: str = "", ok: bool = False) -> str:
    box = f'<div class="msg {"ok" if ok else "bad"}">{html.escape(message)}</div>' if message else ""
    return _PAGE.format(message=box)


class SetupServer:
    def __init__(
        self,
        on_submit: SubmitHandler,
        port: int = SETUP_PORT,
        bind: str = "0.0.0.0",
        ttl_seconds: float = SETUP_TTL_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._on_submit = on_submit
        self._port = port
        self._bind = bind
        self._ttl = ttl_seconds
        self._clock = clock
        self._server: Optional[asyncio.AbstractServer] = None
        self._expires = 0.0
        self._wrong = 0
        self.code = ""
        self.done = False

    @property
    def active(self) -> bool:
        if self._server is not None and self._clock() > self._expires:
            self._close()
        return self._server is not None

    @property
    def port(self) -> int:
        if self._server is not None and self._server.sockets:
            return self._server.sockets[0].getsockname()[1]
        return self._port

    def seconds_left(self) -> int:
        return max(int(self._expires - self._clock()), 0) if self.active else 0

    async def start(self) -> str:
        await self.stop()
        self.code = f"{secrets.randbelow(1_000_000):06d}"
        self._wrong = 0
        self.done = False
        self._server = await asyncio.start_server(self._handle, self._bind, self._port)
        self._expires = self._clock() + self._ttl
        return self.code

    async def stop(self) -> None:
        server = self._server
        self._close()
        if server is not None:
            try:
                await server.wait_closed()
            except Exception:
                pass

    def _close(self) -> None:
        if self._server is not None:
            self._server.close()
            self._server = None

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            status, page = await asyncio.wait_for(self._respond(reader), timeout=30)
        except Exception:
            status, page = 400, render("Bad request.")
        body = page.encode()
        writer.write(
            f"HTTP/1.1 {status} {'OK' if status == 200 else 'Error'}\r\n"
            "Content-Type: text/html; charset=utf-8\r\n"
            f"Content-Length: {len(body)}\r\n"
            "Cache-Control: no-store\r\nConnection: close\r\n\r\n".encode()
            + body
        )
        try:
            await writer.drain()
        finally:
            writer.close()
        if self.done or self._wrong >= MAX_WRONG_CODES:
            self._close()

    async def _respond(self, reader: asyncio.StreamReader) -> Tuple[int, str]:
        request_line = (await reader.readline()).decode("latin-1").strip()
        headers = {}
        while True:
            line = (await reader.readline()).decode("latin-1")
            if line in ("\r\n", "\n", ""):
                break
            name, _, value = line.partition(":")
            headers[name.strip().lower()] = value.strip()
        method = request_line.split(" ", 1)[0].upper()
        if method == "GET":
            return 200, render()
        if method != "POST":
            return 405, render("Unsupported request.")
        length = int(headers.get("content-length") or 0)
        if length <= 0 or length > MAX_BODY:
            return 400, render("Bad request.")
        form = urllib.parse.parse_qs((await reader.readexactly(length)).decode("utf-8", "replace"))
        field = lambda name: (form.get(name) or [""])[0].strip()  # noqa: E731
        if not hmac.compare_digest(field("code"), self.code):
            self._wrong += 1
            left = MAX_WRONG_CODES - self._wrong
            if left <= 0:
                return 403, render("Too many wrong codes. Start the setup again on the Deck.")
            return 403, render(f"Wrong code. {left} attempts left.")
        client_id, secret = field("client_id"), field("client_secret")
        if not client_id or not secret:
            return 400, render("Fill in both the client ID and the secret.")
        ok, message = await self._on_submit(client_id, secret)
        if ok:
            self.done = True
            return 200, render(message + " You can close this page.", ok=True)
        return 400, render(message)
