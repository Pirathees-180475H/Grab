"""Site detection and link normalisation.

Normalising lets Grab treat different spellings of the same video as one link:

    https://youtu.be/dQw4w9WgXcQ
    https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=42s
    https://youtube.com/shorts/dQw4w9WgXcQ
        -> https://www.youtube.com/watch?v=dQw4w9WgXcQ

It is used to remove duplicates in batch mode, to check History before downloading, and
to ignore the same link being copied twice.
"""
from __future__ import annotations

import re
import threading
from urllib.parse import parse_qs, parse_qsl, urlencode, urlsplit, urlunsplit

FIND_URLS = re.compile(r"https?://[^\s<>\"'`]+", re.IGNORECASE)
_URL = re.compile(r"^https?://\S+$", re.IGNORECASE)
_YT_ID = re.compile(r"^[\w-]{11}$")
_YT_PATH_ID = re.compile(r"^/(?:shorts|embed|live|v|e)/([\w-]{11})")
_PH_HOST = re.compile(r"(^|\.)pornhub(premium)?\.[a-z.]+$")
# Query parameters that only track where a click came from; they never change the video.
_TRACKING = {"fbclid", "gclid", "igshid", "si", "feature", "ref", "ref_src", "spm"}

SITE_BADGES = {"youtube": "YouTube detected", "ph": "PH detected", "other": "Supported site"}


# --------------------------------------------------------------------------- basics

def is_valid_url(text: str) -> bool:
    """True for a single http(s) link with a dotted host name."""
    text = (text or "").strip()
    if not _URL.match(text):
        return False
    host = urlsplit(text).hostname or ""
    return "." in host


def host_of(url: str) -> str:
    """Lower-case host without www. / m. / music. prefixes."""
    try:
        host = (urlsplit((url or "").strip()).hostname or "").lower()
    except ValueError:
        return ""
    for prefix in ("www.", "m.", "music."):
        if host.startswith(prefix):
            host = host[len(prefix):]
    return host


def detect_site(url: str) -> str:
    """'youtube', 'ph' or 'other'."""
    host = host_of(url)
    if host in ("youtube.com", "youtu.be", "youtube-nocookie.com") or host.endswith(".youtube.com"):
        return "youtube"
    if _PH_HOST.search(host):
        return "ph"
    return "other"


def site_name(url: str, extractor: str | None = None) -> str:
    """Short label for lists: 'YouTube', 'Vimeo', ..."""
    key = detect_site(url)
    if key == "youtube":
        return "YouTube"
    if key == "ph":
        return "PH"
    if extractor and extractor.lower() != "generic":
        return extractor
    return host_of(url) or "Web"


# --------------------------------------------------------------------------- video ids

def youtube_id(url: str) -> str | None:
    """The 11-character video id of a YouTube video / Shorts / embed link."""
    if detect_site(url) != "youtube":
        return None
    parts = urlsplit(url.strip())
    if host_of(url) == "youtu.be":
        candidate = parts.path.strip("/").split("/")[0]
    else:
        candidate = (parse_qs(parts.query).get("v") or [""])[0]
        if not candidate:
            match = _YT_PATH_ID.match(parts.path)
            candidate = match.group(1) if match else ""
    return candidate if _YT_ID.match(candidate or "") else None


def youtube_playlist_id(url: str) -> str | None:
    if detect_site(url) != "youtube":
        return None
    return (parse_qs(urlsplit(url.strip()).query).get("list") or [None])[0]


def ph_viewkey(url: str) -> str | None:
    if detect_site(url) != "ph":
        return None
    parts = urlsplit(url.strip())
    key = (parse_qs(parts.query).get("viewkey") or [""])[0]
    if not key:
        match = re.match(r"^/embed/([\w-]+)", parts.path)
        key = match.group(1) if match else ""
    return key or None


def video_key(url: str) -> tuple[str, str] | None:
    """(site_key, video_id) when it can be read straight from the link.

    site_key matches yt-dlp's extractor key in lower case (e.g. "youtube"), so it
    can be compared with what a fetch returns.
    """
    vid = youtube_id(url)
    if vid:
        return "youtube", vid
    key = ph_viewkey(url)
    if key:
        return "pornhub", key
    return None


def normalize_url(url: str) -> str:
    """One canonical spelling per video (see the module docstring)."""
    url = (url or "").strip()
    vid = youtube_id(url)
    if vid:
        return f"https://www.youtube.com/watch?v={vid}"
    playlist = youtube_playlist_id(url)
    if playlist:
        return f"https://www.youtube.com/playlist?list={playlist}"
    key = ph_viewkey(url)
    if key:
        return f"https://www.pornhub.com/view_video.php?viewkey={key}"
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if not k.lower().startswith("utm_") and k.lower() not in _TRACKING]
    path = parts.path.rstrip("/") or ""
    return urlunsplit((parts.scheme.lower(), host_of(url), path, urlencode(query), ""))


# --------------------------------------------------------------------------- "is this a video link?"

_extractors: list | None = None
_extractor_lock = threading.Lock()


def _load_extractors() -> list:
    """yt-dlp's site extractors, minus the 'generic' one that matches every URL."""
    global _extractors
    with _extractor_lock:
        if _extractors is None:
            from yt_dlp.extractor import gen_extractor_classes
            _extractors = [ie for ie in gen_extractor_classes() if ie.ie_key() != "Generic"]
        return _extractors


def warm_up() -> None:
    """Load and compile the extractor patterns ahead of time (call from a worker thread)."""
    try:
        matches_extractor("https://example.invalid/warm-up")
    except Exception:  # noqa: BLE001 - only a speed-up
        pass


def matches_extractor(url: str) -> bool:
    for ie in _load_extractors():
        try:
            if ie.suitable(url):
                return True
        except Exception:  # noqa: BLE001 - one broken pattern must not break the check
            continue
    return False


def is_supported_link(url: str) -> bool:
    """True for links that point at a video or playlist Grab can download.

    Known sites are checked with simple patterns. Other sites are checked against
    yt-dlp's own extractor list, so a link to a random web page doesn't count.
    """
    if not is_valid_url(url):
        return False
    site = detect_site(url)
    if site == "youtube":
        return bool(youtube_id(url) or youtube_playlist_id(url))
    if site == "ph":
        return bool(ph_viewkey(url) or "/playlist/" in urlsplit(url).path)
    return matches_extractor(url)
