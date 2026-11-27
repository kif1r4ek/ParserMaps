"""Экран «Настройки»: тема, пути, сроки хранения."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from parser_maps.app.config import Settings
from parser_maps.ui.widgets import Card, ThemedComboBox


class SettingsScreen(QWidget):
    themeChanged = Signal(str)  # "light" | "dark"

    def __init__(self, settings: Settings, theme: str) -> None:
        super().__init__()
        self.settings = settings

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 24, 24, 24)
        root.setSpacing(16)
        title = QLabel("Настройки")
        title.setObjectName("H1")
        root.addWidget(title)

        appearance = Card("Оформление")
        row = QHBoxLayout()
        row.addWidget(QLabel("Тема:"))
        self.theme_box = ThemedComboBox()
        self.theme_box.addItem("Светлая", "light")
        self.theme_box.addItem("Тёмная", "dark")
        self.theme_box.setCurrentIndex(1 if theme == "dark" else 0)
        self.theme_box.currentIndexChanged.connect(
            lambda: self.themeChanged.emit(self.theme_box.currentData())
        )
        row.addWidget(self.theme_box)
        row.addStretch()
        appearance.layout_box().addLayout(row)
        root.addWidget(appearance)

        storage = Card("Данные")
        storage.add(QLabel(f"Папка данных: {settings.data_dir}"))
        fresh = settings.snapshot_fresh_days
        storage.add(QLabel(f"Свежесть снимка для повторного использования: {fresh} дн."))
        storage.add(QLabel(f"Срок хранения в базе: {settings.retention_days} дн."))
        self.open_dir = QPushButton("Открыть папку данных")
        self.open_dir.clicked.connect(self._open_dir)
        storage.add(self.open_dir)
        root.addWidget(storage)

        about = Card("О программе")
        about.add(QLabel("ParserMaps — сбор организаций из 2ГИС и Яндекс Карт (РФ, КЗ, РБ)."))
        about.add(QLabel("География: данные GeoNames (CC-BY 4.0)."))
        about.add(QLabel("Границы городов и районов: © участники OpenStreetMap (ODbL 1.0)."))
        credit = QLabel(
            'Значок копирования — <a href="https://www.flaticon.com/free-icon/copy_6974446">'
            "icon_small / Flaticon</a>."
        )
        credit.setOpenExternalLinks(True)
        about.add(credit)
        root.addWidget(about)
        root.addStretch()

    def _open_dir(self) -> None:
        import os
        import subprocess
        import sys

        path = str(self.settings.data_dir)
        try:
            if sys.platform == "win32":
                os.startfile(path)  # noqa: S606
            else:
                subprocess.Popen(["xdg-open", path])  # noqa: S603, S607
        except Exception:  # noqa: BLE001, S110
            pass
