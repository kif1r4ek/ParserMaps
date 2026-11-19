"""Логирование приложения: файл в %LOCALAPPDATA%\\ParserMaps\\logs с ротацией + перехват исключений.

В собранном .exe (windowed) консоли нет — без файлового лога ошибки движка и UI терялись бы.
"""

from __future__ import annotations

import sys
import threading
from types import TracebackType

from loguru import logger

from parser_maps.app.config import Settings

_configured = False


def setup_logging(settings: Settings, *, level: str = "INFO") -> None:
    global _configured
    if _configured:
        return
    settings.ensure_dirs()
    logger.add(
        settings.logs_dir / "parser_maps_{time:YYYY-MM-DD}.log",
        level=level,
        rotation="10 MB",
        retention="14 days",
        encoding="utf-8",
        enqueue=True,  # потокобезопасно: пишут и UI-поток, и поток движка
        backtrace=False,
        diagnose=False,  # не выводить значения переменных (там могут быть контакты организаций)
    )

    def _excepthook(
        exc_type: type[BaseException], exc: BaseException, tb: TracebackType | None
    ) -> None:
        logger.opt(exception=(exc_type, exc, tb)).critical("Необработанное исключение")

    def _thread_hook(args: threading.ExceptHookArgs) -> None:
        if args.exc_type is SystemExit or args.exc_value is None:
            return
        logger.opt(exception=(args.exc_type, args.exc_value, args.exc_traceback)).critical(
            "Необработанное исключение в потоке {}", getattr(args.thread, "name", "?")
        )

    sys.excepthook = _excepthook
    threading.excepthook = _thread_hook
    _configured = True
    logger.info("Логирование запущено: {}", settings.logs_dir)
