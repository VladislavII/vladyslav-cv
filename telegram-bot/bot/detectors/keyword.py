"""Детектор по ключевым словам и регуляркам из config/rules.yaml."""

from __future__ import annotations

import logging
from dataclasses import replace
from pathlib import Path

from bot.detectors.base import DetectionContext, DetectionResult, Detector
from bot.detectors.normalizer import VARIANT_LABELS
from bot.detectors.rules import Rule, RuleMatch, load_rules, match_all

log = logging.getLogger(__name__)


def match_to_result(match: RuleMatch, others: list[RuleMatch] | None = None) -> DetectionResult:
    return DetectionResult(
        detector=KeywordDetector.name,
        rule_name=match.rule.name,
        severity=match.rule.severity,
        auto_delete=match.rule.auto_delete,
        matched_fragment=match.fragment,
        matched_in=VARIANT_LABELS.get(match.variant, match.variant),
        details={
            "pattern": match.pattern,
            "other_rules": [m.rule.name for m in (others or [])],
        },
    )


class KeywordDetector(Detector):
    name = "keyword"

    def __init__(self, rules_path: Path, rules: list[Rule] | None = None) -> None:
        self.rules_path = rules_path
        self._rules: list[Rule] = rules or []

    @property
    def rules(self) -> list[Rule]:
        return self._rules

    def reload(self) -> int:
        """Перечитать rules.yaml. При ошибке бросает RulesError и оставляет старые правила."""
        rules = load_rules(self.rules_path)
        self._rules = rules
        log.info("Загружено правил: %d (%s)", len(rules), self.rules_path)
        return len(rules)

    def match_all(self, text: str) -> list[RuleMatch]:
        return match_all(self._rules, text)

    async def check(self, message_text: str, context: DetectionContext) -> DetectionResult | None:
        matches = self.match_all(message_text)
        if not matches:
            return None
        # Если хотя бы одно из сработавших правил требует авто-удаления — удаляем.
        primary = matches[0]
        result = match_to_result(primary, matches[1:])
        if not result.auto_delete and any(m.rule.auto_delete for m in matches):
            result = replace(result, auto_delete=True)
        return result
