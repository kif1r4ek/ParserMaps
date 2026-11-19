"""Точка входа GUI-приложения."""

from __future__ import annotations

import sys

from parser_maps.app.config import get_settings


def main() -> int:
    from PySide6.QtWidgets import QApplication

    from parser_maps.ui.main_window import MainWindow
    from parser_maps.ui.theme import qss_for

    settings = get_settings()
    settings.ensure_dirs()

    app = QApplication(sys.argv)
    app.setApplicationName("ParserMaps")
    window = MainWindow(settings)
    app.setStyleSheet(qss_for(window.theme))
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
