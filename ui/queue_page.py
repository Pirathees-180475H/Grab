"""Queue page: every download in run order, including scheduled ones."""
from __future__ import annotations

from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

from core.queue_manager import DOWNLOADING, PAUSED, QUEUED, SCHEDULED, QueueManager

from .schedule_dialog import ScheduleDialog
from .widgets.common import label
from .widgets.download_list import DownloadList


class QueuePage(QWidget):
    def __init__(self, queue: QueueManager, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("Page")
        self.queue = queue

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

        head = QHBoxLayout()
        titles = QVBoxLayout()
        titles.addWidget(label("Queue", "H1"))
        self.sub = label("", "Sub")
        titles.addWidget(self.sub)
        head.addLayout(titles, 1)
        btn_pause_all = QPushButton("Pause all")
        btn_resume_all = QPushButton("Resume all")
        btn_clear = QPushButton("Clear finished")
        for btn in (btn_pause_all, btn_resume_all, btn_clear):
            head.addWidget(btn)
        layout.addLayout(head)
        layout.addSpacing(6)

        self.list = DownloadList(queue, "The queue is empty.")
        self.list.edit_schedule.connect(self.edit_schedule)
        layout.addWidget(self.list)
        layout.addStretch(1)

        btn_pause_all.clicked.connect(self._pause_all)
        btn_resume_all.clicked.connect(self._resume_all)
        btn_clear.clicked.connect(queue.clear_finished)
        queue.pending_count_changed.connect(self._update_sub)
        self._update_sub(queue.pending_count())

    def _update_sub(self, count: int) -> None:
        limit = self.queue.settings.max_simultaneous
        scheduled = sum(1 for j in self.queue.jobs() if j.status == SCHEDULED)
        text = (f"{count} waiting or downloading · up to {limit} at a time" if count
                else "Downloads run in order and continue after a restart.")
        if scheduled:
            text += f" · {scheduled} scheduled"
        self.sub.setText(text)

    def edit_schedule(self, job_id: str) -> None:
        job = self.queue.get(job_id)
        if not job:
            return
        dialog = ScheduleDialog(self.window(), job.start_dt(), job.stop_dt(), subject=job.title)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.queue.set_schedule([job_id], dialog.start, dialog.stop)
            self._update_sub(self.queue.pending_count())

    def _pause_all(self) -> None:
        for job in self.queue.jobs():
            if job.status in (QUEUED, DOWNLOADING):
                self.queue.pause(job.id)

    def _resume_all(self) -> None:
        for job in self.queue.jobs():
            if job.status == PAUSED:
                self.queue.resume(job.id)
