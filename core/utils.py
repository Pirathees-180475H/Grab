"""Small helpers shared by the core and UI layers: paths, output files, formatting, errors.

Site detection and link normalisation live in url_utils.py; file-name templates in
filename.py. The names below are re-exported so older imports keep working.
"""
from __future__ import annotations

import glob
import os
import re
import shutil
import sys
import threading

APP_NAME = "Grab"
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# --------------------------------------------------------------------------- paths

def app_data_dir() -> str:
    """%APPDATA%\\Grab: the database, logs and yt-dlp updates live here."""
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    path = os.path.join(base, APP_NAME)
    os.makedirs(path, exist_ok=True)
    return path


def resource_path(*parts: str) -> str:
    """Path to a bundled resource; works from source and inside the PyInstaller exe."""
    base = getattr(sys, "_MEIPASS", PROJECT_ROOT)
    return os.path.join(base, *parts)


def default_download_folder() -> str:
    return os.path.join(os.path.expanduser("~"), "Downloads", "Grab")


def find_ffmpeg() -> str | None:
    """Return the folder that contains ffmpeg.exe, or None if it can't be found.

    Search order: inside the exe bundle, next to the exe, the project's bin\\ folder, PATH.
    """
    candidates: list[str] = []
    if getattr(sys, "frozen", False):
        candidates.append(getattr(sys, "_MEIPASS", ""))
        candidates.append(os.path.dirname(sys.executable))
    candidates.append(os.path.join(PROJECT_ROOT, "bin"))
    for folder in candidates:
        if folder and os.path.isfile(os.path.join(folder, "ffmpeg.exe")):
            return folder
    found = shutil.which("ffmpeg")
    return os.path.dirname(found) if found else None


# --------------------------------------------------------------------------- output files

def clean_filename(name: str, max_len: int = 150) -> str:
    """Make a string safe to use as a Windows file name (without extension)."""
    from .filename import clean_name
    return clean_name(name, max_len) or "video"


def output_file_pattern(base: str) -> re.Pattern:
    """Regex matching every file yt-dlp may create for an output base path:
    the final file, .part files, fragments, per-format temp files (.f137.mp4) and .ytdl."""
    stem = re.escape(os.path.basename(base))
    return re.compile(stem + r"(\.f[\w-]+)?(\.temp)?\.\w{1,5}(\.part(-Frag\d+(\.part)?)?)?(\.ytdl)?$",
                      re.IGNORECASE)


def files_for_base(base: str) -> list[str]:
    """All existing files that belong to an output base path (see output_file_pattern)."""
    pattern = output_file_pattern(base)
    return [p for p in glob.glob(glob.escape(base) + ".*")
            if pattern.fullmatch(os.path.basename(p))]


def has_partial_files(base: str) -> bool:
    return any(p.lower().endswith((".part", ".ytdl")) or "-frag" in p.lower()
               for p in files_for_base(base)) if base else False


_reserved: set[str] = set()
_reserved_lock = threading.Lock()


def reserve_unique_base(folder: str, stem: str, ext: str) -> str:
    """Pick an output path (without extension) that doesn't clash with any existing file
    or with another download in progress. Adds " (1)", " (2)", ... when needed."""
    with _reserved_lock:
        n = 0
        while True:
            name = stem if n == 0 else f"{stem} ({n})"
            base = os.path.join(folder, name)
            key = os.path.normcase(base)
            taken = (key in _reserved
                     or os.path.exists(f"{base}.{ext}")
                     or glob.glob(glob.escape(base) + ".*"))
            if not taken:
                _reserved.add(key)
                return base
            n += 1


def reserve_existing(base: str) -> None:
    """Mark a base path as in use (used for jobs restored from the saved queue)."""
    if base:
        with _reserved_lock:
            _reserved.add(os.path.normcase(base))


def release_base(base: str) -> None:
    if base:
        with _reserved_lock:
            _reserved.discard(os.path.normcase(base))


# --------------------------------------------------------------------------- formatting

def human_size(num: float | int | None) -> str:
    if not num:
        return "?"
    num = float(num)
    for unit in ("B", "KB", "MB", "GB"):
        if num < 1024 or unit == "GB":
            return f"{num:.0f} {unit}" if unit in ("B", "KB") else f"{num:.1f} {unit}"
        num /= 1024
    return f"{num:.1f} TB"


def human_duration(seconds: float | int | None) -> str:
    if seconds is None:
        return ""
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def short_time(dt) -> str:
    """'9:14 PM' (no leading zero)."""
    return dt.strftime("%I:%M %p").lstrip("0")


def short_datetime(dt) -> str:
    """'12 Dec 2026, 9:14 PM'"""
    return f"{dt.day} {dt:%b %Y}, {short_time(dt)}"


# --------------------------------------------------------------------------- errors

_ANSI = re.compile(r"\x1b\[[0-9;]*m")

UPDATE_HINT = " If this keeps happening, try “Update yt-dlp now” in Settings."

_NETWORK_PATTERNS = (
    "timed out", "timeout", "getaddrinfo", "connection", "network", "urlopen error",
    "http error 5", "remote end closed", "ssl", "temporary failure", "name resolution",
    "incompleteread", "incomplete read", "unable to download video data", "errno 10054",
    "errno 10060", "errno 11001", "errno 11004", "winerror 10054", "winerror 10060",
    "curl: (6)", "curl: (7)", "curl: (28)", "curl: (35)", "curl: (52)", "curl: (55)",
    "curl: (56)", "giving up after",
)


def is_network_error(raw: str) -> bool:
    """True when a failure looks like a dropped / missing internet connection, so it is
    worth waiting and trying again (the partial file is kept)."""
    low = _ANSI.sub("", raw or "").lower()
    if "http error 4" in low or "private video" in low or "unsupported url" in low:
        return False
    return any(p in low for p in _NETWORK_PATTERNS)


def friendly_error(raw: str) -> str:
    """Turn a yt-dlp / Python error into a short message a person can act on."""
    msg = _ANSI.sub("", raw or "").strip()
    msg = re.sub(r"^(ERROR:\s*)+", "", msg)
    low = msg.lower()

    if "ffmpeg" in low and ("not found" in low or "not installed" in low):
        return "ffmpeg wasn't found. Put ffmpeg.exe in the bin folder (see README) and restart Grab."
    if "cookie" in low and ("could not copy" in low or "database" in low or "decrypt" in low
                            or "permission" in low or "dpapi" in low):
        return ("Couldn't read cookies from your browser. Close the browser completely and try "
                "again, or pick a different browser in Settings.")
    if "private video" in low or "this video is private" in low:
        return "This video is private."
    if ("not available in your country" in low or "blocked it in your country" in low
            or "geo restrict" in low or "geo-restrict" in low or "not available from your location" in low
            or "http error 451" in low):
        return "This video is region-blocked and can't be downloaded from your location."
    if ("sign in" in low or "login required" in low or "log in" in low or "age-restricted" in low
            or "confirm your age" in low or "inappropriate for some users" in low
            or "members-only" in low or "join this channel" in low):
        return ("This video needs you to be signed in. Turn on “Use cookies from browser” in "
                "Settings, using a browser where you're logged in.")
    if ("video unavailable" in low or "video is unavailable" in low or "has been removed" in low or "no longer available" in low
            or "account associated with this video has been terminated" in low
            or "http error 404" in low or "does not exist" in low or "has been disabled" in low):
        return "This video was removed or is unavailable."
    if "unsupported url" in low:
        return "This link isn't supported."
    if "drm" in low:
        return "This video is DRM-protected, so Grab can't download it."
    if is_network_error(msg):
        return "Network error. Check your internet connection and try again."
    if ("unable to extract" in low or "nsig" in low or "signature" in low or "extractor" in low
            or "please report this issue" in low or "unable to download" in low
            or "requested format is not available" in low):
        return "Couldn't read this page; the site may have changed." + UPDATE_HINT

    first_line = msg.splitlines()[0] if msg else "Unknown error"
    if len(first_line) > 220:
        first_line = first_line[:217] + "..."
    return f"Download failed: {first_line}." + UPDATE_HINT


# --------------------------------------------------------------------------- re-exports

from .url_utils import (SITE_BADGES, detect_site, is_valid_url,  # noqa: E402,F401
                        normalize_url, site_name)
