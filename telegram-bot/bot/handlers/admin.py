"""Команды админов: /reload_rules, /stats, /test.

Работают только в чате «Модерация» (ADMIN_CHAT_ID) или в личке с ботом,
и только для админов группы обсуждения.
"""

from __future__ import annotations

import logging
from html import escape

from aiogram import Router
from aiogram.enums import ChatType
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

from bot.config import Settings
from bot.db import Database
from bot.detectors import KeywordDetector
from bot.detectors.normalizer import VARIANT_LABELS, normalize
from bot.detectors.rules import RulesError
from bot.services.admins import AdminService
from bot.texts import ADMIN_COMMAND_WRONG_CHAT, ADMIN_ONLY, render_stats, truncate

log = logging.getLogger(__name__)

router = Router(name="admin")


async def _allowed(message: Message, settings: Settings, admins: AdminService) -> bool:
    """Проверить место и права. Сам отвечает пользователю, если нельзя."""
    user = message.from_user
    if user is None:
        return False
    in_admin_chat = settings.admin_chat_id is not None and message.chat.id == settings.admin_chat_id
    in_private = message.chat.type == ChatType.PRIVATE
    is_admin = await admins.is_admin(user.id)

    if not (in_admin_chat or in_private):
        # В других чатах (например, в группе обсуждения) не шумим перед обычными участниками.
        if is_admin:
            await message.reply(ADMIN_COMMAND_WRONG_CHAT)
        return False
    if not is_admin:
        if settings.discussion_chat_id is None:
            await message.reply("Бот в режиме настройки: сначала укажите DISCUSSION_CHAT_ID в .env.")
        else:
            await message.reply(ADMIN_ONLY)
        return False
    return True


@router.message(Command("reload_rules"))
async def cmd_reload_rules(
    message: Message, settings: Settings, admins: AdminService, keyword_detector: KeywordDetector
) -> None:
    if not await _allowed(message, settings, admins):
        return
    try:
        count = keyword_detector.reload()
    except RulesError as exc:
        log.warning("Ошибка перезагрузки правил: %s", exc)
        await message.reply(
            f"❌ Правила не загружены, продолжаю работать со старыми ({len(keyword_detector.rules)} шт.).\n\n"
            f"<code>{escape(str(exc))}</code>"
        )
        return
    names = ", ".join(escape(r.name) for r in keyword_detector.rules) or "—"
    await message.reply(f"✅ Правила перезагружены. Загружено: <b>{count}</b>\n{names}")


@router.message(Command("stats"))
async def cmd_stats(message: Message, settings: Settings, admins: AdminService, db: Database) -> None:
    if not await _allowed(message, settings, admins):
        return
    day, week = await db.stats()
    await message.reply(render_stats(day, week))


def render_test(text: str, detector: KeywordDetector) -> str:
    norm = normalize(text)
    matches = detector.match_all(text)
    lines = [f"🧪 <b>Проверка текста</b>\n<blockquote>{escape(truncate(text))}</blockquote>", "<b>После нормализации:</b>"]
    for variant, value in norm.variants.items():
        if variant == "original":
            continue
        lines.append(f"• {VARIANT_LABELS[variant]}: <code>{escape(truncate(value, 300))}</code>")
    lines.append("")
    if not matches:
        lines.append("✅ Ни одно правило не сработало.")
    else:
        lines.append(f"🚨 <b>Сработало правил: {len(matches)}</b>")
        for m in matches:
            flags = "авто-удаление" if m.rule.auto_delete else "без авто-удаления"
            lines.append(
                f"• <b>{escape(m.rule.name)}</b> ({m.rule.severity.value}, {flags})\n"
                f"  совпало: <code>{escape(m.fragment)}</code> — {VARIANT_LABELS.get(m.variant, m.variant)}\n"
                f"  паттерн: <code>{escape(m.pattern)}</code>"
            )
    return "\n".join(lines)


@router.message(Command("test"))
async def cmd_test(
    message: Message,
    command: CommandObject,
    settings: Settings,
    admins: AdminService,
    keyword_detector: KeywordDetector,
) -> None:
    if not await _allowed(message, settings, admins):
        return
    text = command.args
    if not text and message.reply_to_message:
        text = message.reply_to_message.text or message.reply_to_message.caption
    if not text:
        await message.reply("Использование: <code>/test текст для проверки</code>\n(или ответьте командой /test на сообщение)")
        return
    await message.reply(render_test(text, keyword_detector))
