"""Темы оформления (светлая/тёмная). Нейтральная палитра, один спокойный акцент-градиент."""

from __future__ import annotations

from pathlib import Path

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
    "option_hover": "#F1F3FB",
    "option_selected": "#E8EDFF",
    "option_border": "#C5D0FA",
    "indicator": "#8993A3",
    "scroll_thumb": "#A7B2C5",
    "scroll_hover": "#7D8BA4",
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
    "option_hover": "#252C39",
    "option_selected": "#2B3555",
    "option_border": "#465684",
    "indicator": "#8590A2",
    "scroll_thumb": "#59667D",
    "scroll_hover": "#8590A2",
}


def _qss(c: dict[str, str], arrow: str, up: str, radio: str, check: str) -> str:
    return f"""
* {{ font-family: "Segoe UI", "Inter", sans-serif; font-size: 13px; color: {c['text']}; }}
QMainWindow, QWidget#Root {{ background: {c['bg']}; }}
QScrollArea#PageScroll {{ background: {c['bg']}; border: none; }}
QScrollArea#PageScroll > QWidget > QWidget {{ background: {c['bg']}; }}
QWidget#Nav {{ background: {c['panel']}; border-right: 1px solid {c['border']}; }}
QPushButton#NavBtn {{ text-align: left; padding: 10px 16px; border: none; border-radius: 8px;
    background: transparent; color: {c['muted']}; }}
QPushButton#NavBtn:checked {{ background: {c['selbg']}; color: {c['text']}; font-weight: 600; }}
QFrame#Card {{ background: {c['panel']}; border: 1px solid {c['border']}; border-radius: 12px; }}
QLabel#H1 {{ font-size: 20px; font-weight: 700; }}
QLabel#H2 {{ font-size: 15px; font-weight: 600; }}
QLabel#Muted {{ color: {c['muted']}; }}
QToolTip {{ background: {c['panel']}; color: {c['text']};
    border: 1px solid {c['border']}; padding: 6px 8px; }}
QLineEdit, QComboBox, QSpinBox {{ background: {c['panel']}; border: 1px solid {c['border']};
    border-radius: 8px; padding: 7px 10px; }}
QLineEdit:focus {{ border: 1px solid {_ACCENT}; }}
QComboBox:focus, QSpinBox:focus {{ border-color: {c['indicator']}; }}
QSpinBox QLineEdit, QSpinBox QLineEdit:focus {{ background: transparent; border: none; padding: 0; }}
QComboBox {{ padding-right: 36px; min-height: 20px; combobox-popup: 0; }}
QComboBox::drop-down {{ subcontrol-origin: padding; subcontrol-position: top right;
    width: 32px; border: none; background: transparent; }}
QComboBox::down-arrow {{ image: url("{arrow}"); width: 14px; height: 14px; }}
QComboBox QAbstractItemView {{ background: {c['panel']}; color: {c['text']};
    border: 1px solid {c['border']}; border-radius: 8px; outline: 0; padding: 3px;
    selection-background-color: {c['option_selected']}; selection-color: {c['text']}; }}
QComboBox QAbstractItemView::item {{
    margin: 1px 2px; padding: 4px 8px; border: 1px solid transparent; border-radius: 6px; }}
QComboBox QAbstractItemView::item:hover {{ background: {c['option_hover']}; }}
QComboBox QAbstractItemView::item:selected {{
    background: {c['option_selected']}; border-color: {c['option_border']}; color: {c['text']}; }}
QListWidget::item:hover, QTreeView::item:hover {{ background: {c['hover']}; }}
QListWidget::item:selected, QTreeView::item:selected {{ background: {c['selbg']}; color: {c['text']}; }}
QListWidget, QTreeView, QTableView, QTextBrowser {{ background: {c['panel']}; border: 1px solid {c['border']};
    border-radius: 10px;
    gridline-color: {c['border']}; selection-background-color: {c['selbg']}; selection-color: {c['text']}; }}
QTextBrowser {{ padding: 12px; }}
QTableView {{ alternate-background-color: {c['panel2']}; }}
QTableView#HybridTable::item:selected {{ background: {c['selbg']}; color: {c['text']}; }}
QSplitter#HybridSplit::handle {{ background: {c['bg']}; }}
QSplitter#HybridSplit::handle:hover {{ background: {c['border']}; }}
QListWidget::item {{ padding: 5px 8px; }}
QDialog#NichePicker {{ background: {c['bg']}; }}
QTreeView::item {{ min-height: 27px; padding: 3px 5px; }}
QTabBar#NicheSources {{ background: {c['bg']}; }}
QTabBar#NicheSources::tab {{ background: {c['panel']}; border: 1px solid {c['border']};
    border-radius: 8px; padding: 7px 14px; margin-right: 6px; }}
QTabBar#NicheSources::tab:selected {{ background: {c['selbg']}; border-color: {_ACCENT}; }}
QTabBar#NicheSources::tab:!selected:hover {{ background: {c['hover']}; }}
QScrollBar:vertical {{
    width: 12px; margin: 3px 0; background: transparent; border: none; }}
QScrollBar:horizontal {{
    height: 12px; margin: 0 3px; background: transparent; border: none; }}
QScrollBar::handle {{
    background: {c['scroll_thumb']}; border: 2px solid transparent; border-radius: 6px; }}
QScrollBar::handle:vertical {{ min-height: 32px; }}
QScrollBar::handle:horizontal {{ min-width: 32px; }}
QScrollBar::handle:hover {{ background: {c['scroll_hover']}; }}
QScrollBar::handle:pressed {{ background: {_ACCENT}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; border: none; background: transparent; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QAbstractScrollArea::corner {{ background: {c['panel']}; }}
QHeaderView::section {{ background: {c['panel2']}; border: none; border-right: 1px solid {c['border']};
    border-bottom: 1px solid {c['border']}; padding: 7px 8px; font-weight: 600; }}
QPushButton {{ background: {c['panel2']}; border: 1px solid {c['border']};
    border-radius: 8px; padding: 8px 16px; }}
QPushButton#SourceMode:checked {{ background: {c['selbg']}; border: 1px solid {_ACCENT};
    color: {c['text']}; font-weight: 600; }}
QPushButton:disabled {{ color: {c['muted']}; }}
QPushButton#Primary {{ border: none; color: white; font-weight: 600;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {_ACCENT}, stop:1 {_ACCENT2}); }}
QPushButton#Primary:disabled {{ background: {c['panel2']}; color: {c['muted']}; }}
QProgressBar {{ background: {c['panel2']}; border: none; border-radius: 6px;
    height: 8px; text-align: center; }}
QProgressBar::chunk {{ border-radius: 6px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {_ACCENT}, stop:1 {_ACCENT2}); }}
QCheckBox, QRadioButton {{ spacing: 7px; }}
QRadioButton::indicator, QCheckBox::indicator, QListWidget#DistrictList::indicator,
QTableView#ResultsTable::indicator {{
    width: 16px; height: 16px; background: {c['panel']}; border: 1px solid {c['indicator']}; }}
QRadioButton::indicator {{ border-radius: 8px; }}
QCheckBox::indicator, QListWidget#DistrictList::indicator,
QTableView#ResultsTable::indicator {{ border-radius: 4px; }}
QRadioButton::indicator:checked {{ image: url("{radio}"); border: none; width: 18px; height: 18px; }}
QCheckBox::indicator:checked, QListWidget#DistrictList::indicator:checked,
QTableView#ResultsTable::indicator:checked {{
    image: url("{check}"); border: none; width: 18px; height: 18px; }}
QRadioButton::indicator:disabled, QCheckBox::indicator:disabled {{ border-color: {c['border']}; }}
QSpinBox {{ padding-right: 34px; min-height: 20px; }}
QSpinBox::up-button, QSpinBox::down-button {{ subcontrol-origin: border; right: 2px; width: 28px;
    border: none; background: transparent; }}
QSpinBox::up-button {{ subcontrol-position: top right; }}
QSpinBox::down-button {{ subcontrol-position: bottom right; }}
QSpinBox::up-arrow {{ image: url("{up}"); width: 12px; height: 12px; }}
QSpinBox::down-arrow {{ image: url("{arrow}"); width: 12px; height: 12px; }}
QToolButton#Chip {{ background: {c['panel2']}; border: 1px solid {c['border']}; border-radius: 14px;
    padding: 5px 12px; }}
QToolButton#Chip:checked {{ background: {_ACCENT}; color: white; border: none; }}
"""


def qss_for(theme: str) -> str:
    dark = theme == "dark"
    assets = Path(__file__).parent / "assets"
    name = 'dark' if dark else 'light'
    arrow = (assets / f"chevron-{name}.svg").as_posix()
    up = (assets / f"chevron-up-{name}.svg").as_posix()
    return _qss(_DARK if dark else _LIGHT, arrow, up, (assets / "radio-checked.svg").as_posix(),
                (assets / "check-checked.svg").as_posix())
