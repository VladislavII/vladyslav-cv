"""Команды для всех: /start, /help (/instructions), /id."""

from __future__ import annotations

from html import escape

from aiogram import Router
from aiogram.enums import ChatType
from aiogram.filters import Command, CommandStart
from aiogram.types import Message

from bot.config import Settings
from bot.services.admins import AdminService
from bot.texts import ADMIN_COMMAND_WRONG_CHAT, ADMIN_HELP_TEXT, START_TEXT, USER_HELP_TEXT

router = Router(name="common")


@router.message(CommandStart())
async def cmd_start(message: Message) -> None:
    await message.answer(START_TEXT)


@router.message(Command("help", "instructions"))
async def cmd_help(message: Message, settings: Settings, admins: AdminService) -> None:
    """Инструкция: полная — для модераторов, краткая — для остальных (только в личке)."""
    in_admin_chat = settings.admin_chat_id is not None and message.chat.id == settings.admin_chat_id
    in_private = message.chat.type == ChatType.PRIVATE
    is_admin = message.from_user is not None and await admins.is_admin(message.from_user.id)

    if in_admin_chat or (in_private and is_admin):
        await message.answer(ADMIN_HELP_TEXT)
    elif in_private:
        await message.answer(USER_HELP_TEXT)
    elif is_admin:
        # В группе обсуждения инструкцию модератора не показываем всем участникам.
        await message.reply(ADMIN_COMMAND_WRONG_CHAT)


@router.message(Command("id"))
async def cmd_id(message: Message) -> None:
    chat = message.chat
    lines = [
        f"🆔 <b>ID этого чата:</b> <code>{chat.id}</code>",
        f"Тип чата: {escape(chat.type)}",
    ]
    if chat.title:
        lines.append(f"Название: {escape(chat.title)}")
    if message.sender_chat:
        lines.append(f"Отправитель — чат/канал: <code>{message.sender_chat.id}</code>")
    if message.from_user:
        lines.append(f"👤 <b>Ваш ID:</b> <code>{message.from_user.id}</code>")
    if str(chat.id).startswith("-100"):
        lines.append("\nКопируйте ID целиком, вместе с минусом и -100.")
    await message.reply("\n".join(lines))
