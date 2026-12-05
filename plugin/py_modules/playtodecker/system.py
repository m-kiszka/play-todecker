"""Thin wrappers around subprocesses so the rest of the code can be tested with fakes."""

from __future__ import annotations

import asyncio
import os
import signal
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Protocol, Sequence

# Decky Loader is a PyInstaller bundle and exports its own library paths.
# Child processes (Sunshine, xprop, pactl, ...) must not inherit them.
_POISONED_ENV_VARS = ("LD_LIBRARY_PATH", "LD_PRELOAD", "PYTHONHOME", "PYTHONPATH")


def clean_env(base: Optional[Dict[str, str]] = None, **extra: str) -> Dict[str, str]:
    """Return a copy of `base` (default: os.environ) without bundle-specific variables, plus `extra`."""
    env = dict(os.environ if base is None else base)
    for name in _POISONED_ENV_VARS:
        env.pop(name, None)
    env.update(extra)
    return env


@dataclass
class CommandResult:
    returncode: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.returncode == 0


class Runner(Protocol):
    async def run(
        self,
        argv: Sequence[str],
        env: Optional[Dict[str, str]] = None,
        as_user: Optional[str] = None,
        cwd: Optional[str] = None,
        timeout: float = 30.0,
    ) -> CommandResult: ...


def as_user_argv(argv: Sequence[str], as_user: Optional[str]) -> List[str]:
    """Prefix a command so that it runs as `as_user` (the backend itself runs as root)."""
    if not as_user:
        return list(argv)
    return ["runuser", "-u", as_user, "--", *argv]


class SubprocessRunner:
    """Runs short-lived commands and captures their output."""

    async def run(
        self,
        argv: Sequence[str],
        env: Optional[Dict[str, str]] = None,
        as_user: Optional[str] = None,
        cwd: Optional[str] = None,
        timeout: float = 30.0,
    ) -> CommandResult:
        full_argv = as_user_argv(argv, as_user)
        try:
            proc = await asyncio.create_subprocess_exec(
                *full_argv,
                env=clean_env(env) if env is not None else clean_env(),
                cwd=cwd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except FileNotFoundError as exc:
            return CommandResult(127, "", str(exc))
        try:
            out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            return CommandResult(124, "", f"timeout after {timeout}s: {' '.join(full_argv)}")
        return CommandResult(
            proc.returncode if proc.returncode is not None else -1,
            out.decode("utf-8", "replace"),
            err.decode("utf-8", "replace"),
        )


class ProcessHandle(Protocol):
    pid: int

    async def wait(self) -> int: ...

    async def stop(self, grace_seconds: float = 5.0) -> None: ...


class Launcher(Protocol):
    async def spawn(self, argv: Sequence[str], env: Dict[str, str], log_path: str) -> ProcessHandle: ...


class _AsyncioProcessHandle:
    def __init__(self, proc: "asyncio.subprocess.Process", log_file) -> None:
        self._proc = proc
        self._log_file = log_file
        self.pid = proc.pid

    async def wait(self) -> int:
        rc = await self._proc.wait()
        self._close_log()
        return rc

    async def stop(self, grace_seconds: float = 5.0) -> None:
        """SIGTERM the whole process group, then SIGKILL if it does not exit in time."""
        if self._proc.returncode is not None:
            self._close_log()
            return
        self._signal_group(signal.SIGTERM)
        try:
            await asyncio.wait_for(self._proc.wait(), timeout=grace_seconds)
        except asyncio.TimeoutError:
            self._signal_group(signal.SIGKILL)
            await self._proc.wait()
        self._close_log()

    def _signal_group(self, sig: int) -> None:
        try:
            os.killpg(os.getpgid(self._proc.pid), sig)  # type: ignore[attr-defined]
        except (ProcessLookupError, PermissionError, OSError):
            pass

    def _close_log(self) -> None:
        if self._log_file is not None:
            try:
                self._log_file.close()
            except OSError:
                pass
            self._log_file = None


class SubprocessLauncher:
    """Starts a long-running process in its own session (so it can be killed as a group)."""

    async def spawn(self, argv: Sequence[str], env: Dict[str, str], log_path: str) -> ProcessHandle:
        log_file = open(log_path, "wb")  # truncated on every start
        try:
            proc = await asyncio.create_subprocess_exec(
                *argv,
                env=env,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=log_file,
                stderr=asyncio.subprocess.STDOUT,
                start_new_session=True,
            )
        except Exception:
            log_file.close()
            raise
        return _AsyncioProcessHandle(proc, log_file)


def find_pids(marker: str, proc_root: str = "/proc") -> List[int]:
    """PIDs whose command line contains `marker` (used to find processes we left behind)."""
    pids: List[int] = []
    try:
        entries = os.listdir(proc_root)
    except OSError:
        return pids
    me = os.getpid()
    for name in entries:
        if not name.isdigit() or int(name) == me:
            continue
        try:
            with open(os.path.join(proc_root, name, "cmdline"), "rb") as fh:
                cmdline = fh.read().replace(b"\0", b" ").decode("utf-8", "replace")
        except OSError:
            continue
        if marker in cmdline:
            pids.append(int(name))
    return pids


async def kill_strays(marker: str, grace_seconds: float = 3.0, proc_root: str = "/proc") -> int:
    """Terminate processes matching `marker` that survived a plugin restart. Returns how many were found.

    Decky may kill the plugin before `_unload` finishes; children started in their own session
    (Sunshine, tailscaled) then keep running and block the next start.
    """
    pids = find_pids(marker, proc_root)
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    deadline = time.monotonic() + grace_seconds
    alive = list(pids)
    while alive and time.monotonic() < deadline:
        await asyncio.sleep(0.1)
        alive = [pid for pid in alive if os.path.exists(os.path.join(proc_root, str(pid)))]
    for pid in alive:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    return len(pids)
