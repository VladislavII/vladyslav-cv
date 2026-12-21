"""Фикстуры: фейковый Telegram API (без сети) и собранный Dispatcher."""

from __future__ import annotations

import itertools
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.base import BaseSession
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import (
    AnswerCallbackQuery,
    BanChatMember,
    DeleteMessage,
    EditMessageText,
    GetChatMember,
    GetMe,
    SendMessage,
    SendPhoto,
    TelegramMethod,
)
from aiogram.types import ChatMemberAdministrator, ChatMemberMember, ChatMemberOwner, Message, Update, User

from bot.config import Settings
from bot.db import Database
from bot.detectors import KeywordDetector, ModerationPipeline
from bot.handlers import build_router
from bot.services.admins import AdminService
from bot.services.buttons import ButtonsProvider
from bot.services.notifier import AdminNotifier

ROOT = Path(__file__).resolve().parent.parent
BOT_ID = 4242
ADMIN_CHAT = -1001111111111
DISCUSSION = -1002222222222
CHANNEL = -1003333333333
ADMIN_USER = 100
OWNER_USER = 101
SPAMMER = 200


class FakeSession(BaseSession):
    """Записывает все запросы к API и отвечает правдоподобными объектами."""

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[TelegramMethod[Any]] = []
        self.admins: set[int] = {ADMIN_USER}
        self.owners: set[int] = {OWNER_USER}
        self.fail: dict[type, str] = {}  # тип метода → текст ошибки Bad Request
        self._ids = itertools.count(1000)

    def of(self, method_type: type) -> list[Any]:
        return [c for c in self.calls if isinstance(c, method_type)]

    async def close(self) -> None:  # pragma: no cover
        pass

    async def stream_content(self, *args: Any, **kwargs: Any):  # pragma: no cover
        raise NotImplementedError
        yield b""

    async def make_request(self, bot: Bot, method: TelegramMethod[Any], timeout: int | None = None) -> Any:
        self.calls.append(method)
        if type(method) in self.fail:
            raise TelegramBadRequest(method=method, message=self.fail[type(method)])

        if isinstance(method, GetMe):
            return User(id=BOT_ID, is_bot=True, first_name="checkchik", username="checkchik_bot")
        if isinstance(method, (SendMessage, EditMessageText, SendPhoto)):
            chat_id = method.chat_id
            return Message.model_validate(
                {
                    "message_id": getattr(method, "message_id", None) or next(self._ids),
                    "date": int(time.time()),
                    "chat": {"id": chat_id, "type": "supergroup", "title": "x"},
                    "text": getattr(method, "text", None) or getattr(method, "caption", None),
                },
                context={"bot": bot},
            )
        if isinstance(method, GetChatMember):
            user = User(id=method.user_id, is_bot=False, first_name="U")
            if method.user_id in self.owners:
                return ChatMemberOwner(user=user, is_anonymous=False)
            if method.user_id in self.admins:
                # Все обязательные права выставляем автоматически: набор полей меняется между версиями aiogram.
                rights = {
                    name: True
                    for name, f in ChatMemberAdministrator.model_fields.items()
                    if name.startswith("can_") and f.is_required()
                }
                return ChatMemberAdministrator(user=user, is_anonymous=False, **{**rights, "can_be_edited": False})
            return ChatMemberMember(user=user)
        if isinstance(method, (DeleteMessage, BanChatMember, AnswerCallbackQuery)):
            return True
        return True


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        bot_token=f"{BOT_ID}:TEST",
        admin_chat_id=ADMIN_CHAT,
        discussion_chat_id=DISCUSSION,
        data_dir=tmp_path,
        config_dir=ROOT / "config",
        timezone=ZoneInfo("UTC"),
        log_level="DEBUG",
    )


@pytest.fixture
async def db(tmp_path: Path) -> AsyncIterator[Database]:
    database = Database(tmp_path / "test.db")
    await database.connect()
    yield database
    await database.close()


@pytest.fixture
def keyword_detector(settings: Settings) -> KeywordDetector:
    det = KeywordDetector(settings.rules_path)
    det.reload()
    return det


class Harness:
    def __init__(self, bot: Bot, dp: Dispatcher, session: FakeSession, db: Database) -> None:
        self.bot = bot
        self.dp = dp
        self.session = session
        self.db = db
        self._update_ids = itertools.count(1)
        self._msg_ids = itertools.count(1)

    async def feed(self, **payload: Any) -> None:
        update = Update.model_validate({"update_id": next(self._update_ids), **payload}, context={"bot": self.bot})
        await self.dp.feed_update(self.bot, update)

    def message(
        self,
        text: str | None = None,
        *,
        chat_id: int = DISCUSSION,
        user_id: int = SPAMMER,
        chat_type: str = "supergroup",
        message_id: int | None = None,
        **extra: Any,
    ) -> dict[str, Any]:
        msg: dict[str, Any] = {
            "message_id": message_id or next(self._msg_ids),
            "date": int(time.time()),
            "chat": {"id": chat_id, "type": chat_type, "title": "Обсуждение"},
            "from": {"id": user_id, "is_bot": False, "first_name": "Вася", "last_name": "Спамов", "username": "vasya"},
        }
        if text is not None:
            msg["text"] = text
        msg.update(extra)
        return msg

    async def send(self, text: str | None = None, **kwargs: Any) -> dict[str, Any]:
        msg = self.message(text, **kwargs)
        await self.feed(message=msg)
        return msg

    async def press(self, data: str, *, user_id: int = ADMIN_USER, card_message_id: int = 1000) -> None:
        await self.feed(
            callback_query={
                "id": str(next(self._update_ids)),
                "from": {"id": user_id, "is_bot": False, "first_name": "Админ"},
                "chat_instance": "ci",
                "data": data,
                "message": {
                    "message_id": card_message_id,
                    "date": int(time.time()),
                    "chat": {"id": ADMIN_CHAT, "type": "supergroup", "title": "Модерация"},
                    "text": "card",
                },
            }
        )


@pytest.fixture
async def harness(settings: Settings, db: Database, keyword_detector: KeywordDetector) -> AsyncIterator[Harness]:
    session = FakeSession()
    bot = Bot(token=settings.bot_token, session=session, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher(
        settings=settings,
        db=db,
        admins=AdminService(bot, settings.discussion_chat_id, ttl=60),
        notifier=AdminNotifier(bot, settings.admin_chat_id),
        pipeline=ModerationPipeline([keyword_detector]),
        keyword_detector=keyword_detector,
        buttons=ButtonsProvider(settings.buttons_path),
    )
    dp.include_router(build_router())
    yield Harness(bot, dp, session, db)
