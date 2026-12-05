"""Restores the Deck's default audio output after hosting.

While a client is connected Sunshine switches the default sink to its virtual `sink-sunshine-*`.
It switches back on a clean disconnect, but not if it is killed mid-session.
"""

from __future__ import annotations

from typing import Optional

from .system import Runner

SUNSHINE_SINK_PREFIX = "sink-sunshine"


class AudioGuard:
    def __init__(self, runner: Runner, user: str, runtime_dir: str) -> None:
        self._runner = runner
        self._user = user
        self._env = {"XDG_RUNTIME_DIR": runtime_dir}
        self._saved: Optional[str] = None

    async def _default_sink(self) -> Optional[str]:
        result = await self._runner.run(
            ["pactl", "get-default-sink"], env=self._env, as_user=self._user, timeout=5
        )
        sink = result.stdout.strip()
        return sink if result.ok and sink else None

    async def remember(self) -> None:
        sink = await self._default_sink()
        if sink and not sink.startswith(SUNSHINE_SINK_PREFIX):
            self._saved = sink

    async def restore(self) -> None:
        current = await self._default_sink()
        if self._saved and current and current.startswith(SUNSHINE_SINK_PREFIX):
            await self._runner.run(
                ["pactl", "set-default-sink", self._saved], env=self._env, as_user=self._user, timeout=5
            )
