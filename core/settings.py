"""User settings. Stored in the `settings` table of grab.db (see history_db.py)."""
from __future__ import annotations

from dataclasses import asdict, dataclass, fields

from .filename import DEFAULT_TEMPLATE
from .utils import default_download_folder

QUALITIES = ["best", "1080", "720", "480"]
FORMATS = ["video", "audio"]
BROWSERS = ["chrome", "edge", "firefox"]
DUPLICATE_POLICIES = ["ask", "skip", "download"]
MAX_SIMULTANEOUS = 5                       # highest choice for "Max simultaneous downloads"


@dataclass
class Settings:
    # ---- downloads ----
    download_folder: str = ""
    default_quality: str = "best"          # one of QUALITIES
    default_format: str = "video"          # "video" (MP4) or "audio" (MP3)
    max_simultaneous: int = 2              # 1..MAX_SIMULTANEOUS
    filename_template: str = DEFAULT_TEMPLATE
    smooth_seeking: bool = True            # re-encode videos whose keyframes are >4 s apart
    use_http3: bool = True                 # download over HTTP/3 (QUIC) where servers allow it
    use_browser_cookies: bool = False
    cookies_browser: str = "chrome"        # one of BROWSERS
    # ---- batch / clipboard / drag and drop ----
    batch_mode: bool = False               # last state of the "Batch mode" switch
    watch_clipboard: bool = True
    clipboard_to_batch: bool = True        # copied links go straight to the batch box in batch mode
    accept_drops: bool = True
    # ---- already downloaded ----
    duplicate_policy: str = "ask"          # one of DUPLICATE_POLICIES
    # ---- resume and retry ----
    resume_on_start: bool = True
    retry_attempts: int = 10               # after a dropped connection
    retry_wait: int = 30                   # seconds between attempts
    # ---- schedule ----
    keep_awake: bool = False               # only while scheduled downloads run
    # ---- app ----
    check_updates_on_startup: bool = True
    theme: str = "dark"                    # "dark" or "light"
    window_geometry: str = ""              # hex-encoded QByteArray from saveGeometry()
    tray_hint_shown: bool = False          # "Grab is still running in the tray" shown once
    close_to_tray: bool = False            # X keeps Grab in the tray instead of quitting

    def normalized(self) -> "Settings":
        """Clamp values loaded from disk or typed by the user to something valid."""
        defaults = Settings()
        for f in fields(self):                     # wrong JSON types -> default
            value, default = getattr(self, f.name), getattr(defaults, f.name)
            if isinstance(default, bool):
                if not isinstance(value, bool):
                    setattr(self, f.name, default)
            elif isinstance(default, int):
                try:
                    setattr(self, f.name, int(value))
                except (TypeError, ValueError):
                    setattr(self, f.name, default)
            elif not isinstance(value, str):
                setattr(self, f.name, default)
        if not self.download_folder:
            self.download_folder = default_download_folder()
        if self.default_quality not in QUALITIES:
            self.default_quality = "best"
        if self.default_format not in FORMATS:
            self.default_format = "video"
        self.max_simultaneous = max(1, min(MAX_SIMULTANEOUS, self.max_simultaneous))
        self.retry_attempts = max(1, min(50, self.retry_attempts))
        self.retry_wait = max(5, min(600, self.retry_wait))
        template = self.filename_template.replace("/", "").replace("\\", "").strip()
        self.filename_template = template or DEFAULT_TEMPLATE
        if self.cookies_browser not in BROWSERS:
            self.cookies_browser = "chrome"
        if self.duplicate_policy not in DUPLICATE_POLICIES:
            self.duplicate_policy = "ask"
        if self.theme not in ("dark", "light"):
            self.theme = "dark"
        return self


_store = None     # the Database that load_settings() read from


def load_settings(db) -> Settings:
    global _store
    _store = db
    data = db.settings_load()
    known = {f.name for f in fields(Settings)}
    return Settings(**{k: v for k, v in data.items() if k in known}).normalized()


def save_settings(settings: Settings) -> None:
    if _store is not None:
        _store.settings_save(asdict(settings))
