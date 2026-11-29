"""Grab · Video Downloader: entry point.

Run from source:   python main.py
Build the .exe:    build.bat

Only one Grab runs at a time (it lives in the tray): starting it again just brings the
running window to the front.
"""
from __future__ import annotations

import os
import sys
import traceback

# Make "core" and "ui" importable no matter where the app is started from.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# A windowed exe has no console: give libraries somewhere harmless to write.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115

from core.updater import install_override_finder  # noqa: E402
from core.utils import app_data_dir  # noqa: E402

install_override_finder()   # must run before anything imports yt_dlp

INSTANCE_KEY = "Grab.VideoDownloader.instance"


def _excepthook(exc_type, exc, tb) -> None:
    """Log unexpected errors to %APPDATA%\\Grab\\error.log instead of dying silently."""
    text = "".join(traceback.format_exception(exc_type, exc, tb))
    try:
        with open(os.path.join(app_data_dir(), "error.log"), "a", encoding="utf-8") as fh:
            fh.write(text + "\n")
    except OSError:
        pass
    sys.__excepthook__(exc_type, exc, tb)


def _signal_running_instance() -> bool:
    """True if another Grab is running (it is asked to show its window)."""
    from PySide6.QtNetwork import QLocalSocket
    socket = QLocalSocket()
    socket.connectToServer(INSTANCE_KEY)
    if socket.waitForConnected(300):
        socket.write(b"show")
        socket.flush()
        socket.waitForBytesWritten(300)
        socket.disconnectFromServer()
        return True
    return False


def main() -> int:
    sys.excepthook = _excepthook
    if sys.platform == "win32":
        try:   # own taskbar icon / toast identity instead of "python.exe"
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Grab.VideoDownloader")
        except Exception:  # noqa: BLE001
            pass

    from PySide6.QtCore import Qt
    from PySide6.QtNetwork import QLocalServer
    from PySide6.QtWidgets import QApplication

    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName("Grab")
    app.setApplicationDisplayName("Grab")
    app.setQuitOnLastWindowClosed(False)        # keep running in the tray

    if _signal_running_instance():
        return 0
    server = QLocalServer()
    QLocalServer.removeServer(INSTANCE_KEY)     # left over after a crash
    server.listen(INSTANCE_KEY)

    from ui.main_window import MainWindow
    window = MainWindow()

    def on_new_instance() -> None:
        conn = server.nextPendingConnection()
        if conn:
            conn.disconnected.connect(conn.deleteLater)
        window.bring_to_front()

    server.newConnection.connect(on_new_instance)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
