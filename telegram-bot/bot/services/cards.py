"""Карточки нарушений в чате «Модерация»: клавиатура, отправка, обновление."""

from __future__ import annotations

import logging
from enum import Enum

from aiogram import Bot
from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from bot.config import Settings
from bot.db import STATUS_PENDING, Incident
from bot.services.telegram_safe import ErrorKind, safe_call
from bot.texts import render_card

log = logging.getLogger(__name__)


class Action(str, Enum):
    BAN = "ban"
    DELETE = "del"
    IGNORE = "ign"


class ModAction(CallbackData, prefix="mod"):
    action: Action
    incident_id: int


def card_keyboard(incident: Incident) -> InlineKeyboardMarkup | None:
    if incident.status != STATUS_PENDING:
        return None
    row = [InlineKeyboardButton(text="🔨 Забанить", callback_data=ModAction(action=Action.BAN, incident_id=incident.id).pack())]
    if not incident.auto_deleted:
        row.append(
            InlineKeyboardButton(
                text="🗑 Удалить сообщение",
                callback_data=ModAction(action=Action.DELETE, incident_id=incident.id).pack(),
            )
        )
    row.append(
        InlineKeyboardButton(text="✅ Игнорировать", callback_data=ModAction(action=Action.IGNORE, incident_id=incident.id).pack())
    )
    # Три кнопки не помещаются в ряд на телефоне: бан + удалить сверху, игнор снизу.
    return InlineKeyboardMarkup(inline_keyboard=[row[:-1], row[-1:]])


async def send_card(bot: Bot, settings: Settings, incident: Incident) -> int | None:
    if settings.admin_chat_id is None:
        return None
    res = await safe_call(
        lambda: bot.send_message(
            settings.admin_chat_id,  # type: ignore[arg-type]
            render_card(incident, settings.timezone),
            reply_markup=card_keyboard(incident),
        ),
        f"карточка инцидента #{incident.id}",
    )
    return res.value.message_id if res.ok and res.value else None


async def refresh_card(bot: Bot, settings: Settings, incident: Incident) -> bool:
    """Перерисовать карточку по данным из БД (текст + кнопки только для pending)."""
    if incident.card_chat_id is None or incident.card_message_id is None:
        return False
    res = await safe_call(
        lambda: bot.edit_message_text(
            text=render_card(incident, settings.timezone),
            chat_id=incident.card_chat_id,
            message_id=incident.card_message_id,
            reply_markup=card_keyboard(incident),
        ),
        f"обновление карточки #{incident.id}",
        quiet=(ErrorKind.NOT_MODIFIED,),
    )
    return res.ok or res.kind == ErrorKind.NOT_MODIFIED
