"""Download page: a header with the "Batch mode" switch, then the single or batch panel."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QScrollArea, QStackedWidget, QVBoxLayout, QWidget

from core.queue_manager import QueueManager
from core.settings import Settings, save_settings

from .batch_panel import BatchPanel
from .enqueue import Enqueuer
from .single_panel import SinglePanel
from .widgets.common import label
from .widgets.toggle_switch import ToggleSwitch


class DownloadPage(QWidget):
    batch_mode_changed = Signal(bool)

    def __init__(self, settings: Settings, queue: QueueManager, enqueuer: Enqueuer,
                 parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("Page")
        self.settings = settings

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        content.setObjectName("PageContent")
        scroll.setWidget(content)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

        layout = QVBoxLayout(content)
        layout.setContentsMargins(36, 28, 36, 28)
        layout.setSpacing(14)

        head = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(4)
        self.heading = label("", "H1")
        self.subheading = label("", "Sub")
        titles.addWidget(self.heading)
        titles.addWidget(self.subheading)
        head.addLayout(titles, 1)
        switch_box = QHBoxLayout()
        switch_box.setSpacing(10)
        switch_box.addWidget(label("Batch mode"))
        self.batch_switch = ToggleSwitch(settings.batch_mode)
        self.batch_switch.setToolTip("Paste many links at once")
        switch_box.addWidget(self.batch_switch)
        head.addLayout(switch_box)
        head.setAlignment(switch_box, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(head)
        layout.addSpacing(6)

        self.single = SinglePanel(settings, queue, enqueuer)
        self.batch = BatchPanel(settings, queue, enqueuer)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.single)
        self.stack.addWidget(self.batch)
        layout.addWidget(self.stack, 1)

        self.batch_switch.toggled.connect(self.set_batch_mode)
        self._apply(settings.batch_mode)

    # ------------------------------------------------------------------ mode
    def is_batch(self) -> bool:
        return self.batch_switch.isChecked()

    def set_batch_mode(self, on: bool) -> None:
        if self.batch_switch.isChecked() != on:
            self.batch_switch.setChecked(on)          # re-enters through toggled
            return
        self._apply(on)
        if self.settings.batch_mode != on:
            self.settings.batch_mode = on
            save_settings(self.settings)
        self.batch_mode_changed.emit(on)

    def _apply(self, on: bool) -> None:
        self.stack.setCurrentWidget(self.batch if on else self.single)
        if on:
            self.heading.setText("Batch download")
            self.subheading.setText("Paste many links, fetch them all, then download in one go.")
        else:
            self.heading.setText("Download a video")
            self.subheading.setText("Paste a link from YouTube or any other site yt-dlp supports.")

    # ------------------------------------------------------------------ used by the main window
    def paste_and_fetch(self) -> None:
        if self.is_batch():
            self.batch.paste_from_clipboard()
        else:
            self.single.paste_and_fetch()

    def handle_enter(self) -> None:
        if not self.is_batch():
            self.single.handle_enter()

    def open_links(self, links: list[str]) -> None:
        """Dropped links: one -> single mode and fetch; more -> batch mode and Fetch all."""
        if len(links) == 1 and not self.is_batch():
            self.single.set_url_and_fetch(links[0])
            return
        self.set_batch_mode(True)
        self.batch.append_links(links)
        self.batch.fetch_all()

    def refresh_name_hints(self) -> None:
        self.single.refresh_name_hint()
        self.batch.refresh_name_hint()
