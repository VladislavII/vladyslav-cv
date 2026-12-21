"""Кнопки карточек: 🔨 Забанить / 🗑 Удалить сообщение / ✅ Игнорировать."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from aiogram import Bot, Router
from aiogram.types import CallbackQuery

from bot.config import Settings
from bot.db import STATUS_BANNED, STATUS_DELETED, STATUS_IGNORED, Database, Incident
from bot.logging_setup import INCIDENTS_LOGGER
from bot.services.admins import AdminService
from bot.services.cards import Action, ModAction, refresh_card
from bot.services.notifier import AdminNotifier
from bot.services.telegram_safe import ErrorKind, safe_call
from bot.texts import ADMIN_ONLY, STATUS_TITLES

log = logging.getLogger(__name__)
incidents_log = logging.getLogger(INCIDENTS_LOGGER)

router = Router(name="callbacks")


@dataclass
class Outcome:
    ok: bool
    status: str | None = None
    note: str | None = None
    error: str | None = None


async def _delete_violation(bot: Bot, incident: Incident) -> tuple[bool, str | None]:
    """(успех, пояснение). Уже удалённое сообщение — тоже успех."""
    if incident.auto_deleted:
        return True, None
    res = await safe_call(
        lambda: bot.delete_message(incident.chat_id, incident.message_id),
        f"удаление сообщения {incident.message_id} (инцидент #{incident.id})",
        quiet=(ErrorKind.MESSAGE_GONE,),
    )
    if res.ok:
        return True, None
    if res.kind == ErrorKind.MESSAGE_GONE:
        return True, "Сообщение уже было удалено ранее."
    return False, res.human_error


async def _do_ban(bot: Bot, incident: Incident) -> Outcome:
    if incident.user_id is None:
        return Outcome(ok=False, error="в инциденте нет ID пользователя")
    res = await safe_call(
        lambda: bot.ban_chat_member(incident.chat_id, incident.user_id),  # type: ignore[arg-type]
        f"бан пользователя {incident.user_id} (инцидент #{incident.id})",
    )
    if not res.ok:
        if res.kind == ErrorKind.TARGET_IS_ADMIN:
            return Outcome(ok=False, error="Админов банить нельзя")
        return Outcome(ok=False, error=f"Не удалось забанить: {res.human_error}")
    deleted, note = await _delete_violation(bot, incident)
    if not deleted:
        note = f"Бан выполнен, но сообщение удалить не удалось: {note}"
    return Outcome(ok=True, status=STATUS_BANNED, note=note)


async def _do_delete(bot: Bot, incident: Incident) -> Outcome:
    deleted, note = await _delete_violation(bot, incident)
    if not deleted:
        return Outcome(ok=False, error=f"Не удалось удалить: {note}")
    return Outcome(ok=True, status=STATUS_DELETED, note=note)


@router.callback_query(ModAction.filter())
async def on_mod_action(
    callback: CallbackQuery,
    callback_data: ModAction,
    bot: Bot,
    settings: Settings,
    db: Database,
    admins: AdminService,
    notifier: AdminNotifier,
) -> None:
    admin = callback.from_user
    if not await admins.is_admin(admin.id):
        await callback.answer(ADMIN_ONLY, show_alert=True)
        return

    incident = await db.get_incident(callback_data.incident_id)
    if incident is None:
        await callback.answer("Карточка не найдена в базе", show_alert=True)
        return
    if incident.card_message_id is None and callback.message is not None:
        await db.set_card(incident.id, callback.message.chat.id, callback.message.message_id)
        incident.card_chat_id = callback.message.chat.id
        incident.card_message_id = callback.message.message_id

    if incident.status not in ("pending",):
        # Повторное нажатие: просто показываем, что уже сделано, и убираем кнопки.
        who = incident.resolved_by_name or "другой админ"
        title = STATUS_TITLES.get(incident.status, incident.status)
        await callback.answer(f"Уже обработано: {title} ({who})" if incident.resolved_by_name else "Уже обрабатывается")
        await refresh_card(bot, settings, incident)
        return

    if callback_data.action == Action.BAN and incident.user_id is not None:
        if await admins.is_admin(incident.user_id, force=True):
            await callback.answer("Это администратор группы — админов банить нельзя.", show_alert=True)
            return

    if not await db.claim_incident(incident.id):
        await callback.answer("Карточку уже обрабатывает другой админ")
        return

    try:
        if callback_data.action == Action.BAN:
            outcome = await _do_ban(bot, incident)
        elif callback_data.action == Action.DELETE:
            outcome = await _do_delete(bot, incident)
        else:
            outcome = Outcome(ok=True, status=STATUS_IGNORED)
    except Exception:
        await db.release_incident(incident.id)
        raise

    if not outcome.ok:
        await db.release_incident(incident.id)
        await callback.answer(outcome.error or "Ошибка", show_alert=True)
        if outcome.error != "Админов банить нельзя":
            await notifier.warn(f"Инцидент #{incident.id}: {outcome.error}")
        incidents_log.warning(
            "ACTION_FAILED #%d action=%s admin=%s (%s) error=%s",
            incident.id, callback_data.action.value, admin.id, admin.full_name, outcome.error,
        )
        return

    await db.resolve_incident(
        incident.id, status=outcome.status, admin_id=admin.id, admin_name=admin.full_name, note=outcome.note  # type: ignore[arg-type]
    )
    incidents_log.info(
        "DECISION #%d status=%s admin=%s (%s) note=%s rule=%r user=%s",
        incident.id, outcome.status, admin.id, admin.full_name, outcome.note, incident.rule_name, incident.user_id,
    )

    updated = await db.get_incident(incident.id)
    if updated is not None:
        await refresh_card(bot, settings, updated)
    await callback.answer(STATUS_TITLES.get(outcome.status or "", "Готово"))
