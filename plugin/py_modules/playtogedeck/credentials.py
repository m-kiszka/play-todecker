"""Sunshine web UI / API credentials owned by the plugin."""

from __future__ import annotations

import json
import os
import re
import secrets
from dataclasses import dataclass
from typing import Optional

# Digits only: easy to read off the Deck and to type with the on-screen keyboard.
# The web UI is only reachable on the LAN / tailnet; users can set a stronger login in the plugin.
_ALPHABET = "0123456789"
_USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,32}$")
MIN_PASSWORD = 4
MAX_PASSWORD = 64
DEFAULT_USERNAME = "deck"


@dataclass(frozen=True)
class Credentials:
    username: str
    password: str
    # False until Sunshine has been told about these credentials (`AppRun --creds`).
    applied: bool = False


def generate(username: str = DEFAULT_USERNAME, length: int = 8) -> Credentials:
    return Credentials(username, "".join(secrets.choice(_ALPHABET) for _ in range(length)))


def validate(username: str, password: str) -> Optional[str]:
    """Return an error message, or None when the pair is acceptable."""
    if not _USERNAME_RE.match(username or ""):
        return "Username: 1-32 characters, letters, digits, '.', '_' or '-'."
    if not (MIN_PASSWORD <= len(password or "") <= MAX_PASSWORD):
        return f"Password: {MIN_PASSWORD}-{MAX_PASSWORD} characters."
    if any(c.isspace() for c in password):
        return "Password cannot contain spaces."
    return None


def load(path: str) -> Optional[Credentials]:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return Credentials(str(data["username"]), str(data["password"]), bool(data.get("applied", True)))
    except (OSError, ValueError, KeyError, TypeError):
        return None


def save(path: str, creds: Credentials) -> None:
    """Write atomically and readable by the owner (root) only."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump({"username": creds.username, "password": creds.password, "applied": creds.applied}, fh)
    os.replace(tmp, path)
