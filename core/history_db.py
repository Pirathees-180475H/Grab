"""Grab's SQLite database: %APPDATA%\\Grab\\grab.db.

Tables
  settings  key/value (JSON) for every setting
  history   ONE ROW PER DOWNLOADED LINK, METADATA ONLY (never the video itself):
            site, video id, normalised URL, original URL, title, channel, duration,
            quality, format, file path, size, downloaded_at.
            A row stays when the file is deleted: the link still counts as downloaded.
  queue     every unfinished download with its state, URL, format/quality, output
            path, last progress and schedule, so it survives crashes and restarts.

The first start after upgrading moves the old settings.json, queue.json and history.db
into grab.db (the old files are renamed *.old).
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from datetime import datetime

from .url_utils import normalize_url, site_name, video_key
from .utils import app_data_dir

SCHEMA_VERSION = 1

_SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS history (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    site          TEXT,               -- display name: YouTube, Vimeo ...
    site_key      TEXT,               -- yt-dlp extractor key in lower case
    video_id      TEXT,
    norm_url      TEXT,
    url           TEXT,               -- the link as the user gave it
    title         TEXT NOT NULL,
    channel       TEXT,
    duration      INTEGER,
    quality       TEXT,               -- 1080p, 720p, audio ...
    format        TEXT,               -- MP4 / MP3
    file_path     TEXT,
    size          INTEGER DEFAULT 0,
    downloaded_at TEXT NOT NULL       -- ISO 8601, local time
);
CREATE INDEX IF NOT EXISTS ix_history_video ON history(site_key, video_id);
CREATE INDEX IF NOT EXISTS ix_history_url   ON history(norm_url);
CREATE TABLE IF NOT EXISTS queue (
    id             TEXT PRIMARY KEY,
    position       INTEGER NOT NULL,
    state          TEXT NOT NULL,     -- queued, scheduled, downloading, paused, done, failed
    url            TEXT NOT NULL,
    fmt            TEXT,
    quality        TEXT,
    out_base       TEXT,              -- output path without extension (the .part files use it)
    percent        REAL DEFAULT 0,
    schedule_start TEXT,
    schedule_stop  TEXT,
    data           TEXT NOT NULL,     -- the whole job as JSON
    updated_at     TEXT
);
"""


def _like(text: str) -> str:
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


class Database:
    def __init__(self, path: str | None = None):
        self.folder = os.path.dirname(path) if path else app_data_dir()
        self.path = path or os.path.join(self.folder, "grab.db")
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")      # safe if Grab crashes mid-write
            self._conn.executescript(_SCHEMA)
            version = self._conn.execute("PRAGMA user_version").fetchone()[0]
            if version < 1:
                self._migrate_legacy_files()
                self._conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ================================================================== settings
    def settings_load(self) -> dict:
        with self._lock:
            rows = self._conn.execute("SELECT key, value FROM settings").fetchall()
        data = {}
        for row in rows:
            try:
                data[row["key"]] = json.loads(row["value"])
            except ValueError:
                pass
        return data

    def settings_save(self, values: dict) -> None:
        with self._lock:
            self._conn.executemany(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                [(k, json.dumps(v)) for k, v in values.items()])
            self._conn.commit()

    # ================================================================== history
    def history_add(self, entry: dict) -> int:
        stamp = entry.get("downloaded_at") or datetime.now().isoformat(timespec="seconds")
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO history (site, site_key, video_id, norm_url, url, title, channel,"
                " duration, quality, format, file_path, size, downloaded_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (entry.get("site", ""), (entry.get("site_key") or "").lower(),
                 entry.get("video_id", ""), entry.get("norm_url") or normalize_url(entry.get("url", "")),
                 entry.get("url", ""), entry.get("title") or "Untitled", entry.get("channel", ""),
                 int(entry["duration"]) if entry.get("duration") else None,
                 entry.get("quality", ""), entry.get("format", ""), entry.get("file_path", ""),
                 int(entry.get("size") or 0), stamp))
            self._conn.commit()
            return int(cur.lastrowid)

    def history_find(self, site_key: str = "", video_id: str = "", norm_url: str = "") -> dict | None:
        """Newest History row for a video: by (site + video id), falling back to the URL."""
        with self._lock:
            row = None
            if site_key and video_id:
                row = self._conn.execute(
                    "SELECT * FROM history WHERE site_key = ? AND video_id = ? ORDER BY id DESC LIMIT 1",
                    (site_key.lower(), video_id)).fetchone()
            if row is None and norm_url:
                row = self._conn.execute(
                    "SELECT * FROM history WHERE norm_url = ? ORDER BY id DESC LIMIT 1",
                    (norm_url,)).fetchone()
        return dict(row) if row else None

    def history_search(self, text: str = "") -> list[dict]:
        """Newest first; `text` matches title, channel, site or file path."""
        query, params = "SELECT * FROM history", ()
        text = (text or "").strip()
        if text:
            like = _like(text)
            query += (" WHERE title LIKE ? ESCAPE '\\' OR channel LIKE ? ESCAPE '\\'"
                      " OR site LIKE ? ESCAPE '\\' OR file_path LIKE ? ESCAPE '\\'")
            params = (like, like, like, like)
        with self._lock:
            return [dict(r) for r in self._conn.execute(query + " ORDER BY id DESC", params)]

    def history_count(self) -> int:
        with self._lock:
            return int(self._conn.execute("SELECT COUNT(*) FROM history").fetchone()[0])

    def history_remove(self, entry_id: int) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM history WHERE id = ?", (entry_id,))
            self._conn.commit()

    def history_clear(self) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM history")
            self._conn.commit()

    # ================================================================== queue
    def queue_load(self) -> list[dict]:
        """Saved jobs in run order (each is the job's JSON plus the authoritative columns)."""
        with self._lock:
            rows = self._conn.execute("SELECT * FROM queue ORDER BY position").fetchall()
        jobs = []
        for row in rows:
            try:
                data = json.loads(row["data"])
            except ValueError:
                continue
            data.update(id=row["id"], status=row["state"], url=row["url"], out_base=row["out_base"] or "",
                        percent=row["percent"] or 0.0, schedule_start=row["schedule_start"] or "",
                        schedule_stop=row["schedule_stop"] or "", position=row["position"])
            jobs.append(data)
        return jobs

    def queue_upsert(self, jobs: list[dict]) -> None:
        if not jobs:
            return
        stamp = datetime.now().isoformat(timespec="seconds")
        with self._lock:
            self._conn.executemany(
                "INSERT INTO queue (id, position, state, url, fmt, quality, out_base, percent,"
                " schedule_start, schedule_stop, data, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)"
                " ON CONFLICT(id) DO UPDATE SET position=excluded.position, state=excluded.state,"
                " url=excluded.url, fmt=excluded.fmt, quality=excluded.quality,"
                " out_base=excluded.out_base, percent=excluded.percent,"
                " schedule_start=excluded.schedule_start, schedule_stop=excluded.schedule_stop,"
                " data=excluded.data, updated_at=excluded.updated_at",
                [(j["id"], int(j.get("position") or 0), j["status"], j["url"], j.get("fmt"),
                  j.get("quality"), j.get("out_base"), float(j.get("percent") or 0),
                  j.get("schedule_start") or None, j.get("schedule_stop") or None,
                  json.dumps(j), stamp) for j in jobs])
            self._conn.commit()

    def queue_delete(self, job_ids: list[str]) -> None:
        with self._lock:
            self._conn.executemany("DELETE FROM queue WHERE id = ?", [(i,) for i in job_ids])
            self._conn.commit()

    # ================================================================== migration
    def _migrate_legacy_files(self) -> None:
        """Copy data from Grab 1.x files (settings.json, queue.json, history.db)."""
        folder = self.folder

        def retire(path: str) -> None:
            try:
                os.replace(path, path + ".old")
            except OSError:
                pass

        settings_json = os.path.join(folder, "settings.json")
        if os.path.isfile(settings_json):
            try:
                with open(settings_json, encoding="utf-8") as fh:
                    data = json.load(fh)
                if isinstance(data, dict):
                    if data.get("filename_template") == "%(title)s":
                        data.pop("filename_template")          # old default -> new default
                    self._conn.executemany(
                        "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                        [(k, json.dumps(v)) for k, v in data.items()])
                retire(settings_json)
            except (OSError, ValueError):
                pass

        queue_json = os.path.join(folder, "queue.json")
        if os.path.isfile(queue_json):
            try:
                with open(queue_json, encoding="utf-8") as fh:
                    items = json.load(fh)
                for pos, item in enumerate(items if isinstance(items, list) else []):
                    if not isinstance(item, dict) or not item.get("id") or not item.get("url"):
                        continue
                    item["position"] = pos
                    self._conn.execute(
                        "INSERT OR REPLACE INTO queue (id, position, state, url, fmt, quality, out_base,"
                        " percent, data) VALUES (?,?,?,?,?,?,?,?,?)",
                        (item["id"], pos, item.get("status", "queued"), item["url"], item.get("fmt"),
                         item.get("quality"), item.get("out_base"), float(item.get("percent") or 0),
                         json.dumps(item)))
                retire(queue_json)
            except (OSError, ValueError):
                pass

        old_db = os.path.join(folder, "history.db")
        if os.path.isfile(old_db):
            try:
                old = sqlite3.connect(old_db)
                old.row_factory = sqlite3.Row
                rows = old.execute("SELECT * FROM history ORDER BY id").fetchall()
                old.close()
                for row in rows:
                    url = row["url"] or ""
                    key = video_key(url) or ("", "")
                    fmt_label = row["fmt"] or ""
                    is_audio = fmt_label.upper().startswith("MP3")
                    quality = "audio" if is_audio else (fmt_label.split("·")[-1].strip() if "·" in fmt_label else "")
                    stamp = (row["finished_at"] or "").replace(" ", "T") or datetime.now().isoformat()
                    self._conn.execute(
                        "INSERT INTO history (site, site_key, video_id, norm_url, url, title, channel,"
                        " duration, quality, format, file_path, size, downloaded_at)"
                        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (row["site"] or site_name(url), key[0], key[1], normalize_url(url), url,
                         row["title"], "", None, quality, "MP3" if is_audio else "MP4",
                         row["path"], row["size"] or 0, stamp))
                retire(old_db)
            except sqlite3.Error:
                pass


# Older modules imported this name.
HistoryDB = Database
