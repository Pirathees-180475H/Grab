"""History page: searchable list of downloaded links (metadata only, from grab.db).

Each row has four small icon buttons: play the file, open its folder, delete the file
(after a confirmation; it goes to the Recycle Bin) and remove the row from History.
Removing a row doesn't touch the file. A deleted file is shown as "file deleted" but the
link still counts as downloaded until its History row is removed.
"""
from __future__ import annotations

import os
from datetime import datetime

from PySide6.QtCore import QFile, QSize, QTimer, Qt
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QHBoxLayout, QHeaderView,
                               QLineEdit, QMessageBox, QPushButton, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from core.history_db import Database
from core.utils import human_duration, human_size, short_datetime

from .icons import icon
from .widgets.common import label, open_file, open_folder, set_prop
from .widgets.dialog import ConfirmDialog

ACTIONS_WIDTH = 4 * 36 + 3 * 6 + 22      # four ~36 px buttons (with border), 6 px apart, margins


def delete_to_recycle_bin(path: str) -> bool:
    """Move a file to the Recycle Bin (it can be restored from there). True on success."""
    if not path or not os.path.exists(path):
        return False
    if QFile.moveToTrash(path):
        return True
    try:                                   # no Recycle Bin on this drive: delete for good
        os.remove(path)
        return True
    except OSError:
        return False

COLUMNS = ["Title", "Channel", "Site", "Quality", "Downloaded", ""]


class HistoryPage(QWidget):
    def __init__(self, db: Database, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("Page")
        self.db = db

        layout = QVBoxLayout(self)
        layout.setContentsMargins(36, 28, 36, 28)
        layout.setSpacing(14)
        layout.addWidget(label("History", "H1"))
        self.sub = label("", "Sub")
        layout.addWidget(self.sub)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Search by title, channel, site or folder")
        self.search.addAction(icon("search", size=16), QLineEdit.ActionPosition.LeadingPosition)
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumHeight(36)
        layout.addWidget(self.search)

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(False)
        self.table.verticalHeader().setDefaultSectionSize(44)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        header.resizeSection(1, 160)
        for col in (2, 3, 4):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        header.resizeSection(5, ACTIONS_WIDTH)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self.table, 1)

        self.empty = label("No downloads yet.", "Empty")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.empty)

        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(200)
        self._debounce.timeout.connect(self.refresh)
        self.search.textChanged.connect(lambda _t: self._debounce.start())
        self.table.cellDoubleClicked.connect(self._open_row)

        self.refresh()

    def refresh(self) -> None:
        rows = self.db.history_search(self.search.text())
        total = self.db.history_count()
        self.sub.setText(f"{total:,} link{'s' if total != 1 else ''} in History. Only details are "
                         "kept here, never the videos. Double-click a row to play the file.")
        self.table.setRowCount(0)
        for entry in rows:
            r = self.table.rowCount()
            self.table.insertRow(r)
            try:
                when = short_datetime(datetime.fromisoformat(entry["downloaded_at"]))
            except (TypeError, ValueError):
                when = entry.get("downloaded_at") or ""
            quality = entry.get("quality") or ""
            fmt = entry.get("format") or ""
            what = "MP3" if fmt == "MP3" else " ".join(p for p in (quality, fmt) if p)
            duration = human_duration(entry.get("duration"))
            values = [entry["title"], entry.get("channel") or "", entry.get("site") or "", what, when]
            path = entry.get("file_path") or ""
            missing = bool(path) and not os.path.exists(path)
            for c, value in enumerate(values):
                item = QTableWidgetItem(value)
                tip = value
                if c == 0:
                    item.setData(Qt.ItemDataRole.UserRole, entry)
                    tip = "\n".join(p for p in (value, duration, path, entry.get("url") or "") if p)
                    if missing:
                        tip += "\n(file was moved or deleted; the link still counts as downloaded)"
                        item.setText(value + "   · file deleted")
                item.setToolTip(tip)
                self.table.setItem(r, c, item)
            self.table.setCellWidget(r, 5, self._actions(entry))
        self.empty.setVisible(not rows)
        self.empty.setText("No matches." if not rows and self.search.text().strip() else "No downloads yet.")

    @staticmethod
    def _icon_button(name: str, tip: str, danger: bool = False) -> QPushButton:
        btn = QPushButton()
        btn.setObjectName("RowIcon")
        btn.setIcon(icon(name, size=16))
        btn.setIconSize(QSize(16, 16))
        btn.setToolTip(tip)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        set_prop(btn, "danger", danger)
        return btn

    def _actions(self, entry: dict) -> QWidget:
        box = QWidget()
        row = QHBoxLayout(box)
        row.setContentsMargins(8, 0, 8, 0)
        row.setSpacing(6)
        exists = bool(entry.get("file_path")) and os.path.exists(entry["file_path"])
        btn_play = self._icon_button("play", "Play the video")
        btn_folder = self._icon_button("folder", "Open folder")
        btn_delete = self._icon_button("trash", "Delete the file…", danger=True)
        btn_remove = self._icon_button("close", "Remove from History (keeps the file)")
        btn_play.setEnabled(exists)
        btn_delete.setEnabled(exists)
        if not exists:
            btn_play.setToolTip("The file was moved or deleted")
            btn_delete.setToolTip("The file was moved or deleted")
        for btn in (btn_play, btn_folder, btn_delete, btn_remove):
            row.addWidget(btn)
        btn_play.clicked.connect(lambda: self._open_file(entry))
        btn_folder.clicked.connect(lambda: open_folder(entry.get("file_path") or ""))
        btn_delete.clicked.connect(lambda: self._delete_file(entry))
        btn_remove.clicked.connect(lambda: self._remove(entry))
        return box

    def _open_row(self, row: int, _col: int) -> None:
        item = self.table.item(row, 0)
        if item:
            self._open_file(item.data(Qt.ItemDataRole.UserRole))

    def _open_file(self, entry: dict) -> None:
        if not open_file(entry.get("file_path") or ""):
            QMessageBox.information(self, "File not found",
                                    "This file was moved or deleted:\n" + (entry.get("file_path") or ""))

    def _remove(self, entry: dict) -> None:
        """Removes the History row only (the link no longer counts as downloaded)."""
        self.db.history_remove(entry["id"])
        self.refresh()

    def _delete_file(self, entry: dict) -> None:
        """Ask first, then move the downloaded file to the Recycle Bin."""
        path = entry.get("file_path") or ""
        if not path or not os.path.exists(path):
            self.refresh()
            return
        try:
            size = f" ({human_size(os.path.getsize(path))})"
        except OSError:
            size = ""
        dialog = ConfirmDialog(
            "Delete this file?",
            f"{os.path.basename(path)}{size}\n\nThe file goes to the Recycle Bin, so you can "
            "still restore it from there.",
            "Delete file", self.window(), danger=True, width=480)
        also = QCheckBox("Also remove it from History (it won't count as downloaded)")
        dialog.body.insertWidget(1, also)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        if not delete_to_recycle_bin(path):
            QMessageBox.warning(self, "Couldn't delete the file",
                                "The file may be open in a player. Close it and try again.\n\n" + path)
            return
        if also.isChecked():
            self.db.history_remove(entry["id"])
        self.refresh()
