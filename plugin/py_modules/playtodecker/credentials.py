"""Sunshine web UI / API credentials owned by the plugin."""

from __future__ import annotations

import json
import os
import secrets
import string
from dataclasses import dataclass
from typing import Optional

_ALPHABET = string.ascii_letters + string.digits


@dataclass(frozen=True)
class Credentials:
    username: str
    password: str


def generate(username: str = "playtodecker", length: int = 20) -> Credentials:
    return Credentials(username, "".join(secrets.choice(_ALPHABET) for _ in range(length)))


def load(path: str) -> Optional[Credentials]:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return Credentials(str(data["username"]), str(data["password"]))
    except (OSError, ValueError, KeyError, TypeError):
        return None


def save(path: str, creds: Credentials) -> None:
    """Write atomically and readable by the owner (root) only."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump({"username": creds.username, "password": creds.password}, fh)
    os.replace(tmp, path)
