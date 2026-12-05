"""Test doubles for subprocess-facing interfaces."""

from __future__ import annotations

import asyncio
from typing import Callable, Dict, List, Optional, Sequence

from playtodecker.system import CommandResult


class FakeRunner:
    """Records commands; `responder(argv)` returns a CommandResult (default: success, empty output)."""

    def __init__(self, responder: Optional[Callable[[List[str]], CommandResult]] = None) -> None:
        self.calls: List[dict] = []
        self._responder = responder or (lambda argv: CommandResult(0, "", ""))

    async def run(self, argv: Sequence[str], env=None, as_user=None, cwd=None, timeout=30.0) -> CommandResult:
        argv = list(argv)
        self.calls.append({"argv": argv, "env": env, "as_user": as_user, "cwd": cwd})
        return self._responder(argv)

    def commands(self) -> List[str]:
        return [" ".join(c["argv"]) for c in self.calls]


class FakeProcess:
    _next_pid = 1000

    def __init__(self) -> None:
        FakeProcess._next_pid += 1
        self.pid = FakeProcess._next_pid
        self._exit: asyncio.Future = asyncio.get_event_loop().create_future()
        self.stopped = False

    def crash(self, code: int = 1) -> None:
        if not self._exit.done():
            self._exit.set_result(code)

    async def wait(self) -> int:
        return await asyncio.shield(self._exit)

    async def stop(self, grace_seconds: float = 5.0) -> None:
        self.stopped = True
        if not self._exit.done():
            self._exit.set_result(0)


class FakeLauncher:
    def __init__(self) -> None:
        self.spawned: List[dict] = []
        self.processes: List[FakeProcess] = []

    async def spawn(self, argv: Sequence[str], env: Dict[str, str], log_path: str) -> FakeProcess:
        proc = FakeProcess()
        self.spawned.append({"argv": list(argv), "env": env, "log_path": log_path})
        self.processes.append(proc)
        return proc


class FakeInstaller:
    def __init__(self, installed: bool = True, fail_with: Optional[Exception] = None) -> None:
        self.installed = installed
        self.fail_with = fail_with
        self.install_calls = 0

        class _Release:
            version = "test"

        self.release = _Release()
        self.apprun = "/engine/squashfs-root/AppRun"

    def is_installed(self) -> bool:
        return self.installed

    async def install(self, progress=None) -> None:
        self.install_calls += 1
        if self.fail_with:
            raise self.fail_with
        if progress:
            progress(0.5)
            progress(1.0)
        self.installed = True
