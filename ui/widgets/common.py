"""Small shared widgets and helpers."""
from __future__ import annotations

import os
import subprocess

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QFrame, QLabel, QPushButton, QSizePolicy, QWidget

from ..icons import icon


def repolish(widget: QWidget) -> None:
    """Re-apply the style sheet after a dynamic property changed."""
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


def set_prop(widget: QWidget, name: str, value) -> None:
    if widget.property(name) != value:
        widget.setProperty(name, value)
        repolish(widget)


def label(text: str = "", obj: str | None = None, wrap: bool = False) -> QLabel:
    lab = QLabel(text)
    if obj:
        lab.setObjectName(obj)
    lab.setWordWrap(wrap)
    return lab


def divider() -> QFrame:
    line = QFrame()
    line.setObjectName("Divider")
    return line


def icon_button(name: str, tooltip: str, size: int = 16) -> QPushButton:
    btn = QPushButton()
    btn.setObjectName("IconBtn")
    btn.setIcon(icon(name, size=size))
    btn.setIconSize(QSize(size, size))
    btn.setToolTip(tooltip)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    return btn


class ElidedLabel(QLabel):
    """A one-line label that shows "..." when the text is too long (full text in tooltip)."""

    def __init__(self, text: str = "", obj: str | None = None, parent: QWidget | None = None):
        super().__init__(parent)
        if obj:
            self.setObjectName(obj)
        self._full = ""
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(40)
        self.set_full_text(text)

    def set_full_text(self, text: str) -> None:
        self._full = text or ""
        self.setToolTip(self._full)
        self._refresh()

    def full_text(self) -> str:
        return self._full

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt naming
        super().resizeEvent(event)
        self._refresh()

    def _refresh(self) -> None:
        metrics = QFontMetrics(self.font())
        super().setText(metrics.elidedText(self._full, Qt.TextElideMode.ElideRight, max(20, self.width())))


# --------------------------------------------------------------------------- Explorer

def open_folder(path: str) -> None:
    """Open Explorer with the file selected (or just the folder)."""
    if path and os.path.isfile(path):
        subprocess.Popen(f'explorer /select,"{os.path.normpath(path)}"')
    else:
        folder = path if path and os.path.isdir(path) else os.path.dirname(path or "")
        if folder and os.path.isdir(folder):
            os.startfile(folder)  # noqa: S606 - opening a local folder in Explorer


def open_file(path: str) -> bool:
    if path and os.path.isfile(path):
        os.startfile(path)  # noqa: S606 - opening a downloaded file with its default app
        return True
    return False
