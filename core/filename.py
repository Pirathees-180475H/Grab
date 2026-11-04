"""File-name templates such as  {channel} - {title} [{quality}].

Two ways to turn a template into a name:

* to_outtmpl() + render_stem(): builds a real yt-dlp output template
  (%(uploader)s, %(title)s, ...) and lets yt-dlp fill it in from the video info. Used for
  the actual download.
* render_preview(): fills the tokens in plain Python. Used for the live previews in
  Settings and under "Save to", where there may not be a yt-dlp info dict.

Both end with clean_name(): characters Windows doesn't allow are removed and the name is
trimmed to 150 characters. Grab adds " (1)", " (2)" later if the file already exists.
"""
from __future__ import annotations

import re
from datetime import datetime

DEFAULT_TEMPLATE = "{channel} - {title} [{quality}]"
MAX_NAME = 150

# token -> yt-dlp field. "a,b|x" means: use a, else b, else x (yt-dlp template syntax).
_YTDLP_FIELDS = {
    "channel": "%(uploader,channel,creator,uploader_id|)s",
    "title": "%(title,id|video)s",
    "site": "%(extractor_key|)s",
    "date": "%(upload_date>%Y-%m-%d|)s",
    "id": "%(id|)s",
}

# Shown as clickable chips in Settings.
TOKENS = [
    ("{channel}", "Uploader / channel"),
    ("{title}", "Video title"),
    ("{quality}", "1080p, 720p, ... or audio"),
    ("{site}", "Site name"),
    ("{date}", "Upload date (YYYY-MM-DD)"),
    ("{id}", "Video id"),
]

_TOKEN = re.compile(r"\{(\w+)\}")
_BAD_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL",
             *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


# --------------------------------------------------------------------------- helpers

def quality_text(fmt: str, quality: str, info: dict | None = None) -> str:
    """What {quality} becomes: '1080p', '720p', ... or 'audio' for MP3.

    When the video info is known its real height is used, so a "1080p" request for a
    video that only goes up to 720p is named [720p].
    """
    if fmt == "audio":
        return "audio"
    height = (info or {}).get("height")
    if height:
        return f"{int(height)}p"
    return "best" if quality in ("", "best") else f"{quality}p"


def clean_name(name: str, max_len: int = MAX_NAME) -> str:
    """Remove characters Windows doesn't allow, tidy separators and trim the length."""
    name = _BAD_CHARS.sub("", name or "")
    name = re.sub(r"\[\s*\]|\(\s*\)", "", name)          # "[]" left by an empty token
    name = re.sub(r"\s+", " ", name).strip()
    name = re.sub(r"^(?:[-–·_]\s*)+", "", name)            # " - Title" when channel is empty
    name = re.sub(r"(?:\s*[-–·_])+$", "", name)
    name = re.sub(r"\s-\s(?:-\s)+", " - ", name)
    name = name.strip().rstrip(". ")
    if name.split(".")[0].upper() in _RESERVED:
        name = "_" + name
    if len(name) > max_len:
        name = name[:max_len].rstrip(". -")
    return name


def _escape(text: str) -> str:
    """Literal text in a yt-dlp template: '%' must be written as '%%'."""
    return text.replace("%", "%%")


# --------------------------------------------------------------------------- yt-dlp path

def to_outtmpl(template: str, quality: str) -> str:
    """'{channel} - {title} [{quality}]' -> '%(uploader,...|)s - %(title,id|video)s [1080p]'"""
    template = template or DEFAULT_TEMPLATE
    out, pos = [], 0
    for match in _TOKEN.finditer(template):
        out.append(_escape(template[pos:match.start()]))
        token = match.group(1).lower()
        if token == "quality":
            out.append(_escape(quality))
        elif token in _YTDLP_FIELDS:
            out.append(_YTDLP_FIELDS[token])
        else:
            out.append(_escape(match.group(0)))          # unknown token: keep as text
        pos = match.end()
    out.append(_escape(template[pos:]))
    return "".join(out)


def render_stem(ydl, info: dict, template: str, quality: str) -> str:
    """File name (without extension) for a download, filled in by yt-dlp."""
    try:
        name = ydl.evaluate_outtmpl(to_outtmpl(template, quality), info)
    except Exception:  # noqa: BLE001 - a broken template falls back to the title
        name = ""
    name = clean_name(name)
    return name or clean_name(info.get("title") or info.get("id") or "") or "video"


# --------------------------------------------------------------------------- previews

SAMPLE = {"channel": "Grab Channel", "title": "How to build a video downloader",
          "site": "Youtube", "date": "2026-12-12", "id": "dQw4w9WgXcQ"}


def values_from_info(info: dict) -> dict:
    """Token values from Grab's simplified fetch result (see downloader.fetch_info)."""
    date = info.get("upload_date") or ""
    if len(date) == 8 and date.isdigit():
        date = f"{date[:4]}-{date[4:6]}-{date[6:]}"
    return {"channel": info.get("uploader") or info.get("channel") or "",
            "title": info.get("title") or info.get("video_id") or "video",
            "site": info.get("extractor") or info.get("site") or "",
            "date": date, "id": info.get("video_id") or ""}


def render_preview(template: str, values: dict, quality: str) -> str:
    """Fill a template in plain Python (no yt-dlp needed)."""
    def sub(match: re.Match) -> str:
        token = match.group(1).lower()
        if token == "quality":
            return quality
        return str(values.get(token, match.group(0)))
    name = clean_name(_TOKEN.sub(sub, template or DEFAULT_TEMPLATE))
    return name or "video"


def template_problem(template: str) -> str:
    """A short warning for the Settings page, or '' if the template is fine."""
    if not template.strip():
        return "Empty template: the video title will be used."
    unknown = [m.group(0) for m in _TOKEN.finditer(template)
               if m.group(1).lower() not in (*_YTDLP_FIELDS, "quality")]
    if unknown:
        return f"Unknown token {unknown[0]} will be kept as plain text."
    if _BAD_CHARS.search(template):
        return 'Characters \\ / : * ? " < > | are removed from file names.'
    return ""


def today_stamp() -> str:
    return datetime.now().strftime("%Y-%m-%d")
