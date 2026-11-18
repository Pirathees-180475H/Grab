"""One row in a downloads list: thumbnail, title, progress, status and actions."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton,
                               QVBoxLayout, QWidget)

from core.queue_manager import (DONE, DOWNLOADING, FAILED, PAUSED, QUEUED, SCHEDULED, Job,
                                QueueManager)
from core.scheduler import window_label
from core.utils import human_duration, human_size

from ..icons import icon, pixmap
from ..theme import colors
from .common import ElidedLabel, icon_button, label, open_folder, set_prop
from .thumbnail import ThumbView


class DownloadRow(QFrame):
    edit_schedule = Signal(str)          # job id

    def __init__(self, job: Job, queue: QueueManager, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("Row")
        self.queue = queue
        self.job = job
        self._state = None

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(14)

        self.thumb = ThumbView(112, 63)
        self.thumb.set_url(job.thumbnail, job.url)
        self._thumb_url = job.thumbnail
        layout.addWidget(self.thumb)

        middle = QVBoxLayout()
        middle.setSpacing(4)
        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        self.title = ElidedLabel(job.title, obj="RowTitle")
        self.resumed = label("Resumed after restart", "Pill")
        self.resumed.hide()
        title_row.addWidget(self.title, 1)
        title_row.addWidget(self.resumed)
        middle.addLayout(title_row)
        self.meta = label("", "Muted")
        middle.addWidget(self.meta)
        middle.addSpacing(2)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        middle.addWidget(self.bar)
        status_row = QHBoxLayout()
        status_row.setSpacing(6)
        self.clock = QLabel()
        self.clock.setFixedSize(14, 14)
        self.clock.hide()
        self.status = label("", "RowStatus", wrap=True)
        status_row.addWidget(self.clock, 0, Qt.AlignmentFlag.AlignTop)
        status_row.addWidget(self.status, 1)
        middle.addLayout(status_row)
        layout.addLayout(middle, 1)

        self.btn_start_now = QPushButton("Start now")
        self.btn_edit = QPushButton("Edit schedule")
        self.btn_retry = QPushButton("Retry")
        self.btn_open = QPushButton("Open folder")
        self.btn_open.setIcon(icon("folder", size=16))
        self.btn_pause = icon_button("pause", "Pause")
        self.btn_cancel = icon_button("close", "Cancel")
        for btn in (self.btn_start_now, self.btn_edit, self.btn_retry, self.btn_open,
                    self.btn_pause, self.btn_cancel):
            layout.addWidget(btn)

        self.btn_pause.clicked.connect(self._toggle_pause)
        self.btn_cancel.clicked.connect(self._cancel_or_remove)
        self.btn_retry.clicked.connect(lambda: self.queue.retry(self.job.id))
        self.btn_open.clicked.connect(lambda: open_folder(self.job.filepath or self.job.folder))
        self.btn_start_now.clicked.connect(lambda: self.queue.start_now(self.job.id))
        self.btn_edit.clicked.connect(lambda: self.edit_schedule.emit(self.job.id))

        self.update_job(job)

    # ------------------------------------------------------------------ actions
    def _toggle_pause(self) -> None:
        if self.job.status == PAUSED:
            self.queue.resume(self.job.id)
        else:
            self.queue.pause(self.job.id)

    def _cancel_or_remove(self) -> None:
        if self.job.status in (DONE, FAILED):
            self.queue.remove(self.job.id)      # keeps the downloaded file
        else:
            self.queue.cancel(self.job.id)

    # ------------------------------------------------------------------ display
    def update_job(self, job: Job) -> None:
        self.job = job
        if self.title.full_text() != job.title:
            self.title.set_full_text(job.title)
        if job.thumbnail != self._thumb_url:
            self._thumb_url = job.thumbnail
            self.thumb.set_url(job.thumbnail, job.url)
        meta = [p for p in (job.site, job.format_label()) if p]
        if job.channel:
            meta.insert(0, job.channel)
        if job.schedule_stop and job.status in (QUEUED, DOWNLOADING):
            meta.append(window_label(None, job.stop_dt()))
        self.meta.setText(" · ".join(meta))
        self.bar.setValue(int(job.percent * 10))
        self.resumed.setVisible(job.resumed and job.status != DONE)
        # A finished download: clicking the thumbnail plays the file.
        wanted = job.filepath if job.status == DONE else ""
        if wanted != getattr(self, "_thumb_file", None):
            self._thumb_file = wanted
            self.thumb.set_file(wanted)

        state = job.status
        by_schedule = state == PAUSED and job.pause_reason == "schedule"
        key = (state, by_schedule, job.has_schedule())
        if key != self._state:
            self._state = key
            set_prop(self, "state", state)
            set_prop(self.bar, "state", state)
            self.btn_pause.setVisible(state in (QUEUED, DOWNLOADING, PAUSED, SCHEDULED))
            self.btn_retry.setVisible(state == FAILED)
            self.btn_open.setVisible(state == DONE)
            self.btn_start_now.setVisible(state == SCHEDULED or by_schedule)
            self.btn_edit.setVisible(state == SCHEDULED or by_schedule
                                     or (state in (QUEUED, PAUSED) and job.has_schedule()))
            self.bar.setVisible(state != FAILED)
            self.btn_pause.setIcon(icon("play" if state == PAUSED else "pause", size=16))
            self.btn_pause.setToolTip("Resume" if state == PAUSED else "Pause")
            self.btn_cancel.setToolTip("Remove from list" if state in (DONE, FAILED) else "Cancel")
            show_clock = state == SCHEDULED or by_schedule
            self.clock.setVisible(show_clock)
            if show_clock:
                self.clock.setPixmap(pixmap("clock", colors()["warn_text"], 14))

        waiting = state == DOWNLOADING and job.stage_text.startswith("Waiting for connection")
        kind = {"done": "done", "failed": "error", "scheduled": "scheduled"}.get(state, "")
        if by_schedule:
            kind = "scheduled"
        elif waiting:
            kind = "waiting"
        set_prop(self.status, "kind", kind)
        self.status.setText(self._status_text(job, by_schedule))

    @staticmethod
    def _status_text(job: Job, by_schedule: bool) -> str:
        pct = f"{job.percent:.0f}%"
        if job.status == DONE:
            return f"Done · {human_size(job.size)}"
        if job.status == FAILED:
            return job.error or "Download failed."
        if job.status == SCHEDULED:
            return "Scheduled · " + window_label(job.start_dt(), job.stop_dt())
        if job.status == PAUSED:
            return ("Paused by schedule" if by_schedule else "Paused") + (f" · {pct}" if job.percent else "")
        if job.status == QUEUED:
            return "Waiting in queue" + (f" · {pct}" if job.percent else "")
        if job.stage_text:
            return job.stage_text
        parts = [pct]
        if job.speed:
            parts.append(f"{human_size(job.speed)}/s")
        if job.eta is not None:
            parts.append(f"ETA {human_duration(job.eta)}")
        return " · ".join(parts)
