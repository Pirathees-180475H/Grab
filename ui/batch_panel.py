"""Batch mode of the Download page.

Left card "Links": a monospace text box with line numbers, one link per line, a live
counter ("10 links · 1 duplicate · 0 invalid") and Paste / Clear / Fetch all / Import /
Export. Ctrl+Enter = Fetch all.

Right card "Fetched videos": one row per link (playlists expand into one row per video),
fetched 3 at a time. Row states: Waiting, Fetching…, Ready, Already downloaded, Failed,
Added to queue.

Bottom bar: format / quality for all, folder, when (now or scheduled), a size summary
and "Download all (N)", which is enabled only when every row has finished fetching and
at least one row is ticked.
"""
from __future__ import annotations

import os
from datetime import datetime

from PySide6.QtCore import QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QFont, QKeySequence, QPainter, QShortcut, QTextCursor,
                           QTextFormat)
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog,
                               QFileDialog, QFrame, QHBoxLayout, QLineEdit, QMenu,
                               QPlainTextEdit, QProgressBar, QPushButton, QRadioButton,
                               QScrollArea, QTextEdit, QVBoxLayout, QWidget)

from core import filename
from core.batch import BatchFetcher, append_links, fallback_quality, parse_links
from core.links_io import default_export_name, export_links, link_lines, read_text_file
from core.queue_manager import QueueManager
from core.settings import Settings
from core.url_utils import normalize_url
from core.utils import human_duration, human_size

from .enqueue import Enqueuer, entry_from_info
from .icons import icon
from .schedule_dialog import ScheduleDialog, schedule_chip_text
from .theme import colors, pick_mono_font
from .widgets.common import ElidedLabel, icon_button, label, set_prop
from .widgets.dialog import GrabDialog
from .widgets.thumbnail import ThumbView

QUALITY_CHOICES = [("best", "Best"), ("1080", "1080p"), ("720", "720p"), ("480", "480p")]

WAITING, FETCHING, READY, DUP, FAILED, ADDED = "waiting", "fetching", "ready", "dup", "failed", "added"
FINISHED = (READY, DUP, FAILED, ADDED)


# =========================================================================== text box

class _LineNumbers(QWidget):
    def __init__(self, editor: "LinksEdit"):
        super().__init__(editor)
        self.editor = editor

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(self.editor.number_width(), 0)

    def paintEvent(self, event) -> None:  # noqa: N802
        self.editor.paint_numbers(self, event)


class LinksEdit(QPlainTextEdit):
    """Plain-text box with line numbers. Invalid / duplicate lines get a coloured number."""

    submit = Signal()                # Ctrl+Enter

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("LinksEdit")
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setPlaceholderText("Paste links here, one per line.\n# Lines starting with # are ignored.")
        font = QFont(pick_mono_font())
        font.setPixelSize(12)
        self.setFont(font)
        self.marks: dict[int, str] = {}           # line number -> "invalid" | "duplicate"
        self._numbers = _LineNumbers(self)
        self.blockCountChanged.connect(self._update_margin)
        self.updateRequest.connect(self._update_numbers)
        self._update_margin()

    def number_width(self) -> int:
        digits = max(2, len(str(max(1, self.blockCount()))))
        return 14 + self.fontMetrics().horizontalAdvance("9") * digits

    def _update_margin(self, *_args) -> None:
        self.setViewportMargins(self.number_width(), 0, 0, 0)

    def _update_numbers(self, rect: QRect, dy: int) -> None:
        if dy:
            self._numbers.scroll(0, dy)
        else:
            self._numbers.update(0, rect.y(), self._numbers.width(), rect.height())

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        cr = self.contentsRect()
        self._numbers.setGeometry(QRect(cr.left(), cr.top(), self.number_width(), cr.height()))

    def set_marks(self, marks: dict[int, str]) -> None:
        self.marks = marks
        self._numbers.update()
        # Underline-free hint: tint invalid / duplicate lines slightly.
        selections = []
        c = colors()
        for number, kind in marks.items():
            block = self.document().findBlockByNumber(number - 1)
            if not block.isValid():
                continue
            sel = QTextEdit.ExtraSelection()
            tint = QColor(c["danger"] if kind == "invalid" else c["warn"])
            tint.setAlpha(28)
            sel.format.setBackground(tint)
            sel.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
            sel.cursor = QTextCursor(block)
            selections.append(sel)
        self.setExtraSelections(selections)

    def paint_numbers(self, area: QWidget, event) -> None:
        c = colors()
        p = QPainter(area)
        p.fillRect(event.rect(), QColor(c["input"]))
        block = self.firstVisibleBlock()
        number = block.blockNumber() + 1
        top = int(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        height = self.fontMetrics().height()
        while block.isValid() and top <= event.rect().bottom():
            bottom = top + int(self.blockBoundingRect(block).height())
            if block.isVisible() and bottom >= event.rect().top():
                kind = self.marks.get(number)
                color = {"invalid": c["danger"], "duplicate": c["warn_text"]}.get(kind, c["muted"])
                p.setPen(QColor(color))
                p.drawText(0, top, area.width() - 8, height,
                           Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, str(number))
            block = block.next()
            top = bottom
            number += 1
        p.end()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if (event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                and event.modifiers() & Qt.KeyboardModifier.ControlModifier):
            self.submit.emit()
            event.accept()
            return
        super().keyPressEvent(event)


# =========================================================================== one row

class BatchRow(QFrame):
    changed = Signal()                     # tick, quality or state changed
    retry_clicked = Signal(int)
    remove_clicked = Signal(int)

    def __init__(self, row_id: int, url: str, source: str):
        super().__init__()
        self.setObjectName("BatchRow")
        self.row_id = row_id
        self.url = url
        self.norm = normalize_url(url)
        self.source = source              # normalised link of the text line it came from
        self.state = WAITING
        self.info: dict | None = None
        self.entry: dict | None = None    # queue entry (entry_from_info)
        self._fmt = "video"

        row = QHBoxLayout(self)
        row.setContentsMargins(6, 6, 8, 6)
        row.setSpacing(10)
        self.number = label("", "RowNumber")
        self.number.setFixedWidth(24)
        self.number.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.check = QCheckBox()
        self.check.setEnabled(False)
        self.thumb = ThumbView(80, 45, radius=4)
        text = QVBoxLayout()
        text.setSpacing(2)
        self.title = ElidedLabel(url, obj="RowTitle")
        self.sub = ElidedLabel("", obj="Muted")
        text.addWidget(self.title)
        text.addWidget(self.sub)
        self.quality = QComboBox()
        self.quality.setObjectName("Mini")
        self.quality.setEnabled(False)
        self.quality.setFixedWidth(92)
        keep = self.quality.sizePolicy()
        keep.setRetainSizeWhenHidden(True)            # rows stay aligned while it's hidden
        self.quality.setSizePolicy(keep)
        self.quality.hide()
        self.size = label("", "Muted")
        self.size.setFixedWidth(60)
        self.size.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        status = QVBoxLayout()
        status.setSpacing(2)
        self.status = ElidedLabel("Waiting", obj="State")
        self.status.setFixedWidth(170)
        buttons = QHBoxLayout()
        buttons.setSpacing(2)
        self.btn_retry = self._small("Retry")
        self.btn_remove = self._small("Remove")
        self.btn_skip = self._small("Skip")
        self.btn_again = self._small("Download again")
        for btn in (self.btn_retry, self.btn_remove, self.btn_skip, self.btn_again):
            buttons.addWidget(btn)
            btn.hide()
        buttons.addStretch(1)
        status.addWidget(self.status)
        status.addLayout(buttons)

        row.addWidget(self.number)
        row.addWidget(self.check)
        row.addWidget(self.thumb)
        row.addLayout(text, 1)
        row.addWidget(self.quality)
        row.addWidget(self.size)
        row.addLayout(status)

        self.check.toggled.connect(lambda _v: self.changed.emit())
        self.quality.currentIndexChanged.connect(self._on_quality)
        self.btn_retry.clicked.connect(lambda: self.retry_clicked.emit(self.row_id))
        self.btn_remove.clicked.connect(lambda: self.remove_clicked.emit(self.row_id))
        self.btn_skip.clicked.connect(self._skip)
        self.btn_again.clicked.connect(self._again)

    @staticmethod
    def _small(text: str) -> QPushButton:
        btn = QPushButton(text)
        btn.setObjectName("SmallLink")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        return btn

    # ------------------------------------------------------------------ state
    def _set_state(self, state: str, text: str, kind: str = "") -> None:
        self.state = state
        set_prop(self, "state", {"failed": "failed", "dup": "dup"}.get(state, ""))
        set_prop(self.status, "kind", kind)
        self.status.set_full_text(text)
        self.btn_retry.setVisible(state == FAILED)
        self.btn_remove.setVisible(state == FAILED)
        self.btn_skip.setVisible(state == DUP and self.check.isChecked())
        self.btn_again.setVisible(state == DUP and not self.check.isChecked())
        selectable = state in (READY, DUP)
        self.check.setEnabled(selectable)
        self.quality.setEnabled(selectable and self._fmt == "video")
        self.changed.emit()

    def set_waiting(self) -> None:
        self.check.setChecked(False)
        self._set_state(WAITING, "Waiting")

    def set_fetching(self) -> None:
        self._set_state(FETCHING, "Fetching…", "busy")

    def set_failed(self, message: str) -> None:
        self.check.setChecked(False)
        self._set_state(FAILED, message, "failed")
        self.status.setToolTip(message)
        if not self.info:
            self.sub.set_full_text(self.url)

    def set_ready(self, info: dict, wanted_quality: str, fmt: str) -> None:
        self.info = info
        self.entry = entry_from_info(info)
        self.title.set_full_text(info.get("title") or self.url)
        parts = [info.get("site") or "", human_duration(info.get("duration"))]
        self.sub.set_full_text(" · ".join(p for p in parts if p))
        self.thumb.set_url(info.get("thumbnail", ""), info.get("url", self.url))
        self.quality.blockSignals(True)
        self.quality.clear()
        for q in info.get("qualities") or [{"key": "best", "label": "Best"}]:
            self.quality.addItem(q["label"], q["key"])
        self.quality.blockSignals(False)
        self.quality.show()
        self.set_quality(wanted_quality)
        self._fmt = fmt
        self.check.setChecked(True)
        self._set_state(READY, "Ready", "ready")
        self._update_size()

    def set_duplicate(self, when: str, ticked: bool) -> None:
        """'Already downloaded · 12 Dec' (or already queued). Unticked unless policy says so."""
        self.check.blockSignals(True)
        self.check.setChecked(ticked)
        self.check.blockSignals(False)
        self._set_state(DUP, when, "dup")

    def set_added(self) -> None:
        self.check.blockSignals(True)
        self.check.setChecked(False)
        self.check.blockSignals(False)
        self._set_state(ADDED, "Added to queue", "ready")
        self.check.setEnabled(False)
        self.quality.setEnabled(False)

    def _skip(self) -> None:
        self.check.setChecked(False)
        self._set_state(DUP, self.status.full_text(), "dup")

    def _again(self) -> None:
        self.check.setChecked(True)
        self._set_state(DUP, self.status.full_text(), "dup")

    # ------------------------------------------------------------------ options
    def available_qualities(self) -> list[str]:
        return [self.quality.itemData(i) for i in range(self.quality.count())]

    def set_quality(self, wanted: str) -> None:
        key = fallback_quality(wanted, self.available_qualities())
        index = self.quality.findData(key)
        if index >= 0:
            self.quality.setCurrentIndex(index)

    def set_format(self, fmt: str) -> None:
        self._fmt = fmt
        self.quality.setEnabled(self.state in (READY, DUP) and fmt == "video")
        self._update_size()

    def quality_key(self) -> str:
        return self.quality.currentData() or "best"

    def estimated_size(self) -> int:
        if not self.info:
            return 0
        if self._fmt == "audio":
            return int(self.info.get("mp3_size") or 0)
        key = self.quality_key()
        return next((int(q.get("size") or 0) for q in self.info.get("qualities") or []
                     if q["key"] == key), 0)

    def is_ticked(self) -> bool:
        return self.check.isChecked() and self.state in (READY, DUP)

    def _on_quality(self, _index: int) -> None:
        self._update_size()
        self.changed.emit()

    def _update_size(self) -> None:
        size = self.estimated_size()
        self.size.setText(human_size(size) if size else "")


# =========================================================================== export dialog

class ExportDialog(GrabDialog):
    def __init__(self, counts: dict[str, int], parent: QWidget | None = None):
        super().__init__("Export links", parent, width=380)
        self.body.addWidget(label("What do you want to export?", "Muted"))
        self._group = QButtonGroup(self)
        self.choice = "all"
        for key, text in (("all", "All links"), ("ready", "Only ready"), ("failed", "Only failed")):
            radio = QRadioButton(f"{text}  ({counts.get(key, 0)})")
            radio.setEnabled(counts.get(key, 0) > 0)
            radio.setProperty("key", key)
            self._group.addButton(radio)
            self.body.addWidget(radio)
            if key == "all":
                radio.setChecked(True)
        buttons = self.button_row()
        cancel = QPushButton("Cancel")
        ok = QPushButton("Export…")
        ok.setObjectName("Primary")
        buttons.addWidget(cancel)
        buttons.addWidget(ok)
        cancel.clicked.connect(self.reject)
        ok.clicked.connect(self._ok)

    def _ok(self) -> None:
        checked = self._group.checkedButton()
        self.choice = checked.property("key") if checked else "all"
        self.accept()


# =========================================================================== panel

class BatchPanel(QWidget):
    go_to_queue = Signal()

    def __init__(self, settings: Settings, queue: QueueManager, enqueuer: Enqueuer,
                 parent: QWidget | None = None):
        super().__init__(parent)
        self.settings = settings
        self.queue = queue
        self.enqueuer = enqueuer
        self.fetcher = BatchFetcher(settings, self)
        self.rows: list[BatchRow] = []
        self._by_id: dict[int, BatchRow] = {}
        self._next_id = 1
        self._start: datetime | None = None
        self._stop: datetime | None = None
        self._fmt = settings.default_format

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        cards = QHBoxLayout()
        cards.setSpacing(14)
        layout.addLayout(cards)
        cards.addWidget(self._build_links_card(), 2)
        cards.addWidget(self._build_results_card(), 3)
        layout.addWidget(self._build_bottom_bar())

        self.fetcher.started.connect(self._on_started)
        self.fetcher.ready.connect(self._on_ready)
        self.fetcher.failed.connect(self._on_failed)

        self._count_timer = QTimer(self)
        self._count_timer.setSingleShot(True)
        self._count_timer.setInterval(150)
        self._count_timer.timeout.connect(self._update_counter)
        self.edit.textChanged.connect(self._count_timer.start)
        self.edit.submit.connect(self.fetch_all)
        for keys in ("Ctrl+Return", "Ctrl+Enter"):
            shortcut = QShortcut(QKeySequence(keys), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(self.fetch_all)

        self._update_counter()
        self._refresh()

    # ------------------------------------------------------------------ building
    def _build_links_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        box = QVBoxLayout(card)
        box.setContentsMargins(16, 14, 16, 14)
        box.setSpacing(10)
        head = QHBoxLayout()
        head.addWidget(label("Links", "Section"))
        head.addStretch(1)
        self.counter = label("", "Counter")
        head.addWidget(self.counter)
        box.addLayout(head)

        self.edit = LinksEdit()
        self.edit.setMinimumHeight(330)
        box.addWidget(self.edit, 1)

        row = QHBoxLayout()
        row.setSpacing(6)
        self.btn_paste = QPushButton("Paste")
        self.btn_clear = QPushButton("Clear")
        self.btn_import = icon_button("import", "Import .txt", size=16)
        self.btn_import.setObjectName("")
        self.btn_export = icon_button("export", "Export .txt", size=16)
        self.btn_export.setObjectName("")
        for btn in (self.btn_import, self.btn_export):
            btn.setFixedSize(34, 32)
        self.btn_fetch = QPushButton("Fetch all")
        self.btn_fetch.setObjectName("Primary")
        self.btn_fetch.setToolTip("Ctrl+Enter")
        for btn in (self.btn_paste, self.btn_clear, self.btn_import, self.btn_export):
            row.addWidget(btn)
        row.addStretch(1)
        row.addWidget(self.btn_fetch)
        box.addLayout(row)
        self.note = label("", "Note", wrap=True)
        self.note.hide()
        box.addWidget(self.note)

        self.btn_paste.clicked.connect(self._paste)
        self.btn_clear.clicked.connect(self.clear)
        self.btn_import.clicked.connect(self._import)
        self.btn_export.clicked.connect(self._export)
        self.btn_fetch.clicked.connect(self.fetch_all)
        return card

    def _build_results_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        box = QVBoxLayout(card)
        box.setContentsMargins(16, 14, 16, 14)
        box.setSpacing(8)
        head = QHBoxLayout()
        head.addWidget(label("Fetched videos", "Section"))
        head.addStretch(1)
        self.select_all = QCheckBox("Select all")
        head.addWidget(self.select_all)
        box.addLayout(head)
        self.header_status = label("", "Muted")
        box.addWidget(self.header_status)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setTextVisible(False)
        box.addWidget(self.progress)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setMinimumHeight(330)
        inner = QWidget()
        inner.setObjectName("PageContent")
        inner.setStyleSheet("#PageContent { background: transparent; }")
        self.rows_layout = QVBoxLayout(inner)
        self.rows_layout.setContentsMargins(0, 0, 4, 0)
        self.rows_layout.setSpacing(0)
        self.empty = label("Fetched videos appear here. Add links on the left and press "
                           "Fetch all.", "Empty", wrap=True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.rows_layout.addWidget(self.empty)
        self.rows_layout.addStretch(1)
        self.scroll.setWidget(inner)
        box.addWidget(self.scroll, 1)

        self.select_all.clicked.connect(self._on_select_all)
        return card

    def _build_bottom_bar(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("BottomBar")
        row = QHBoxLayout(bar)
        row.setContentsMargins(16, 12, 16, 12)
        row.setSpacing(18)

        def column(title: str) -> QVBoxLayout:
            col = QVBoxLayout()
            col.setSpacing(4)
            col.addWidget(label(title, "Caption"))
            row.addLayout(col)
            return col

        col = column("FORMAT FOR ALL")
        seg = QHBoxLayout()
        seg.setSpacing(6)
        self.btn_mp4 = QPushButton("MP4")
        self.btn_mp3 = QPushButton("MP3")
        self._fmt_group = QButtonGroup(self)
        for btn in (self.btn_mp4, self.btn_mp3):
            btn.setObjectName("Segment")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self._fmt_group.addButton(btn)
            seg.addWidget(btn)
        (self.btn_mp3 if self._fmt == "audio" else self.btn_mp4).setChecked(True)
        col.addLayout(seg)

        col = column("QUALITY FOR ALL")
        self.quality_all = QComboBox()
        self.quality_all.setMinimumWidth(110)
        for key, text in QUALITY_CHOICES:
            self.quality_all.addItem(text, key)
        self.quality_all.setCurrentIndex(max(0, self.quality_all.findData(self.settings.default_quality)))
        col.addWidget(self.quality_all)

        col = column("SAVE TO")
        folder_row = QHBoxLayout()
        folder_row.setSpacing(6)
        self.folder = QLineEdit(self.settings.download_folder)
        self.folder.setMinimumWidth(180)
        browse = icon_button("folder", "Choose folder", size=16)
        browse.setObjectName("")
        browse.setFixedSize(34, 32)
        folder_row.addWidget(self.folder, 1)
        folder_row.addWidget(browse)
        col.addLayout(folder_row)
        self.name_hint = ElidedLabel("", obj="NameHint")
        col.addWidget(self.name_hint)
        row.setStretch(row.count() - 1, 1)

        col = column("WHEN")
        self.btn_when = QPushButton("Now  ▾")
        self.btn_when.setMinimumWidth(130)
        menu = QMenu(self.btn_when)
        menu.addAction("Now", self._when_now)
        menu.addAction("Schedule…", self._when_schedule)
        self.btn_when.setMenu(menu)
        col.addWidget(self.btn_when)

        go = QVBoxLayout()
        go.setSpacing(4)
        self.summary = label("", "Muted")
        self.summary.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.btn_download = QPushButton("  Download all")
        self.btn_download.setObjectName("BigPrimary")
        self.btn_download.setIcon(icon("download", "#FFFFFF", 18))
        self.btn_download.setIconSize(QSize(18, 18))
        self.btn_download.setMinimumHeight(44)
        self.btn_download.setMinimumWidth(190)
        self.btn_download.setCursor(Qt.CursorShape.PointingHandCursor)
        self.download_note = label("Available when every link is fetched", "Note")
        self.download_note.setAlignment(Qt.AlignmentFlag.AlignRight)
        go.addWidget(self.summary)
        go.addWidget(self.btn_download)
        go.addWidget(self.download_note)
        row.addLayout(go)

        self.btn_mp4.clicked.connect(lambda: self._set_format("video"))
        self.btn_mp3.clicked.connect(lambda: self._set_format("audio"))
        self.quality_all.currentIndexChanged.connect(self._apply_quality_all)
        browse.clicked.connect(self._browse)
        self.btn_download.clicked.connect(self.download_all)
        return bar

    # ------------------------------------------------------------------ text box helpers
    def _show_note(self, text: str, kind: str = "") -> None:
        self.note.setText(text)
        set_prop(self.note, "kind", kind)
        self.note.setVisible(bool(text))

    def _update_counter(self) -> None:
        result = parse_links(self.edit.toPlainText())
        self.counter.setText(result.summary())
        set_prop(self.counter, "warn", bool(result.count("invalid") or result.count("duplicate")))
        self.edit.set_marks({ln.number: ln.kind for ln in result.lines if ln.kind != "link"})
        count = len(result.links)
        self.btn_fetch.setText(f"Fetch all ({count})" if count else "Fetch all")
        self.btn_fetch.setEnabled(count > 0)

    def append_links(self, links: list[str]) -> int:
        """Add links to the end of the text box, skipping ones already there."""
        text, added = append_links(self.edit.toPlainText(), links)
        if added:
            self.edit.setPlainText(text)
            self.edit.moveCursor(QTextCursor.MoveOperation.End)
            self._update_counter()
        return added

    def _paste(self) -> None:
        text = QApplication.clipboard().text()
        added = self.append_links(link_lines(text))
        self._show_note(f"Pasted {added} new link{'s' if added != 1 else ''}." if added
                        else "Nothing new to paste.")

    def paste_from_clipboard(self) -> None:
        self._paste()

    def clear(self) -> None:
        self.fetcher.clear_waiting()
        self.edit.clear()
        for row in list(self.rows):
            self._remove_row(row.row_id, refresh=False)
        self._show_note("")
        self._refresh()

    def _import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import links", self.settings.download_folder,
                                              "Text files (*.txt);;All files (*.*)")
        if path:
            self.import_file(path)

    def import_file(self, path: str) -> int:
        try:
            lines = link_lines(read_text_file(path))
        except (OSError, ValueError) as exc:
            self._show_note(f"Couldn't read {os.path.basename(path)}: {exc}", "error")
            return 0
        added = self.append_links(lines)
        self._show_note(f"Imported {added} link{'s' if added != 1 else ''} from {os.path.basename(path)}."
                        if added else f"No new links in {os.path.basename(path)}.")
        return added

    def _export(self) -> None:
        all_links = [ln.text for ln in parse_links(self.edit.toPlainText()).links]
        ready = [r.url for r in self.rows if r.state in (READY, DUP, ADDED)]
        failed = [r.url for r in self.rows if r.state == FAILED]
        if not all_links:
            self._show_note("Nothing to export yet.")
            return
        dialog = ExportDialog({"all": len(all_links), "ready": len(ready), "failed": len(failed)},
                              self.window())
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        links = {"all": all_links, "ready": ready, "failed": failed}[dialog.choice]
        start = os.path.join(self.settings.download_folder, default_export_name())
        path, _ = QFileDialog.getSaveFileName(self, "Export links", start, "Text files (*.txt)")
        if not path:
            return
        try:
            export_links(path, links)
            self._show_note(f"Exported {len(links)} link{'s' if len(links) != 1 else ''} to "
                            f"{os.path.basename(path)}.")
        except OSError as exc:
            self._show_note(f"Couldn't save the file: {exc}", "error")

    # ------------------------------------------------------------------ rows
    def _new_row(self, url: str, source: str) -> BatchRow:
        row = BatchRow(self._next_id, url, source)
        self._next_id += 1
        row.changed.connect(self._refresh)
        row.retry_clicked.connect(self._retry)
        row.remove_clicked.connect(self._remove_row)
        row.set_format(self._fmt)
        self._by_id[row.row_id] = row
        return row

    def _relayout(self) -> None:
        """Put the row widgets in self.rows order and renumber them."""
        for index, row in enumerate(self.rows, 1):
            self.rows_layout.removeWidget(row)
            self.rows_layout.insertWidget(index - 1, row)
            row.number.setText(str(index))
        self.empty.setVisible(not self.rows)

    def _remove_row(self, row_id: int, refresh: bool = True) -> None:
        row = self._by_id.pop(row_id, None)
        if not row:
            return
        self.rows.remove(row)
        row.hide()
        row.setParent(None)
        row.deleteLater()
        if refresh:
            self._relayout()
            self._refresh()

    def fetch_all(self) -> None:
        """Make one row per link (keeping rows already fetched) and fetch the new ones."""
        links = parse_links(self.edit.toPlainText()).links
        wanted = {ln.norm for ln in links}
        for row in [r for r in self.rows if r.source not in wanted]:
            self._remove_row(row.row_id, refresh=False)
        by_source: dict[str, list[BatchRow]] = {}
        for row in self.rows:
            by_source.setdefault(row.source, []).append(row)

        ordered: list[BatchRow] = []
        to_fetch: list[BatchRow] = []
        for ln in links:
            existing = by_source.get(ln.norm)
            if existing:
                ordered.extend(existing)
                to_fetch.extend(r for r in existing if r.state == FAILED)
            else:
                row = self._new_row(ln.text, ln.norm)
                ordered.append(row)
                to_fetch.append(row)
        self.rows = ordered
        self._relayout()
        for row in to_fetch:
            self._fetch(row)
        if not links:
            self._show_note("Add some links first (one per line).")
        self._refresh()

    def _fetch(self, row: BatchRow) -> None:
        row.set_waiting()
        self.fetcher.fetch(row.row_id, row.url)

    def _retry(self, row_id: int) -> None:
        row = self._by_id.get(row_id)
        if row:
            self._fetch(row)
            self._refresh()

    def _on_started(self, row_id: int) -> None:
        row = self._by_id.get(row_id)
        if row and row.state == WAITING:
            row.set_fetching()

    def _on_failed(self, row_id: int, message: str) -> None:
        row = self._by_id.get(row_id)
        if row:
            row.set_failed(message)

    def _on_ready(self, row_id: int, info: dict) -> None:
        row = self._by_id.get(row_id)
        if not row:
            return                                # the row was removed meanwhile
        if info.get("kind") == "playlist":
            self._expand_playlist(row, info)
            return
        row.set_ready(info, self.quality_all.currentData(), self._fmt)
        self._check_duplicate(row)

    def _expand_playlist(self, row: BatchRow, info: dict) -> None:
        """Replace a playlist row with one row per video in it."""
        entries = info.get("entries") or []
        if not entries:
            row.set_failed("This playlist is empty or its videos are unavailable.")
            return
        known = {r.norm for r in self.rows}
        index = self.rows.index(row)
        children = []
        for entry in entries:
            norm = entry.get("norm_url") or normalize_url(entry["url"])
            if norm in known:
                continue
            known.add(norm)
            child = self._new_row(entry["url"], row.source)
            child.title.set_full_text(entry.get("title") or entry["url"])
            child.thumb.set_url(entry.get("thumbnail", ""), entry["url"])
            children.append(child)
        self._by_id.pop(row.row_id, None)
        self.rows[index:index + 1] = children
        row.hide()
        row.setParent(None)
        row.deleteLater()
        self._relayout()
        for child in children:
            self._fetch(child)
        self._show_note(f"Playlist “{info.get('title', '')}” added {len(children)} video"
                        f"{'s' if len(children) != 1 else ''}.")
        self._refresh()

    def _check_duplicate(self, row: BatchRow) -> None:
        entry = row.entry or {}
        job = self.enqueuer.queue_hit(entry)
        if job:
            row.set_duplicate("Already in the queue", ticked=False)
            return
        hit = self.enqueuer.history_hit(entry)
        if hit:
            try:
                when = datetime.fromisoformat(hit["downloaded_at"])
                text = f"Already downloaded · {when.day} {when:%b}"
            except ValueError:
                text = "Already downloaded"
            row.set_duplicate(text, ticked=self.settings.duplicate_policy == "download")
            row.status.setToolTip(f"{hit.get('title', '')}\n{hit.get('file_path') or ''}")

    # ------------------------------------------------------------------ bottom bar
    def _set_format(self, fmt: str) -> None:
        self._fmt = fmt
        self.quality_all.setEnabled(fmt == "video")
        for row in self.rows:
            row.set_format(fmt)
        self._refresh()

    def _apply_quality_all(self, _index: int) -> None:
        wanted = self.quality_all.currentData()
        for row in self.rows:
            if row.state in (READY, DUP):
                row.set_quality(wanted)
        self._refresh()

    def _browse(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Save downloads to", self.folder.text())
        if folder:
            self.folder.setText(folder.replace("/", "\\"))

    def _when_now(self) -> None:
        self._start = self._stop = None
        self.btn_when.setText("Now  ▾")

    def _when_schedule(self) -> None:
        dialog = ScheduleDialog(self.window(), self._start, self._stop,
                                subject="Applies to every video added with “Download all”.")
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._start, self._stop = dialog.start, dialog.stop
            self.btn_when.setText(schedule_chip_text(self._start, self._stop) + "  ▾")

    def refresh_name_hint(self) -> None:
        quality = "audio" if self._fmt == "audio" else filename.quality_text(
            "video", self.quality_all.currentData() or "best")
        name = filename.render_preview(self.settings.filename_template, filename.SAMPLE, quality)
        self.name_hint.set_full_text("Names like: " + name + (".mp3" if self._fmt == "audio" else ".mp4"))

    def _on_select_all(self, checked: bool) -> None:
        for row in self.rows:
            if row.state in (READY, DUP):
                row.check.blockSignals(True)
                row.check.setChecked(checked)
                row.check.blockSignals(False)
                if row.state == DUP:
                    row.btn_skip.setVisible(checked)
                    row.btn_again.setVisible(not checked)
        self._refresh()

    def _refresh(self) -> None:
        """Header status, progress, summary and the Download all button."""
        total = len(self.rows)
        counts = {s: 0 for s in (WAITING, FETCHING, READY, DUP, FAILED, ADDED)}
        for row in self.rows:
            counts[row.state] += 1
        busy = counts[WAITING] + counts[FETCHING]
        finished = total - busy

        if not total:
            self.header_status.setText("Nothing fetched yet.")
            self.progress.setValue(0)
        elif busy:
            self.header_status.setText(f"Fetching {min(total, finished + 1)} of {total}…")
            self.progress.setValue(int(finished / total * 1000))
        else:
            parts = [f"{counts[READY]} ready"]
            if counts[DUP]:
                parts.append(f"{counts[DUP]} already downloaded")
            if counts[FAILED]:
                parts.append(f"{counts[FAILED]} failed")
            if counts[ADDED]:
                parts.append(f"{counts[ADDED]} added to queue")
            self.header_status.setText(" · ".join(parts))
            self.progress.setValue(1000)
        self.progress.setVisible(bool(total))

        ticked = [r for r in self.rows if r.is_ticked()]
        selectable = [r for r in self.rows if r.state in (READY, DUP)]
        self.select_all.blockSignals(True)
        self.select_all.setChecked(bool(selectable) and len(ticked) == len(selectable))
        self.select_all.setEnabled(bool(selectable))
        self.select_all.blockSignals(False)

        size = sum(r.estimated_size() for r in ticked)
        n = len(ticked)
        self.summary.setText(f"{n} video{'s' if n != 1 else ''}" + (f" · about {human_size(size)}" if size else ""))
        self.btn_download.setText(f"  Download all ({n})" if n else "  Download all")
        enabled = total > 0 and busy == 0 and n > 0
        self.btn_download.setEnabled(enabled)
        if busy:
            self.download_note.setText("Available when every link is fetched")
        elif total and not n:
            self.download_note.setText("Tick at least one video")
        else:
            self.download_note.setText("")
        self.download_note.setVisible(bool(self.download_note.text()))
        self.refresh_name_hint()

    # ------------------------------------------------------------------ download all
    def download_all(self) -> None:
        if not self.btn_download.isEnabled():
            return
        now = datetime.now()
        start = self._start if self._start and self._start > now else None
        stop = self._stop if self._stop and self._stop > now else None
        folder = self.folder.text().strip() or self.settings.download_folder
        ticked = [r for r in self.rows if r.is_ticked() and r.entry]
        jobs = [self.enqueuer.make_job(r.entry, self._fmt, r.quality_key(), folder, start, stop)
                for r in ticked]
        if not jobs:
            return
        self.queue.add_many(jobs)
        for row in ticked:
            row.set_added()
        self._refresh()
        self.go_to_queue.emit()
