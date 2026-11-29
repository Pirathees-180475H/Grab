"""Frameless main window. The X button quits (or hides to the tray if that setting is on).
Wires the pieces together:

  database + settings + queue + scheduler      (core)
  Download / Queue / History / Settings pages
  clipboard watcher -> "Link copied" popup (or straight into the batch list)
  drag and drop of links and .txt files
  tray icon: closing the window keeps Grab running there; Quit is in the tray menu
"""
from __future__ import annotations

from PySide6.QtCore import QByteArray, QEvent, QPoint, QRunnable, QThreadPool, QTimer, Qt
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QMainWindow, QStackedWidget,
                               QSystemTrayIcon, QVBoxLayout, QWidget)

from core import updater, url_utils
from core.clipboard_watcher import ClipboardWatcher
from core.history_db import Database
from core.queue_manager import DOWNLOADING, QUEUED, Job, QueueManager
from core.scheduler import Scheduler
from core.settings import load_settings, save_settings
from core.utils import find_ffmpeg

from .clipboard_popup import ClipboardPopup
from .download_page import DownloadPage
from .drop_overlay import DropHandler
from .enqueue import Enqueuer, entry_from_info
from .history_page import HistoryPage
from .icons import pixmap
from .queue_page import QueuePage
from .settings_page import SettingsPage
from .theme import build_qss, pick_font
from .tray import Tray
from .widgets.common import open_folder
from .widgets.dialog import ConfirmDialog
from .widgets.sidebar import Sidebar
from .widgets.title_bar import TitleBar

RESIZE_MARGIN = 6
PAGE_DOWNLOAD, PAGE_QUEUE, PAGE_HISTORY, PAGE_SETTINGS = range(4)


class _WarmUp(QRunnable):
    """Loads yt-dlp's extractor list in the background so the first clipboard check is fast."""

    def run(self) -> None:
        url_utils.warm_up()


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.db = Database()
        self.settings = load_settings(self.db)
        self.queue = QueueManager(self.settings, self.db, self)
        self.scheduler = Scheduler(self.queue, self.settings, self)
        self.enqueuer = Enqueuer(self.settings, self.db, self.queue)
        self._font = pick_font()
        self._toast_path = ""            # folder opened when a toast is clicked
        self._edge_cursor = False
        self._filter_installed = False
        self._quitting = False

        self.setWindowFlag(Qt.WindowType.FramelessWindowHint)
        self.setWindowTitle("Grab · Video Downloader")
        self.app_icon = QIcon(pixmap("app", size=64))
        self.setWindowIcon(self.app_icon)
        self.setMinimumSize(1040, 680)
        self.resize(1280, 840)

        # ---- layout ----
        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        v = QVBoxLayout(root)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.title_bar = TitleBar(self)
        v.addWidget(self.title_bar)
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        v.addLayout(body, 1)

        self.sidebar = Sidebar()
        body.addWidget(self.sidebar)
        self.stack = QStackedWidget()
        body.addWidget(self.stack, 1)

        self.download_page = DownloadPage(self.settings, self.queue, self.enqueuer)
        self.queue_page = QueuePage(self.queue)
        self.history_page = HistoryPage(self.db)
        self.settings_page = SettingsPage(self.settings, self.db)
        for page in (self.download_page, self.queue_page, self.history_page, self.settings_page):
            self.stack.addWidget(page)

        # ---- tray, clipboard, popup, drag & drop ----
        self.tray = Tray(self.app_icon, self)
        self.tray.show()
        self.watcher = ClipboardWatcher(self.settings, self)
        self.popup = ClipboardPopup(self.settings)
        self.drops = DropHandler(self, root, self.settings)

        self._connect()
        self._shortcuts()
        self.apply_theme(self.settings.theme)
        self._restore_geometry()
        self._check_tools()
        self._update_tray_menu()

        self.scheduler.start()
        QThreadPool.globalInstance().start(_WarmUp())
        if self.queue.resumed_count:
            QTimer.singleShot(1500, lambda: self._toast(
                "Resuming downloads",
                f"{self.queue.resumed_count} unfinished download"
                f"{'s' if self.queue.resumed_count != 1 else ''} continue where they stopped."))

    # ------------------------------------------------------------------ wiring
    def _connect(self) -> None:
        self.sidebar.page_selected.connect(self._show_page)
        self.queue.pending_count_changed.connect(self.sidebar.queue_button.set_badge)
        self.sidebar.queue_button.set_badge(self.queue.pending_count())
        self.queue.job_completed.connect(self._on_job_completed)
        self.queue.notice.connect(lambda text: self._toast("Grab", text, 8000))

        self.download_page.batch.go_to_queue.connect(lambda: self.sidebar.select(PAGE_QUEUE))

        self.settings_page.theme_changed.connect(self.apply_theme)
        self.settings_page.max_changed.connect(self.queue.set_max_simultaneous)
        self.settings_page.ytdlp_status.connect(
            lambda state, text: self.sidebar.ytdlp_status.set_state(state, text))
        self.settings_page.template_changed.connect(self.download_page.refresh_name_hints)
        self.settings_page.watcher_changed.connect(self._update_tray_menu)
        self.settings_page.history_cleared.connect(self.history_page.refresh)

        self.watcher.link_copied.connect(self._on_link_copied)
        self.watcher.paused_changed.connect(lambda _p: self._update_tray_menu())
        self.popup.download_requested.connect(self._on_popup_download)
        self.popup.add_to_batch.connect(self._add_to_batch)
        self.popup.pause_watcher.connect(lambda: self.watcher.set_paused(True))

        self.tray.open_requested.connect(self.bring_to_front)
        self.tray.toggle_watcher.connect(self.watcher.toggle_paused)
        self.tray.quit_requested.connect(self.quit_app)
        self.tray.messageClicked.connect(self._on_toast_clicked)

        self.drops.links_dropped.connect(self._on_links_dropped)

    def _shortcuts(self) -> None:
        paste = QShortcut(QKeySequence(QKeySequence.StandardKey.Paste), self)
        paste.activated.connect(self._on_ctrl_v)
        for key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            enter = QShortcut(QKeySequence(key), self)
            enter.activated.connect(self._on_enter)

    # ------------------------------------------------------------------ pages / theme
    def _show_page(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        page = self.stack.currentWidget()
        if page is self.history_page:
            self.history_page.refresh()
        elif page is self.settings_page:
            self.settings_page.sync_from_settings()

    def apply_theme(self, theme: str) -> None:
        QApplication.instance().setStyleSheet(build_qss(theme, self._font))
        self.update()

    # ------------------------------------------------------------------ status dots
    def _check_tools(self) -> None:
        ffmpeg = find_ffmpeg()
        if ffmpeg:
            self.sidebar.ffmpeg_status.set_state("ok", "ffmpeg found", ffmpeg)
        else:
            self.sidebar.ffmpeg_status.set_state(
                "bad", "ffmpeg not found", "Put ffmpeg.exe and ffprobe.exe in the bin folder.")

        try:
            version = updater.current_version()
        except Exception:  # noqa: BLE001
            version = "?"
        if not self.settings.check_updates_on_startup:
            self.sidebar.ytdlp_status.set_state("unknown", f"yt-dlp {version}",
                                                "Update check on startup is turned off.")
            return
        self.sidebar.ytdlp_status.set_state("unknown", "Checking yt-dlp...")
        self._update_signals = updater.UpdateSignals(self)
        self._update_signals.checked.connect(self._on_update_checked)
        QThreadPool.globalInstance().start(updater.CheckTask(self._update_signals))

    def _on_update_checked(self, current: str, latest: str, error: str) -> None:
        if error:
            self.sidebar.ytdlp_status.set_state("unknown", f"yt-dlp {current}",
                                                "Couldn't check for updates (offline?).")
        elif updater.is_newer(latest, current):
            self.sidebar.ytdlp_status.set_state(
                "bad", "yt-dlp update available",
                f"Installed {current}, latest {latest}. Update it in Settings.")
        else:
            self.sidebar.ytdlp_status.set_state("ok", "yt-dlp up to date", f"Version {current}")

    # ------------------------------------------------------------------ toasts
    def _toast(self, title: str, text: str, msecs: int = 4000, path: str = "") -> None:
        self._toast_path = path
        self.tray.toast(title, text, msecs)

    def _on_toast_clicked(self) -> None:
        if self._toast_path:
            open_folder(self._toast_path)
        else:
            self.bring_to_front()

    def _on_job_completed(self, job: Job) -> None:
        if self.stack.currentWidget() is self.history_page:
            self.history_page.refresh()
        self._toast("Download finished", job.title, 5000, path=job.filepath)

    # ------------------------------------------------------------------ clipboard
    def _update_tray_menu(self) -> None:
        self.tray.set_watcher_state(self.settings.watch_clipboard, self.watcher.is_paused())

    def _on_link_copied(self, url: str) -> None:
        if self.download_page.is_batch() and self.settings.clipboard_to_batch:
            self._add_to_batch(url)
        else:
            self.popup.show_link(url)

    def _add_to_batch(self, url: str) -> None:
        self.download_page.set_batch_mode(True)
        added = self.download_page.batch.append_links([url])
        self._toast("Added to batch" if added else "Already in the batch list", url, 2500)

    def _on_popup_download(self, request: dict) -> None:
        info = request.get("info")
        if info and info.get("kind") == "playlist":
            entries = [entry_from_info(dict(e, site=info.get("site", ""))) for e in info.get("entries") or []]
        else:
            entries = [entry_from_info(info if info else {"url": request["url"]})]
        parent = self if self.isVisible() and not self.isMinimized() else None
        added, message = self.enqueuer.add_with_checks(
            parent, entries, request["fmt"], request["quality"], self.settings.download_folder)
        self._toast("Added to queue" if added else "Not added", message, 3000)

    # ------------------------------------------------------------------ drag & drop
    def _on_links_dropped(self, links: list[str]) -> None:
        self.sidebar.select(PAGE_DOWNLOAD)
        self.download_page.open_links(links)
        self.activateWindow()

    # ------------------------------------------------------------------ keyboard
    def _on_ctrl_v(self) -> None:
        self.sidebar.select(PAGE_DOWNLOAD)
        self.download_page.paste_and_fetch()

    def _on_enter(self) -> None:
        if self.stack.currentWidget() is self.download_page:
            self.download_page.handle_enter()

    # ------------------------------------------------------------------ window state
    def bring_to_front(self) -> None:
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()

    def changeEvent(self, event) -> None:  # noqa: N802
        if event.type() == QEvent.Type.WindowStateChange:
            self.title_bar.update_max_icon()
            # No border when maximized so the window fills the screen edge to edge.
            self.centralWidget().setStyleSheet("#Root { border: none; }" if self.isMaximized() else "")
        super().changeEvent(event)

    # ------------------------------------------------------------------ resizing a frameless window
    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if not self._filter_installed and self.windowHandle():
            # The QWindow sees every mouse move, even over child widgets.
            self.windowHandle().installEventFilter(self)
            self._filter_installed = True

    def _edges_at(self, pos: QPoint) -> Qt.Edge:
        edges = Qt.Edge(0)
        if self.isMaximized():
            return edges
        m = RESIZE_MARGIN
        if pos.x() <= m:
            edges |= Qt.Edge.LeftEdge
        if pos.x() >= self.width() - m:
            edges |= Qt.Edge.RightEdge
        if pos.y() <= m:
            edges |= Qt.Edge.TopEdge
        if pos.y() >= self.height() - m:
            edges |= Qt.Edge.BottomEdge
        return edges

    @staticmethod
    def _cursor_for(edges: Qt.Edge) -> Qt.CursorShape:
        left, right = bool(edges & Qt.Edge.LeftEdge), bool(edges & Qt.Edge.RightEdge)
        top, bottom = bool(edges & Qt.Edge.TopEdge), bool(edges & Qt.Edge.BottomEdge)
        if (left and top) or (right and bottom):
            return Qt.CursorShape.SizeFDiagCursor
        if (right and top) or (left and bottom):
            return Qt.CursorShape.SizeBDiagCursor
        if left or right:
            return Qt.CursorShape.SizeHorCursor
        return Qt.CursorShape.SizeVerCursor

    def eventFilter(self, obj, event):  # noqa: N802
        if obj is self.windowHandle():
            etype = event.type()
            if etype == QEvent.Type.MouseMove and event.buttons() == Qt.MouseButton.NoButton:
                edges = self._edges_at(event.position().toPoint())
                if edges and not self._edge_cursor:
                    QApplication.setOverrideCursor(self._cursor_for(edges))
                    self._edge_cursor = True
                elif edges and self._edge_cursor:
                    QApplication.changeOverrideCursor(self._cursor_for(edges))
                elif not edges and self._edge_cursor:
                    QApplication.restoreOverrideCursor()
                    self._edge_cursor = False
            elif etype == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                edges = self._edges_at(event.position().toPoint())
                if edges:
                    self.windowHandle().startSystemResize(edges)
                    return True
            elif etype == QEvent.Type.Leave and self._edge_cursor:
                QApplication.restoreOverrideCursor()
                self._edge_cursor = False
        return super().eventFilter(obj, event)

    # ------------------------------------------------------------------ geometry / shutdown
    def _restore_geometry(self) -> None:
        if self.settings.window_geometry:
            try:
                self.restoreGeometry(QByteArray.fromHex(self.settings.window_geometry.encode()))
            except Exception:  # noqa: BLE001
                pass

    def _save_geometry(self) -> None:
        self.settings.window_geometry = bytes(self.saveGeometry().toHex()).decode()
        save_settings(self.settings)

    def closeEvent(self, event) -> None:  # noqa: N802
        """The X button quits Grab (asking first if something is downloading).
        With "Keep running in the tray" on, it hides the window to the tray instead."""
        if not self._quitting and not self.settings.close_to_tray:
            if not self._confirm_quit():
                event.ignore()
                return
            self._quitting = True
            self._shutdown()
            super().closeEvent(event)
            QApplication.instance().quit()
            return
        if not self._quitting and QSystemTrayIcon.isSystemTrayAvailable() and self.tray.isVisible():
            self._save_geometry()
            self.hide()
            event.ignore()
            if not self.settings.tray_hint_shown:
                self.settings.tray_hint_shown = True
                save_settings(self.settings)
                self._toast("Grab is still running",
                            "It keeps watching the clipboard and runs scheduled downloads. "
                            "Right-click the tray icon to quit.", 6000)
            return
        self._shutdown()
        super().closeEvent(event)

    def _confirm_quit(self) -> bool:
        """Ask before quitting while downloads are running. True = go ahead and quit."""
        running = sum(1 for job in self.queue.jobs() if job.status in (DOWNLOADING, QUEUED))
        if not running:
            return True
        self.bring_to_front()
        dialog = ConfirmDialog(
            "Quit Grab?",
            f"{running} download{'s are' if running != 1 else ' is'} still running. They "
            "continue the next time you open Grab (videos from some sites start over).",
            "Quit", self, danger=True)
        return dialog.exec() == QDialog.DialogCode.Accepted

    def quit_app(self) -> None:
        if not self._confirm_quit():
            return
        self._quitting = True
        self.close()
        QApplication.instance().quit()

    def _shutdown(self) -> None:
        self._save_geometry()
        self.popup.dismiss()
        self.popup.close()
        self.scheduler.stop()
        self.download_page.batch.fetcher.wait_done(2000)
        self.queue.shutdown()
        self.tray.hide()
        self.db.close()
