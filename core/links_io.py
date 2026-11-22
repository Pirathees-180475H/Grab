"""Import and export link lists as .txt files (UTF-8, one link per line, # = comment)."""
from __future__ import annotations

import os
from datetime import date, datetime

from .url_utils import FIND_URLS, is_valid_url

MAX_FILE_BYTES = 4 * 1024 * 1024     # a link list is never this big; protects against huge drops


def read_text_file(path: str) -> str:
    """Read a .txt file as UTF-8 (a BOM is fine; broken bytes are replaced)."""
    if os.path.getsize(path) > MAX_FILE_BYTES:
        raise ValueError("This file is too large to be a list of links.")
    with open(path, encoding="utf-8-sig", errors="replace") as fh:
        return fh.read()


def link_lines(text: str) -> list[str]:
    """Non-empty, non-comment lines, trimmed. Invalid lines are kept so the batch box
    can show them as invalid."""
    lines = []
    for raw in (text or "").splitlines():
        line = raw.strip()
        if line and not line.startswith("#"):
            lines.append(line)
    return lines


def extract_links(text: str) -> list[str]:
    """Every http(s) link in free text (a line may hold more than one, e.g. in a chat log)."""
    links = []
    for line in link_lines(text):
        if is_valid_url(line):
            links.append(line)
        else:
            links.extend(m.group(0).rstrip(").,;]") for m in FIND_URLS.finditer(line))
    return links


def default_export_name() -> str:
    return f"grab-batch-{date.today():%Y-%m-%d}.txt"


def export_links(path: str, links: list[str]) -> None:
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    with open(path, "w", encoding="utf-8", newline="\r\n") as fh:
        fh.write(f"# Exported by Grab {stamp}\n")
        for link in links:
            fh.write(link.strip() + "\n")
