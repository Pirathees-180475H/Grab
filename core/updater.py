"""Keeping yt-dlp up to date, also inside the packaged .exe.

Sites change often, so yt-dlp needs frequent updates. A PyInstaller exe can't pip-install,
so "Update yt-dlp now" downloads the official yt-dlp wheel from PyPI, checks its SHA-256,
and unpacks it to %APPDATA%\\Grab\\ytdlp. On the next start, install_override_finder()
makes Python import yt_dlp from there instead of the copy bundled in the exe.
"""
from __future__ import annotations

import hashlib
import importlib.abc
import importlib.machinery
import io
import json
import os
import re
import shutil
import sys
import urllib.request
import zipfile

from PySide6.QtCore import QObject, QRunnable, Signal

from .utils import app_data_dir

OVERRIDE_DIR = os.path.join(app_data_dir(), "ytdlp")
PYPI_URL = "https://pypi.org/pypi/yt-dlp/json"
_USER_AGENT = "Grab-Video-Downloader"


class _OverrideFinder(importlib.abc.MetaPathFinder):
    """Loads yt_dlp (and its submodules) from OVERRIDE_DIR before any bundled copy."""

    def find_spec(self, fullname, path=None, target=None):
        if fullname != "yt_dlp" and not fullname.startswith("yt_dlp."):
            return None
        search = [OVERRIDE_DIR] if fullname == "yt_dlp" else path
        return importlib.machinery.PathFinder.find_spec(fullname, search)


def install_override_finder() -> None:
    """Call before anything imports yt_dlp."""
    if os.path.isfile(os.path.join(OVERRIDE_DIR, "yt_dlp", "__init__.py")):
        sys.meta_path.insert(0, _OverrideFinder())


def current_version() -> str:
    from yt_dlp.version import __version__
    return __version__


def _parse(version: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", version or "0"))


def _pypi_release() -> tuple[str, str, str]:
    """Return (latest version, wheel URL, wheel sha256) from PyPI."""
    req = urllib.request.Request(PYPI_URL, headers={"User-Agent": _USER_AGENT})
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.load(resp)
    version = data["info"]["version"]
    for item in data.get("urls", []):
        if item.get("packagetype") == "bdist_wheel" and item["filename"].endswith("py3-none-any.whl"):
            return version, item["url"], item["digests"]["sha256"]
    raise RuntimeError("No yt-dlp wheel found on PyPI.")


def check_for_update() -> tuple[str, str]:
    """Return (current, latest). Raises on network errors."""
    latest, _, _ = _pypi_release()
    return current_version(), latest


def is_newer(latest: str, current: str) -> bool:
    return _parse(latest) > _parse(current)


def install_latest() -> str:
    """Download the newest yt-dlp into OVERRIDE_DIR. Returns the installed version."""
    version, url, sha256 = _pypi_release()
    req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as resp:
        blob = resp.read()
    if hashlib.sha256(blob).hexdigest() != sha256:
        raise RuntimeError("The downloaded yt-dlp file failed its checksum.")

    staging = OVERRIDE_DIR + ".new"
    shutil.rmtree(staging, ignore_errors=True)
    os.makedirs(staging)
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        for member in zf.namelist():
            if member.startswith("yt_dlp/") and ".." not in member:
                zf.extract(member, staging)
    shutil.rmtree(OVERRIDE_DIR, ignore_errors=True)
    os.replace(staging, OVERRIDE_DIR)
    return version


class UpdateSignals(QObject):
    checked = Signal(str, str, str)     # current, latest ("" if unknown), error ("" if ok)
    installed = Signal(bool, str)       # ok, version or error message


class CheckTask(QRunnable):
    def __init__(self, signals: UpdateSignals):
        super().__init__()
        self.signals = signals

    def run(self) -> None:
        try:
            current, latest = check_for_update()
            result = (current, latest, "")
        except Exception as exc:  # noqa: BLE001
            try:
                current = current_version()
            except Exception:  # noqa: BLE001
                current = "?"
            result = (current, "", str(exc) or "offline")
        try:
            self.signals.checked.emit(*result)
        except RuntimeError:     # the window closed while we were checking
            pass


class InstallTask(QRunnable):
    def __init__(self, signals: UpdateSignals):
        super().__init__()
        self.signals = signals

    def run(self) -> None:
        try:
            result = (True, install_latest())
        except Exception as exc:  # noqa: BLE001
            result = (False, str(exc) or "Update failed")
        try:
            self.signals.installed.emit(*result)
        except RuntimeError:     # the window closed during the update
            pass
