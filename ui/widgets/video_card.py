"""The card shown after a fetch in single mode: preview on the left, options on the right.

Works for a single video and for playlists (which add a checkbox list of videos).
Under "Save to" it shows the file name the download will get; the clock button next to
Download opens the schedule dialog.
"""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (QButtonGroup, QFileDialog, QFrame, QHBoxLayout, QLineEdit,
                               QListWidget, QListWidgetItem, QPushButton, QVBoxLayout, QWidget)

from core import filename
from core.settings import Settings
from core.utils import human_duration, human_size

from ..icons import icon
from ..theme import colors
from .common import ElidedLabel, icon_button, label, set_prop
from .thumbnail import ThumbView

PLAYLIST_QUALITIES = [{"key": "best", "label": "Best", "size": 0},
                      {"key": "1080", "label": "1080p", "size": 0},
                      {"key": "720", "label": "720p", "size": 0},
                      {"key": "480", "label": "480p", "size": 0}]


class VideoCard(QFrame):
    # {"fmt", "quality", "folder", "entries": [info-like dicts]}
    download_requested = Signal(dict)
    schedule_clicked = Signal()

    def __init__(self, settings: Settings, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("Card")
        self.settings = settings
        self.info: dict = {}
        self._quality_buttons: list[QPushButton] = []

        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 18, 18, 18)
        outer.setSpacing(16)

        top = QHBoxLayout()
        top.setSpacing(22)
        outer.addLayout(top)

        # ---- left: preview ----
        left = QVBoxLayout()
        left.setSpacing(8)
        self.thumb = ThumbView(320, 180, radius=8)
        self.title = label("", "CardTitle", wrap=True)
        self.title.setFixedWidth(320)
        self.title.setMaximumHeight(48)
        self.uploader = ElidedLabel("", obj="Muted")
        self.uploader.setFixedWidth(320)
        self.site = label("", "Muted")
        self.history_note = label("", "Pill")
        set_prop(self.history_note, "kind", "amber")
        self.history_note.hide()
        left.addWidget(self.thumb)
        left.addWidget(self.title)
        left.addWidget(self.uploader)
        left.addWidget(self.site)
        left.addWidget(self.history_note, 0, Qt.AlignmentFlag.AlignLeft)
        left.addStretch(1)
        top.addLayout(left)

        # ---- right: options ----
        right = QVBoxLayout()
        right.setSpacing(8)
        top.addLayout(right, 1)

        right.addWidget(label("FORMAT", "Caption"))
        fmt_row = QHBoxLayout()
        fmt_row.setSpacing(8)
        self.btn_video = self._segment("Video · MP4")
        self.btn_audio = self._segment("Audio · MP3")
        self._fmt_group = QButtonGroup(self)
        self._fmt_group.addButton(self.btn_video)
        self._fmt_group.addButton(self.btn_audio)
        fmt_row.addWidget(self.btn_video)
        fmt_row.addWidget(self.btn_audio)
        fmt_row.addStretch(1)
        right.addLayout(fmt_row)
        self.btn_video.toggled.connect(self._format_changed)

        right.addSpacing(6)
        right.addWidget(label("QUALITY", "Caption"))
        self._quality_row = QHBoxLayout()
        self._quality_row.setSpacing(8)
        self._quality_group = QButtonGroup(self)
        self._quality_group.buttonClicked.connect(lambda _b: self._update_name_hint())
        right.addLayout(self._quality_row)
        self.audio_note = label("", "Muted")
        right.addWidget(self.audio_note)

        right.addSpacing(6)
        right.addWidget(label("SAVE TO", "Caption"))
        folder_row = QHBoxLayout()
        folder_row.setSpacing(8)
        self.folder = QLineEdit()
        self.folder.setMinimumHeight(34)
        self.btn_browse = icon_button("folder", "Choose folder", size=18)
        self.btn_browse.setObjectName("")       # use the normal bordered button look
        self.btn_browse.setFixedSize(38, 34)
        self.btn_browse.clicked.connect(self._browse)
        folder_row.addWidget(self.folder, 1)
        folder_row.addWidget(self.btn_browse)
        right.addLayout(folder_row)
        self.name_hint = ElidedLabel("", obj="NameHint")
        right.addWidget(self.name_hint)

        right.addStretch(1)
        go_row = QHBoxLayout()
        go_row.setSpacing(8)
        self.btn_schedule = QPushButton("  Schedule")
        self.btn_schedule.setObjectName("ClockBtn")
        self.btn_schedule.setIcon(icon("clock", size=20))
        self.btn_schedule.setIconSize(QSize(20, 20))
        self.btn_schedule.setFixedHeight(46)
        self.btn_schedule.setMinimumWidth(124)
        self.btn_schedule.setToolTip("Schedule this download")
        self.btn_schedule.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_schedule.clicked.connect(self.schedule_clicked)
        self.btn_download = QPushButton("  Download")
        self.btn_download.setObjectName("BigPrimary")
        self.btn_download.setIcon(icon("download", "#FFFFFF", 18))
        self.btn_download.setIconSize(QSize(18, 18))
        self.btn_download.setMinimumHeight(46)
        self.btn_download.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_download.clicked.connect(self.trigger_download)
        go_row.addWidget(self.btn_schedule)
        go_row.addWidget(self.btn_download, 1)
        right.addLayout(go_row)
        self.schedule_note = label("", "Note")
        set_prop(self.schedule_note, "kind", "warn")
        self.schedule_note.hide()
        right.addWidget(self.schedule_note)

        # ---- playlist list (hidden for single videos) ----
        self.playlist_box = QWidget()
        pl = QVBoxLayout(self.playlist_box)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(8)
        head = QHBoxLayout()
        self.playlist_label = label("", "Section")
        btn_all = QPushButton("Select all")
        btn_all.setObjectName("Link")
        btn_none = QPushButton("Select none")
        btn_none.setObjectName("Link")
        btn_all.clicked.connect(lambda: self._check_all(True))
        btn_none.clicked.connect(lambda: self._check_all(False))
        head.addWidget(self.playlist_label)
        head.addStretch(1)
        head.addWidget(btn_all)
        head.addWidget(btn_none)
        pl.addLayout(head)
        self.entry_list = QListWidget()
        self.entry_list.setMinimumHeight(160)
        self.entry_list.setMaximumHeight(300)
        self.entry_list.itemChanged.connect(self._update_download_label)
        pl.addWidget(self.entry_list)
        outer.addWidget(self.playlist_box)
        self.playlist_box.hide()

    # ------------------------------------------------------------------ building
    def _segment(self, text: str) -> QPushButton:
        btn = QPushButton(text)
        btn.setObjectName("Segment")
        btn.setCheckable(True)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        return btn

    def _set_qualities(self, qualities: list[dict]) -> None:
        for btn in self._quality_buttons:
            self._quality_group.removeButton(btn)
            btn.hide()
            btn.setParent(None)
            btn.deleteLater()
        self._quality_buttons = []
        while self._quality_row.count():
            self._quality_row.takeAt(0)

        for q in qualities:
            text = q["label"] + (f"\n~{human_size(q['size'])}" if q.get("size") else "")
            btn = QPushButton(text)
            btn.setObjectName("Quality")
            btn.setCheckable(True)
            btn.setMinimumWidth(84)
            btn.setMinimumHeight(48 if q.get("size") else 36)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setProperty("q", q["key"])
            btn.setProperty("vheight", q.get("height") or 0)   # not "height": QWidget already has one
            self._quality_group.addButton(btn)
            self._quality_row.addWidget(btn)
            self._quality_buttons.append(btn)
        self._quality_row.addStretch(1)

        wanted = self.settings.default_quality
        chosen = next((b for b in self._quality_buttons if b.property("q") == wanted), None)
        (chosen or self._quality_buttons[0]).setChecked(True)

    def _reset_common(self, info: dict) -> None:
        self.info = info
        self.thumb.set_url(info.get("thumbnail", ""), info.get("url", ""))
        self.folder.setText(self.settings.download_folder)
        self.set_history_note("")
        if self.settings.default_format == "audio":
            self.btn_audio.setChecked(True)
        else:
            self.btn_video.setChecked(True)

    def set_video(self, info: dict) -> None:
        self._reset_common(info)
        self.thumb.set_duration(human_duration(info.get("duration")))
        self.title.setText(info.get("title", ""))
        self.title.setToolTip(info.get("title", ""))
        self.uploader.set_full_text(info.get("uploader", ""))
        self.site.setText(info.get("site", ""))
        self._set_qualities(info.get("qualities") or PLAYLIST_QUALITIES[:1])
        mp3 = info.get("mp3_size")
        self._mp3_note = "MP3 · 192 kbps" + (f" · ~{human_size(mp3)}" if mp3 else "")
        self.playlist_box.hide()
        self._format_changed()
        self._update_download_label()

    def set_playlist(self, info: dict) -> None:
        self._reset_common(info)
        self.thumb.set_duration("")
        entries = info.get("entries") or []
        self.title.setText(info.get("title", "Playlist"))
        self.title.setToolTip(info.get("title", ""))
        self.uploader.set_full_text(info.get("uploader", ""))
        self.site.setText(f"{info.get('site', '')} · Playlist · {len(entries)} videos")
        self._set_qualities(PLAYLIST_QUALITIES)
        self._mp3_note = "MP3 · 192 kbps"

        self.entry_list.blockSignals(True)
        self.entry_list.clear()
        for index, entry in enumerate(entries, 1):
            duration = human_duration(entry.get("duration"))
            text = f"{index}.  {entry['title']}" + (f"   ({duration})" if duration else "")
            item = QListWidgetItem(text)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
            item.setData(Qt.ItemDataRole.UserRole, entry)
            self.entry_list.addItem(item)
        self.entry_list.blockSignals(False)
        self.playlist_label.setText(f"{info.get('title', 'Playlist')} · {len(entries)} videos")
        self.playlist_box.show()
        self._format_changed()
        self._update_download_label()

    def set_history_note(self, text: str) -> None:
        """Amber 'Already downloaded · 12 Dec' under the preview ('' hides it)."""
        self.history_note.setText(text)
        self.history_note.setVisible(bool(text))

    def set_schedule_text(self, text: str) -> None:
        """Show the chosen schedule under the Download button ('' = start now)."""
        set_prop(self.btn_schedule, "active", bool(text))
        self.btn_schedule.setIcon(icon("clock", colors()["warn_text"] if text else "#8E8E93", 20))
        self.schedule_note.setText(f"Scheduled · {text}  (click the clock to change)" if text else "")
        self.schedule_note.setVisible(bool(text))
        self.btn_download.setText("  Schedule download" if text else "  Download")

    def refresh_name_hint(self) -> None:
        """Re-render the file name, e.g. after the template changed in Settings."""
        self._update_name_hint()

    # ------------------------------------------------------------------ behaviour
    def _format_changed(self, *_args) -> None:
        audio = self.btn_audio.isChecked()
        for btn in self._quality_buttons:
            btn.setEnabled(not audio)
        self.audio_note.setText(getattr(self, "_mp3_note", "") if audio else "")
        self.audio_note.setVisible(audio)
        self._update_name_hint()

    def _update_name_hint(self) -> None:
        if not self.info:
            return
        audio = self.btn_audio.isChecked()
        checked = self._quality_group.checkedButton()
        if audio:
            quality = "audio"
        elif checked and checked.property("vheight"):
            quality = f"{checked.property('vheight')}p"
        else:
            quality = filename.quality_text("video", checked.property("q") if checked else "best")
        if self.info.get("kind") == "playlist":
            values = dict(filename.SAMPLE, channel=self.info.get("uploader") or "Channel",
                          title="Video title", site=self.info.get("site", ""))
            prefix = "Names like: "
        else:
            values = filename.values_from_info(self.info)
            prefix = "Name: "
        name = filename.render_preview(self.settings.filename_template, values, quality)
        self.name_hint.set_full_text(prefix + name + (".mp3" if audio else ".mp4"))

    def _check_all(self, checked: bool) -> None:
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for i in range(self.entry_list.count()):
            self.entry_list.item(i).setCheckState(state)

    def selected_entries(self) -> list[dict]:
        if self.info.get("kind") != "playlist":
            return [dict(self.info)]
        chosen = []
        for i in range(self.entry_list.count()):
            item = self.entry_list.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                entry = dict(item.data(Qt.ItemDataRole.UserRole))
                entry.setdefault("site", self.info.get("site", ""))
                chosen.append(entry)
        return chosen

    def _update_download_label(self, *_args) -> None:
        if self.info.get("kind") == "playlist":
            count = len(self.selected_entries())
            self.btn_download.setText(f"  Download {count} video{'s' if count != 1 else ''}")
            self.btn_download.setEnabled(count > 0)
        else:
            self.btn_download.setEnabled(True)

    def _browse(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Save downloads to", self.folder.text())
        if folder:
            self.folder.setText(folder.replace("/", "\\"))

    def trigger_download(self) -> None:
        if not self.isVisible() or not self.btn_download.isEnabled():
            return
        entries = self.selected_entries()
        if not entries:
            return
        checked = self._quality_group.checkedButton()
        self.download_requested.emit({
            "fmt": "audio" if self.btn_audio.isChecked() else "video",
            "quality": checked.property("q") if checked else "best",
            "folder": self.folder.text().strip() or self.settings.download_folder,
            "entries": entries,
        })
