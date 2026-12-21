"""Кнопки под постами: config/buttons.yaml, перечитывается при каждом посте."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from aiogram.types import FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup

log = logging.getLogger(__name__)

DEFAULT_TITLE = "Важные ссылки 👇"
_ALLOWED_SCHEMES = ("https://", "http://", "tg://")
_IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp")
CAPTION_LIMIT = 1024  # лимит Telegram для подписи к фото


class ButtonsConfigError(Exception):
    pass


@dataclass(frozen=True)
class ButtonsConfig:
    title: str
    rows: list[list[tuple[str, str]]]
    # Картинка: https-ссылка, путь к файлу (относительно папки config/) или file_id Telegram.
    image: str | None = None
    base_dir: Path | None = None

    def photo(self) -> str | FSInputFile | None:
        """Значение для send_photo или None, если картинки нет."""
        if not self.image:
            return None
        if self.image.startswith(("https://", "http://")):
            return self.image
        if self.image.lower().endswith(_IMAGE_EXTENSIONS):
            path = Path(self.image)
            if not path.is_absolute() and self.base_dir is not None:
                path = self.base_dir / path
            return FSInputFile(path)
        return self.image  # file_id уже загруженной в Telegram картинки

    def keyboard(self) -> InlineKeyboardMarkup | None:
        if not self.rows:
            return None
        return InlineKeyboardMarkup(
            inline_keyboard=[[InlineKeyboardButton(text=t, url=u) for t, u in row] for row in self.rows]
        )


def _parse_button(raw: Any, where: str) -> tuple[str, str]:
    if not isinstance(raw, dict):
        raise ButtonsConfigError(f"{where}: кнопка должна иметь поля text и url")
    text = str(raw.get("text") or "").strip()
    url = str(raw.get("url") or "").strip()
    if not text:
        raise ButtonsConfigError(f"{where}: пустой text")
    if not url.startswith(_ALLOWED_SCHEMES):
        raise ButtonsConfigError(f"{where}: url должен начинаться с https://, http:// или tg:// (сейчас {url!r})")
    return text, url


def parse_buttons(data: Any, base_dir: Path | None = None) -> ButtonsConfig:
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ButtonsConfigError("buttons.yaml должен содержать поля title и rows")
    title = str(data.get("title") or DEFAULT_TITLE).strip()
    raw_rows = data.get("rows") or []
    if not isinstance(raw_rows, list):
        raise ButtonsConfigError("rows должен быть списком рядов")

    rows: list[list[tuple[str, str]]] = []
    for r_idx, raw_row in enumerate(raw_rows, start=1):
        # Ряд может быть списком кнопок или одной кнопкой (словарём).
        items = raw_row if isinstance(raw_row, list) else [raw_row]
        row = [_parse_button(b, f"Ряд {r_idx}, кнопка {b_idx}") for b_idx, b in enumerate(items, start=1)]
        if row:
            rows.append(row)
    image = str(data.get("image") or "").strip() or None
    if image and image.lower().endswith(_IMAGE_EXTENSIONS) and not image.startswith(("https://", "http://")):
        path = Path(image) if Path(image).is_absolute() or base_dir is None else base_dir / image
        if not path.is_file():
            raise ButtonsConfigError(f"Картинка не найдена: {path}")
    if image and len(title) > CAPTION_LIMIT:
        raise ButtonsConfigError(f"С картинкой title должен быть не длиннее {CAPTION_LIMIT} символов")
    return ButtonsConfig(title=title, rows=rows, image=image, base_dir=base_dir)


def load_buttons(path: Path) -> ButtonsConfig:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ButtonsConfigError(f"Файл не найден: {path}") from exc
    except yaml.YAMLError as exc:
        raise ButtonsConfigError(f"Ошибка синтаксиса YAML: {exc}") from exc
    return parse_buttons(data, base_dir=path.parent)


class ButtonsProvider:
    """Читает файл заново на каждый пост; при ошибке использует последнюю рабочую версию."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._last_good: ButtonsConfig | None = None

    def get(self) -> tuple[ButtonsConfig | None, str | None]:
        """(конфиг, текст ошибки). Конфиг может быть прошлой версией, если файл сейчас сломан."""
        try:
            cfg = load_buttons(self.path)
        except ButtonsConfigError as exc:
            log.warning("buttons.yaml: %s", exc)
            return self._last_good, str(exc)
        self._last_good = cfg
        return cfg, None
