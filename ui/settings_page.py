"""Settings page: cards in two columns. Every change is saved immediately."""
from __future__ import annotations

from PySide6.QtCore import QThreadPool, QTimer, Qt, Signal
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QDialog, QFileDialog, QFrame,
                               QGridLayout, QHBoxLayout, QLineEdit, QPushButton, QScrollArea,
                               QSpinBox, QVBoxLayout, QWidget)

from core import filename, updater
from core.history_db import Database
from core.settings import BROWSERS, MAX_SIMULTANEOUS, QUALITIES, Settings, save_settings

from .widgets.common import divider, label, set_prop
from .widgets.dialog import ConfirmDialog
from .widgets.toggle_switch import ToggleSwitch

QUALITY_LABELS = {"best": "Best available", "1080": "1080p", "720": "720p", "480": "480p"}
BROWSER_LABELS = {"chrome": "Chrome", "edge": "Edge", "firefox": "Firefox"}
POLICY_LABELS = [("ask", "Ask me"), ("skip", "Always skip"), ("download", "Always download")]

_ConfirmDialog = ConfirmDialog       # older name used below


class SettingsPage(QWidget):
    theme_changed = Signal(str)
    max_changed = Signal(int)
    ytdlp_status = Signal(str, str)     # state, text (for the sidebar dot)
    template_changed = Signal()
    watcher_changed = Signal()          # "Watch the clipboard" switched on/off
    history_cleared = Signal()

    def __init__(self, settings: Settings, db: Database, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("Page")
        self.settings = settings
        self.db = db

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        content.setObjectName("PageContent")
        scroll.setWidget(content)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

        layout = QVBoxLayout(content)
        layout.setContentsMargins(36, 28, 36, 28)
        layout.setSpacing(14)
        layout.addWidget(label("Settings", "H1"))
        layout.addWidget(label("Changes are saved automatically.", "Sub"))
        layout.addSpacing(6)

        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(0)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        left, right = QVBoxLayout(), QVBoxLayout()
        for col, column in enumerate((left, right)):
            column.setSpacing(16)
            grid.addLayout(column, 0, col, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(grid)
        layout.addStretch(1)

        left.addWidget(self._file_names_card())
        left.addWidget(self._downloads_card())
        left.addWidget(self._appearance_card())
        right.addWidget(self._clipboard_card())
        right.addWidget(self._duplicates_card())
        right.addWidget(self._resume_card())
        right.addWidget(self._schedule_card())
        right.addWidget(self._updates_card())
        left.addStretch(1)
        right.addStretch(1)

    # ================================================================== layout helpers
    def _card(self, title: str) -> tuple[QFrame, QVBoxLayout]:
        card = QFrame()
        card.setObjectName("SettingsCard")
        box = QVBoxLayout(card)
        box.setContentsMargins(20, 16, 20, 16)
        box.setSpacing(10)
        box.addWidget(label(title, "Section"))
        return card, box

    def _row(self, box: QVBoxLayout, title: str, description: str, control: QWidget,
             stacked: bool = False, desc_widget: QWidget | None = None) -> None:
        """Title + description on the left, control on the right (or below if stacked)."""
        box.addWidget(divider())
        text = QVBoxLayout()
        text.setSpacing(2)
        text.addWidget(label(title))
        if desc_widget is not None:
            text.addWidget(desc_widget)
        elif description:
            text.addWidget(label(description, "Muted", wrap=True))
        if stacked:
            box.addLayout(text)
            box.addWidget(control)
            return
        row = QHBoxLayout()
        row.setSpacing(18)
        row.addLayout(text, 1)
        row.addWidget(control, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        box.addLayout(row)

    def _switch(self, name: str) -> ToggleSwitch:
        switch = ToggleSwitch(bool(getattr(self.settings, name)))
        switch.toggled.connect(lambda v, n=name: self._set(n, v))
        return switch

    # ================================================================== cards
    def _file_names_card(self) -> QFrame:
        card, box = self._card("File names")
        self.template = QLineEdit(self.settings.filename_template)
        self.template.setPlaceholderText(filename.DEFAULT_TEMPLATE)
        chips = QGridLayout()
        chips.setHorizontalSpacing(6)
        chips.setVerticalSpacing(6)
        for i, (token, tip) in enumerate(filename.TOKENS):
            chip = QPushButton(token)
            chip.setObjectName("Chip")
            chip.setToolTip(tip)
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.clicked.connect(lambda _c=False, t=token: self._insert_token(t))
            chips.addWidget(chip, i // 3, i % 3)
        box.addWidget(divider())
        box.addWidget(label("Template"))
        box.addWidget(label("Click a token to insert it at the cursor. Characters Windows "
                            "doesn't allow are removed; names are cut at 150 characters; an "
                            "existing file gets “ (1)” instead of being overwritten.", "Muted", wrap=True))
        box.addWidget(self.template)
        box.addLayout(chips)
        box.addWidget(label("PREVIEW", "Caption"))
        self.preview_mp4 = label("", "Preview")
        self.preview_mp3 = label("", "Preview")
        for lab in (self.preview_mp4, self.preview_mp3):
            lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            box.addWidget(lab)
        self.template_note = label("", "Note", wrap=True)
        set_prop(self.template_note, "kind", "warn")
        box.addWidget(self.template_note)
        reset = QPushButton("Reset to default")
        reset.setObjectName("SmallLink")
        reset.clicked.connect(lambda: self.template.setText(filename.DEFAULT_TEMPLATE))
        box.addWidget(reset, 0, Qt.AlignmentFlag.AlignLeft)

        self._template_timer = QTimer(self)
        self._template_timer.setSingleShot(True)
        self._template_timer.setInterval(500)
        self._template_timer.timeout.connect(self._save_template)
        self.template.textChanged.connect(self._template_edited)
        self.template.editingFinished.connect(self._save_template)
        self._update_previews()
        return card

    def _clipboard_card(self) -> QFrame:
        card, box = self._card("Clipboard and drag & drop")
        self.watch = self._switch("watch_clipboard")
        self.watch.toggled.connect(lambda _v: self.watcher_changed.emit())
        self._row(box, "Watch the clipboard for video links",
                  "When you copy a YouTube or other supported link anywhere, a small popup "
                  "offers to download it. Keeps working with the window closed (tray).", self.watch)
        self._row(box, "Add copied links to batch when Batch mode is on",
                  "Skips the popup and appends the link to the batch list.",
                  self._switch("clipboard_to_batch"))
        self._row(box, "Accept dropped links and .txt files",
                  "Drag a link from the browser, or a .txt list, onto the window.",
                  self._switch("accept_drops"))
        return card

    def _duplicates_card(self) -> QFrame:
        card, box = self._card("Already downloaded")
        self.policy = QComboBox()
        for key, text in POLICY_LABELS:
            self.policy.addItem(text, key)
        self.policy.currentIndexChanged.connect(lambda _i: self._set("duplicate_policy", self.policy.currentData()))
        self._row(box, "When a link is already in History",
                  "Checked by site + video id, so youtu.be and youtube.com links match.", self.policy)
        clear_box = QWidget()
        cb = QHBoxLayout(clear_box)
        cb.setContentsMargins(0, 0, 0, 0)
        self.btn_clear_history = QPushButton("Clear History")
        cb.addWidget(self.btn_clear_history)
        self.history_count = label("", "Muted")
        self._row(box, "History", "", clear_box, desc_widget=self.history_count)
        self.btn_clear_history.clicked.connect(self._clear_history)
        self.sync_from_settings()
        return card

    def _resume_card(self) -> QFrame:
        card, box = self._card("Resume and retry")
        self._row(box, "Resume unfinished downloads when Grab starts",
                  "Continues from the partial file after a crash or restart.",
                  self._switch("resume_on_start"))
        self.attempts = QSpinBox()
        self.attempts.setRange(1, 50)
        self.attempts.setValue(self.settings.retry_attempts)
        self.attempts.setSuffix("  attempts")
        self.attempts.setMinimumWidth(130)
        self.attempts.valueChanged.connect(lambda v: self._set("retry_attempts", v))
        self._row(box, "When the connection drops", "Tries again this many times before the "
                  "download shows as failed.", self.attempts)
        self.wait = QSpinBox()
        self.wait.setRange(5, 600)
        self.wait.setSingleStep(5)
        self.wait.setValue(self.settings.retry_wait)
        self.wait.setSuffix("  s")
        self.wait.setMinimumWidth(130)
        self.wait.valueChanged.connect(lambda v: self._set("retry_wait", v))
        self._row(box, "Wait between attempts", "", self.wait)
        return card

    def _schedule_card(self) -> QFrame:
        card, box = self._card("Schedule and closing")
        self._row(box, "Keep the PC awake during scheduled downloads",
                  "Stops Windows from sleeping only while a scheduled download is running. "
                  "The screen can still turn off.", self._switch("keep_awake"))
        self._row(box, "Keep running in the tray when I close the window",
                  "Off: the X button quits Grab. On: Grab stays in the tray so the clipboard "
                  "watcher and scheduled downloads keep working.", self._switch("close_to_tray"))
        return card

    def _downloads_card(self) -> QFrame:
        card, box = self._card("Downloads")
        folder_box = QWidget()
        fb = QHBoxLayout(folder_box)
        fb.setContentsMargins(0, 0, 0, 0)
        self.folder = QLineEdit(self.settings.download_folder)
        btn_browse = QPushButton("Browse...")
        fb.addWidget(self.folder, 1)
        fb.addWidget(btn_browse)
        self._row(box, "Default folder", "Where new downloads are saved.", folder_box, stacked=True)
        btn_browse.clicked.connect(self._browse)
        self.folder.editingFinished.connect(self._save_folder)

        self.quality = QComboBox()
        for key in QUALITIES:
            self.quality.addItem(QUALITY_LABELS[key], key)
        self.quality.setCurrentIndex(QUALITIES.index(self.settings.default_quality))
        self.quality.currentIndexChanged.connect(lambda _i: self._set("default_quality", self.quality.currentData()))
        self._row(box, "Default quality", "Falls back to the next lower one if a video doesn't have it.",
                  self.quality)

        self.format = QComboBox()
        self.format.addItem("Video · MP4", "video")
        self.format.addItem("Audio · MP3", "audio")
        self.format.setCurrentIndex(0 if self.settings.default_format == "video" else 1)
        self.format.currentIndexChanged.connect(lambda _i: self._set("default_format", self.format.currentData()))
        self._row(box, "Default format", "", self.format)

        self.max_sim = QComboBox()
        for n in range(1, MAX_SIMULTANEOUS + 1):
            self.max_sim.addItem(str(n), n)
        self.max_sim.setCurrentIndex(self.settings.max_simultaneous - 1)
        self.max_sim.currentIndexChanged.connect(self._save_max)
        self._row(box, "Max simultaneous downloads", "", self.max_sim)

        cookie_box = QWidget()
        cbx = QHBoxLayout(cookie_box)
        cbx.setContentsMargins(0, 0, 0, 0)
        cbx.setSpacing(10)
        self.use_cookies = ToggleSwitch(self.settings.use_browser_cookies)
        self.browser = QComboBox()
        for key in BROWSERS:
            self.browser.addItem(BROWSER_LABELS[key], key)
        self.browser.setCurrentIndex(BROWSERS.index(self.settings.cookies_browser))
        self.browser.setEnabled(self.settings.use_browser_cookies)
        cbx.addWidget(self.use_cookies)
        cbx.addWidget(self.browser)
        self._row(box, "Cookies from browser",
                  "For age-restricted or members-only videos your own account can watch. "
                  "Close Chrome / Edge first if you get a cookie error.", cookie_box)
        self.use_cookies.toggled.connect(self._save_cookies)
        self.browser.currentIndexChanged.connect(lambda _i: self._set("cookies_browser", self.browser.currentData()))

        self._row(box, "Download over HTTP/3 (QUIC)",
                  "Uses QUIC with servers that support it (YouTube does), normal HTTPS otherwise.",
                  self._switch("use_http3"))
        self._row(box, "Re-encode for smooth seeking",
                  "Only for videos with keyframes far apart, which show blocky frames "
                  "when you skip ahead. Uses your GPU if possible.", self._switch("smooth_seeking"))
        return card

    def _updates_card(self) -> QFrame:
        card, box = self._card("Updates")
        self._row(box, "Check for yt-dlp updates on startup",
                  "Sites change often; a newer yt-dlp usually fixes failed downloads.",
                  self._switch("check_updates_on_startup"))
        update_box = QWidget()
        ub = QHBoxLayout(update_box)
        ub.setContentsMargins(0, 0, 0, 0)
        ub.setSpacing(12)
        self.btn_update = QPushButton("Update yt-dlp now")
        self.btn_update.setObjectName("Primary")
        ub.addWidget(self.btn_update)
        try:
            version = updater.current_version()
        except Exception:  # noqa: BLE001
            version = "unknown"
        self.version_label = label(f"Installed version: {version}", "Muted")
        self._row(box, "yt-dlp", "", update_box, desc_widget=self.version_label)
        self.update_status = label("", "Message", wrap=True)
        self.update_status.hide()
        box.addWidget(self.update_status)
        self._update_signals = updater.UpdateSignals(self)
        self._update_signals.installed.connect(self._on_installed)
        self.btn_update.clicked.connect(self._start_update)
        return card

    def _appearance_card(self) -> QFrame:
        card, box = self._card("Appearance")
        theme_box = QWidget()
        tb = QHBoxLayout(theme_box)
        tb.setContentsMargins(0, 0, 0, 0)
        tb.setSpacing(8)
        self.btn_dark = QPushButton("Dark")
        self.btn_light = QPushButton("Light")
        self._theme_group = QButtonGroup(self)
        for btn in (self.btn_dark, self.btn_light):
            btn.setObjectName("Segment")
            btn.setCheckable(True)
            btn.setMinimumWidth(80)
            self._theme_group.addButton(btn)
            tb.addWidget(btn)
        (self.btn_light if self.settings.theme == "light" else self.btn_dark).setChecked(True)
        self._row(box, "Theme", "", theme_box)
        self.btn_dark.clicked.connect(lambda: self._save_theme("dark"))
        self.btn_light.clicked.connect(lambda: self._save_theme("light"))
        return card

    # ================================================================== saving
    def _set(self, name: str, value) -> None:
        setattr(self.settings, name, value)
        self.settings.normalized()
        save_settings(self.settings)

    def sync_from_settings(self) -> None:
        """Refresh values that can change elsewhere (policy via "Remember my choice")."""
        index = self.policy.findData(self.settings.duplicate_policy)
        self.policy.blockSignals(True)
        self.policy.setCurrentIndex(max(0, index))
        self.policy.blockSignals(False)
        count = self.db.history_count()
        self.history_count.setText(f"{count:,} link{'s' if count != 1 else ''} in History")
        self.btn_clear_history.setEnabled(count > 0)

    def _clear_history(self) -> None:
        count = self.db.history_count()
        dialog = _ConfirmDialog(
            "Clear History?",
            f"Grab will forget all {count:,} downloaded links, so they won't be flagged as "
            "“already downloaded” any more. Your video files are not deleted.",
            "Clear History", self.window())
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.db.history_clear()
            self.sync_from_settings()
            self.history_cleared.emit()

    def _insert_token(self, token: str) -> None:
        self.template.insert(token)
        self.template.setFocus()

    def _template_edited(self, _text: str) -> None:
        self._update_previews()
        self._template_timer.start()

    def _update_previews(self) -> None:
        template = self.template.text()
        mp4 = filename.render_preview(template, filename.SAMPLE, "1080p")
        mp3 = filename.render_preview(template, filename.SAMPLE, "audio")
        self.preview_mp4.setText(f"MP4   {mp4}.mp4")
        self.preview_mp3.setText(f"MP3   {mp3}.mp3")
        problem = filename.template_problem(template)
        self.template_note.setText(problem)
        self.template_note.setVisible(bool(problem))

    def _save_template(self) -> None:
        self._template_timer.stop()
        before = self.settings.filename_template
        self._set("filename_template", self.template.text())
        if self.template.text().strip() == "":
            self.template.blockSignals(True)
            self.template.setText(self.settings.filename_template)
            self.template.blockSignals(False)
            self._update_previews()
        if self.settings.filename_template != before:
            self.template_changed.emit()

    def _browse(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Default download folder", self.folder.text())
        if folder:
            self.folder.setText(folder.replace("/", "\\"))
            self._save_folder()

    def _save_folder(self) -> None:
        self._set("download_folder", self.folder.text().strip())
        self.folder.setText(self.settings.download_folder)

    def _save_max(self, _index: int) -> None:
        self._set("max_simultaneous", self.max_sim.currentData())
        self.max_changed.emit(self.settings.max_simultaneous)

    def _save_cookies(self, enabled: bool) -> None:
        self.browser.setEnabled(enabled)
        self._set("use_browser_cookies", enabled)

    def _save_theme(self, theme: str) -> None:
        self._set("theme", theme)
        self.theme_changed.emit(theme)

    # ================================================================== yt-dlp update
    def _start_update(self) -> None:
        self.btn_update.setEnabled(False)
        self.update_status.setText("Downloading the latest yt-dlp...")
        set_prop(self.update_status, "kind", "info")
        self.update_status.show()
        QThreadPool.globalInstance().start(updater.InstallTask(self._update_signals))

    def _on_installed(self, ok: bool, message: str) -> None:
        self.btn_update.setEnabled(True)
        if ok:
            self.update_status.setText(f"yt-dlp {message} installed. Restart Grab to use it.")
            set_prop(self.update_status, "kind", "ok")
            self.ytdlp_status.emit("warn", "Restart to finish update")
        else:
            self.update_status.setText("Update failed: " + message)
            set_prop(self.update_status, "kind", "error")
