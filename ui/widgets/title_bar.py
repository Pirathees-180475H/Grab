"""Custom title bar for the frameless main window."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QWidget

from ..icons import icon, pixmap


class TitleBar(QFrame):
    HEIGHT = 40

    def __init__(self, window: QWidget):
        super().__init__(window)
        self._window = window
        self.setObjectName("TitleBar")
        self.setFixedHeight(self.HEIGHT)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 0, 0, 0)
        layout.setSpacing(10)

        logo = QLabel()
        logo.setPixmap(pixmap("app", size=18))
        title = QLabel("Grab · Video Downloader")
        title.setObjectName("TitleText")
        layout.addWidget(logo)
        layout.addWidget(title)
        layout.addStretch(1)

        self.btn_min = self._button("minimize", "Minimize")
        self.btn_max = self._button("maximize", "Maximize")
        self.btn_close = self._button("close", "Close", obj="CloseBtn")
        for btn in (self.btn_min, self.btn_max, self.btn_close):
            layout.addWidget(btn)

        self.btn_min.clicked.connect(window.showMinimized)
        self.btn_max.clicked.connect(self.toggle_maximized)
        self.btn_close.clicked.connect(window.close)

    def _button(self, name: str, tip: str, obj: str = "TitleBtn") -> QPushButton:
        btn = QPushButton()
        btn.setObjectName(obj)
        btn.setIcon(icon(name, size=14))
        btn.setIconSize(QSize(14, 14))
        btn.setFixedSize(46, self.HEIGHT)
        btn.setToolTip(tip)
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        return btn

    def toggle_maximized(self) -> None:
        if self._window.isMaximized():
            self._window.showNormal()
        else:
            self._window.showMaximized()

    def update_max_icon(self) -> None:
        maximized = self._window.isMaximized()
        self.btn_max.setIcon(icon("restore" if maximized else "maximize", size=14))
        self.btn_max.setToolTip("Restore" if maximized else "Maximize")

    # Drag the window by its title bar (Windows also gives us Aero Snap this way).
    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self._window.windowHandle():
            self._window.windowHandle().startSystemMove()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.toggle_maximized()
            event.accept()
