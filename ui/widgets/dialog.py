"""Base class for Grab's own dialogs: frameless, rounded, dark like the main window."""
from __future__ import annotations

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import (QDialog, QFrame, QGraphicsDropShadowEffect, QHBoxLayout,
                               QPushButton, QVBoxLayout, QWidget)
from PySide6.QtGui import QColor

from .common import icon_button, label


class GrabDialog(QDialog):
    """A modal dialog with a title row and a close button. Put content in `self.body`."""

    def __init__(self, title: str, parent: QWidget | None = None, width: int = 460):
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle(title)
        self.setModal(True)
        self._drag: QPoint | None = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 16, 16, 16)        # room for the shadow
        self.card = QFrame()
        self.card.setObjectName("DialogCard")
        self.card.setFixedWidth(width)
        shadow = QGraphicsDropShadowEffect(self.card)
        shadow.setBlurRadius(28)
        shadow.setOffset(0, 6)
        shadow.setColor(QColor(0, 0, 0, 120))
        self.card.setGraphicsEffect(shadow)
        outer.addWidget(self.card)

        box = QVBoxLayout(self.card)
        box.setContentsMargins(20, 14, 14, 18)
        box.setSpacing(12)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.title_label = label(title, "DialogTitle")
        head.addWidget(self.title_label, 1)
        close = icon_button("close", "Close", size=14)
        close.clicked.connect(self.reject)
        head.addWidget(close, 0, Qt.AlignmentFlag.AlignTop)
        box.addLayout(head)

        self.body = QVBoxLayout()
        self.body.setContentsMargins(0, 0, 6, 0)
        self.body.setSpacing(12)
        box.addLayout(self.body)

    def button_row(self) -> QHBoxLayout:
        """A right-aligned row for the dialog's buttons, added at the bottom of the body."""
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addStretch(1)
        self.body.addSpacing(4)
        self.body.addLayout(row)
        return row

    # Drag the dialog by any empty area.
    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.windowHandle():
            self.windowHandle().startSystemMove()
            event.accept()
        else:
            super().mousePressEvent(event)


class ConfirmDialog(GrabDialog):
    """'Are you sure?' with Cancel (the default) and a confirm button.
    `danger=True` paints the confirm button red (for deleting files)."""

    def __init__(self, title: str, text: str, ok_text: str, parent: QWidget | None = None,
                 danger: bool = False, width: int = 440):
        super().__init__(title, parent, width=width)
        self.text_label = label(text, wrap=True)
        self.text_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.body.addWidget(self.text_label)
        buttons = self.button_row()
        cancel = QPushButton("Cancel")
        self.ok = QPushButton(ok_text)
        self.ok.setObjectName("Danger" if danger else "Primary")
        cancel.setDefault(True)
        cancel.setAutoDefault(True)
        self.ok.setAutoDefault(False)
        for btn in (cancel, self.ok):
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setMinimumHeight(34)
            buttons.addWidget(btn)
        cancel.clicked.connect(self.reject)
        self.ok.clicked.connect(self.accept)
        cancel.setFocus()
