"""Мягкая подсветка интерактивных элементов при наведении."""

from __future__ import annotations

from PySide6.QtCore import Property, QEasingCurve, QEvent, QObject, QPropertyAnimation, QRect, Qt
from PySide6.QtGui import QColor, QCursor, QHoverEvent, QPainter
from PySide6.QtWidgets import (
    QComboBox,
    QPushButton,
    QSpinBox,
    QStyle,
    QStyleOptionComboBox,
    QStyleOptionSpinBox,
    QToolButton,
    QWidget,
)

from parser_maps.ui.widgets import JobButton


class _HoverGlow(QWidget):
    def __init__(self, target: QWidget, arrow: QStyle.SubControl | None = None) -> None:
        super().__init__(target)
        self.target = target
        self.arrow = arrow
        self._amount = 0.0
        self._active = False
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setGeometry(target.rect())
        self.animation = QPropertyAnimation(self, b"amount", self)
        self.animation.setDuration(180)
        self.animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        if arrow is not None or isinstance(target, JobButton):
            target.setAttribute(Qt.WidgetAttribute.WA_Hover)
        target.installEventFilter(self)
        self.show()

    def _get_amount(self) -> float:
        return self._amount

    def _set_amount(self, value: float) -> None:
        self._amount = value
        self.update()

    amount = Property(float, _get_amount, _set_amount)

    def _arrow_rect(self) -> QRect:
        control = self.target
        if isinstance(control, QComboBox):
            combo_option = QStyleOptionComboBox()
            control.initStyleOption(combo_option)
            option: QStyleOptionComboBox | QStyleOptionSpinBox = combo_option
            kind = QStyle.ComplexControl.CC_ComboBox
        elif isinstance(control, QSpinBox):
            spin_option = QStyleOptionSpinBox()
            control.initStyleOption(spin_option)
            option = spin_option
            kind = QStyle.ComplexControl.CC_SpinBox
        else:
            return QRect()
        assert self.arrow is not None
        return control.style().subControlRect(kind, option, self.arrow, control)

    def _animate(self, active: bool) -> None:
        if self._active == active:
            return
        self._active = active
        self.animation.stop()
        self.animation.setStartValue(self._amount)
        self.animation.setEndValue(1.0 if active else 0.0)
        self.animation.start()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if watched is self.target:
            if event.type() == QEvent.Type.Resize:
                self.setGeometry(self.target.rect())
                self.raise_()
            elif event.type() in (QEvent.Type.Leave, QEvent.Type.HoverLeave, QEvent.Type.Hide):
                self._animate(False)
            elif isinstance(self.target, JobButton):
                if event.type() in (QEvent.Type.Enter, QEvent.Type.HoverEnter):
                    self._animate(True)
                elif event.type() == QEvent.Type.EnabledChange:
                    self.update()
            elif event.type() == QEvent.Type.EnabledChange:
                self._animate(False)
            elif self.target.isEnabled():
                if self.arrow is None and event.type() == QEvent.Type.Enter:
                    self._animate(True)
                elif self.arrow is not None:
                    if event.type() == QEvent.Type.HoverMove and isinstance(event, QHoverEvent):
                        self._animate(self._arrow_rect().contains(event.position().toPoint()))
                    elif event.type() == QEvent.Type.Enter:
                        self._animate(self._arrow_rect().contains(self.target.mapFromGlobal(QCursor.pos())))
        return False

    def paintEvent(self, event) -> None:  # noqa: N802, ANN001
        if self._amount <= 0:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(91, 108, 240, round(24 * self._amount)))
        if self.arrow is not None:
            bounds = self._arrow_rect()
            side = min(24, bounds.width(), bounds.height() - 2)
            if side <= 0:
                return
            rect = QRect(0, 0, side, side)
            rect.moveCenter(bounds.center())
            painter.drawRoundedRect(rect, 4, 4)
        elif isinstance(self.target, JobButton):
            enabled = self.target.isEnabled()
            primary = enabled and self.target.objectName() == "Primary"
            color = QColor("#FFFFFF" if primary else "#5B6CF0")
            color.setAlpha(round((36 if enabled else 12) * self._amount))
            painter.setBrush(color)
            color.setAlpha(round((135 if enabled else 90) * self._amount))
            painter.setPen(color)
            painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 7, 7)
        else:
            radius = 14 if self.target.objectName() == "Chip" else 8
            painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), radius, radius)


def install_hover_motion(root: QWidget) -> None:
    """У каждого элемента своя анимация; подложка не перехватывает клики."""
    for widget in root.findChildren(QWidget):
        if isinstance(widget, QComboBox):
            _HoverGlow(widget, QStyle.SubControl.SC_ComboBoxArrow)
        elif isinstance(widget, QSpinBox):
            _HoverGlow(widget, QStyle.SubControl.SC_SpinBoxUp)
            _HoverGlow(widget, QStyle.SubControl.SC_SpinBoxDown)
        elif isinstance(widget, (QPushButton, QToolButton)):
            _HoverGlow(widget)
