"""Настройки бота из переменных окружения (.env)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv

BOT_NAME = "checkchik"


class ConfigError(Exception):
    """Ошибка в переменных окружения."""


def _parse_chat_id(name: str) -> int | None:
    raw = os.getenv(name, "").strip()
    if not raw:
        return None
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(
            f"{name}={raw!r} — это не число. Скопируйте ID целиком, вместе с минусом (например -1001234567890)."
        ) from exc
    return value or None


@dataclass(frozen=True)
class Settings:
    bot_token: str
    admin_chat_id: int | None
    discussion_chat_id: int | None
    data_dir: Path
    config_dir: Path
    timezone: ZoneInfo
    log_level: str

    @property
    def db_path(self) -> Path:
        return self.data_dir / "bot.db"

    @property
    def log_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def rules_path(self) -> Path:
        return self.config_dir / "rules.yaml"

    @property
    def buttons_path(self) -> Path:
        return self.config_dir / "buttons.yaml"

    @property
    def setup_mode(self) -> bool:
        """True, пока не заданы ID чатов: работает только /id и /start."""
        return self.discussion_chat_id is None or self.admin_chat_id is None


def load_settings() -> Settings:
    load_dotenv()

    token = os.getenv("BOT_TOKEN", "").strip()
    if not token or token.startswith("123456789:AAAA"):
        raise ConfigError("Не задан BOT_TOKEN. Получите токен у @BotFather и пропишите его в .env.")

    tz_name = os.getenv("TIMEZONE", "UTC").strip() or "UTC"
    try:
        tz = ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ConfigError(f"Неизвестный часовой пояс TIMEZONE={tz_name!r}") from exc

    return Settings(
        bot_token=token,
        admin_chat_id=_parse_chat_id("ADMIN_CHAT_ID"),
        discussion_chat_id=_parse_chat_id("DISCUSSION_CHAT_ID"),
        data_dir=Path(os.getenv("DATA_DIR", "data")),
        config_dir=Path(os.getenv("CONFIG_DIR", "config")),
        timezone=tz,
        log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
    )
