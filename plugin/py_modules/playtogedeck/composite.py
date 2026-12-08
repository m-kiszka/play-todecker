"""Forces gamescope to composite every frame while hosting.

Sunshine >= 2026.906 captures one DRM plane chosen at start-up; when gamescope switches planes
(direct scan-out) the stream turns black (LizardByte/Sunshine#5839). With GAMESCOPE_COMPOSITE_FORCE=1
gamescope always composites into the captured plane.
"""

from __future__ import annotations

import re
from typing import Optional

from .system import Runner

ATOM = "GAMESCOPE_COMPOSITE_FORCE"
_VALUE_RE = re.compile(r"=\s*(\d+)")


def parse_xprop_value(output: str) -> Optional[int]:
    """Parse `GAMESCOPE_COMPOSITE_FORCE(CARDINAL) = 1`; None when the atom is not set."""
    if "not found" in output or "no such atom" in output:
        return None
    match = _VALUE_RE.search(output)
    return int(match.group(1)) if match else None


class CompositeForcer:
    def __init__(self, runner: Runner, user: str, display: str = ":0") -> None:
        self._runner = runner
        self._user = user
        self._display = display
        self._previous: Optional[int] = None
        self._active = False

    def _argv(self, *args: str):
        return ["env", f"DISPLAY={self._display}", "xprop", "-root", *args]

    async def get(self) -> Optional[int]:
        result = await self._runner.run(self._argv(ATOM), as_user=self._user, timeout=5)
        if not result.ok:
            return None
        return parse_xprop_value(result.stdout)

    async def set(self, value: int) -> bool:
        result = await self._runner.run(
            self._argv("-f", ATOM, "32c", "-set", ATOM, str(value)), as_user=self._user, timeout=5
        )
        return result.ok

    async def enable(self) -> bool:
        """Turn forcing on, remembering the previous value so `restore` can put it back."""
        if not self._active:
            self._previous = await self.get()
        ok = await self.set(1)
        self._active = self._active or ok
        return ok

    async def restore(self) -> None:
        """Put back what was there before `enable` (the user may have the Developer toggle on)."""
        if not self._active:
            return
        await self.set(self._previous if self._previous is not None else 0)
        self._active = False
        self._previous = None
