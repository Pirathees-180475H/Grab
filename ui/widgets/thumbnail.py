"""Asynchronous thumbnail loading with a small in-memory cache."""
from __future__ import annotations

import os
from collections import OrderedDict
from typing import Callable
from urllib.parse import urlsplit

from PySide6.QtCore import QObject, QRectF, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QPainter, QPainterPath, QPixmap
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import QLabel, QWidget


class ThumbnailLoader(QObject):
    """Downloads images on the UI thread's event loop (QNetworkAccessManager is async)."""

    _instance: "ThumbnailLoader | None" = None
    MAX_CACHE = 200

    @classmethod
    def instance(cls) -> "ThumbnailLoader":
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def __init__(self) -> None:
        super().__init__()
        self._nam = QNetworkAccessManager(self)
        self._cache: OrderedDict[str, QPixmap] = OrderedDict()
        self._pending: dict[str, list[Callable[[QPixmap], None]]] = {}

    def load(self, url: str, callback: Callable[[QPixmap], None], referer: str = "") -> None:
        if not url:
            return
        if url in self._cache:
            self._cache.move_to_end(url)
            callback(self._cache[url])
            return
        if url in self._pending:
            self._pending[url].append(callback)
            return
        self._pending[url] = [callback]
        request = QNetworkRequest(QUrl(url))
        request.setHeader(QNetworkRequest.KnownHeaders.UserAgentHeader, "Mozilla/5.0")
        if referer:
            # Some image servers refuse requests that don't come from their site.
            request.setRawHeader(b"Referer", referer.encode())
        reply = self._nam.get(request)
        reply.finished.connect(lambda r=reply, u=url: self._finished(r, u))

    def _finished(self, reply: QNetworkReply, url: str) -> None:
        callbacks = self._pending.pop(url, [])
        pix = QPixmap()
        if reply.error() == QNetworkReply.NetworkError.NoError:
            pix.loadFromData(reply.readAll())
        reply.deleteLater()
        if not pix.isNull():
            self._cache[url] = pix
            while len(self._cache) > self.MAX_CACHE:
                self._cache.popitem(last=False)
        for cb in callbacks:
            try:
                cb(pix)
            except RuntimeError:     # the widget was deleted while the image loaded
                pass


def _origin(page_url: str) -> str:
    """'https://www.site.com/watch?v=1' -> 'https://www.site.com/'"""
    parts = urlsplit(page_url or "")
    return f"{parts.scheme}://{parts.netloc}/" if parts.scheme and parts.netloc else ""


def cover(pix: QPixmap, width: int, height: int, radius: int, ratio: float) -> QPixmap:
    """Scale to fill width x height (cropping the overflow) and round the corners."""
    w, h = int(width * ratio), int(height * ratio)
    scaled = pix.scaled(w, h, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                        Qt.TransformationMode.SmoothTransformation)
    x, y = (scaled.width() - w) // 2, (scaled.height() - h) // 2
    out = QPixmap(w, h)
    out.fill(Qt.GlobalColor.transparent)
    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, w, h), radius * ratio, radius * ratio)
    painter.setClipPath(path)
    painter.drawPixmap(0, 0, scaled, x, y, w, h)
    painter.end()
    out.setDevicePixelRatio(ratio)
    return out


class ThumbView(QLabel):
    """Fixed-size rounded thumbnail with an optional duration tag in the corner.

    After set_file(path) with an existing file, clicking the thumbnail plays that file
    in the default video player."""

    def __init__(self, width: int, height: int, radius: int = 6, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("Thumb")
        self.setFixedSize(width, height)
        self._radius = radius
        self._url = ""
        self._file = ""
        self._duration = QLabel(self)
        self._duration.setObjectName("DurationTag")
        self._duration.hide()

    def set_file(self, path: str) -> None:
        """Make the thumbnail open `path` when clicked ('' or a missing file: not clickable)."""
        self._file = path if path and os.path.isfile(path) else ""
        clickable = bool(self._file)
        self.setCursor(Qt.CursorShape.PointingHandCursor if clickable else Qt.CursorShape.ArrowCursor)
        self.setToolTip("Click to play the video" if clickable else "")
        self.setProperty("clickable", clickable)
        self.style().unpolish(self)
        self.style().polish(self)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if (event.button() == Qt.MouseButton.LeftButton and self._file
                and self.rect().contains(event.position().toPoint())):
            if os.path.isfile(self._file):
                QDesktopServices.openUrl(QUrl.fromLocalFile(self._file))
            else:
                self.set_file("")            # it was deleted meanwhile
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def set_url(self, url: str, page_url: str = "") -> None:
        """`page_url` is the video page; its site is sent as the Referer."""
        self._url = url or ""
        self.clear()
        if self._url:
            ThumbnailLoader.instance().load(self._url, lambda pix, u=self._url: self._apply(u, pix),
                                            referer=_origin(page_url))

    def _apply(self, url: str, pix: QPixmap) -> None:
        if url != self._url or pix.isNull():
            return
        self.setPixmap(cover(pix, self.width(), self.height(), self._radius, self.devicePixelRatioF()))

    def set_duration(self, text: str) -> None:
        if text:
            self._duration.setText(text)
            self._duration.adjustSize()
            self._duration.move(self.width() - self._duration.width() - 8,
                                self.height() - self._duration.height() - 8)
            self._duration.show()
            self._duration.raise_()
        else:
            self._duration.hide()
