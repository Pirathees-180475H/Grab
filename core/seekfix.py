"""Optional post-processing: make videos with sparse keyframes seek smoothly.

Some sites encode a keyframe only every ~10 seconds. Many players (Windows
Media Player included) show blocky, smeared frames after seeking into such a file until the
next keyframe arrives. Re-encoding with a keyframe every 2 seconds fixes that.

The fastest available H.264 encoder is used: NVIDIA (NVENC), Intel (Quick Sync) or AMD (AMF)
if present, otherwise the CPU encoder libx264.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
from typing import Callable

KEYFRAME_TARGET = 2.0          # seconds between keyframes after re-encoding
# Re-encode when the source is worse than this. Files with a keyframe every 3.75 s
# still showed blocky frames after seeking, so anything clearly above the 2 s target counts.
MAX_ACCEPTABLE_GAP = 2.5
_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0   # don't flash a console window

_ENCODERS: dict[str, list[str]] = {
    "h264_nvenc": ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "19", "-b:v", "0",
                   "-forced-idr", "1"],
    # idr_interval 0 / gops_per_idr 1: every keyframe is an IDR frame, so the MP4 index marks
    # it as a seek point (plain I-frames are not).
    "h264_qsv": ["-c:v", "h264_qsv", "-global_quality", "20", "-look_ahead", "0",
                 "-idr_interval", "0", "-forced_idr", "1"],
    "h264_amf": ["-c:v", "h264_amf", "-quality", "quality", "-rc", "cqp",
                 "-qp_i", "18", "-qp_p", "20", "-qp_b", "22", "-gops_per_idr", "1"],
    "libx264": ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18"],
}
_chosen: str | None = None
_chosen_lock = threading.Lock()


class Stopped(Exception):
    """The user paused or cancelled while re-encoding."""


def _run(args: list[str], timeout: float = 120) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                          creationflags=_NO_WINDOW, stdin=subprocess.DEVNULL)


def keyframe_gap(path: str, ffprobe: str, window: int = 180) -> float:
    """Largest distance in seconds between keyframes in the first `window` seconds.
    Reads the MP4 index only (no decoding), so it takes well under a second."""
    out = _run([ffprobe, "-v", "error", "-select_streams", "v:0",
                "-show_entries", "packet=pts_time,flags", "-of", "csv=p=0",
                "-read_intervals", f"%+{window}", path]).stdout
    keys, last = [], None
    for line in out.splitlines():
        parts = line.strip().split(",")
        if len(parts) < 2 or parts[0] in ("", "N/A"):
            continue
        t = float(parts[0])
        last = t if last is None else max(last, t)
        if parts[1].startswith("K"):
            keys.append(t)
    if not keys or last is None:
        return 0.0
    keys.sort()
    gaps = [b - a for a, b in zip(keys, keys[1:])]
    gaps.append(last - keys[-1])                 # a long stretch with no keyframe at the end
    return max(gaps)


def playable_seconds(path: str, ffprobe: str) -> float:
    """How many seconds of the file can really be played: the last timestamp among the
    packets ffprobe can read (first video stream, else first audio stream).

    The header's duration is not enough: a damaged download can say 34:55 in its
    header while its readable data stops after a few minutes. Reads the whole file
    (packets only, no decoding): a few seconds for a 1-2 GB video. 0.0 = unknown."""
    for select in ("v:0", "a:0"):
        out = _run([ffprobe, "-v", "quiet", "-select_streams", select,
                    "-show_entries", "packet=pts_time", "-of", "csv=p=0", path],
                   timeout=600).stdout
        last = 0.0
        for line in out.split():
            try:
                last = max(last, float(line.strip().strip(",")))
            except ValueError:
                continue
        if last:
            return last
    return 0.0


def is_truncated(path: str, ffprobe: str, expected: float | None) -> bool:
    """True when the file plays clearly shorter than the site's `expected` duration."""
    if not expected or expected < 10 or not os.path.isfile(ffprobe):
        return False
    try:
        got = playable_seconds(path, ffprobe)
    except (OSError, subprocess.SubprocessError):
        return False
    return bool(got) and got < expected - max(5.0, expected * 0.02)


def _video_info(path: str, ffprobe: str) -> tuple[float, float]:
    """(duration seconds, frames per second)."""
    out = _run([ffprobe, "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=avg_frame_rate:format=duration",
                "-of", "default=nw=1", path]).stdout
    duration, fps = 0.0, 30.0
    for line in out.splitlines():
        key, _, value = line.partition("=")
        try:
            if key == "duration":
                duration = float(value)
            elif key == "avg_frame_rate" and "/" in value:
                num, den = value.split("/")
                if float(den):
                    fps = float(num) / float(den)
        except ValueError:
            pass
    return duration, fps if 1 <= fps <= 240 else 30.0


def _encoder_works(ffmpeg: str, name: str) -> bool:
    try:
        result = _run([ffmpeg, "-hide_banner", "-v", "error", "-f", "lavfi",
                       "-i", "color=c=black:s=640x360:r=30:d=0.3", *_ENCODERS[name],
                       "-f", "null", "-"], timeout=20)
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def pick_encoder(ffmpeg: str) -> str:
    """First hardware encoder that actually works on this PC, else libx264. Cached."""
    global _chosen
    with _chosen_lock:
        if _chosen is None:
            _chosen = next((n for n in ("h264_nvenc", "h264_qsv", "h264_amf")
                            if _encoder_works(ffmpeg, n)), "libx264")
        return _chosen


def _durations(path: str, ffprobe: str) -> tuple[float, float, float]:
    """(container, video stream, audio stream) durations in seconds; 0 when unknown."""
    out = _run([ffprobe, "-v", "error", "-show_entries",
                "format=duration:stream=codec_type,duration", "-of", "csv=p=0", path]).stdout
    fmt = video = audio = 0.0
    for line in out.splitlines():
        parts = line.strip().split(",")
        try:
            if len(parts) == 1 and parts[0]:
                fmt = float(parts[0])
            elif len(parts) >= 2 and parts[1] not in ("", "N/A"):
                if parts[0] == "video" and not video:
                    video = float(parts[1])
                elif parts[0] == "audio" and not audio:
                    audio = float(parts[1])
        except ValueError:
            continue
    return fmt, video, audio


def _same_length(src: str, out: str, ffprobe: str) -> bool:
    """True if the re-encoded file is as long as the original (video AND audio).

    Guards against encoders that stop early: a re-encode must never replace a full
    download with a shorter file."""
    try:
        a, b = _durations(src, ffprobe), _durations(out, ffprobe)
    except (OSError, subprocess.SubprocessError):
        return False
    reference = a[0] or a[1]
    if not reference:
        return False
    tolerance = max(2.0, reference * 0.01)
    for want, got in ((a[0], b[0]), (a[1], b[1]), (a[2], b[2])):
        if want and abs(want - got) > tolerance:
            return False
    return True


def reencode(src: str, tmp: str, ffmpeg: str, ffprobe: str,
             on_progress: Callable[[float], None], should_stop: Callable[[], bool]) -> bool:
    """Re-encode `src` in place (via `tmp`) with a keyframe every KEYFRAME_TARGET seconds.
    Audio is copied unchanged. Raises Stopped if should_stop() becomes true.

    Returns True when `src` was replaced. The original is kept (False) whenever the
    result can't be verified to be complete and seekable."""
    global _chosen
    duration, fps = _video_info(src, ffprobe)
    gop = max(1, round(fps * KEYFRAME_TARGET))
    encoder = pick_encoder(ffmpeg)

    def good() -> bool:
        return (_same_length(src, tmp, ffprobe)
                and keyframe_gap(tmp, ffprobe) <= MAX_ACCEPTABLE_GAP)

    try:
        _encode(src, tmp, ffmpeg, encoder, gop, duration, on_progress, should_stop)
        ok = good()
    except RuntimeError:
        ok = False
    if not ok and encoder != "libx264":
        # The GPU encoder failed, stopped early, or ignored the keyframe settings (some
        # drivers do). Redo it on the CPU and stop using that GPU encoder this session.
        with _chosen_lock:
            _chosen = "libx264"
        try:
            _encode(src, tmp, ffmpeg, "libx264", gop, duration, on_progress, should_stop)
            ok = good()
        except RuntimeError:
            ok = False
    if not ok:
        _remove(tmp)            # keep the original download exactly as it is
        return False
    os.replace(tmp, src)
    return True


def _encode(src: str, tmp: str, ffmpeg: str, encoder: str, gop: int, duration: float,
            on_progress: Callable[[float], None], should_stop: Callable[[], bool]) -> None:
    args = [ffmpeg, "-hide_banner", "-nostdin", "-v", "error", "-y", "-i", src,
            "-map", "0:v:0", "-map", "0:a?", "-c:a", "copy",
            *_ENCODERS[encoder], "-g", str(gop),
            "-force_key_frames", f"expr:gte(t,n_forced*{KEYFRAME_TARGET})",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart",
            "-progress", "pipe:1", "-nostats", tmp]
    proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            stdin=subprocess.DEVNULL, creationflags=_NO_WINDOW)
    stopped = False
    try:
        for line in proc.stdout:              # ffmpeg prints key=value progress lines
            if should_stop():
                stopped = True
                proc.kill()
                break
            key, _, value = line.strip().partition("=")
            if key in ("out_time_us", "out_time_ms") and duration and value.isdigit():
                on_progress(min(99.0, int(value) / 1e6 / duration * 100))
        proc.wait()
        error = proc.stderr.read() if proc.stderr else ""
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    if stopped or should_stop():
        _remove(tmp)
        raise Stopped()
    if proc.returncode != 0:
        _remove(tmp)
        raise RuntimeError(f"Re-encoding failed ({encoder}): {error.strip()[:300]}")


def _remove(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass
