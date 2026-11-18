"""A live list of DownloadRow widgets that follows the QueueManager."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QVBoxLayout, QWidget

from core.queue_manager import Job, QueueManager

from .common import label
from .progress_row import DownloadRow


class DownloadList(QWidget):
    edit_schedule = Signal(str)          # job id (from a row's "Edit schedule" button)

    def __init__(self, queue: QueueManager, empty_text: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.queue = queue
        self.rows: dict[str, DownloadRow] = {}

        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(8)
        self.empty = label(empty_text, "Empty")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._layout.addWidget(self.empty)

        for job in queue.jobs():
            self._add(job)
        queue.job_added.connect(self._add)
        queue.job_updated.connect(self._update)
        queue.job_removed.connect(self._remove)
        self._refresh_empty()

    def _add(self, job: Job) -> None:
        if job.id in self.rows:
            return
        row = DownloadRow(job, self.queue)
        row.edit_schedule.connect(self.edit_schedule)
        self.rows[job.id] = row
        self._layout.addWidget(row)
        self._refresh_empty()

    def _update(self, job: Job) -> None:
        row = self.rows.get(job.id)
        if row:
            row.update_job(job)

    def _remove(self, job_id: str) -> None:
        row = self.rows.pop(job_id, None)
        if row:
            row.setParent(None)
            row.deleteLater()
        self._refresh_empty()

    def _refresh_empty(self) -> None:
        self.empty.setVisible(not self.rows)
