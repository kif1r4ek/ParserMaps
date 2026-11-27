"""Мелкие переиспользуемые виджеты."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QLabel,
    QListView,
    QPushButton,
    QSpinBox,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)


class JobButton(QPushButton):
    """Кнопка запуска, паузы или остановки сбора."""


class Card(QFrame):
    """Панель-карточка с вертикальной раскладкой."""

    def __init__(self, title: str | None = None) -> None:
        super().__init__()
        self.setObjectName("Card")
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(16, 16, 16, 16)
        self._lay.setSpacing(10)
        if title:
            lbl = QLabel(title)
            lbl.setObjectName("H2")
            self._lay.addWidget(lbl)

    def add(self, w: QWidget) -> None:
        self._lay.addWidget(w)

    def layout_box(self) -> QVBoxLayout:
        return self._lay


class StepSpinBox(QSpinBox):
    """Изменяет число по шагам без автоматического выделения текста."""

    def stepBy(self, steps: int) -> None:  # noqa: N802
        super().stepBy(steps)
        self.lineEdit().deselect()


class ThemedComboBox(QComboBox):
    """Рисует варианты выбора как строки списка с палитрой приложения."""

    def __init__(self) -> None:
        super().__init__()
        view = QListView()
        view.setMouseTracking(True)
        self.setView(view)
        self.setItemDelegate(QStyledItemDelegate(self))
