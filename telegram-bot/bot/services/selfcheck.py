"""Самопроверка при старте: членство и права бота в чатах. Никогда не роняет бота."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from aiogram import Bot
from aiogram.enums import ChatMemberStatus
from aiogram.types import ChatMemberAdministrator, ChatMemberRestricted

from bot.config import BOT_NAME, Settings
from bot.services.telegram_safe import safe_call

log = logging.getLogger(__name__)


@dataclass
class SelfCheckReport:
    ok: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    admin_chat_writable: bool = False

    def render(self) -> str:
        lines = [f"🤖 <b>{BOT_NAME} запущен</b>"]
        lines += [f"✅ {x}" for x in self.ok]
        lines += [f"⚠️ {x}" for x in self.warnings]
        return "\n".join(lines)


async def _check_discussion(bot: Bot, settings: Settings, bot_id: int, report: SelfCheckReport) -> None:
    chat_id = settings.discussion_chat_id
    if chat_id is None:
        report.warnings.append("DISCUSSION_CHAT_ID не задан — модерация и кнопки под постами выключены.")
        return

    chat_res = await safe_call(lambda: bot.get_chat(chat_id), "get_chat(DISCUSSION_CHAT_ID)")
    if not chat_res.ok or chat_res.value is None:
        report.warnings.append(
            f"Группа обсуждения {chat_id} недоступна: {chat_res.human_error}. "
            "Проверьте ID (с минусом и -100) и что бот добавлен в группу."
        )
        return
    chat = chat_res.value
    if chat.type != "supergroup":
        report.warnings.append(f"Группа обсуждения «{chat.title}» имеет тип {chat.type}, ожидается supergroup.")
    linked = getattr(chat, "linked_chat_id", None)
    if linked:
        report.ok.append(f"Группа обсуждения «{chat.title}» связана с каналом {linked}.")
    else:
        report.warnings.append(
            f"Группа «{chat.title}» не связана с каналом — посты не будут приходить. "
            "Канал → Управление каналом → Обсуждение."
        )

    member_res = await safe_call(lambda: bot.get_chat_member(chat_id, bot_id), "права бота в группе обсуждения")
    member = member_res.value
    if not member_res.ok or member is None:
        report.warnings.append(f"Не удалось проверить права бота в группе обсуждения: {member_res.human_error}")
        return
    if member.status in (ChatMemberStatus.LEFT, ChatMemberStatus.KICKED):
        report.warnings.append("Бот не состоит в группе обсуждения. Добавьте его и назначьте админом.")
        return
    if not isinstance(member, ChatMemberAdministrator):
        report.warnings.append(
            "Бот не администратор группы обсуждения: он не сможет удалять сообщения и банить. "
            "Назначьте его админом с правами «Удаление сообщений» и «Блокировка пользователей»."
        )
        return
    missing = []
    if not member.can_delete_messages:
        missing.append("удаление сообщений")
    if not member.can_restrict_members:
        missing.append("блокировка пользователей")
    if missing:
        report.warnings.append("В группе обсуждения у бота нет прав: " + ", ".join(missing) + ".")
    else:
        report.ok.append("Права в группе обсуждения: удаление сообщений и блокировка пользователей есть.")


async def _check_admin_chat(bot: Bot, settings: Settings, bot_id: int, report: SelfCheckReport) -> None:
    chat_id = settings.admin_chat_id
    if chat_id is None:
        report.warnings.append("ADMIN_CHAT_ID не задан — карточки нарушений отправлять некуда.")
        return
    if chat_id == settings.discussion_chat_id:
        report.warnings.append("ADMIN_CHAT_ID совпадает с группой обсуждения — карточки увидят все участники!")

    member_res = await safe_call(lambda: bot.get_chat_member(chat_id, bot_id), "бот в чате модерации")
    member = member_res.value
    if not member_res.ok or member is None:
        report.warnings.append(
            f"Чат «Модерация» {chat_id} недоступен: {member_res.human_error}. Добавьте бота в группу и проверьте ID."
        )
        return
    if member.status in (ChatMemberStatus.LEFT, ChatMemberStatus.KICKED):
        report.warnings.append("Бот не состоит в чате «Модерация».")
        return
    if isinstance(member, ChatMemberRestricted) and not member.can_send_messages:
        report.warnings.append("В чате «Модерация» боту запрещено писать сообщения.")
        return
    report.admin_chat_writable = True
    report.ok.append("Чат «Модерация» доступен.")


async def run_selfcheck(bot: Bot, settings: Settings, extra_warnings: list[str] | None = None) -> SelfCheckReport:
    report = SelfCheckReport()
    try:
        me = await bot.get_me()
        await _check_discussion(bot, settings, me.id, report)
        await _check_admin_chat(bot, settings, me.id, report)
        if not me.can_read_all_group_messages:
            report.ok.append(
                "Privacy mode включён — это нормально: админ группы всё равно получает все сообщения."
            )
    except Exception as exc:  # самопроверка не должна ронять бота
        log.exception("Самопроверка не завершилась")
        report.warnings.append(f"Самопроверка не завершилась: {exc}")

    report.warnings.extend(extra_warnings or [])
    for line in report.ok:
        log.info("Самопроверка: %s", line)
    for line in report.warnings:
        log.warning("Самопроверка: %s", line)

    if report.admin_chat_writable and settings.admin_chat_id is not None:
        sent = await safe_call(
            lambda: bot.send_message(settings.admin_chat_id, report.render()),  # type: ignore[arg-type]
            "отчёт самопроверки",
        )
        if not sent.ok:
            report.admin_chat_writable = False
            log.warning("Не удалось написать в чат «Модерация»: %s", sent.human_error)
    return report
