"""Общий интерфейс детекторов нарушений.

Пайплайн модерации перебирает список объектов Detector. Чтобы добавить проверку
нейросетью, достаточно написать новый класс-наследник Detector и добавить его в
список в bot/main.py — остальной код (карточки, кнопки, БД) менять не нужно.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class Severity(str, Enum):
    LOW = "low"
    HIGH = "high"

    @property
    def weight(self) -> int:
        return {"low": 1, "high": 2}[self.value]


@dataclass(frozen=True)
class DetectionContext:
    """Всё, что детектор может знать о сообщении, кроме самого текста."""

    chat_id: int
    message_id: int
    user_id: int | None = None
    username: str | None = None
    is_edited: bool = False
    has_media: bool = False
    # Свободное поле для будущих детекторов (например, история сообщений для ИИ).
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class DetectionResult:
    detector: str            # имя детектора: "keyword", позже "ai"
    rule_name: str           # что сработало (название правила / категория ИИ)
    severity: Severity
    auto_delete: bool
    matched_fragment: str    # совпавший фрагмент (или цитата, на которую указал ИИ)
    matched_in: str = ""     # где нашлось: «исходный текст», «нормализованный (кириллица)» …
    confidence: float = 1.0  # для ИИ-детектора; ключевые слова всегда 1.0
    explanation: str | None = None
    details: dict[str, Any] = field(default_factory=dict)


class Detector(ABC):
    """Базовый класс детектора."""

    name: str = "detector"

    @abstractmethod
    async def check(self, message_text: str, context: DetectionContext) -> DetectionResult | None:
        """Вернуть самое серьёзное нарушение в тексте или None."""
