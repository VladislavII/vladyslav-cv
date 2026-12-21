"""Функция 1: ответ с кнопками под каждым постом канала в группе обсуждения."""

from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.types import Message, MessageOriginChannel

from bot.config import Settings
from bot.db import Database
from bot.services.buttons import ButtonsProvider
from bot.services.notifier import AdminNotifier
from bot.services.telegram_safe import safe_call

log = logging.getLogger(__name__)

router = Router(name="posts")


def post_key(message: Message) -> str:
    """Ключ для защиты от дублей.

    Альбом из нескольких фото приходит несколькими сообщениями с одним media_group_id —
    отвечаем только на первое из них.
    """
    if message.media_group_id:
        return f"album:{message.chat.id}:{message.media_group_id}"
    origin = message.forward_origin
    if isinstance(origin, MessageOriginChannel):
        return f"post:{origin.chat.id}:{origin.message_id}"
    return f"msg:{message.chat.id}:{message.message_id}"


@router.message(F.is_automatic_forward)
async def on_channel_post(
    message: Message,
    settings: Settings,
    db: Database,
    buttons: ButtonsProvider,
    notifier: AdminNotifier,
) -> None:
    if settings.discussion_chat_id is None or message.chat.id != settings.discussion_chat_id:
        log.info(
            "Автопересылка поста в чате %s, но DISCUSSION_CHAT_ID=%s — пропускаю",
            message.chat.id,
            settings.discussion_chat_id,
        )
        return

    key = post_key(message)
    if not await db.claim_post(key, message.chat.id, message.message_id):
        log.debug("Пост %s уже обработан", key)
        return

    config, error = buttons.get()
    if error:
        await notifier.warn(
            f"Ошибка в buttons.yaml: {error}\n"
            + ("Использую последнюю рабочую версию кнопок." if config else "Кнопки под постом не добавлены.")
        )
    if config is None or not (config.rows or config.image):
        await db.release_post(key)
        if config is not None:
            await notifier.warn("В buttons.yaml нет ни кнопок, ни картинки — под постом ничего не добавлено.")
        return

    res = None
    photo = config.photo()
    if photo is not None:
        res = await safe_call(
            lambda: message.reply_photo(photo, caption=config.title, reply_markup=config.keyboard()),
            f"картинка с кнопками под постом {key}",
        )
        if not res.ok:
            # Картинка недоступна — не оставляем пост пустым, отправляем текст с кнопками.
            await notifier.warn(f"Не удалось отправить картинку из buttons.yaml: {res.human_error}. Отправляю без неё.")
    if res is None or not res.ok:
        res = await safe_call(
            lambda: message.reply(config.title, reply_markup=config.keyboard()),
            f"кнопки под постом {key}",
        )
    if res.ok and res.value is not None:
        await db.set_post_reply(key, res.value.message_id)
        log.info("Кнопки добавлены под пост %s (сообщение %s)", key, message.message_id)
    else:
        await db.release_post(key)
        await notifier.warn(f"Не удалось добавить кнопки под пост: {res.human_error}")
