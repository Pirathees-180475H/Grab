"""Adding downloads to the queue, with the "already downloaded / already queued" checks.

Used by the single panel, the clipboard popup and drag & drop. Batch mode does its own
checks per row (no dialogs) and then calls make_job().
"""
from __future__ import annotations

from datetime import datetime

from PySide6.QtWidgets import QDialog, QWidget

from core.history_db import Database
from core.queue_manager import Job, QueueManager
from core.settings import Settings, save_settings
from core.url_utils import normalize_url, site_name, video_key

from .duplicate_dialog import DuplicateDialog


def entry_from_info(info: dict) -> dict:
    """A queue entry from a fetch result (or a playlist entry)."""
    url = info.get("url", "")
    key = video_key(url) or ("", "")
    return {
        "url": url,
        "title": info.get("title") or url,
        "thumbnail": info.get("thumbnail", ""),
        "site": info.get("site") or site_name(url),
        "site_key": (info.get("site_key") or key[0]).lower(),
        "video_id": info.get("video_id") or key[1],
        "norm_url": info.get("norm_url") or normalize_url(url),
        "channel": info.get("uploader") or info.get("channel") or "",
        "duration": info.get("duration"),
    }


class Enqueuer:
    def __init__(self, settings: Settings, db: Database, queue: QueueManager):
        self.settings, self.db, self.queue = settings, db, queue

    # ------------------------------------------------------------------ lookups
    def history_hit(self, entry: dict) -> dict | None:
        return self.db.history_find(entry.get("site_key", ""), entry.get("video_id", ""),
                                    entry.get("norm_url", ""))

    def queue_hit(self, entry: dict) -> Job | None:
        return self.queue.find_existing(entry.get("site_key", ""), entry.get("video_id", ""),
                                        entry.get("norm_url", ""))

    # ------------------------------------------------------------------ adding
    @staticmethod
    def make_job(entry: dict, fmt: str, quality: str, folder: str,
                 start: datetime | None = None, stop: datetime | None = None) -> Job:
        return Job.new(
            url=entry["url"], title=entry.get("title") or entry["url"],
            thumbnail=entry.get("thumbnail", ""), site=entry.get("site") or site_name(entry["url"]),
            fmt=fmt, quality=quality if fmt == "video" else "best", folder=folder,
            channel=entry.get("channel", ""), duration=entry.get("duration"),
            video_id=entry.get("video_id", ""), site_key=entry.get("site_key", ""),
            norm_url=entry.get("norm_url") or normalize_url(entry["url"]),
            schedule_start=start.isoformat(timespec="minutes") if start else "",
            schedule_stop=stop.isoformat(timespec="minutes") if stop else "",
        )

    def add_with_checks(self, parent: QWidget | None, entries: list[dict], fmt: str, quality: str,
                        folder: str, start: datetime | None = None,
                        stop: datetime | None = None) -> tuple[int, str]:
        """Add entries, skipping ones already queued and asking about ones in History.

        Returns (number added, message for the user)."""
        fresh, in_queue, hits = [], 0, []
        for entry in entries:
            if self.queue_hit(entry):
                in_queue += 1
                continue
            hit = self.history_hit(entry)
            if hit:
                hits.append((entry, hit))
            else:
                fresh.append(entry)

        again: list[dict] = []
        if hits:
            policy = self.settings.duplicate_policy
            if policy == "ask":
                first_entry, first_hit = hits[0]
                row = dict(first_hit, title=first_entry.get("title") or first_hit.get("title"))
                dialog = DuplicateDialog(row, first_entry.get("thumbnail", ""), first_entry.get("url", ""),
                                         parent, count=len(hits))
                yes = dialog.exec() == QDialog.DialogCode.Accepted
                if dialog.remember:
                    self.settings.duplicate_policy = "download" if yes else "skip"
                    save_settings(self.settings)
            else:
                yes = policy == "download"
            if yes:
                again = [e for e, _ in hits]

        chosen = fresh + again
        if chosen:
            self.queue.add_many([self.make_job(e, fmt, quality, folder, start, stop) for e in chosen])

        parts = []
        if chosen:
            what = "download" if len(chosen) == 1 else "downloads"
            parts.append(f"Added {len(chosen)} {what} to the queue.")
        skipped = len(hits) - len(again)
        if skipped:
            parts.append(f"Skipped {skipped} already in History." if len(entries) > 1
                         else "Skipped: it's already in your History.")
        if in_queue:
            parts.append(f"{in_queue} already in the queue." if len(entries) > 1
                         else "This video is already in the queue.")
        return len(chosen), " ".join(parts) or "Nothing was added."
