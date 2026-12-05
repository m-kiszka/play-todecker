"""Downloads, verifies and unpacks the pinned Sunshine AppImage into the plugin's runtime folder."""

from __future__ import annotations

import asyncio
import hashlib
import os
import shutil
import ssl
import urllib.request
from dataclasses import dataclass
from typing import Callable, Optional, Sequence

from .system import Runner

ProgressCallback = Callable[[float], None]


@dataclass(frozen=True)
class EngineRelease:
    version: str
    url: str
    sha256: str


# Validated on a Steam Deck (stage 1 spike). Bump only after re-testing picture, audio and gamepad.
SUNSHINE = EngineRelease(
    version="2026.914.233613",
    url=(
        "https://github.com/LizardByte/Sunshine/releases/download/"
        "v2026.914.233613/Sunshine_2026.914.233613_x86_64.AppImage"
    ),
    sha256="6f80297a853bcf8cda114ff131b5c0a8c9a4d96a2a9c3dee1f04c39c54206846",
)


class EngineError(Exception):
    pass


# Decky Loader's bundled Python does not find the system CA store on its own
# (downloads fail with CERTIFICATE_VERIFY_FAILED), so point it at SteamOS's bundle explicitly.
SYSTEM_CA_BUNDLES = (
    "/etc/ssl/certs/ca-certificates.crt",  # SteamOS / Arch, Debian, Ubuntu
    "/etc/ca-certificates/extracted/tls-ca-bundle.pem",  # Arch (source of the file above)
    "/etc/pki/tls/certs/ca-bundle.crt",  # Fedora-based distros
)


def system_ssl_context(candidates: Sequence[str] = SYSTEM_CA_BUNDLES) -> ssl.SSLContext:
    """A verifying TLS context using the first system CA bundle found (falls back to Python's default)."""
    for path in candidates:
        if os.path.isfile(path):
            return ssl.create_default_context(cafile=path)
    return ssl.create_default_context()


def default_download(url: str, dest: str, progress: Optional[ProgressCallback]) -> str:
    """Blocking download; returns the SHA-256 of what was written."""
    digest = hashlib.sha256()
    request = urllib.request.Request(url, headers={"User-Agent": "PlayTodecker"})
    context = system_ssl_context()
    with urllib.request.urlopen(request, timeout=60, context=context) as response, open(dest, "wb") as out:
        total = int(response.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = response.read(1 << 20)
            if not chunk:
                break
            out.write(chunk)
            digest.update(chunk)
            done += len(chunk)
            if progress and total:
                progress(min(done / total, 1.0))
    return digest.hexdigest()


class EngineInstaller:
    MARKER = ".installed"

    def __init__(
        self,
        base_dir: str,
        runner: Runner,
        release: EngineRelease = SUNSHINE,
        download: Callable[[str, str, Optional[ProgressCallback]], str] = default_download,
    ) -> None:
        self._base_dir = base_dir
        self._runner = runner
        self._release = release
        self._download = download

    @property
    def release(self) -> EngineRelease:
        return self._release

    @property
    def install_dir(self) -> str:
        return os.path.join(self._base_dir, f"sunshine-{self._release.version}")

    @property
    def apprun(self) -> str:
        return os.path.join(self.install_dir, "squashfs-root", "AppRun")

    def is_installed(self) -> bool:
        marker = os.path.join(self.install_dir, self.MARKER)
        try:
            with open(marker, "r", encoding="utf-8") as fh:
                return fh.read().strip() == self._release.sha256 and os.path.exists(self.apprun)
        except OSError:
            return False

    async def install(self, progress: Optional[ProgressCallback] = None) -> None:
        if self.is_installed():
            return
        shutil.rmtree(self.install_dir, ignore_errors=True)
        os.makedirs(self.install_dir, exist_ok=True)
        appimage = os.path.join(self.install_dir, "sunshine.AppImage")
        try:
            sha = await asyncio.to_thread(self._download, self._release.url, appimage, progress)
        except Exception as exc:
            shutil.rmtree(self.install_dir, ignore_errors=True)
            raise EngineError(f"Download failed: {exc}") from exc
        if sha.lower() != self._release.sha256.lower():
            shutil.rmtree(self.install_dir, ignore_errors=True)
            raise EngineError("Downloaded Sunshine does not match the expected checksum.")
        os.chmod(appimage, 0o755)
        # Extracting avoids needing FUSE at run time.
        result = await self._runner.run(
            [appimage, "--appimage-extract"], cwd=self.install_dir, timeout=300
        )
        if not result.ok or not os.path.exists(self.apprun):
            shutil.rmtree(self.install_dir, ignore_errors=True)
            raise EngineError(f"Unpacking Sunshine failed: {result.stderr.strip()[-300:]}")
        os.remove(appimage)
        with open(os.path.join(self.install_dir, self.MARKER), "w", encoding="utf-8") as fh:
            fh.write(self._release.sha256)
        self._remove_other_versions()

    def _remove_other_versions(self) -> None:
        current = os.path.basename(self.install_dir)
        try:
            entries = os.listdir(self._base_dir)
        except OSError:
            return
        for name in entries:
            if name.startswith("sunshine-") and name != current:
                shutil.rmtree(os.path.join(self._base_dir, name), ignore_errors=True)
