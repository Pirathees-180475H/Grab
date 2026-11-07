"""Send yt-dlp's network traffic over HTTP/3 (QUIC) when the server supports it.

yt-dlp picks a "request handler" for every request it makes (web pages, video files,
HLS/DASH chunks). One of them is based on curl_cffi, whose libcurl can speak HTTP/3.
When enabled, this module:
  * ranks the curl_cffi handler above the default one, so every request goes through it, and
  * makes its sessions ask for HTTP/3. libcurl falls back to HTTP/2 / 1.1 by itself when a
    server doesn't offer HTTP/3, so nothing breaks on such sites.

`stats` counts the HTTP versions servers actually answered with (useful to confirm QUIC).
"""
from __future__ import annotations

import threading
from collections import Counter

_enabled = False
_installed = False
_lock = threading.Lock()
stats: Counter = Counter()            # e.g. {"HTTP/3": 120, "HTTP/2": 3}

_VERSION_NAMES = {30: "HTTP/3", 3: "HTTP/3", 20: "HTTP/2", 2: "HTTP/2", 11: "HTTP/1.1", 10: "HTTP/1.0"}


def available() -> bool:
    try:
        from curl_cffi import CurlHttpVersion  # noqa: F401
        from yt_dlp.networking import _curlcffi  # noqa: F401
        return hasattr(CurlHttpVersion, "V3")
    except Exception:  # noqa: BLE001
        return False


def set_enabled(enabled: bool) -> None:
    """Turn HTTP/3 on or off for YoutubeDL instances created from now on."""
    global _enabled
    _install()
    _enabled = bool(enabled) and _installed


def is_enabled() -> bool:
    return _enabled


def _install() -> None:
    global _installed
    with _lock:
        if _installed or not available():
            return
        import curl_cffi.requests
        from curl_cffi import CurlHttpVersion
        from yt_dlp.networking import _curlcffi
        from yt_dlp.networking.common import register_preference

        class _H3Session(curl_cffi.requests.Session):
            def request(self, *args, **kwargs):
                kwargs.setdefault("http_version", CurlHttpVersion.V3)
                response = super().request(*args, **kwargs)
                version = getattr(response, "http_version", None)
                stats[_VERSION_NAMES.get(version, f"other ({version})")] += 1
                return response

        handler = _curlcffi.CurlCFFIRH
        original_create = handler._create_instance

        def _create_instance(self, cookiejar=None):
            if _enabled:
                return _H3Session(cookies=cookiejar)
            return original_create(self, cookiejar)

        handler._create_instance = _create_instance

        @register_preference(handler)
        def _prefer_curl_for_http3(rh, request):
            # Built-in scores: requests +100, curl_cffi -100 (+1000 when a site needs
            # browser impersonation). +300 puts curl_cffi first for every request.
            return 300 if _enabled else 0

        _installed = True
