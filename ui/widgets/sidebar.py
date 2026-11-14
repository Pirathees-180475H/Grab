"""Left navigation sidebar with a queue badge and status dots."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (QButtonGroup, QFrame, QHBoxLayout, QLabel, QPushButton,
                               QVBoxLayout, QWidget)

from ..icons import icon
from .common import set_prop


class NavButton(QPushButton):
    def __init__(self, text: str, icon_name: str):
        super().__init__("   " + text)
        self.setObjectName("NavButton")
        self.setCheckable(True)
        self.setFixedHeight(38)
        self.setIcon(icon(icon_name, size=18))
        self.setIconSize(QSize(18, 18))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        inner = QHBoxLayout(self)
        inner.setContentsMargins(0, 0, 10, 0)
        inner.addStretch(1)
        self.badge = QLabel()
        self.badge.setObjectName("NavBadge")
        self.badge.setFixedHeight(18)
        self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.badge.hide()
        inner.addWidget(self.badge)

    def set_badge(self, count: int) -> None:
        self.badge.setText(str(count))
        self.badge.setMinimumWidth(18)
        self.badge.setVisible(count > 0)


class StatusDot(QWidget):
    def __init__(self, text: str):
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 2, 0, 2)
        layout.setSpacing(8)
        self.dot = QLabel()
        self.dot.setObjectName("Dot")
        self.dot.setFixedSize(8, 8)
        self.text = QLabel(text)
        self.text.setObjectName("StatusText")
        layout.addWidget(self.dot)
        layout.addWidget(self.text, 1)

    def set_state(self, state: str, text: str, tooltip: str = "") -> None:
        """state: 'ok' (green), 'bad' (red), 'warn' (amber) or 'unknown' (grey)."""
        set_prop(self.dot, "state", state)
        self.text.setText(text)
        self.setToolTip(tooltip or text)


class Sidebar(QFrame):
    page_selected = Signal(int)

    PAGES = [("Download", "download"), ("Queue", "queue"), ("History", "history"), ("Settings", "settings")]

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("Sidebar")
        self.setFixedWidth(220)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 14)
        layout.setSpacing(4)

        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self.buttons: list[NavButton] = []
        for index, (text, icon_name) in enumerate(self.PAGES):
            btn = NavButton(text, icon_name)
            self._group.addButton(btn, index)
            self.buttons.append(btn)
            layout.addWidget(btn)
        self._group.idClicked.connect(self.page_selected.emit)
        self.buttons[0].setChecked(True)

        layout.addStretch(1)
        self.ytdlp_status = StatusDot("Checking yt-dlp...")
        self.ffmpeg_status = StatusDot("Looking for ffmpeg...")
        layout.addWidget(self.ytdlp_status)
        layout.addWidget(self.ffmpeg_status)

    @property
    def queue_button(self) -> NavButton:
        return self.buttons[1]

    def select(self, index: int) -> None:
        self.buttons[index].setChecked(True)
        self.page_selected.emit(index)
