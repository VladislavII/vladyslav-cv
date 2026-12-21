"""Пайплайн проверки: прогоняет текст через все детекторы по очереди."""

from __future__ import annotations

import logging
from collections.abc import Sequence

from bot.detectors.base import DetectionContext, DetectionResult, Detector

log = logging.getLogger(__name__)


class ModerationPipeline:
    def __init__(self, detectors: Sequence[Detector]) -> None:
        self.detectors = list(detectors)

    async def check(self, message_text: str, context: DetectionContext) -> list[DetectionResult]:
        """Результаты всех сработавших детекторов, самые серьёзные первыми.

        Ошибка одного детектора (например, недоступен API нейросети) не ломает остальные.
        """
        results: list[DetectionResult] = []
        for detector in self.detectors:
            try:
                result = await detector.check(message_text, context)
            except Exception:
                log.exception("Детектор %s упал на сообщении %s", detector.name, context.message_id)
                continue
            if result is not None:
                results.append(result)
        results.sort(key=lambda r: (r.severity.weight, r.confidence), reverse=True)
        return results
