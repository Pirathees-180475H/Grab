"""Load SVG icons from assets/ and tint them (SVGs use stroke="currentColor")."""
from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from core.utils import resource_path

from .theme import ICON_GRAY


@lru_cache(maxsize=None)
def _svg_source(name: str) -> str:
    with open(resource_path("assets", f"{name}.svg"), encoding="utf-8") as fh:
        return fh.read()


@lru_cache(maxsize=256)
def pixmap(name: str, color: str = ICON_GRAY, size: int = 18, ratio: float = 2.0) -> QPixmap:
    """Render an SVG at `size` logical pixels (drawn at 2x so it stays crisp on HiDPI)."""
    data = _svg_source(name).replace("currentColor", color)
    renderer = QSvgRenderer(QByteArray(data.encode("utf-8")))
    px = QPixmap(int(size * ratio), int(size * ratio))
    px.fill(Qt.GlobalColor.transparent)
    painter = QPainter(px)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter)
    painter.end()
    px.setDevicePixelRatio(ratio)
    return px


def icon(name: str, color: str = ICON_GRAY, size: int = 18) -> QIcon:
    return QIcon(pixmap(name, color, size))
