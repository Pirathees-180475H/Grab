"""A Windows 11 style on/off switch (painted, with a sliding knob)."""
from __future__ import annotations

from PySide6.QtCore import Property, QEasingCurve, QPropertyAnimation, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QAbstractButton, QWidget

from ..theme import colors


class ToggleSwitch(QAbstractButton):
    """Checkable button drawn as a pill. Use `toggled(bool)` like a QCheckBox."""

    def __init__(self, checked: bool = False, parent: QWidget | None = None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(40, 20)
        self._pos = 1.0 if checked else 0.0
        self._anim = QPropertyAnimation(self, b"knob", self)
        self._anim.setDuration(140)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.toggled.connect(self._animate)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(40, 20)

    # animated knob position: 0.0 = off, 1.0 = on
    def _get_knob(self) -> float:
        return self._pos

    def _set_knob(self, value: float) -> None:
        self._pos = value
        self.update()

    knob = Property(float, _get_knob, _set_knob)

    def _animate(self, checked: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if checked else 0.0)
        self._anim.start()

    def setChecked(self, checked: bool) -> None:  # noqa: N802 - jump without animating
        super().setChecked(checked)
        if not getattr(self, "_anim", None) or self._anim.state() != QPropertyAnimation.State.Running:
            self._pos = 1.0 if checked else 0.0
            self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        c = colors()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        radius = rect.height() / 2
        on = self.isChecked()
        enabled = self.isEnabled()
        if on:
            track = QColor(c["accent"] if enabled else c["border_strong"])
            p.setPen(Qt.PenStyle.NoPen)
        else:
            track = QColor(c["input"])
            p.setPen(QColor(c["border_strong"] if enabled else c["border"]))
        p.setBrush(track)
        p.drawRoundedRect(rect, radius, radius)

        d = rect.height() - 8 + (2 if self.underMouse() and enabled else 0)
        x = rect.left() + 4 + (rect.width() - 8 - d) * self._pos
        y = rect.center().y() - d / 2
        knob = QColor("#FFFFFF") if on else QColor(c["muted"])
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(knob)
        p.drawEllipse(QRectF(x, y, d, d))
        p.end()

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(event)
