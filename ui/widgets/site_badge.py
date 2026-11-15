"""The coloured "YouTube detected" / "Supported site" label."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QWidget

from core.url_utils import SITE_BADGES, detect_site, is_valid_url

from .common import set_prop


class SiteBadge(QLabel):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("Badge")
        self.setFixedHeight(24)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hide()

    def set_url(self, url: str, short: bool = False) -> None:
        """Show the badge for a link (hidden when it isn't a link)."""
        url = (url or "").strip()
        if not is_valid_url(url):
            self.hide()
            return
        key = detect_site(url)
        text = SITE_BADGES[key]
        if short:
            text = {"youtube": "YouTube", "ph": "PH"}.get(key, "Supported site")
        self.setText(text)
        set_prop(self, "site", key)
        self.show()
