"""System-tray icon. Grab keeps running here when its window is closed, so the clipboard
watcher and scheduled downloads keep working.

Menu: Open Grab · Pause/Resume clipboard watcher · Quit
"""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QMenu, QSystemTrayIcon, QWidget


class Tray(QSystemTrayIcon):
    open_requested = Signal()
    toggle_watcher = Signal()
    quit_requested = Signal()

    def __init__(self, icon: QIcon, parent: QWidget | None = None):
        super().__init__(icon, parent)
        self.setToolTip("Grab · Video Downloader")
        self._menu = QMenu()
        self.open_action = QAction("Open Grab", self._menu)
        self.watcher_action = QAction("Pause clipboard watcher", self._menu)
        self.quit_action = QAction("Quit", self._menu)
        self._menu.addAction(self.open_action)
        self._menu.addAction(self.watcher_action)
        self._menu.addSeparator()
        self._menu.addAction(self.quit_action)
        self.setContextMenu(self._menu)

        self.open_action.triggered.connect(self.open_requested)
        self.watcher_action.triggered.connect(self.toggle_watcher)
        self.quit_action.triggered.connect(self.quit_requested)
        self.activated.connect(self._on_activated)

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger,
                      QSystemTrayIcon.ActivationReason.DoubleClick):
            self.open_requested.emit()

    def set_watcher_state(self, enabled: bool, paused: bool) -> None:
        """Update the menu text: the watcher can be off in Settings, paused, or running."""
        self.watcher_action.setEnabled(enabled)
        if not enabled:
            self.watcher_action.setText("Clipboard watcher is off (Settings)")
        else:
            self.watcher_action.setText("Resume clipboard watcher" if paused else "Pause clipboard watcher")

    def toast(self, title: str, text: str, msecs: int = 4000) -> None:
        if self.isVisible() and QSystemTrayIcon.supportsMessages():
            self.showMessage(title, text, self.icon(), msecs)
