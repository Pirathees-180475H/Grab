"""'You already downloaded this' dialog (single mode, clipboard popup)."""
from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from core.utils import short_datetime

from .widgets.common import ElidedLabel, label
from .widgets.dialog import GrabDialog
from .widgets.thumbnail import ThumbView


def history_line(entry: dict) -> str:
    """'YouTube · 1080p MP4 · 12 Dec 2026, 9:14 PM'"""
    quality = entry.get("quality") or ""
    fmt = entry.get("format") or ""
    what = "MP3" if fmt == "MP3" else " ".join(p for p in (quality, fmt) if p and p != "best")
    try:
        when = short_datetime(datetime.fromisoformat(entry.get("downloaded_at") or ""))
    except ValueError:
        when = entry.get("downloaded_at") or ""
    return " · ".join(p for p in (entry.get("site") or "", what, when) if p)


class DuplicateDialog(GrabDialog):
    """exec() == Accepted means "Yes, download". `remember` is the checkbox state."""

    def __init__(self, entry: dict, thumbnail: str = "", page_url: str = "",
                 parent: QWidget | None = None, count: int = 1):
        super().__init__("You already downloaded this" if count == 1
                         else f"You already downloaded {count} of these", parent, width=480)
        row = QHBoxLayout()
        row.setSpacing(14)
        thumb = ThumbView(128, 72)
        thumb.set_url(thumbnail, page_url or entry.get("url", ""))
        row.addWidget(thumb, 0, Qt.AlignmentFlag.AlignTop)
        text = QVBoxLayout()
        text.setSpacing(4)
        title = ElidedLabel(entry.get("title") or "", obj="RowTitle")
        title.setMinimumWidth(260)
        text.addWidget(title)
        text.addWidget(label(history_line(entry), "Muted", wrap=True))
        if count > 1:
            text.addWidget(label(f"…and {count - 1} more video{'s' if count > 2 else ''} "
                                 "from this list.", "Muted"))
        text.addStretch(1)
        row.addLayout(text, 1)
        self.body.addLayout(row)

        question = ("This link is in your History. Do you want to download it again?" if count == 1
                    else "These links are in your History. Do you want to download them again?")
        self.body.addWidget(label(question, wrap=True))
        self.remember_box = QCheckBox("Remember my choice")
        self.body.addWidget(self.remember_box)

        buttons = self.button_row()
        no = QPushButton("No, skip")
        yes = QPushButton("Yes, download")
        yes.setObjectName("Primary")
        no.setDefault(True)
        buttons.addWidget(no)
        buttons.addWidget(yes)
        no.clicked.connect(self.reject)
        yes.clicked.connect(self.accept)

    @property
    def remember(self) -> bool:
        return self.remember_box.isChecked()
