from bot.detectors.base import DetectionContext, DetectionResult, Detector, Severity
from bot.detectors.keyword import KeywordDetector
from bot.detectors.pipeline import ModerationPipeline

# TODO(AI): добавить bot/detectors/ai.py с классом AIDetector(Detector):
#   async def check(self, message_text, context) -> DetectionResult | None
#   — отправляет текст в API нейросети, возвращает DetectionResult(detector="ai", confidence=…)
#   и подключить его в списке детекторов в bot/main.py:
#   ModerationPipeline([keyword_detector, AIDetector(...)])

__all__ = [
    "DetectionContext",
    "DetectionResult",
    "Detector",
    "KeywordDetector",
    "ModerationPipeline",
    "Severity",
]
