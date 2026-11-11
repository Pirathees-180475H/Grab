"""Scheduled downloads: optional start time, optional stop time.

    Start only  -> wait until the start time, then run until everything is done.
    Stop only   -> start now; whatever is left at the stop time is paused.
    Both        -> run only inside that window.
    Neither     -> start now (a normal download).

A QTimer fires once a minute, on the minute (schedules are minute-precise), and moves
jobs between states. Nothing busy-waits. Paused jobs keep their .part files, so they
continue where they stopped.

When Grab starts it runs the same check once: a start time that passed while Grab was
closed starts the download now (if the stop time hasn't passed too); if both passed, the
job stays paused and the user gets a notice.

Optional: keep the PC awake (SetThreadExecutionState) only while scheduled downloads run.
"""
from __future__ import annotations

import ctypes
import sys
from datetime import datetime, timedelta

from PySide6.QtCore import QObject, QTimer

from .queue_manager import DOWNLOADING, PAUSED, QUEUED, SCHEDULED, QueueManager
from .settings import Settings
from .utils import short_time

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


# --------------------------------------------------------------------------- wording

def _day_word(dt: datetime, now: datetime, evening_word: bool = True) -> str:
    days = (dt.date() - now.date()).days
    if days == 0:
        return "tonight" if evening_word and dt.hour >= 18 else "today"
    if days == 1:
        return "tomorrow night" if evening_word and dt.hour >= 18 else "tomorrow"
    return f"on {dt:%a} {dt.day} {dt:%b}"


def describe(start: datetime | None, stop: datetime | None, now: datetime | None = None) -> str:
    """The sentence under the schedule switches, e.g.
    'Starts tonight at 11:00 PM. Anything not finished by 7:00 AM is paused and keeps its progress.'"""
    now = now or datetime.now()
    keep = "is paused and keeps its progress."
    if not start and not stop:
        return "Starts now, like a normal download."
    if start and not stop:
        return f"Starts {_day_word(start, now)} at {short_time(start)} and runs until everything is done."
    stop_text = short_time(stop)
    ref = start or now
    if stop - ref > timedelta(hours=24):             # "by 7:00 AM" is clear within a day
        stop_text += " " + _day_word(stop, now, evening_word=False)
    if not start:
        return f"Starts now. Anything not finished by {stop_text} {keep}"
    return f"Starts {_day_word(start, now)} at {short_time(start)}. Anything not finished by {stop_text} {keep}"


def validate(start: datetime | None, stop: datetime | None, now: datetime | None = None) -> str:
    """'' when the schedule is fine, otherwise the inline error to show."""
    now = now or datetime.now()
    if start and start <= now:
        return "The start time must be in the future."
    if stop and stop <= now:
        return "The stop time must be in the future."
    if start and stop and stop <= start:
        return "The stop time must be after the start time."
    return ""


def window_label(start: datetime | None, stop: datetime | None, now: datetime | None = None) -> str:
    """Short form for the queue: '11:00 PM – 7:00 AM', 'from 11:00 PM', 'until 7:00 AM'."""
    now = now or datetime.now()

    def with_day(dt: datetime) -> str:
        days = (dt.date() - now.date()).days
        if days == 0:
            return short_time(dt)
        if days == 1:
            return f"Tomorrow {short_time(dt)}"
        return f"{dt:%a} {dt.day} {dt:%b} {short_time(dt)}"

    def stop_part(stop_dt: datetime, ref: datetime) -> str:
        # "11:00 PM – 7:00 AM" is clear: the stop is the next morning, no day needed.
        if stop_dt - ref <= timedelta(hours=24) and (stop_dt.date() == ref.date() or stop_dt.time() <= ref.time()):
            return short_time(stop_dt)
        return with_day(stop_dt)

    if start and stop:
        return f"{with_day(start)} – {stop_part(stop, start)}"
    if start:
        return f"from {with_day(start)}"
    if stop:
        return f"until {stop_part(stop, now)}"
    return ""


def default_window(now: datetime | None = None) -> tuple[datetime, datetime]:
    """Tonight 11:00 PM -> tomorrow 7:00 AM (or the next such window)."""
    now = now or datetime.now()
    start = now.replace(hour=23, minute=0, second=0, microsecond=0)
    if start <= now:                                   # after 11 PM: the next full hour
        start = (now + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
    stop = start.replace(hour=7, minute=0)
    while stop <= start:                               # the first 7:00 AM after the start
        stop += timedelta(days=1)
    return start, stop


# --------------------------------------------------------------------------- keep awake

def _set_keep_awake(on: bool) -> None:
    if sys.platform != "win32":
        return
    flags = ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0)
    try:
        ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint(flags))
    except Exception:  # noqa: BLE001
        pass


# --------------------------------------------------------------------------- scheduler

class Scheduler(QObject):
    def __init__(self, queue: QueueManager, settings: Settings, parent: QObject | None = None):
        super().__init__(parent)
        self.queue = queue
        self.settings = settings
        self._awake = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._on_timer)
        queue.job_updated.connect(lambda _job: self.update_keep_awake())
        queue.job_removed.connect(lambda _id: self.update_keep_awake())

    def start(self) -> None:
        """Run the startup check, then tick once a minute."""
        self.tick(startup=True)
        self._arm()

    def stop(self) -> None:
        self._timer.stop()
        if self._awake:
            _set_keep_awake(False)
            self._awake = False

    def _arm(self) -> None:
        # Fire just after the start of the next minute: schedules are minute-precise.
        now = datetime.now()
        ms = int((60 - now.second - now.microsecond / 1e6) * 1000) + 200
        self._timer.start(max(1000, ms))

    def _on_timer(self) -> None:
        self.tick()
        self._arm()

    def tick(self, startup: bool = False) -> None:
        now = datetime.now()
        missed = 0
        for job in self.queue.jobs():
            start, stop = job.start_dt(), job.stop_dt()
            if job.status == SCHEDULED:
                if start is None or start <= now:
                    if stop and stop <= now:
                        job.status, job.pause_reason = PAUSED, "schedule"
                        self.queue._changed(job)          # noqa: SLF001 - no worker to stop
                        missed += startup
                    else:
                        self.queue.activate(job.id)
            elif job.status in (QUEUED, DOWNLOADING) and stop and stop <= now:
                if startup and job.status == QUEUED:
                    missed += 1
                self.queue.pause_by_schedule(job.id)
        if missed:
            self.queue.notice.emit(
                f"{missed} scheduled download{'s' if missed != 1 else ''} couldn't run while "
                "Grab was closed. They're paused in the Queue; press Resume to continue.")
        self.update_keep_awake()

    def update_keep_awake(self) -> None:
        want = self.settings.keep_awake and any(
            j.status == DOWNLOADING and j.has_schedule() for j in self.queue.jobs())
        if want != self._awake:
            _set_keep_awake(want)
            self._awake = want
