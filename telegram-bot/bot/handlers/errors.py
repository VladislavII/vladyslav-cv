"""Глобальный обработчик непредвиденных ошибок: лог + сообщение в чат модерации."""

from __future__ import annotations

import logging
from html import escape

from aiogram import Router
from aiogram.types import ErrorEvent

from bot.services.notifier import AdminNotifier

log = logging.getLogger(__name__)

router = Router(name="errors")


@router.errors()
async def on_error(event: ErrorEvent, notifier: AdminNotifier) -> bool:
    log.exception("Необработанная ошибка в апдейте %s", event.update.update_id, exc_info=event.exception)
    await notifier.send(
        f"⚠️ Внутренняя ошибка бота: <code>{escape(type(event.exception).__name__)}: "
        f"{escape(str(event.exception))[:300]}</code>\nПодробности в логе."
    )
    return True
