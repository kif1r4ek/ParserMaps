"""Мелкие переиспользуемые виджеты."""

from __future__ import annotations

from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget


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
