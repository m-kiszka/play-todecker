"""Tracks how many Moonlight clients are streaming by following Sunshine's log output."""

from __future__ import annotations

import os

# Lines Sunshine 2026.9 writes from its control stream (src/stream.cpp).
CONNECTED = "CLIENT CONNECTED"
DISCONNECTED = "CLIENT DISCONNECTED"
PING_TIMEOUT = ": Ping Timeout"  # client vanished without saying goodbye


def apply_line(count: int, line: str) -> int:
    if CONNECTED in line and DISCONNECTED not in line:
        return count + 1
    if DISCONNECTED in line or PING_TIMEOUT in line:
        return max(count - 1, 0)
    return count


class GuestLogWatcher:
    """Reads only the bytes appended since the last poll; cheap enough to call on every status request."""

    def __init__(self, log_path: str) -> None:
        self._path = log_path
        self._offset = 0
        self._partial = ""
        self.count = 0

    def reset(self) -> None:
        """Call when Sunshine (re)starts: the log is truncated and nobody is connected."""
        self._offset = 0
        self._partial = ""
        self.count = 0

    def poll(self) -> int:
        try:
            size = os.path.getsize(self._path)
            if size < self._offset:  # file was truncated behind our back
                self.reset()
            if size == self._offset:
                return self.count
            with open(self._path, "rb") as fh:
                fh.seek(self._offset)
                chunk = fh.read(size - self._offset)
        except OSError:
            return self.count
        self._offset += len(chunk)
        lines = (self._partial + chunk.decode("utf-8", "replace")).split("\n")
        self._partial = lines.pop()  # last element is an unfinished line (or "")
        for line in lines:
            self.count = apply_line(self.count, line)
        return self.count
