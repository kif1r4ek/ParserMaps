"""Точка входа GUI-приложения."""

from __future__ import annotations

import sys

from parser_maps.app.config import get_settings
from parser_maps.app.logging_setup import setup_logging
from parser_maps.app.resources import setup_playwright_env


def main() -> int:
    setup_playwright_env()  # в сборке указать Playwright на встроенный Chromium

    from PySide6.QtWidgets import QApplication

    from parser_maps.ui.main_window import MainWindow
    from parser_maps.ui.theme import qss_for

    settings = get_settings()
    settings.ensure_dirs()
    setup_logging(settings)

    app = QApplication(sys.argv)
    app.setApplicationName("ParserMaps")
    window = MainWindow(settings)
    app.setStyleSheet(qss_for(window.theme))
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
