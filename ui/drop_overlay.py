"""Drag and drop: links (from a browser's address bar or a page) and .txt files.

DropHandler watches drag events for the whole main window (an application event filter,
so it works even over text boxes that would normally take the drop) and shows
DropOverlay: a full-window layer with a dashed accent border, "Drop to add links" and
a line such as "links.txt · 12 video links found".
"""
from __future__ import annotations

import os

from PySide6.QtCore import QEvent, QMimeData, QObject, QRectF, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QApplication, QWidget

from core.links_io import extract_links, read_text_file
from core.settings import Settings
from core.url_utils import is_valid_url

from .theme import colors


def links_from_mime(mime: QMimeData) -> tuple[list[str], str]:
    """(links, description) for dragged data. Description is shown on the overlay."""
    links: list[str] = []
    files: list[str] = []
    if mime.hasUrls():
        for qurl in mime.urls():
            if qurl.isLocalFile():
                path = qurl.toLocalFile()
                if path.lower().endswith(".txt") and os.path.isfile(path):
                    try:
                        links.extend(extract_links(read_text_file(path)))
                        files.append(os.path.basename(path))
                    except (OSError, ValueError):
                        pass
            else:
                text = qurl.toString()
                if is_valid_url(text):
                    links.append(text)
    if not links and mime.hasText():
        links = extract_links(mime.text())

    unique, seen = [], set()
    for link in links:
        if link not in seen:
            seen.add(link)
            unique.append(link)
    count = len(unique)
    what = f"{count} video link{'s' if count != 1 else ''} found" if count else "No links found"
    if files:
        name = files[0] if len(files) == 1 else f"{len(files)} files"
        return unique, f"{name} · {what}"
    return unique, what


class DropOverlay(QWidget):
    """Painted layer that covers the whole window while something is dragged over it."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.detail = ""
        self.has_links = True
        self.hide()

    def show_for(self, detail: str, has_links: bool) -> None:
        self.detail, self.has_links = detail, has_links
        self.setGeometry(self.parentWidget().rect())
        self.raise_()
        self.show()
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        c = colors()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(c["overlay"]))
        accent = QColor(c["accent"] if self.has_links else c["muted"])
        pen = QPen(accent, 2.5, Qt.PenStyle.DashLine)
        pen.setDashPattern([6, 5])
        p.setPen(pen)
        p.drawRoundedRect(QRectF(self.rect()).adjusted(18, 18, -18, -18), 16, 16)

        title = QFont(self.font())
        title.setPixelSize(26)
        title.setWeight(QFont.Weight.DemiBold)
        p.setFont(title)
        p.setPen(QColor(c["text"]))
        mid = self.rect().center().y()
        p.drawText(QRectF(0, mid - 40, self.width(), 40), Qt.AlignmentFlag.AlignCenter,
                   "Drop to add links" if self.has_links else "Nothing to add here")
        sub = QFont(self.font())
        sub.setPixelSize(14)
        p.setFont(sub)
        p.setPen(accent if self.has_links else QColor(c["muted"]))
        p.drawText(QRectF(0, mid + 4, self.width(), 26), Qt.AlignmentFlag.AlignCenter, self.detail)
        p.end()


class DropHandler(QObject):
    """Catches drag events anywhere in `window` and emits the dropped links."""

    links_dropped = Signal(list)

    def __init__(self, window: QWidget, overlay_parent: QWidget, settings: Settings):
        super().__init__(window)
        self.window = window
        self.settings = settings
        self.overlay = DropOverlay(overlay_parent)
        self._links: list[str] = []
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.setInterval(80)        # leaving one child widget and entering the next
        self._hide_timer.timeout.connect(self.overlay.hide)
        window.setAcceptDrops(True)
        QApplication.instance().installEventFilter(self)

    def _ours(self, obj) -> bool:
        return isinstance(obj, QWidget) and obj.window() is self.window

    def eventFilter(self, obj, event):  # noqa: N802
        etype = event.type()
        if etype not in (QEvent.Type.DragEnter, QEvent.Type.DragMove,
                         QEvent.Type.DragLeave, QEvent.Type.Drop):
            return False
        if not self.settings.accept_drops or not self._ours(obj):
            return False
        if etype == QEvent.Type.DragEnter:
            self._hide_timer.stop()
            self._links, detail = links_from_mime(event.mimeData())
            self.overlay.show_for(detail, bool(self._links))
            event.acceptProposedAction()
            return True
        if etype == QEvent.Type.DragMove:
            self._hide_timer.stop()
            event.acceptProposedAction()
            return True
        if etype == QEvent.Type.DragLeave:
            self._hide_timer.start()
            return True
        # Drop
        self._hide_timer.stop()
        self.overlay.hide()
        links, _ = links_from_mime(event.mimeData())
        event.acceptProposedAction()
        if links:
            self.links_dropped.emit(links)
        return True
