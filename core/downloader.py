"""Thin wrapper around yt-dlp: metadata fetching and a pausable, resumable download worker.

All yt-dlp work happens off the UI thread:
  * FetchTask      (QRunnable) reads video / playlist info without downloading.
  * DownloadWorker (QThread) downloads one job and reports progress through Qt signals.

Resume
  yt-dlp keeps unfinished data in .part files (nopart=False) and continues them
  (continuedl=True). Pause raises from the progress hook; the next worker for the same
  job uses the same output path, so it carries on from the .part file. The same happens
  after a crash or restart, because the output path is saved in the queue table.

Dropped connections
  A network error doesn't fail the job straight away: the worker shows
  "Waiting for connection... retry 3/10", waits (Settings: 30 s), and tries again from the
  partial file. Only when every attempt fails does the job become Failed.
"""
from __future__ import annotations

import os
import threading
import time
from dataclasses import replace
from typing import Any

import yt_dlp
from PySide6.QtCore import QObject, QRunnable, QThread, Signal

from . import filename, http3, seekfix
from .settings import Settings
from .url_utils import normalize_url, site_name
from .utils import (files_for_base, find_ffmpeg, friendly_error, is_network_error,
                    reserve_unique_base)


class _QuietLogger:
    """Keeps yt-dlp from writing to stdout/stderr (which don't exist in a windowed exe)
    and remembers error lines so we can show them."""

    def __init__(self) -> None:
        self.errors: list[str] = []

    def debug(self, msg: str) -> None:
        pass

    def info(self, msg: str) -> None:
        pass

    def warning(self, msg: str) -> None:
        pass

    def error(self, msg: str) -> None:
        self.errors.append(msg)


class _Stop(Exception):
    """Raised from a progress hook to stop yt-dlp (pause or cancel)."""


MAX_LINK_REFRESHES = 3


class _Damaged(Exception):
    """The finished file plays much shorter than the video (a resumed chunked download
    can come out like that). The file is deleted and downloaded again from the start."""


def _is_expired_link(raw: str) -> bool:
    """Sites like YouTube sometimes answer 403 for a media URL that worked a moment ago
    (signed URLs expire or get rejected, often right after resuming). Extracting the
    page again gives fresh URLs, and the download continues from the .part file."""
    low = (raw or "").lower()
    return "http error 403" in low and ("video data" in low or "fragment" in low)


def base_options(settings: Settings, logger: _QuietLogger | None = None) -> dict[str, Any]:
    """yt-dlp options shared by fetching and downloading."""
    http3.set_enabled(settings.use_http3)   # must happen before the YoutubeDL is created
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "noplaylist": True,          # a watch?v=..&list=.. link means "this video"
        "windowsfilenames": True,
        "overwrites": False,
        # ---- resume support ----
        "continuedl": True,          # continue .part files instead of starting over
        "nopart": False,             # write to .part files so there is something to continue
        "socket_timeout": 30,
        "retries": settings.retry_attempts,
        "fragment_retries": settings.retry_attempts,
        # HLS/DASH videos come in chunks; fetch several at once so one slow
        # connection from the site's CDN can't stall the whole download.
        "concurrent_fragment_downloads": 4,
        "logger": logger or _QuietLogger(),
    }
    if settings.use_browser_cookies:
        # Uses the cookies of the user's own signed-in browser profile.
        opts["cookiesfrombrowser"] = (settings.cookies_browser,)
    ffmpeg = find_ffmpeg()
    if ffmpeg:
        opts["ffmpeg_location"] = ffmpeg
    return opts


# --------------------------------------------------------------------------- fetching

def _best_thumbnail(entry: dict) -> str:
    if entry.get("thumbnail"):
        return entry["thumbnail"]
    thumbs = entry.get("thumbnails") or []
    return thumbs[-1].get("url", "") if thumbs else ""


def _estimate_qualities(info: dict) -> tuple[list[dict], int]:
    """Work out which of Best/1080p/720p/480p exist and their approximate size.

    Returns (qualities, mp3_size) where qualities is a list of
    {"key": "best"|"1080"|..., "label": "1080p", "size": bytes or 0, "height": int}.
    """
    formats = info.get("formats") or []
    duration = info.get("duration") or 0

    def size_of(fmt: dict | None) -> float:
        if not fmt:
            return 0
        size = fmt.get("filesize") or fmt.get("filesize_approx")
        if not size and fmt.get("tbr") and duration:
            size = fmt["tbr"] * 1000 / 8 * duration
        return size or 0

    videos = [f for f in formats if f.get("vcodec") != "none" and f.get("height")]
    audios = [f for f in formats if f.get("vcodec") == "none" and f.get("acodec") not in (None, "none")]
    best_audio = max(audios, key=lambda f: f.get("abr") or f.get("tbr") or 0, default=None)
    audio_size = size_of(best_audio)

    def pick(limit: int | None) -> dict | None:
        cands = [f for f in videos if limit is None or f["height"] <= limit]
        return max(cands, key=lambda f: (f["height"], f.get("tbr") or 0)) if cands else None

    def estimate(fmt: dict | None) -> float:
        if not fmt:
            return 0
        size = size_of(fmt)
        if fmt.get("acodec") in (None, "none"):
            size += audio_size
        return size

    if videos:
        best = pick(None)
        qualities = [{"key": "best", "label": "Best", "size": int(estimate(best)),
                      "height": best["height"]}]
        max_height = best["height"]
        for height in (1080, 720, 480):
            if max_height >= height:
                fmt = pick(height)
                qualities.append({"key": str(height), "label": f"{height}p",
                                  "size": int(estimate(fmt)), "height": fmt["height"]})
    else:
        qualities = [{"key": "best", "label": "Best", "height": info.get("height") or 0,
                      "size": int(info.get("filesize") or info.get("filesize_approx") or 0)}]

    mp3_size = int(duration * 192_000 / 8) if duration else 0
    return qualities, mp3_size


def _entry_url(entry: dict) -> str:
    url = entry.get("webpage_url") or entry.get("url") or ""
    if url and not url.startswith("http") and entry.get("ie_key") == "Youtube":
        url = f"https://www.youtube.com/watch?v={url}"
    return url


def fetch_info(url: str, settings: Settings) -> dict:
    """Read a video or playlist without downloading. Returns a simplified dict:

    video:    kind, url, norm_url, title, uploader, duration, thumbnail, site, site_key,
              extractor, video_id, upload_date, qualities, mp3_size
    playlist: kind, url, title, uploader, site, thumbnail,
              entries [{url, norm_url, title, duration, thumbnail, video_id, site_key}]
    """
    opts = base_options(settings)
    opts.update(skip_download=True, extract_flat="in_playlist")
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    if not info:
        raise RuntimeError("No video information was returned.")

    if info.get("_type") == "playlist" or info.get("entries") is not None:
        entries = []
        for entry in list(info.get("entries") or []):
            if not entry:
                continue
            entry_url = _entry_url(entry)
            if not entry_url:
                continue
            entries.append({
                "url": entry_url,
                "norm_url": normalize_url(entry_url),
                "title": entry.get("title") or entry.get("id") or "Untitled",
                "duration": entry.get("duration"),
                "thumbnail": _best_thumbnail(entry),
                "video_id": entry.get("id") or "",
                "site_key": (entry.get("ie_key") or "").lower(),
                "uploader": entry.get("uploader") or entry.get("channel") or "",
            })
        return {
            "kind": "playlist",
            "url": url,
            "title": info.get("title") or "Playlist",
            "uploader": info.get("uploader") or info.get("channel") or "",
            "site": site_name(url, info.get("extractor_key")),
            "thumbnail": _best_thumbnail(info) or (entries[0]["thumbnail"] if entries else ""),
            "entries": entries,
        }

    qualities, mp3_size = _estimate_qualities(info)
    page_url = info.get("webpage_url") or url
    extractor = info.get("extractor_key") or ""
    return {
        "kind": "video",
        "url": page_url,
        "norm_url": normalize_url(page_url),
        "title": info.get("title") or "Untitled",
        "uploader": info.get("uploader") or info.get("channel") or "",
        "duration": info.get("duration"),
        "thumbnail": _best_thumbnail(info),
        "site": site_name(url, extractor),
        "site_key": extractor.lower(),
        "extractor": extractor,
        "video_id": info.get("id") or "",
        "upload_date": info.get("upload_date") or "",
        "qualities": qualities,
        "mp3_size": mp3_size,
    }


class FetchSignals(QObject):
    started = Signal(int)        # token: the fetch has actually begun (not just queued)
    done = Signal(int, object)   # token, info dict
    failed = Signal(int, str)    # token, friendly message


class FetchTask(QRunnable):
    """Runs fetch_info() on a thread pool. `token` lets the caller match results to requests."""

    def __init__(self, url: str, settings: Settings, token: int, signals: FetchSignals):
        super().__init__()
        self.url, self.settings, self.token, self.signals = url, replace(settings), token, signals

    def run(self) -> None:
        try:
            self.signals.started.emit(self.token)
            try:
                info = fetch_info(self.url, self.settings)
            except Exception as exc:  # noqa: BLE001 - any failure becomes a message
                self.signals.failed.emit(self.token, friendly_error(str(exc)))
            else:
                self.signals.done.emit(self.token, info)
        except RuntimeError:     # the receiver was deleted while fetching
            pass


# --------------------------------------------------------------------------- downloading

class DownloadWorker(QThread):
    """Downloads one job. Lives as long as one download attempt (pause = worker ends)."""

    progress = Signal(str, object)       # job_id, {"percent", "speed", "eta"}
    stage = Signal(str, str)             # job_id, text such as "Merging video and audio..."
    meta = Signal(str, object)           # job_id, metadata read from the site (for History)
    base_decided = Signal(str, str)      # job_id, output path without extension
    succeeded = Signal(str, str, int)    # job_id, final path, size in bytes
    failed = Signal(str, str)            # job_id, friendly message
    stopped = Signal(str, str)           # job_id, "paused" | "cancelled"

    def __init__(self, job_id: str, url: str, fmt: str, quality: str, folder: str,
                 out_base: str, settings: Settings, parent: QObject | None = None):
        super().__init__(parent)
        self.job_id, self.url, self.fmt, self.quality = job_id, url, fmt, quality
        self.folder, self.out_base, self.settings = folder, out_base, replace(settings)
        self._pause = threading.Event()
        self._cancel = threading.Event()
        self._fresh = False             # True on the second try after a damaged result
        self._logger = _QuietLogger()
        self._stages = 1
        self._stage_index = 0
        self._last_emit = 0.0

    # -- controls (called from the UI thread) --------------------------------
    def pause(self) -> None:
        self._pause.set()

    def cancel(self) -> None:
        self._cancel.set()

    def _stopping(self) -> bool:
        return self._pause.is_set() or self._cancel.is_set()

    # -- thread body ---------------------------------------------------------
    def run(self) -> None:
        attempts = max(1, self.settings.retry_attempts)
        attempt = 0
        refreshes = 0           # see _is_expired_link
        redone = False          # see _Damaged
        while True:
            self._logger.errors.clear()
            self._stages, self._stage_index = 1, 0
            try:
                path = self._download()
                size = os.path.getsize(path) if os.path.exists(path) else 0
                self.succeeded.emit(self.job_id, path, size)
                return
            except _Damaged:
                if self._report_stop():
                    return
                if not redone:
                    redone = True
                    self._fresh = True
                    self.stage.emit(self.job_id,
                                    "The file came out incomplete, downloading it again from the start…")
                    continue
                self.failed.emit(self.job_id, "The downloaded file came out incomplete twice. "
                                              "Try again later or pick another quality.")
                return
            except Exception as exc:  # noqa: BLE001
                if self._report_stop():
                    return
                raw = str(exc) or (self._logger.errors[-1] if self._logger.errors else repr(exc))
                if self._logger.errors and self._logger.errors[-1] not in raw:
                    raw += "\n" + self._logger.errors[-1]
                if _is_expired_link(raw) and refreshes < MAX_LINK_REFRESHES:
                    refreshes += 1
                    if self._pause_before_refresh(refreshes):
                        continue                 # fresh video URLs, same .part file
                    self._report_stop()
                    return
                if is_network_error(raw) and attempt < attempts:
                    attempt += 1
                    if self._wait_before_retry(attempt, attempts):
                        continue                 # try again; the .part file is continued
                    self._report_stop()
                    return
                message = friendly_error(raw)
                if attempt:
                    message += f" (gave up after {attempt} retr{'y' if attempt == 1 else 'ies'})"
                self.failed.emit(self.job_id, message)
                return

    def _report_stop(self) -> bool:
        if self._cancel.is_set():
            self._remove_partials()
            self.stopped.emit(self.job_id, "cancelled")
            return True
        if self._pause.is_set():
            self.stopped.emit(self.job_id, "paused")
            return True
        return False

    def _pause_before_refresh(self, n: int) -> bool:
        self.stage.emit(self.job_id, f"Video link expired, getting a fresh one… ({n}/{MAX_LINK_REFRESHES})")
        deadline = time.monotonic() + 2 * n
        while time.monotonic() < deadline:
            if self._stopping():
                return False
            time.sleep(0.25)
        return True

    def _wait_before_retry(self, attempt: int, attempts: int) -> bool:
        """Show a countdown, then return True to retry (False if paused/cancelled meanwhile)."""
        deadline = time.monotonic() + self.settings.retry_wait
        shown = -1
        while not self._stopping():
            left = int(deadline - time.monotonic() + 0.999)
            if left <= 0:
                self.stage.emit(self.job_id, f"Waiting for connection… retry {attempt}/{attempts}")
                return True
            if left != shown:
                shown = left
                self.stage.emit(self.job_id,
                                f"Waiting for connection… retry {attempt}/{attempts} in {left} s")
            time.sleep(0.25)
        return False

    def _download(self) -> str:
        if not find_ffmpeg():
            raise RuntimeError("ffmpeg not found")
        os.makedirs(self.folder, exist_ok=True)

        opts = base_options(self.settings, self._logger)
        if self.out_base and (self._fresh or self._has_chunk_state()):
            # Videos that come in many small chunks (HLS) leave a ".ytdl" file.
            # yt-dlp can't continue those reliably once they were stopped mid-way while
            # 4 chunks were downloading at once: the result plays only up to the pause
            # point. So those start over (at full speed); single-file downloads such as
            # YouTube's keep continuing from their .part file.
            self._remove_partials()
            if not self._fresh:
                self.stage.emit(self.job_id, "Starting over: this video can't be continued safely…")
        if self.fmt == "audio":
            opts["format"] = "bestaudio/best"
            opts["postprocessors"] = [{"key": "FFmpegExtractAudio",
                                       "preferredcodec": "mp3", "preferredquality": "192"}]
            final_ext = "mp3"
        else:
            if self.quality == "best":
                opts["format"] = "bestvideo+bestaudio/best"
            else:
                h = int(self.quality)
                opts["format"] = f"bestvideo[height<={h}]+bestaudio/best[height<={h}]"
            opts["merge_output_format"] = "mp4"
            # At equal resolution prefer H.264 + AAC: they play in every Windows player
            # (AV1/VP9 are only picked when they give a higher resolution, e.g. 4K).
            opts["format_sort"] = ["res", "vcodec:h264", "acodec:aac", "ext:mp4:m4a"]
            # If the site only had one non-MP4 file, remux it to MP4 too.
            opts["postprocessors"] = [{"key": "FFmpegVideoRemuxer", "preferedformat": "mp4"}]
            final_ext = "mp4"

        self.stage.emit(self.job_id, "Preparing...")
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(self.url, download=False)
            if not info:
                raise RuntimeError("No video information was returned.")
            quality = filename.quality_text(self.fmt, self.quality, info)
            self._emit_meta(info, quality)
            if not self.out_base:
                stem = filename.render_stem(ydl, info, self.settings.filename_template, quality)
                self.out_base = reserve_unique_base(self.folder, stem, final_ext)
                self.base_decided.emit(self.job_id, self.out_base)
        self._check_stop()

        self._stages = max(1, len(info.get("requested_formats") or []))
        dl_opts = dict(opts)
        dl_opts["outtmpl"] = {"default": self.out_base.replace("%", "%%") + ".%(ext)s"}
        dl_opts["progress_hooks"] = [self._on_progress]
        dl_opts["postprocessor_hooks"] = [self._on_postprocess]
        with yt_dlp.YoutubeDL(dl_opts) as ydl:
            ydl.process_ie_result(info, download=True)
        self._check_stop()
        path = self._find_output(final_ext)
        self._remove_leftovers(path)
        self._check_complete(path, info.get("duration"))
        if self.fmt == "video" and self.settings.smooth_seeking and path.lower().endswith(".mp4"):
            self._make_seekable(path)
        return path

    def _emit_meta(self, info: dict, quality: str) -> None:
        page = info.get("webpage_url") or self.url
        extractor = info.get("extractor_key") or ""
        self.meta.emit(self.job_id, {
            "title": info.get("title") or "",
            "channel": info.get("uploader") or info.get("channel") or "",
            "duration": info.get("duration"),
            "video_id": info.get("id") or "",
            "site_key": extractor.lower(),
            "site": site_name(page, extractor),
            "norm_url": normalize_url(page),
            "quality_label": quality,
            "thumbnail": _best_thumbnail(info),
        })

    def _has_chunk_state(self) -> bool:
        """True if an earlier run left a chunked (HLS/DASH-fragment) download unfinished."""
        return any(p.lower().endswith(".ytdl") or "-frag" in p.lower()
                   for p in files_for_base(self.out_base))

    def _check_complete(self, path: str, expected: float | None) -> None:
        """Make sure the file really plays for the whole video; otherwise delete it and
        raise _Damaged so run() downloads it again from the start."""
        ffmpeg_dir = find_ffmpeg()
        ffprobe = os.path.join(ffmpeg_dir, "ffprobe.exe") if ffmpeg_dir else ""
        self.stage.emit(self.job_id, "Checking the file...")
        if not seekfix.is_truncated(path, ffprobe, expected):
            return
        try:
            os.remove(path)
        except OSError:
            pass
        self._remove_partials()
        raise _Damaged()

    def _make_seekable(self, path: str) -> None:
        """Re-encode if keyframes are far apart (see core/seekfix.py)."""
        ffmpeg_dir = find_ffmpeg()
        ffmpeg = os.path.join(ffmpeg_dir, "ffmpeg.exe")
        ffprobe = os.path.join(ffmpeg_dir, "ffprobe.exe")
        if not os.path.isfile(ffprobe):
            return
        try:
            gap = seekfix.keyframe_gap(path, ffprobe)
        except Exception:  # noqa: BLE001 - if we can't measure, leave the file alone
            return
        if gap <= seekfix.MAX_ACCEPTABLE_GAP:
            return

        label = "Optimizing for smooth seeking..."
        self.stage.emit(self.job_id, label)
        last = [-1]

        def progress(pct: float) -> None:
            if int(pct) != last[0]:
                last[0] = int(pct)
                self.stage.emit(self.job_id, f"{label} {pct:.0f}%")

        try:
            # Returns False (original kept untouched) if the result isn't complete.
            seekfix.reencode(path, f"{self.out_base}.temp.mp4", ffmpeg, ffprobe, progress,
                             self._stopping)
        except seekfix.Stopped:
            raise _Stop() from None

    def _check_stop(self) -> None:
        if self._stopping():
            raise _Stop()

    def _on_progress(self, d: dict) -> None:
        self._check_stop()
        status = d.get("status")
        if status == "downloading":
            now = time.monotonic()
            if now - self._last_emit < 0.25:      # don't flood the UI
                return
            self._last_emit = now
            done = d.get("downloaded_bytes") or 0
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            frac = done / total if total else 0.0
            if not total and d.get("fragment_count"):
                frac = (d.get("fragment_index") or 0) / d["fragment_count"]
            percent = min(99.9, (self._stage_index + min(frac, 1.0)) / self._stages * 100)
            self.progress.emit(self.job_id, {"percent": percent, "speed": d.get("speed"),
                                             "eta": d.get("eta")})
        elif status == "finished":
            self._stage_index = min(self._stage_index + 1, self._stages)

    def _on_postprocess(self, d: dict) -> None:
        if d.get("status") != "started":
            return
        labels = {"Merger": "Merging video and audio...",
                  "ExtractAudio": "Converting to MP3...",
                  "VideoRemuxer": "Converting to MP4..."}
        text = labels.get(d.get("postprocessor") or "")
        if text:
            self.stage.emit(self.job_id, text)

    def _find_output(self, final_ext: str) -> str:
        final = f"{self.out_base}.{final_ext}"
        if os.path.exists(final):
            return final
        candidates = [p for p in files_for_base(self.out_base)
                      if not p.lower().endswith((".part", ".ytdl")) and "-frag" not in p.lower()]
        if candidates:
            return max(candidates, key=os.path.getsize)
        raise RuntimeError("The download finished but the output file wasn't found.")

    def _remove_partials(self) -> None:
        remove_partials(self.out_base)

    def _remove_leftovers(self, final_path: str) -> None:
        """After success: delete chunk files a resumed HLS download can leave behind
        (".part-Frag31.part" etc.). The finished file itself is never touched."""
        final = os.path.normcase(os.path.abspath(final_path))
        for path in files_for_base(self.out_base):
            low = path.lower()
            if os.path.normcase(os.path.abspath(path)) == final:
                continue
            if low.endswith((".part", ".ytdl")) or "-frag" in low:
                try:
                    os.remove(path)
                except OSError:
                    pass


def remove_partials(out_base: str) -> None:
    """Delete leftover files of a cancelled job."""
    for path in files_for_base(out_base) if out_base else []:
        try:
            os.remove(path)
        except OSError:
            pass
