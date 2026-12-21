"""Точка входа: python -m bot.main"""

from __future__ import annotations

import asyncio
import logging
import sys

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramNetworkError, TelegramUnauthorizedError
from aiogram.types import BotCommand, BotCommandScopeChat, BotCommandScopeDefault

from bot.config import BOT_NAME, ConfigError, Settings, load_settings
from bot.db import Database
from bot.detectors import KeywordDetector, ModerationPipeline
from bot.detectors.rules import RulesError
from bot.handlers import build_router
from bot.logging_setup import setup_logging
from bot.services.admins import AdminService
from bot.services.buttons import ButtonsProvider
from bot.services.notifier import AdminNotifier
from bot.services.selfcheck import run_selfcheck
from bot.services.telegram_safe import safe_call

log = logging.getLogger(BOT_NAME)

ALLOWED_UPDATES = ["message", "edited_message", "callback_query"]


async def set_commands(bot: Bot, settings: Settings) -> None:
    public = [
        BotCommand(command="start", description="Что умеет бот"),
        BotCommand(command="help", description="Инструкция"),
        BotCommand(command="id", description="ID чата и ваш ID"),
    ]
    admin = public + [
        BotCommand(command="reload_rules", description="Перечитать rules.yaml"),
        BotCommand(command="stats", description="Статистика срабатываний"),
        BotCommand(command="test", description="Проверить текст по правилам"),
    ]
    await safe_call(lambda: bot.set_my_commands(public, scope=BotCommandScopeDefault()), "set_my_commands")
    if settings.admin_chat_id is not None:
        await safe_call(
            lambda: bot.set_my_commands(admin, scope=BotCommandScopeChat(chat_id=settings.admin_chat_id)),  # type: ignore[arg-type]
            "set_my_commands (чат модерации)",
        )


async def wait_for_telegram(bot: Bot) -> bool:
    """Дождаться связи с Telegram. False — токен неверный (дальше работать бессмысленно)."""
    delay = 5
    while True:
        try:
            me = await bot.get_me()
        except TelegramUnauthorizedError:
            log.error("Telegram отклонил BOT_TOKEN. Проверьте токен в @BotFather (/mybots → API Token).")
            return False
        except TelegramNetworkError as exc:
            log.warning("Telegram недоступен (%s). Повтор через %d с…", exc, delay)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 60)
            continue
        log.info("Подключился как @%s (id %s)", me.username, me.id)
        return True


async def run() -> None:
    try:
        settings = load_settings()
    except ConfigError as exc:
        logging.basicConfig(level=logging.INFO)
        logging.getLogger(BOT_NAME).error("Ошибка конфигурации: %s", exc)
        sys.exit(1)

    setup_logging(settings.log_dir, settings.log_level)
    log.info("Запуск %s. Данные: %s, конфиги: %s", BOT_NAME, settings.data_dir, settings.config_dir)
    if settings.setup_mode:
        log.warning(
            "Режим настройки: не заданы ADMIN_CHAT_ID и/или DISCUSSION_CHAT_ID. "
            "Добавьте бота в группы, отправьте там /id и пропишите ID в .env."
        )

    db = Database(settings.db_path)
    await db.connect()

    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML, link_preview_is_disabled=True),
    )

    startup_warnings: list[str] = []
    keyword_detector = KeywordDetector(settings.rules_path)
    try:
        keyword_detector.reload()
    except RulesError as exc:
        log.error("Правила не загружены: %s", exc)
        startup_warnings.append(f"Правила не загружены, модерация по словам не работает: {exc}")

    # Список детекторов. Сюда позже добавится AIDetector (см. bot/detectors/__init__.py).
    pipeline = ModerationPipeline([keyword_detector])

    admins = AdminService(bot, settings.discussion_chat_id, ttl=60)
    notifier = AdminNotifier(bot, settings.admin_chat_id)
    buttons = ButtonsProvider(settings.buttons_path)

    dp = Dispatcher(
        settings=settings,
        db=db,
        admins=admins,
        notifier=notifier,
        pipeline=pipeline,
        keyword_detector=keyword_detector,
        buttons=buttons,
    )
    dp.include_router(build_router())

    try:
        if not await wait_for_telegram(bot):
            sys.exit(1)
        await safe_call(lambda: bot.delete_webhook(drop_pending_updates=False), "delete_webhook")
        await run_selfcheck(bot, settings, startup_warnings)
        await set_commands(bot, settings)
        log.info("Старт long polling, allowed_updates=%s", ALLOWED_UPDATES)
        await dp.start_polling(bot, allowed_updates=ALLOWED_UPDATES, handle_signals=True)
    finally:
        await db.close()
        await bot.session.close()
        log.info("%s остановлен", BOT_NAME)


def main() -> None:
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
