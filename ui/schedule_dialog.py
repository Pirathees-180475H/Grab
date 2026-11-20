"""Schedule dialog: optional "Start at" and "Stop at", each with its own switch.

A live sentence under the rows explains what will happen, and an inline error shows
when the times don't make sense (stop before start, or a time in the past).
"""
from __future__ import annotations

from datetime import datetime
from datetime import time as dt_time

from PySide6.QtCore import QDate, Signal
from PySide6.QtWidgets import QComboBox, QDateEdit, QFrame, QHBoxLayout, QPushButton, QWidget

from core import scheduler
from core.utils import short_time

from .widgets.common import label, set_prop
from .widgets.dialog import GrabDialog
from .widgets.toggle_switch import ToggleSwitch


def _parse_time(text: str) -> dt_time | None:
    """'11:00 PM', '23:00', '7 am' -> time (None if it can't be read)."""
    cleaned = " ".join(text.strip().upper().replace(".", "").split())
    for fmt in ("%I:%M %p", "%I %p", "%I:%M%p", "%I%p", "%H:%M", "%H"):
        try:
            return datetime.strptime(cleaned, fmt).time()
        except ValueError:
            continue
    return None


class _TimeRow(QFrame):
    """Switch + title, then a DATE picker (calendar) and a TIME list (every 15 min,
    or type any time such as 9:40 PM)."""

    changed = Signal()

    def __init__(self, title: str, value: datetime, on: bool):
        super().__init__()
        self.setObjectName("ScheduleRow")
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 8, 10, 8)
        row.setSpacing(10)
        self.switch = ToggleSwitch(on)
        self.title = label(title)
        self.title.setMinimumWidth(60)

        self.date = QDateEdit(QDate(value.year, value.month, value.day))
        self.date.setCalendarPopup(True)
        self.date.setDisplayFormat("ddd d MMM yyyy")
        self.date.setMinimumWidth(150)
        self.date.setToolTip("Date: click the arrow for a calendar")

        self.time = QComboBox()
        self.time.setEditable(True)
        self.time.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.time.setMinimumWidth(120)
        self.time.setMaxVisibleItems(12)
        self.time.setToolTip("Time: pick from the list or type one, e.g. 9:40 PM")
        for minutes in range(0, 24 * 60, 15):
            self.time.addItem(short_time(datetime(2000, 1, 1, minutes // 60, minutes % 60)))
        self.time.setCurrentText(short_time(value))
        index = self.time.findText(short_time(value))
        if index >= 0:
            self.time.setCurrentIndex(index)

        row.addWidget(self.switch)
        row.addWidget(self.title)
        row.addStretch(1)
        row.addWidget(label("Date", "Caption"))
        row.addWidget(self.date)
        row.addWidget(label("Time", "Caption"))
        row.addWidget(self.time)

        self.switch.toggled.connect(self._sync)
        self.date.dateChanged.connect(lambda _d: self.changed.emit())
        self.time.currentTextChanged.connect(lambda _t: self.changed.emit())
        self._sync(on)

    def _sync(self, on: bool) -> None:
        self.date.setEnabled(on)
        self.time.setEnabled(on)
        set_prop(self, "on", on)
        self.changed.emit()

    def bad_time(self) -> bool:
        return self.switch.isChecked() and _parse_time(self.time.currentText()) is None

    def value(self) -> datetime | None:
        if not self.switch.isChecked():
            return None
        t = _parse_time(self.time.currentText())
        if t is None:
            return None
        return datetime.combine(self.date.date().toPython(), t).replace(second=0, microsecond=0)


class ScheduleDialog(GrabDialog):
    """exec() == Accepted -> read .start and .stop (either may be None = not set)."""

    def __init__(self, parent: QWidget | None = None, start: datetime | None = None,
                 stop: datetime | None = None, subject: str = ""):
        super().__init__("Schedule download", parent, width=600)
        default_start, default_stop = scheduler.default_window()
        if subject:
            self.body.addWidget(label(subject, "Muted", wrap=True))
        fresh = start is None and stop is None
        self.start_row = _TimeRow("Start at", start or default_start, on=bool(start) or fresh)
        self.stop_row = _TimeRow("Stop at", stop or default_stop, on=bool(stop) or fresh)
        self.body.addWidget(self.start_row)
        self.body.addWidget(self.stop_row)

        self.summary = label("", "Muted", wrap=True)
        self.summary.setMinimumHeight(36)
        self.error = label("", "ErrorText", wrap=True)
        self.error.hide()
        self.body.addWidget(self.summary)
        self.body.addWidget(self.error)
        self.body.addWidget(label("Paused downloads keep their partial files and continue from "
                                  "there. Grab checks the schedule once a minute.", "Note", wrap=True))

        buttons = self.button_row()
        cancel = QPushButton("Cancel")
        self.ok = QPushButton("Save schedule")
        self.ok.setObjectName("Primary")
        self.ok.setDefault(True)
        buttons.addWidget(cancel)
        buttons.addWidget(self.ok)
        cancel.clicked.connect(self.reject)
        self.ok.clicked.connect(self._accept)

        for row in (self.start_row, self.stop_row):
            row.changed.connect(self._refresh)
        self.start: datetime | None = None
        self.stop: datetime | None = None
        self._refresh()

    def _refresh(self, *_args) -> None:
        if not hasattr(self, "ok"):
            return                                   # rows emit while the dialog is being built
        start, stop = self.start_row.value(), self.stop_row.value()
        problem = scheduler.validate(start, stop)
        if self.start_row.bad_time() or self.stop_row.bad_time():
            problem = "Type the time like 9:40 PM, or pick one from the list."
        self.summary.setText(scheduler.describe(start, stop))
        self.error.setText(problem)
        self.error.setVisible(bool(problem))
        self.ok.setEnabled(not problem)
        self.ok.setText("Save schedule" if (start or stop) else "Start now")

    def _accept(self) -> None:
        start, stop = self.start_row.value(), self.stop_row.value()
        if (scheduler.validate(start, stop) or self.start_row.bad_time()
                or self.stop_row.bad_time()):        # e.g. time moved on while it was open
            self._refresh()
            return
        self.start, self.stop = start, stop
        self.accept()


def schedule_chip_text(start: datetime | None, stop: datetime | None) -> str:
    """Short text for buttons: 'Now' or '11:00 PM – 7:00 AM'."""
    return scheduler.window_label(start, stop) if (start or stop) else "Now"
