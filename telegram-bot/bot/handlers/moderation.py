"""Функция 2: проверка сообщений группы обсуждения по правилам.

Этот роутер подключается первым. Обработав сообщение, он пропускает его дальше
(SkipHandler), чтобы команды вроде /id в группе тоже работали — и чтобы командой
нельзя было обойти модерацию («/id 18+ …» всё равно будет проверено).
"""

from __future__ import annotations

import logging

from aiogram import Bot, Router
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.types import Message

from bot.config import Settings
from bot.db import Database
from bot.detectors import DetectionContext, ModerationPipeline
from bot.logging_setup import INCIDENTS_LOGGER
from bot.services.admins import AdminService
from bot.services.cards import send_card
from bot.services.notifier import AdminNotifier
from bot.services.telegram_safe import ErrorKind, safe_call
from bot.texts import message_link

log = logging.getLogger(__name__)
incidents_log = logging.getLogger(INCIDENTS_LOGGER)

router = Router(name="moderation")


def should_skip(message: Message, settings: Settings, bot_id: int) -> bool:
    """Сообщения, которые модерация не проверяет (без запросов к Telegram)."""
    if settings.discussion_chat_id is None or message.chat.id != settings.discussion_chat_id:
        return True
    if message.is_automatic_forward:   # пост канала, пересланный в группу
        return True
    if message.sender_chat is not None:  # анонимный админ или пост от имени канала
        return True
    if message.from_user is None or message.from_user.id == bot_id:
        return True
    if not (message.text or message.caption):
        return True
    return False


async def moderate(
    message: Message,
    *,
    bot: Bot,
    settings: Settings,
    db: Database,
    admins: AdminService,
    pipeline: ModerationPipeline,
    notifier: AdminNotifier,
    is_edited: bool,
) -> bool:
    """Проверить сообщение. Возвращает True, если сообщение было удалено."""
    if should_skip(message, settings, bot.id):
        return False
    user = message.from_user
    assert user is not None
    if await admins.is_admin(user.id):
        return False

    text = message.text or message.caption or ""
    context = DetectionContext(
        chat_id=message.chat.id,
        message_id=message.message_id,
        user_id=user.id,
        username=user.username,
        is_edited=is_edited,
        has_media=message.caption is not None,
    )
    results = await pipeline.check(text, context)
    if not results:
        return False

    primary = results[0]
    # При редактировании не присылаем вторую карточку на то же сообщение и правило.
    if await db.incident_exists(message.chat.id, message.message_id, primary.rule_name):
        log.info("Сообщение %s уже есть в инцидентах по правилу %s", message.message_id, primary.rule_name)
        return False

    auto_delete = any(r.auto_delete for r in results)
    deleted = False
    if auto_delete:
        res = await safe_call(
            lambda: bot.delete_message(message.chat.id, message.message_id),
            f"авто-удаление сообщения {message.message_id}",
        )
        deleted = res.ok or res.kind == ErrorKind.MESSAGE_GONE
        if not deleted:
            await notifier.warn(f"Не удалось автоматически удалить сообщение по правилу «{primary.rule_name}»: {res.human_error}")

    link = message_link(message.chat.id, message.message_id, message.chat.username)
    incident_id = await db.create_incident(
        chat_id=message.chat.id,
        message_id=message.message_id,
        user_id=user.id,
        username=user.username,
        full_name=user.full_name,
        detector=primary.detector,
        rule_name=primary.rule_name,
        severity=primary.severity.value,
        matched_fragment=primary.matched_fragment,
        matched_in=primary.matched_in,
        message_text=text,
        message_link=link,
        is_edited=is_edited,
        auto_deleted=deleted,
    )
    other = [r.rule_name for r in results[1:]] + list(primary.details.get("other_rules", []))
    incidents_log.info(
        "INCIDENT #%d rule=%r severity=%s detector=%s user=%s (@%s) chat=%s msg=%s edited=%s auto_deleted=%s "
        "fragment=%r other_rules=%s text=%r",
        incident_id, primary.rule_name, primary.severity.value, primary.detector, user.id, user.username,
        message.chat.id, message.message_id, is_edited, deleted, primary.matched_fragment, other, text[:500],
    )

    incident = await db.get_incident(incident_id)
    assert incident is not None
    card_id = await send_card(bot, settings, incident)
    if card_id is not None:
        await db.set_card(incident_id, settings.admin_chat_id, card_id)  # type: ignore[arg-type]
    else:
        log.error("Карточка инцидента #%d не отправлена: проверьте ADMIN_CHAT_ID и права бота", incident_id)
    return deleted


@router.message()
async def on_message(
    message: Message,
    bot: Bot,
    settings: Settings,
    db: Database,
    admins: AdminService,
    pipeline: ModerationPipeline,
    notifier: AdminNotifier,
) -> None:
    deleted = await moderate(
        message, bot=bot, settings=settings, db=db, admins=admins,
        pipeline=pipeline, notifier=notifier, is_edited=False,
    )
    if not deleted:
        # Дать шанс другим обработчикам (команды, посты канала).
        raise SkipHandler()


@router.edited_message()
async def on_edited_message(
    message: Message,
    bot: Bot,
    settings: Settings,
    db: Database,
    admins: AdminService,
    pipeline: ModerationPipeline,
    notifier: AdminNotifier,
) -> None:
    await moderate(
        message, bot=bot, settings=settings, db=db, admins=admins,
        pipeline=pipeline, notifier=notifier, is_edited=True,
    )
