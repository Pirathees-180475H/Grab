"""Batch mode: parse a block of links, remove duplicates, fetch them 3 at a time.

Parsing rules
  * lines are trimmed; blank lines and lines starting with # are ignored
  * non-http(s) lines are marked invalid
  * duplicates are found by the normalised link (youtu.be/X, watch?v=X and shorts/X
    are the same video)
"""
from __future__ import annotations

from dataclasses import dataclass, field

from PySide6.QtCore import QObject, QThreadPool, Signal

from .downloader import FetchSignals, FetchTask
from .settings import QUALITIES, Settings
from .url_utils import is_valid_url, normalize_url

MAX_PARALLEL_FETCHES = 3


@dataclass
class Line:
    number: int          # 1-based line number in the text box
    text: str            # trimmed line
    norm: str = ""       # normalised link (valid lines only)
    kind: str = "link"   # "link" | "duplicate" | "invalid"


@dataclass
class ParseResult:
    lines: list[Line] = field(default_factory=list)

    @property
    def links(self) -> list[Line]:
        """Unique valid links, in text order."""
        return [ln for ln in self.lines if ln.kind == "link"]

    def count(self, kind: str) -> int:
        return sum(1 for ln in self.lines if ln.kind == kind)

    def summary(self) -> str:
        """'10 links · 1 duplicate · 0 invalid'"""
        links, dups, bad = len(self.links), self.count("duplicate"), self.count("invalid")
        return (f"{links} link{'s' if links != 1 else ''} · "
                f"{dups} duplicate{'s' if dups != 1 else ''} · {bad} invalid")


def parse_links(text: str) -> ParseResult:
    result = ParseResult()
    seen: set[str] = set()
    for number, raw in enumerate((text or "").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if not is_valid_url(line):
            result.lines.append(Line(number, line, kind="invalid"))
            continue
        norm = normalize_url(line)
        kind = "duplicate" if norm in seen else "link"
        seen.add(norm)
        result.lines.append(Line(number, line, norm, kind))
    return result


def append_links(text: str, links: list[str]) -> tuple[str, int]:
    """Append links that aren't in `text` yet. Returns (new text, how many were added)."""
    seen = {ln.norm for ln in parse_links(text).lines if ln.norm}
    added = []
    for link in links:
        link = link.strip()
        if not link:
            continue
        norm = normalize_url(link) if is_valid_url(link) else link
        if norm in seen:
            continue
        seen.add(norm)
        added.append(link)
    if not added:
        return text, 0
    base = text.rstrip("\n")
    return (base + "\n" if base else "") + "\n".join(added) + "\n", len(added)


def dedupe_text(text: str) -> str:
    """Drop repeated links (keeping the first), keep everything else as it is."""
    seen: set[str] = set()
    out = []
    for raw in (text or "").splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and is_valid_url(line):
            norm = normalize_url(line)
            if norm in seen:
                continue
            seen.add(norm)
        out.append(raw)
    return "\n".join(out) + ("\n" if out else "")


def fallback_quality(wanted: str, available: list[str]) -> str:
    """The wanted quality if the video has it, else the next lower one ('Quality for all')."""
    if wanted in available:
        return wanted
    order = QUALITIES                                # best, 1080, 720, 480
    start = order.index(wanted) + 1 if wanted in order else 0
    for key in order[start:]:
        if key in available:
            return key
    return available[-1] if available else "best"


class BatchFetcher(QObject):
    """Fetches video info for batch rows, at most 3 at the same time.

    Each request has a row id; results come back with the same id, in whatever order the
    sites answer."""

    started = Signal(int)            # row id
    ready = Signal(int, object)      # row id, info dict (see downloader.fetch_info)
    failed = Signal(int, str)        # row id, friendly message

    def __init__(self, settings: Settings, parent: QObject | None = None):
        super().__init__(parent)
        self.settings = settings
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(MAX_PARALLEL_FETCHES)
        self._signals = FetchSignals(self)
        self._signals.started.connect(self.started)
        self._signals.done.connect(self.ready)
        self._signals.failed.connect(self.failed)

    def fetch(self, row_id: int, url: str) -> None:
        self._pool.start(FetchTask(url, self.settings, row_id, self._signals))

    def clear_waiting(self) -> None:
        """Forget requests that haven't started yet."""
        self._pool.clear()

    def wait_done(self, msecs: int = 3000) -> None:
        self._pool.clear()
        self._pool.waitForDone(msecs)
