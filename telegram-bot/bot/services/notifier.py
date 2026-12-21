"""Служебные сообщения в чат «Модерация» (ошибки, предупреждения)."""

from __future__ import annotations

import logging
import time

from aiogram import Bot

from bot.services.telegram_safe import safe_call

log = logging.getLogger(__name__)


class AdminNotifier:
    def __init__(self, bot: Bot, admin_chat_id: int | None, dedup_seconds: float = 300.0) -> None:
        self.bot = bot
        self.admin_chat_id = admin_chat_id
        self.dedup_seconds = dedup_seconds
        self._recent: dict[str, float] = {}

    async def send(self, text: str, *, dedup: bool = True) -> bool:
        """Отправить сообщение админам. Одинаковые сообщения не чаще раза в 5 минут."""
        if self.admin_chat_id is None:
            log.warning("ADMIN_CHAT_ID не задан, уведомление только в лог: %s", text)
            return False
        now = time.monotonic()
        if dedup:
            last = self._recent.get(text)
            if last is not None and now - last < self.dedup_seconds:
                return False
            self._recent[text] = now
            if len(self._recent) > 500:
                self._recent = {k: v for k, v in self._recent.items() if now - v < self.dedup_seconds}

        res = await safe_call(
            lambda: self.bot.send_message(self.admin_chat_id, text),  # type: ignore[arg-type]
            "уведомление в чат модерации",
        )
        return res.ok

    async def warn(self, text: str) -> bool:
        log.warning(text)
        return await self.send(f"⚠️ {text}")
