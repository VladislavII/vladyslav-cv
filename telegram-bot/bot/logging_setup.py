"""Логи: консоль (для Docker/Railway) + файлы с ротацией."""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

INCIDENTS_LOGGER = "checkchik.incidents"

_FORMAT = "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s"


def setup_logging(log_dir: Path, level: str = "INFO") -> None:
    log_dir.mkdir(parents=True, exist_ok=True)
    formatter = logging.Formatter(_FORMAT)

    root = logging.getLogger()
    root.setLevel(level)
    root.handlers.clear()

    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(formatter)
    root.addHandler(console)

    main_file = RotatingFileHandler(log_dir / "bot.log", maxBytes=5_000_000, backupCount=5, encoding="utf-8")
    main_file.setFormatter(formatter)
    root.addHandler(main_file)

    # Отдельный файл только со срабатываниями и решениями админов.
    # Эти записи также попадают в bot.log и в консоль через root.
    incidents_file = RotatingFileHandler(
        log_dir / "incidents.log", maxBytes=5_000_000, backupCount=10, encoding="utf-8"
    )
    incidents_file.setFormatter(formatter)
    logging.getLogger(INCIDENTS_LOGGER).addHandler(incidents_file)

    # aiogram слишком подробно пишет каждый апдейт на INFO.
    logging.getLogger("aiogram.event").setLevel(logging.WARNING)
