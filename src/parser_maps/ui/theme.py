"""Темы оформления (светлая/тёмная). Нейтральная палитра, один спокойный акцент-градиент."""

from __future__ import annotations

# Акцент: индиго → сине-зелёный, только на главной кнопке и прогрессе.
_ACCENT = "#5B6CF0"
_ACCENT2 = "#2BB9A6"

_LIGHT = {
    "bg": "#F5F6F8",
    "panel": "#FFFFFF",
    "panel2": "#EEF1F6",
    "text": "#1C2330",
    "muted": "#6B7280",
    "border": "#DDE1E8",
    "hover": "#E9EDF4",
    "selbg": "#E4E9FB",
}
_DARK = {
    "bg": "#13161C",
    "panel": "#1B1F27",
    "panel2": "#222733",
    "text": "#E6E9EF",
    "muted": "#9AA3B2",
    "border": "#2B313D",
    "hover": "#262C38",
    "selbg": "#2A3350",
}


def _qss(c: dict[str, str]) -> str:
    return f"""
* {{ font-family: "Segoe UI", "Inter", sans-serif; font-size: 13px; color: {c['text']}; }}
QMainWindow, QWidget#Root {{ background: {c['bg']}; }}
QWidget#Nav {{ background: {c['panel']}; border-right: 1px solid {c['border']}; }}
QPushButton#NavBtn {{ text-align: left; padding: 10px 16px; border: none; border-radius: 8px;
    background: transparent; color: {c['muted']}; }}
QPushButton#NavBtn:hover {{ background: {c['hover']}; }}
QPushButton#NavBtn:checked {{ background: {c['selbg']}; color: {c['text']}; font-weight: 600; }}
QFrame#Card {{ background: {c['panel']}; border: 1px solid {c['border']}; border-radius: 12px; }}
QLabel#H1 {{ font-size: 20px; font-weight: 700; }}
QLabel#H2 {{ font-size: 15px; font-weight: 600; }}
QLabel#Muted {{ color: {c['muted']}; }}
QLineEdit, QComboBox, QSpinBox {{ background: {c['panel']}; border: 1px solid {c['border']};
    border-radius: 8px; padding: 7px 10px; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{ border: 1px solid {_ACCENT}; }}
QListWidget, QTableView {{ background: {c['panel']}; border: 1px solid {c['border']}; border-radius: 10px;
    gridline-color: {c['border']}; selection-background-color: {c['selbg']}; selection-color: {c['text']}; }}
QHeaderView::section {{ background: {c['panel2']}; border: none; border-right: 1px solid {c['border']};
    border-bottom: 1px solid {c['border']}; padding: 7px 8px; font-weight: 600; }}
QPushButton {{ background: {c['panel2']}; border: 1px solid {c['border']};
    border-radius: 8px; padding: 8px 16px; }}
QPushButton:hover {{ background: {c['hover']}; }}
QPushButton:disabled {{ color: {c['muted']}; }}
QPushButton#Primary {{ border: none; color: white; font-weight: 600;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {_ACCENT}, stop:1 {_ACCENT2}); }}
QPushButton#Primary:disabled {{ background: {c['panel2']}; color: {c['muted']}; }}
QProgressBar {{ background: {c['panel2']}; border: none; border-radius: 6px;
    height: 8px; text-align: center; }}
QProgressBar::chunk {{ border-radius: 6px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {_ACCENT}, stop:1 {_ACCENT2}); }}
QCheckBox, QRadioButton {{ spacing: 7px; }}
QToolButton#Chip {{ background: {c['panel2']}; border: 1px solid {c['border']}; border-radius: 14px;
    padding: 5px 12px; }}
QToolButton#Chip:checked {{ background: {_ACCENT}; color: white; border: none; }}
"""


def qss_for(theme: str) -> str:
    return _qss(_DARK if theme == "dark" else _LIGHT)
