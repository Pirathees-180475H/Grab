"""Watches the clipboard for video links (QClipboard.dataChanged, no polling).

Ignored:
  * anything that isn't a single supported video link
    (known sites by pattern, other sites by yt-dlp's extractor list)
  * the same link copied again within 10 seconds
  * text copied inside Grab itself (Grab is the active app, or Grab put it there)
  * everything while the watcher is paused or turned off in Settings
"""
from __future__ import annotations

import time

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QGuiApplication

from .settings import Settings
from .url_utils import is_supported_link, is_valid_url, normalize_url

REPEAT_WINDOW = 10.0      # seconds


class ClipboardWatcher(QObject):
    link_copied = Signal(str)        # the link as copied
    paused_changed = Signal(bool)

    def __init__(self, settings: Settings, parent: QObject | None = None):
        super().__init__(parent)
        self.settings = settings
        self._paused = False
        self._own_text = ""
        self._recent: dict[str, float] = {}          # normalised link -> time it was shown
        self._clipboard = QGuiApplication.clipboard()
        self._clipboard.dataChanged.connect(self._on_change)

    # ------------------------------------------------------------------ control
    def is_paused(self) -> bool:
        return self._paused

    def set_paused(self, paused: bool) -> None:
        if paused != self._paused:
            self._paused = paused
            self.paused_changed.emit(paused)

    def toggle_paused(self) -> None:
        self.set_paused(not self._paused)

    def copy_text(self, text: str) -> None:
        """Put text on the clipboard from inside Grab without triggering the watcher."""
        self._own_text = text.strip()
        self._clipboard.setText(text)

    # ------------------------------------------------------------------ the check
    def _on_change(self) -> None:
        if self._paused or not self.settings.watch_clipboard:
            return
        if QGuiApplication.applicationState() == Qt.ApplicationState.ApplicationActive:
            return                                   # copied inside one of Grab's windows
        mime = self._clipboard.mimeData()
        if mime is None or not mime.hasText():
            return
        text = mime.text().strip()
        if not text or len(text) > 2048 or "\n" in text or text == self._own_text:
            return
        if not is_valid_url(text):
            return
        norm = normalize_url(text)
        now = time.monotonic()
        self._recent = {k: t for k, t in self._recent.items() if now - t < REPEAT_WINDOW}
        if norm in self._recent:
            return
        if not is_supported_link(text):
            return
        self._recent[norm] = now
        self.link_copied.emit(text)
