"""Download queue: runs jobs in order, up to N at a time, and survives crashes and restarts.

Every job is a row in the `queue` table of grab.db. Each state change is saved at once;
progress (percent) is saved every few seconds while downloading.

States
  queued       waiting for a free download slot
  scheduled    waiting for its start time (see scheduler.py)
  downloading  a DownloadWorker is running
  paused       stopped by the user or by the schedule's stop time; the .part file is kept
  done         finished (also written to History)
  failed       error; Retry continues from the partial file

On start, jobs that were downloading or queued when Grab closed (or crashed) are queued
again with a "Resumed after restart" badge, unless that setting is off.
"""
from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, fields
from datetime import datetime

from PySide6.QtCore import QObject, QThread, QTimer, Signal

from .downloader import DownloadWorker, remove_partials
from .history_db import Database
from .settings import MAX_SIMULTANEOUS, Settings
from .utils import release_base, reserve_existing

QUEUED, SCHEDULED, DOWNLOADING, PAUSED, DONE, FAILED = (
    "queued", "scheduled", "downloading", "paused", "done", "failed")
ACTIVE_STATES = (QUEUED, SCHEDULED, DOWNLOADING, PAUSED)
_STOP_LABELS = ("Pausing...", "Cancelling...")


def parse_dt(text: str) -> datetime | None:
    try:
        return datetime.fromisoformat(text) if text else None
    except ValueError:
        return None


@dataclass
class Job:
    id: str
    url: str
    title: str
    thumbnail: str = ""
    site: str = ""
    fmt: str = "video"          # "video" | "audio"
    quality: str = "best"       # "best" | "1080" | "720" | "480"
    folder: str = ""
    status: str = QUEUED
    percent: float = 0.0
    speed: float | None = None
    eta: int | None = None
    size: int = 0
    error: str = ""
    filepath: str = ""
    out_base: str = ""          # output path without extension, fixed once chosen
    stage_text: str = ""        # "Merging...", "Waiting for connection..." etc.
    # ---- metadata (filled in by the fetch and again by the download) ----
    channel: str = ""
    duration: float | None = None
    video_id: str = ""
    site_key: str = ""
    norm_url: str = ""
    quality_label: str = ""     # what was really downloaded: "1080p", "audio" ...
    # ---- schedule ----
    schedule_start: str = ""    # ISO datetime or ""
    schedule_stop: str = ""
    pause_reason: str = ""      # "user" | "schedule"
    # ---- display ----
    resumed: bool = False       # "Resumed after restart" badge
    position: int = 0
    added_at: str = ""

    @classmethod
    def new(cls, **kwargs) -> "Job":
        kwargs.setdefault("added_at", datetime.now().isoformat(timespec="seconds"))
        return cls(id=uuid.uuid4().hex[:12], **kwargs)

    def format_label(self) -> str:
        if self.fmt == "audio":
            return "MP3"
        if self.quality_label and self.quality_label not in ("best", "audio"):
            return f"MP4 · {self.quality_label}"
        return "MP4 · " + ("Best" if self.quality == "best" else f"{self.quality}p")

    def start_dt(self) -> datetime | None:
        return parse_dt(self.schedule_start)

    def stop_dt(self) -> datetime | None:
        return parse_dt(self.schedule_stop)

    def has_schedule(self) -> bool:
        return bool(self.schedule_start or self.schedule_stop)


class QueueManager(QObject):
    job_added = Signal(object)          # Job
    job_updated = Signal(object)        # Job
    job_removed = Signal(str)           # job id
    job_completed = Signal(object)      # Job (status DONE)
    pending_count_changed = Signal(int)
    notice = Signal(str)                # one-off message for the user (shown as a toast)

    def __init__(self, settings: Settings, db: Database, parent: QObject | None = None):
        super().__init__(parent)
        self.settings = settings
        self.db = db
        self._jobs: dict[str, Job] = {}               # insertion order = run order
        self._workers: dict[str, DownloadWorker] = {}  # running downloads by job id
        self._threads: set[QThread] = set()           # every thread not yet finished
        self._shutting_down = False
        self._next_position = 0
        self._dirty: set[str] = set()                 # progress not yet written to the db
        self.resumed_count = 0
        self._load()

        self._progress_timer = QTimer(self)
        self._progress_timer.setInterval(4000)
        self._progress_timer.timeout.connect(self._flush_progress)
        self._progress_timer.start()
        QTimer.singleShot(0, self._pump)

    # ------------------------------------------------------------------ queries
    def jobs(self) -> list[Job]:
        return list(self._jobs.values())

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def pending_count(self) -> int:
        return sum(1 for j in self._jobs.values() if j.status in ACTIVE_STATES)

    def running_count(self) -> int:
        return len(self._workers)

    def find_existing(self, site_key: str = "", video_id: str = "", norm_url: str = "") -> Job | None:
        """A job for the same video that isn't finished yet (to avoid adding it twice)."""
        for job in self._jobs.values():
            if job.status not in ACTIVE_STATES:
                continue
            if site_key and video_id and job.site_key == site_key.lower() and job.video_id == video_id:
                return job
            if norm_url and job.norm_url == norm_url:
                return job
        return None

    # ------------------------------------------------------------------ adding
    def add(self, job: Job) -> None:
        self.add_many([job])

    def add_many(self, jobs: list[Job]) -> None:
        now = datetime.now()
        for job in jobs:
            job.position = self._next_position
            self._next_position += 1
            start, stop = job.start_dt(), job.stop_dt()
            if start and start > now:
                job.status = SCHEDULED
            elif stop and stop <= now:
                job.status = PAUSED
                job.pause_reason = "schedule"
            self._jobs[job.id] = job
            self.job_added.emit(job)
        self.db.queue_upsert([self._row(j) for j in jobs])
        self.pending_count_changed.emit(self.pending_count())
        self._pump()

    # ------------------------------------------------------------------ user actions
    def pause(self, job_id: str, reason: str = "user") -> None:
        job = self._jobs.get(job_id)
        if not job:
            return
        if job.id in self._workers:
            job.pause_reason = reason
            self._workers[job.id].pause()
            job.stage_text = "Pausing..."
            self.job_updated.emit(job)
        elif job.status in (QUEUED, SCHEDULED):
            job.status, job.pause_reason, job.stage_text = PAUSED, reason, ""
            self._changed(job)

    def resume(self, job_id: str) -> None:
        """Continue now. A stop time that has already passed no longer applies."""
        job = self._jobs.get(job_id)
        if job and job.status == PAUSED:
            stop = job.stop_dt()
            if stop and stop <= datetime.now():
                job.schedule_stop = ""
            start = job.start_dt()
            if start and start > datetime.now():
                job.schedule_start = ""          # "Resume" means now
            job.status, job.error, job.stage_text, job.pause_reason = QUEUED, "", "", ""
            self._changed(job)
            self._pump()

    def retry(self, job_id: str) -> None:
        job = self._jobs.get(job_id)
        if job and job.status == FAILED:
            job.status, job.error, job.stage_text = QUEUED, "", ""
            self._changed(job)
            self._pump()

    def start_now(self, job_id: str) -> None:
        """'Start now' on a scheduled job: drop the start time, keep a future stop time."""
        job = self._jobs.get(job_id)
        if not job or job.status not in (SCHEDULED, PAUSED):
            return
        job.schedule_start = ""
        stop = job.stop_dt()
        if stop and stop <= datetime.now():
            job.schedule_stop = ""
        job.status, job.pause_reason, job.stage_text = QUEUED, "", ""
        self._changed(job)
        self._pump()

    def set_schedule(self, job_ids: list[str], start: datetime | None, stop: datetime | None) -> None:
        """Change the schedule of jobs that haven't finished."""
        now = datetime.now()
        for job_id in job_ids:
            job = self._jobs.get(job_id)
            if not job or job.status in (DONE, FAILED):
                continue
            job.schedule_start = start.isoformat(timespec="minutes") if start else ""
            job.schedule_stop = stop.isoformat(timespec="minutes") if stop else ""
            if job.id in self._workers:
                if start and start > now:
                    self.pause(job.id, "schedule")      # it will wait for the new start
            elif job.status in (QUEUED, SCHEDULED) or (job.status == PAUSED and job.pause_reason == "schedule"):
                job.status = SCHEDULED if start and start > now else QUEUED
                job.pause_reason = ""
            self._changed(job)
        self._pump()

    def activate(self, job_id: str) -> None:
        """Scheduler: the start time has come."""
        job = self._jobs.get(job_id)
        if job and job.status == SCHEDULED:
            job.status, job.stage_text = QUEUED, ""
            self._changed(job)
            self._pump()

    def pause_by_schedule(self, job_id: str) -> None:
        """Scheduler: the stop time has come. The partial file is kept."""
        job = self._jobs.get(job_id)
        if job and job.status in (QUEUED, SCHEDULED, DOWNLOADING):
            self.pause(job_id, "schedule")

    def cancel(self, job_id: str) -> None:
        """Stop a job and delete its partial files."""
        job = self._jobs.get(job_id)
        if not job:
            return
        if job.id in self._workers:
            self._workers[job.id].cancel()       # removed when the worker reports back
            job.stage_text = "Cancelling..."
            self.job_updated.emit(job)
        else:
            if job.status != DONE:
                remove_partials(job.out_base)
            self._drop(job.id)

    def remove(self, job_id: str) -> None:
        """Remove a finished or failed row from the list (files are kept)."""
        if job_id not in self._workers:
            self._drop(job_id)

    def clear_finished(self) -> None:
        for job in [j for j in self._jobs.values() if j.status == DONE]:
            self._drop(job.id)

    def set_max_simultaneous(self, value: int) -> None:
        self.settings.max_simultaneous = max(1, min(MAX_SIMULTANEOUS, int(value)))
        self._pump()

    def shutdown(self) -> None:
        """Stop running downloads (keeping their .part files) and save the queue.

        Running jobs stay "downloading" in the database, so the next start knows to
        resume them."""
        self._shutting_down = True
        self._progress_timer.stop()
        for worker in list(self._workers.values()):
            worker.pause()
        for thread in list(self._threads):
            if not thread.wait(5000):
                thread.terminate()
                thread.wait(1000)
        self.db.queue_upsert([self._row(j) for j in self._jobs.values()])

    # ------------------------------------------------------------------ running
    def _pump(self) -> None:
        if self._shutting_down:
            return
        limit = max(1, self.settings.max_simultaneous)
        now = datetime.now()
        for job in list(self._jobs.values()):
            if len(self._workers) >= limit:
                break
            if job.status != QUEUED or job.id in self._workers:
                continue
            stop = job.stop_dt()
            if stop and stop <= now:                  # its window is over
                job.status, job.pause_reason = PAUSED, "schedule"
                self._changed(job)
                continue
            self._start(job)

    def _start(self, job: Job) -> None:
        job.status, job.stage_text, job.speed, job.eta, job.error = DOWNLOADING, "Starting...", None, None, ""
        worker = DownloadWorker(job.id, job.url, job.fmt, job.quality, job.folder,
                                job.out_base, self.settings)
        worker.progress.connect(self._on_progress)
        worker.stage.connect(self._on_stage)
        worker.meta.connect(self._on_meta)
        worker.base_decided.connect(self._on_base)
        worker.succeeded.connect(self._on_success)
        worker.failed.connect(self._on_failed)
        worker.stopped.connect(self._on_stopped)
        worker.finished.connect(lambda w=worker: self._reap(w))
        self._workers[job.id] = worker
        self._threads.add(worker)
        self._changed(job)
        worker.start()

    def _reap(self, worker: QThread) -> None:
        self._threads.discard(worker)
        worker.deleteLater()

    # ------------------------------------------------------------------ worker signals
    def _on_progress(self, job_id: str, data: dict) -> None:
        job = self._jobs.get(job_id)
        if job and job.status == DOWNLOADING:
            job.percent = data.get("percent") or job.percent
            job.speed, job.eta = data.get("speed"), data.get("eta")
            if job.stage_text not in _STOP_LABELS:
                job.stage_text = ""
            self._dirty.add(job_id)
            self.job_updated.emit(job)

    def _on_stage(self, job_id: str, text: str) -> None:
        job = self._jobs.get(job_id)
        if job and job.stage_text not in _STOP_LABELS:
            job.stage_text = text
            self.job_updated.emit(job)

    def _on_meta(self, job_id: str, meta: dict) -> None:
        job = self._jobs.get(job_id)
        if not job:
            return
        for key in ("title", "channel", "duration", "video_id", "site_key", "site",
                    "norm_url", "quality_label", "thumbnail"):
            if meta.get(key):
                setattr(job, key, meta[key])
        self._changed(job, count=False)

    def _on_base(self, job_id: str, base: str) -> None:
        job = self._jobs.get(job_id)
        if job:
            job.out_base = base
            self._save(job)

    def _on_success(self, job_id: str, path: str, size: int) -> None:
        self._workers.pop(job_id, None)
        job = self._jobs.get(job_id)
        if job:
            job.status, job.percent, job.filepath, job.size = DONE, 100.0, path, size
            job.stage_text, job.speed, job.eta, job.pause_reason = "", None, None, ""
            release_base(job.out_base)
            try:
                self.db.history_add({
                    "site": job.site, "site_key": job.site_key, "video_id": job.video_id,
                    "norm_url": job.norm_url, "url": job.url, "title": job.title,
                    "channel": job.channel, "duration": job.duration,
                    "quality": job.quality_label or ("audio" if job.fmt == "audio" else job.quality),
                    "format": "MP3" if job.fmt == "audio" else "MP4",
                    "file_path": path, "size": size,
                })
            except Exception:  # noqa: BLE001 - history problems must not break the queue
                pass
            self._changed(job)
            self.job_completed.emit(job)
        self._pump()

    def _on_failed(self, job_id: str, message: str) -> None:
        self._workers.pop(job_id, None)
        job = self._jobs.get(job_id)
        if job:
            job.status, job.error, job.stage_text, job.speed, job.eta = FAILED, message, "", None, None
            self._changed(job)
        self._pump()

    def _on_stopped(self, job_id: str, reason: str) -> None:
        self._workers.pop(job_id, None)
        job = self._jobs.get(job_id)
        if job:
            if reason == "cancelled":
                self._drop(job_id)
            elif not self._shutting_down:
                start = job.start_dt()
                if job.pause_reason == "schedule" and start and start > datetime.now():
                    job.status = SCHEDULED                # schedule was moved to later
                    job.pause_reason = ""
                else:
                    job.status = PAUSED
                    job.pause_reason = job.pause_reason or "user"
                job.stage_text, job.speed, job.eta = "", None, None
                self._changed(job)
        self._pump()

    # ------------------------------------------------------------------ persistence
    def _drop(self, job_id: str) -> None:
        job = self._jobs.pop(job_id, None)
        self._dirty.discard(job_id)
        if job:
            release_base(job.out_base)
            self.db.queue_delete([job_id])
            self.job_removed.emit(job_id)
            self.pending_count_changed.emit(self.pending_count())

    def _changed(self, job: Job, count: bool = True) -> None:
        self.job_updated.emit(job)
        self._save(job)
        if count:
            self.pending_count_changed.emit(self.pending_count())

    @staticmethod
    def _row(job: Job) -> dict:
        row = asdict(job)
        row["speed"] = row["eta"] = None
        row["stage_text"] = ""
        return row

    def _save(self, job: Job) -> None:
        self._dirty.discard(job.id)
        try:
            self.db.queue_upsert([self._row(job)])
        except Exception:  # noqa: BLE001 - a locked database must not stop downloads
            pass

    def _flush_progress(self) -> None:
        jobs = [self._jobs[i] for i in self._dirty if i in self._jobs]
        self._dirty.clear()
        if jobs:
            try:
                self.db.queue_upsert([self._row(j) for j in jobs])
            except Exception:  # noqa: BLE001
                pass

    def _load(self) -> None:
        known = {f.name for f in fields(Job)}
        resume = self.settings.resume_on_start
        for item in self.db.queue_load():
            try:
                job = Job(**{k: v for k, v in item.items() if k in known})
            except TypeError:
                continue
            job.resumed, job.stage_text, job.speed, job.eta = False, "", None, None
            if job.status in (DOWNLOADING, QUEUED):
                if resume:
                    job.status, job.resumed = QUEUED, True
                    self.resumed_count += 1
                else:
                    job.status, job.pause_reason = PAUSED, "user"
            reserve_existing(job.out_base)
            self._jobs[job.id] = job
            self._next_position = max(self._next_position, job.position + 1)
