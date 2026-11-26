"""The small "Link copied" popup at the bottom-right of the screen.

It sits above the taskbar, stays on top and never takes the keyboard focus away from the
app you copied from. Video details are fetched in the background (a placeholder shows
first). It closes by itself after 8 seconds; the countdown pauses while the mouse is
over it.
"""
from __future__ import annotations

from PySide6.QtCore import QThreadPool, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtWidgets import (QComboBox, QFrame, QGraphicsDropShadowEffect, QHBoxLayout,
                               QPushButton, QVBoxLayout, QWidget)

from core.downloader import FetchSignals, FetchTask
from core.settings import Settings
from core.utils import human_duration, human_size

from .widgets.common import ElidedLabel, icon_button, label
from .widgets.site_badge import SiteBadge
from .widgets.thumbnail import ThumbView

CLOSE_AFTER = 8          # seconds
DEFAULT_CHOICES = [("best", "Best"), ("1080", "1080p"), ("720", "720p"), ("480", "480p")]


class ClipboardPopup(QWidget):
    # {"url", "info" (fetch result or None), "fmt", "quality"}
    download_requested = Signal(dict)
    add_to_batch = Signal(str)
    pause_watcher = Signal()

    def __init__(self, settings: Settings):
        super().__init__(None)
        self.settings = settings
        self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                            | Qt.WindowType.WindowStaysOnTopHint
                            | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.url = ""
        self.info: dict | None = None
        self._token = 0
        self._remaining = CLOSE_AFTER
        self._hovered = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 14, 14, 14)
        card = QFrame()
        card.setObjectName("PopupCard")
        card.setFixedWidth(380)
        shadow = QGraphicsDropShadowEffect(card)
        shadow.setBlurRadius(24)
        shadow.setOffset(0, 4)
        shadow.setColor(QColor(0, 0, 0, 110))
        card.setGraphicsEffect(shadow)
        outer.addWidget(card)

        box = QVBoxLayout(card)
        box.setContentsMargins(14, 10, 8, 12)
        box.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(label("Link copied", "PopupTitle"))
        self.badge = SiteBadge()
        head.addWidget(self.badge)
        head.addStretch(1)
        close = icon_button("close", "Close", size=13)
        close.clicked.connect(self.dismiss)
        head.addWidget(close)
        box.addLayout(head)

        mid = QHBoxLayout()
        mid.setSpacing(12)
        self.thumb = ThumbView(112, 63)
        mid.addWidget(self.thumb, 0, Qt.AlignmentFlag.AlignTop)
        text = QVBoxLayout()
        text.setSpacing(3)
        self.title = ElidedLabel("", obj="RowTitle")
        self.title.setMinimumWidth(200)
        self.meta = label("", "Muted")
        text.addWidget(self.title)
        text.addWidget(self.meta)
        text.addStretch(1)
        self.quality = QComboBox()
        self.quality.setObjectName("Mini")
        self.quality.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.quality.setMinimumWidth(200)
        text.addWidget(self.quality, 0, Qt.AlignmentFlag.AlignLeft)
        mid.addLayout(text, 1)
        box.addLayout(mid)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.btn_batch = QPushButton("Add to batch")
        self.btn_download = QPushButton("Download")
        self.btn_download.setObjectName("Primary")
        for btn in (self.btn_batch, self.btn_download):
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
        buttons.addStretch(1)
        buttons.addWidget(self.btn_batch)
        buttons.addWidget(self.btn_download)
        box.addLayout(buttons)

        foot = QHBoxLayout()
        self.countdown = label("", "Countdown")
        pause = QPushButton("Pause watcher")
        pause.setObjectName("SmallLink")
        pause.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        pause.setCursor(Qt.CursorShape.PointingHandCursor)
        foot.addWidget(self.countdown)
        foot.addStretch(1)
        foot.addWidget(pause)
        box.addLayout(foot)

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)
        self._signals = FetchSignals(self)
        self._signals.done.connect(self._on_fetched)
        self._signals.failed.connect(self._on_failed)

        self.btn_download.clicked.connect(self._download)
        self.btn_batch.clicked.connect(self._batch)
        pause.clicked.connect(self._pause_watcher)

    # ------------------------------------------------------------------ showing
    def show_link(self, url: str) -> None:
        """Show (or refresh) the popup for a newly copied link."""
        self.url, self.info = url, None
        self._token += 1
        self.badge.set_url(url, short=True)
        self.title.set_full_text("Loading video details…")
        self.meta.setText(url)
        self.thumb.set_url("")
        self._fill_qualities(None)
        QThreadPool.globalInstance().start(FetchTask(url, self.settings, self._token, self._signals))
        self._remaining = CLOSE_AFTER
        self._update_countdown()
        self._timer.start()
        self.adjustSize()
        self._place()
        self.show()
        self.raise_()

    def _place(self) -> None:
        screen = QGuiApplication.screenAt(self.cursor().pos()) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()                  # excludes the taskbar
        self.move(area.right() - self.width() + 2, area.bottom() - self.height() + 2)

    def dismiss(self) -> None:
        self._timer.stop()
        self._token += 1                                    # ignore a fetch still running
        self.hide()

    # ------------------------------------------------------------------ countdown
    def _tick(self) -> None:
        if self._hovered or self.quality.view().isVisible():
            return
        self._remaining -= 1
        if self._remaining <= 0:
            self.dismiss()
        else:
            self._update_countdown()

    def _update_countdown(self) -> None:
        self.countdown.setText("Paused while the mouse is here" if self._hovered
                               else f"Closes in {self._remaining} s")

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hovered = True
        self._update_countdown()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hovered = False
        self._update_countdown()
        super().leaveEvent(event)

    # ------------------------------------------------------------------ details
    def _fill_qualities(self, info: dict | None) -> None:
        wanted = "audio" if self.settings.default_format == "audio" else self.settings.default_quality
        current = self.quality.currentData() or wanted
        self.quality.clear()
        if info and info.get("kind") == "video":
            for q in info.get("qualities") or []:
                size = f"  ~{human_size(q['size'])}" if q.get("size") else ""
                self.quality.addItem(f"MP4 · {q['label']}{size}", q["key"])
            mp3 = info.get("mp3_size")
            self.quality.addItem("MP3 audio" + (f"  ~{human_size(mp3)}" if mp3 else ""), "audio")
        else:
            for key, text in DEFAULT_CHOICES:
                self.quality.addItem(f"MP4 · {text}", key)
            self.quality.addItem("MP3 audio", "audio")
        index = self.quality.findData(current)
        if index < 0:      # e.g. 1080p doesn't exist: fall back to the next lower one
            keys = [self.quality.itemData(i) for i in range(self.quality.count())]
            for key in ("1080", "720", "480", "best"):
                if key in keys and (current == "best" or key == "best" or int(key) < int(current)):
                    index = keys.index(key)
                    break
        self.quality.setCurrentIndex(max(0, index))

    def _on_fetched(self, token: int, info: dict) -> None:
        if token != self._token:
            return
        self.info = info
        self.title.set_full_text(info.get("title") or self.url)
        if info.get("kind") == "playlist":
            self.meta.setText(f"Playlist · {len(info.get('entries') or [])} videos")
        else:
            parts = [info.get("uploader") or "", human_duration(info.get("duration"))]
            self.meta.setText(" · ".join(p for p in parts if p) or info.get("site", ""))
        self.thumb.set_url(info.get("thumbnail", ""), info.get("url", self.url))
        self._fill_qualities(info)
        self.adjustSize()

    def _on_failed(self, token: int, message: str) -> None:
        if token != self._token:
            return
        self.title.set_full_text("Couldn't read the video details")
        self.meta.setText(message[:90])

    # ------------------------------------------------------------------ buttons
    def _download(self) -> None:
        choice = self.quality.currentData() or "best"
        self.download_requested.emit({
            "url": self.url, "info": self.info,
            "fmt": "audio" if choice == "audio" else "video",
            "quality": "best" if choice == "audio" else choice,
        })
        self.dismiss()

    def _batch(self) -> None:
        self.add_to_batch.emit(self.url)
        self.dismiss()

    def _pause_watcher(self) -> None:
        self.pause_watcher.emit()
        self.dismiss()
