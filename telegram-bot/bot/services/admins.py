"""Проверка, является ли пользователь админом группы обсуждения (кэш 60 секунд)."""

from __future__ import annotations

import logging
import time

from aiogram import Bot
from aiogram.enums import ChatMemberStatus

from bot.services.telegram_safe import safe_call

log = logging.getLogger(__name__)

ADMIN_STATUSES = {ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.CREATOR}


class AdminService:
    def __init__(self, bot: Bot, chat_id: int | None, ttl: float = 60.0) -> None:
        self.bot = bot
        self.chat_id = chat_id
        self.ttl = ttl
        self._cache: dict[int, tuple[bool, float]] = {}

    async def is_admin(self, user_id: int, *, force: bool = False) -> bool:
        if self.chat_id is None:
            return False
        now = time.monotonic()
        if not force:
            cached = self._cache.get(user_id)
            if cached and cached[1] > now:
                return cached[0]

        res = await safe_call(
            lambda: self.bot.get_chat_member(self.chat_id, user_id),  # type: ignore[arg-type]
            f"get_chat_member({self.chat_id}, {user_id})",
        )
        if not res.ok or res.value is None:
            # При ошибке не кэшируем надолго: через 5 секунд попробуем снова.
            self._cache[user_id] = (False, now + 5)
            return False
        is_admin = res.value.status in ADMIN_STATUSES
        self._cache[user_id] = (is_admin, now + self.ttl)
        return is_admin

    def invalidate(self, user_id: int | None = None) -> None:
        if user_id is None:
            self._cache.clear()
        else:
            self._cache.pop(user_id, None)
