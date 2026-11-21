"""Single mode of the Download page: paste one link, fetch it, choose options, download.

"Clear" next to Fetch empties the link box and hides the card. Once the card's video is
downloaded (now or earlier), clicking its thumbnail plays the file."""
from __future__ import annotations

import os
from datetime import datetime

from PySide6.QtCore import QEvent, QObject, QThreadPool, QTimer, Qt
from PySide6.QtWidgets import (QApplication, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QVBoxLayout, QWidget)

from core.downloader import FetchSignals, FetchTask
from core.queue_manager import DONE, QueueManager
from core.settings import Settings
from core.url_utils import is_valid_url
from core.utils import short_datetime

from .enqueue import Enqueuer, entry_from_info
from .icons import pixmap
from .schedule_dialog import ScheduleDialog, schedule_chip_text
from .widgets.common import label, set_prop
from .widgets.download_list import DownloadList
from .widgets.site_badge import SiteBadge
from .widgets.video_card import VideoCard


class _FocusWatcher(QObject):
    """Highlights the URL box border while its line edit has focus."""

    def __init__(self, box: QFrame):
        super().__init__(box)
        self.box = box

    def eventFilter(self, obj, event):  # noqa: N802
        if event.type() == QEvent.Type.FocusIn:
            set_prop(self.box, "focused", True)
        elif event.type() == QEvent.Type.FocusOut:
            set_prop(self.box, "focused", False)
        return False


class SinglePanel(QWidget):
    def __init__(self, settings: Settings, queue: QueueManager, enqueuer: Enqueuer,
                 parent: QWidget | None = None):
        super().__init__(parent)
        self.settings = settings
        self.queue = queue
        self.enqueuer = enqueuer
        self._token = 0
        self._fetched_url = ""
        self._previous_text = ""
        self._start: datetime | None = None
        self._stop: datetime | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)

        # ---- URL box ----
        self.url_box = QFrame()
        self.url_box.setObjectName("UrlBox")
        self.url_box.setFixedHeight(48)
        row = QHBoxLayout(self.url_box)
        row.setContentsMargins(14, 0, 6, 0)
        row.setSpacing(10)
        link_icon = QLabel()
        link_icon.setPixmap(pixmap("link", size=18))
        self.url = QLineEdit()
        self.url.setObjectName("UrlInput")
        self.url.setPlaceholderText("https://www.youtube.com/watch?v=...")
        self.url.setClearButtonEnabled(True)
        self.url.installEventFilter(_FocusWatcher(self.url_box))
        self.badge = SiteBadge()
        self.btn_clear = QPushButton("Clear")
        self.btn_clear.setToolTip("Clear the link and the video card")
        self.btn_paste = QPushButton("Paste")
        self.btn_fetch = QPushButton("Fetch")
        self.btn_fetch.setObjectName("Primary")
        for btn in (self.btn_clear, self.btn_paste, self.btn_fetch):
            btn.setFixedHeight(36)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
        row.addWidget(link_icon)
        row.addWidget(self.url, 1)
        row.addWidget(self.badge)
        row.addWidget(self.btn_clear)
        row.addWidget(self.btn_paste)
        row.addWidget(self.btn_fetch)
        layout.addWidget(self.url_box)

        self.message = label("", "Message", wrap=True)
        self.message.hide()
        layout.addWidget(self.message)

        # ---- result card ----
        self.card = VideoCard(settings)
        self.card.hide()
        self.card.download_requested.connect(self._enqueue)
        self.card.schedule_clicked.connect(self._edit_schedule)
        layout.addWidget(self.card)

        # ---- downloads ----
        layout.addSpacing(10)
        head = QHBoxLayout()
        head.addWidget(label("Downloads", "Section"))
        head.addStretch(1)
        self.btn_clear_finished = QPushButton("Clear finished")
        self.btn_clear_finished.setToolTip("Remove finished downloads from this list "
                                           "(the files and History stay)")
        self.btn_clear_finished.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clear_finished.clicked.connect(queue.clear_finished)
        head.addWidget(self.btn_clear_finished)
        layout.addLayout(head)
        self.list = DownloadList(queue, "Nothing downloading yet. Paste a link above to start.")
        layout.addWidget(self.list)
        layout.addStretch(1)

        # ---- wiring ----
        self._signals = FetchSignals(self)
        self._signals.done.connect(self._on_fetched)
        self._signals.failed.connect(self._on_fetch_failed)
        self._auto_timer = QTimer(self)
        self._auto_timer.setSingleShot(True)
        self._auto_timer.setInterval(250)
        self._auto_timer.timeout.connect(self.fetch)

        self.btn_clear.clicked.connect(self.clear)
        self.btn_paste.clicked.connect(self.paste_and_fetch)
        self.btn_fetch.clicked.connect(self.fetch)
        self.url.textChanged.connect(self._on_text_changed)
        # When the card's video finishes downloading, its thumbnail becomes playable.
        queue.job_completed.connect(self._on_job_completed)
        for signal in (queue.job_added, queue.job_removed, queue.job_updated):
            signal.connect(lambda *_a: self._refresh_clear_finished())
        self._refresh_clear_finished()

    # ------------------------------------------------------------------ clearing
    def clear(self) -> None:
        """Empty the link box and hide the video card (downloads keep running)."""
        self._auto_timer.stop()
        self._token += 1                    # ignore a fetch that is still running
        self.btn_fetch.setEnabled(True)
        self.url.clear()
        self._fetched_url = ""
        self._previous_text = ""
        self._start = self._stop = None
        self.card.set_schedule_text("")
        self.card.thumb.set_file("")
        self.card.hide()
        self._show_message("", "info")
        self.url.setFocus()

    def _refresh_clear_finished(self) -> None:
        self.btn_clear_finished.setEnabled(any(j.status == DONE for j in self.queue.jobs()))

    def _card_matches(self, job) -> bool:
        info = self.card.info
        if not self.card.isVisible() or not info or info.get("kind") == "playlist":
            return False
        entry = entry_from_info(info)
        if entry.get("video_id") and job.video_id:
            return entry["video_id"] == job.video_id and entry.get("site_key") == job.site_key
        return bool(entry.get("norm_url")) and entry["norm_url"] == job.norm_url

    def _on_job_completed(self, job) -> None:
        if self._card_matches(job) and job.filepath:
            self.card.thumb.set_file(job.filepath)
            self.card.set_history_note("Downloaded · click the picture to play")

    # ------------------------------------------------------------------ public
    def paste_and_fetch(self) -> None:
        text = QApplication.clipboard().text().strip()
        if text:
            self.set_url_and_fetch(text)
        self.url.setFocus()

    def set_url_and_fetch(self, url: str) -> None:
        self.url.setText(url)
        self.fetch()

    def handle_enter(self) -> None:
        """Enter fetches a new link, or starts the download once it's fetched."""
        text = self.url.text().strip()
        if text and text != self._fetched_url:
            self.fetch()
        elif self.card.isVisible():
            self.card.trigger_download()

    def fetch(self) -> None:
        self._auto_timer.stop()
        url = self.url.text().strip()
        if not url:
            return
        if not is_valid_url(url):
            self._show_message("That doesn't look like a link. It should start with http:// or https://", "error")
            return
        self._token += 1
        self._fetched_url = url
        self.card.hide()
        self._show_message("Fetching video info...", "info")
        self.btn_fetch.setEnabled(False)
        QThreadPool.globalInstance().start(FetchTask(url, self.settings, self._token, self._signals))

    def refresh_name_hint(self) -> None:
        self.card.refresh_name_hint()

    # ------------------------------------------------------------------ internals
    def _show_message(self, text: str, kind: str) -> None:
        self.message.setText(text)
        set_prop(self.message, "kind", kind)
        self.message.setVisible(bool(text))

    def _on_text_changed(self, text: str) -> None:
        text = text.strip()
        self.badge.set_url(text)
        # Auto-fetch when a whole link appears at once (pasted), not while typing.
        if is_valid_url(text) and len(text) - len(self._previous_text) >= 8 and text != self._fetched_url:
            self._auto_timer.start()
        self._previous_text = text

    def _on_fetched(self, token: int, info: dict) -> None:
        if token != self._token:
            return                      # a newer fetch replaced this one
        self.btn_fetch.setEnabled(True)
        self._show_message("", "info")
        if info.get("kind") == "playlist":
            if not info.get("entries"):
                self._show_message("This playlist is empty or its videos are unavailable.", "error")
                return
            self.card.set_playlist(info)
        else:
            self.card.set_video(info)
            self.card.thumb.set_file("")
            hit = self.enqueuer.history_hit(entry_from_info(info))
            if hit:
                path = hit.get("file_path") or ""
                playable = bool(path) and os.path.isfile(path)
                self.card.thumb.set_file(path if playable else "")
                tail = " · click the picture to play" if playable else ""
                try:
                    when = datetime.fromisoformat(hit["downloaded_at"])
                    self.card.set_history_note(f"Already downloaded · {when.day} {when:%b}{tail}")
                    self.card.history_note.setToolTip(short_datetime(when))
                except ValueError:
                    self.card.set_history_note("Already downloaded" + tail)
        self.card.show()

    def _on_fetch_failed(self, token: int, message: str) -> None:
        if token != self._token:
            return
        self.btn_fetch.setEnabled(True)
        self._fetched_url = ""
        self._show_message(message, "error")

    def _edit_schedule(self) -> None:
        dialog = ScheduleDialog(self.window(), self._start, self._stop)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._start, self._stop = dialog.start, dialog.stop
            text = schedule_chip_text(self._start, self._stop)
            self.card.set_schedule_text("" if text == "Now" else text)

    def _enqueue(self, request: dict) -> None:
        # A schedule whose start already passed while the card was open just starts now.
        now = datetime.now()
        start = self._start if self._start and self._start > now else None
        stop = self._stop if self._stop and self._stop > now else None
        entries = [entry_from_info(e) for e in request["entries"]]
        added, message = self.enqueuer.add_with_checks(
            self.window(), entries, request["fmt"], request["quality"], request["folder"], start, stop)
        self._show_message(message, "ok" if added else "info")
        if added:
            self._start = self._stop = None
            self.card.set_schedule_text("")
