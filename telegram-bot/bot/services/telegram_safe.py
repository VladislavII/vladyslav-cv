"""Безопасные вызовы Telegram API: не падаем, а возвращаем понятную причину ошибки."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import Enum
from typing import Generic, TypeVar

from aiogram.exceptions import (
    TelegramAPIError,
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramNetworkError,
    TelegramRetryAfter,
)

log = logging.getLogger(__name__)

T = TypeVar("T")


class ErrorKind(str, Enum):
    MESSAGE_GONE = "message_gone"          # сообщение уже удалено / не найдено
    NO_RIGHTS = "no_rights"                # у бота нет прав
    TARGET_IS_ADMIN = "target_is_admin"    # нельзя ограничить админа
    USER_NOT_FOUND = "user_not_found"
    CHAT_UNAVAILABLE = "chat_unavailable"  # чат не найден / бота выгнали
    NOT_MODIFIED = "not_modified"          # редактирование без изменений
    NETWORK = "network"
    OTHER = "other"


ERROR_TEXTS = {
    ErrorKind.MESSAGE_GONE: "сообщение уже удалено",
    ErrorKind.NO_RIGHTS: "у бота не хватает прав",
    ErrorKind.TARGET_IS_ADMIN: "пользователь — администратор",
    ErrorKind.USER_NOT_FOUND: "пользователь не найден",
    ErrorKind.CHAT_UNAVAILABLE: "чат недоступен (бот удалён или ID неверный)",
    ErrorKind.NOT_MODIFIED: "сообщение не изменилось",
    ErrorKind.NETWORK: "ошибка сети",
    ErrorKind.OTHER: "ошибка Telegram",
}


def classify(exc: Exception) -> ErrorKind:
    text = str(exc).lower()
    if isinstance(exc, TelegramForbiddenError):
        return ErrorKind.CHAT_UNAVAILABLE
    if isinstance(exc, TelegramNetworkError):
        return ErrorKind.NETWORK
    if "message is not modified" in text:
        return ErrorKind.NOT_MODIFIED
    if "message to delete not found" in text or "message_id_invalid" in text or "message to edit not found" in text:
        return ErrorKind.MESSAGE_GONE
    if (
        "not enough rights" in text
        or "have no rights" in text
        or "need administrator rights" in text
        or "chat_admin_required" in text
        or "message can't be deleted" in text
    ):
        return ErrorKind.NO_RIGHTS
    if "is an administrator" in text or "can't remove chat owner" in text or "user_admin_invalid" in text:
        return ErrorKind.TARGET_IS_ADMIN
    if "chat not found" in text or "bot was kicked" in text or "peer_id_invalid" in text:
        return ErrorKind.CHAT_UNAVAILABLE
    if "user not found" in text or "participant_id_invalid" in text or "user_id_invalid" in text:
        return ErrorKind.USER_NOT_FOUND
    return ErrorKind.OTHER


@dataclass
class SafeResult(Generic[T]):
    ok: bool
    value: T | None = None
    kind: ErrorKind | None = None
    error: str | None = None

    @property
    def human_error(self) -> str:
        if self.kind is None:
            return ""
        return f"{ERROR_TEXTS[self.kind]} ({self.error})"


async def safe_call(
    factory: Callable[[], Awaitable[T]], what: str, *, retries: int = 1, quiet: tuple[ErrorKind, ...] = ()
) -> SafeResult[T]:
    """Выполнить запрос к Telegram. factory вызывается заново при повторе (после flood wait)."""
    attempt = 0
    while True:
        try:
            return SafeResult(ok=True, value=await factory())
        except TelegramRetryAfter as exc:
            if attempt >= retries:
                log.warning("%s: flood control, повтор не удался (%s)", what, exc)
                return SafeResult(ok=False, kind=ErrorKind.OTHER, error=str(exc))
            attempt += 1
            await asyncio.sleep(exc.retry_after + 1)
        except (TelegramBadRequest, TelegramForbiddenError, TelegramNetworkError, TelegramAPIError) as exc:
            kind = classify(exc)
            level = logging.DEBUG if kind in quiet else logging.WARNING
            log.log(level, "%s: %s — %s", what, ERROR_TEXTS[kind], exc)
            return SafeResult(ok=False, kind=kind, error=str(exc))
