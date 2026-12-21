"""Самопроверка при старте не падает, а собирает понятные предупреждения."""

from aiogram import Bot
from aiogram.methods import GetChat, GetChatMember, SendMessage

from bot.services.selfcheck import run_selfcheck
from tests.conftest import FakeSession


async def test_selfcheck_unavailable_chats(settings) -> None:
    session = FakeSession()
    session.fail[GetChat] = "Bad Request: chat not found"
    session.fail[GetChatMember] = "Bad Request: chat not found"
    bot = Bot(token=settings.bot_token, session=session)
    report = await run_selfcheck(bot, settings, ["Правила не загружены"])
    text = "\n".join(report.warnings)
    assert "Группа обсуждения" in text and "недоступна" in text
    assert "Модерация" in text
    assert "Правила не загружены" in text
    assert report.admin_chat_writable is False
    assert session.of(SendMessage) == []  # писать некуда — только лог


async def test_selfcheck_setup_mode(settings) -> None:
    from dataclasses import replace

    session = FakeSession()
    bot = Bot(token=settings.bot_token, session=session)
    report = await run_selfcheck(bot, replace(settings, admin_chat_id=None, discussion_chat_id=None))
    assert any("DISCUSSION_CHAT_ID не задан" in w for w in report.warnings)
    assert any("ADMIN_CHAT_ID не задан" in w for w in report.warnings)
