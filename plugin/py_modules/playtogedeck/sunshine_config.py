"""Builds and merges Sunshine's `sunshine.conf` and `apps.json`.

The plugin owns a fixed set of keys (`managed_settings`). Any other line in the file
(comments, settings changed by hand or through the Sunshine web UI) is preserved.
"""

from __future__ import annotations

import json
from typing import Dict, Iterable, List

WEB_UI_PORT = 47990


def managed_settings(
    apps_path: str, extra_origins: Iterable[str] = (), max_bitrate_mbps: int = 0, upnp: bool = False
) -> Dict[str, str]:
    """Settings validated on the Steam Deck (see docs/PLAN.md, stage 0 findings)."""
    settings = {
        # The Qt tray icon crashes Sunshine in Game Mode (no X display for root).
        "system_tray": "disabled",
        # Capture the gamescope output through DRM/KMS (we run as root, so cap_sys_admin is available).
        "capture": "kms",
        # The Vulkan encoder produced black/green frames; VA-API H.264 is clean.
        "encoder": "vaapi",
        # hevc_vaapi output is corrupted with the system Mesa driver; AV1 encode is unsupported on the Deck.
        "hevc_mode": "1",
        "av1_mode": "1",
        "file_apps": apps_path,
        # Cap on the bitrate the guest's Moonlight asks for, in Kbps (0 = no cap): the host's upload is
        # usually the bottleneck when streaming over the internet.
        "max_bitrate": str(max(0, int(max_bitrate_mbps)) * 1000),
        # Direct mode: Sunshine opens its stream ports (not the web UI's 47990) on the router while it runs.
        "upnp": "on" if upnp else "off",
    }
    origins = sorted({o for o in extra_origins if o})
    if origins:
        settings["csrf_allowed_origins"] = ",".join(origins)
    return settings


def web_ui_origins(*hosts: str) -> List[str]:
    """Origins the Sunshine web UI should accept besides its localhost defaults."""
    return [f"https://{host}:{WEB_UI_PORT}" for host in hosts if host]


def _split_setting(line: str):
    """Return (key, value) for a `key = value` line, or None for comments/blank/garbage lines."""
    stripped = line.strip()
    if not stripped or stripped.startswith("#") or "=" not in stripped:
        return None
    key, value = stripped.split("=", 1)
    key = key.strip()
    if not key:
        return None
    return key, value.strip()


def parse(text: str) -> Dict[str, str]:
    """Parse `key = value` lines; later duplicates win, like Sunshine does."""
    result: Dict[str, str] = {}
    for line in text.splitlines():
        kv = _split_setting(line)
        if kv:
            result[kv[0]] = kv[1]
    return result


def merge(existing_text: str, managed: Dict[str, str]) -> str:
    """Rewrite managed keys in place, drop their duplicates, append missing ones, keep everything else."""
    out: List[str] = []
    written = set()
    for line in existing_text.splitlines():
        kv = _split_setting(line)
        if kv is None or kv[0] not in managed:
            out.append(line.rstrip("\r"))
            continue
        key = kv[0]
        if key in written:
            continue  # duplicate of a managed key: drop it
        out.append(f"{key} = {managed[key]}")
        written.add(key)
    for key, value in managed.items():
        if key not in written:
            out.append(f"{key} = {value}")
    while out and not out[-1].strip():
        out.pop()
    return "\n".join(out) + "\n"


def apps_json() -> str:
    """A single "Desktop" entry: the guest sees whatever is on the Deck's screen, no prep commands."""
    return json.dumps({"env": {}, "apps": [{"name": "Desktop"}]}, indent=2) + "\n"
