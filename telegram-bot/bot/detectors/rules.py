"""Загрузка правил из config/rules.yaml и сопоставление текста с ними.

Формат паттерна:
* "re:<регулярка>" — регулярное выражение (без учёта регистра). Проверяется по
  всем трём вариантам текста: исходному и двум нормализованным.
* любая другая строка — обычное слово/фраза. Ищется как подстрока; само слово
  нормализуется так же, как текст, поэтому «казино» найдёт и «kaзинo», и «к а з и н о».

whitelist — паттерны того же формата. Совпавшие с ними фрагменты ВЫРЕЗАЮТСЯ из
исходного текста перед проверкой этого правила (а не отменяют всё правило):
«Java 1.8+ и 18+ контент» всё равно сработает на второй фрагмент.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from bot.detectors.base import Severity
from bot.detectors.normalizer import NormalizedText, normalize

REGEX_PREFIX = "re:"
_FLAGS = re.IGNORECASE | re.UNICODE


class RulesError(Exception):
    """Ошибка в rules.yaml (сообщение понятно человеку)."""


@dataclass(frozen=True)
class CompiledPattern:
    source: str
    is_regex: bool
    # вариант текста → регулярка
    by_variant: dict[str, re.Pattern[str]]

    @classmethod
    def build(cls, source: str) -> "CompiledPattern":
        if source.startswith(REGEX_PREFIX):
            expr = source[len(REGEX_PREFIX):]
            rx = re.compile(expr, _FLAGS)
            return cls(source, True, {"original": rx, "cyr": rx, "lat": rx})
        norm = normalize(source)
        by_variant = {}
        for variant, value in norm.variants.items():
            if value:
                by_variant[variant] = re.compile(re.escape(value), _FLAGS)
        return cls(source, False, by_variant)


@dataclass(frozen=True)
class Rule:
    name: str
    severity: Severity
    auto_delete: bool
    patterns: tuple[CompiledPattern, ...]
    whitelist: tuple[CompiledPattern, ...] = field(default_factory=tuple)
    enabled: bool = True


@dataclass(frozen=True)
class RuleMatch:
    rule: Rule
    fragment: str
    variant: str
    pattern: str


def _as_str_list(value: Any, where: str) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (str, int, float)):
        return [str(value)]
    if isinstance(value, list) and all(isinstance(v, (str, int, float)) for v in value):
        return [str(v) for v in value]
    raise RulesError(f"{where}: ожидается список строк")


def _compile_list(items: list[str], where: str) -> tuple[CompiledPattern, ...]:
    compiled = []
    for item in items:
        if not item.strip():
            continue
        try:
            compiled.append(CompiledPattern.build(item))
        except re.error as exc:
            raise RulesError(f"{where}: ошибка в регулярке {item!r}: {exc}") from exc
    return tuple(compiled)


def parse_rules(data: Any) -> list[Rule]:
    if data is None:
        return []
    if isinstance(data, dict):
        data = data.get("rules")
    if data is None:
        return []
    if not isinstance(data, list):
        raise RulesError("Корень rules.yaml должен содержать список rules:")

    rules: list[Rule] = []
    names: set[str] = set()
    for idx, raw in enumerate(data, start=1):
        if not isinstance(raw, dict):
            raise RulesError(f"Правило №{idx}: ожидается словарь с полями name, patterns, …")
        name = str(raw.get("name") or "").strip()
        if not name:
            raise RulesError(f"Правило №{idx}: не задано поле name")
        if name in names:
            raise RulesError(f"Правило «{name}» встречается дважды")
        names.add(name)

        where = f"Правило «{name}»"
        severity_raw = str(raw.get("severity", "low")).strip().lower()
        try:
            severity = Severity(severity_raw)
        except ValueError as exc:
            raise RulesError(f"{where}: severity должен быть low или high, а не {severity_raw!r}") from exc

        patterns = _compile_list(_as_str_list(raw.get("patterns"), f"{where}, patterns"), where)
        if not patterns:
            raise RulesError(f"{where}: пустой список patterns")
        whitelist = _compile_list(_as_str_list(raw.get("whitelist"), f"{where}, whitelist"), where)

        rules.append(
            Rule(
                name=name,
                severity=severity,
                auto_delete=bool(raw.get("auto_delete", False)),
                patterns=patterns,
                whitelist=whitelist,
                enabled=bool(raw.get("enabled", True)),
            )
        )
    return rules


def load_rules(path: Path) -> list[Rule]:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise RulesError(f"Файл правил не найден: {path}") from exc
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise RulesError(f"Ошибка синтаксиса YAML в {path.name}: {exc}") from exc
    return [r for r in parse_rules(data) if r.enabled]


def _apply_whitelist(text: str, whitelist: tuple[CompiledPattern, ...]) -> str:
    for wl in whitelist:
        text = wl.by_variant.get("original", next(iter(wl.by_variant.values()))).sub(" ", text)
    return text


def match_rule(rule: Rule, text: str, normalized: NormalizedText | None = None) -> RuleMatch | None:
    if rule.whitelist:
        normalized = normalize(_apply_whitelist(text, rule.whitelist))
    elif normalized is None:
        normalized = normalize(text)

    variants = normalized.variants
    for pattern in rule.patterns:
        for variant, rx in pattern.by_variant.items():
            m = rx.search(variants[variant])
            if m:
                fragment = m.group(0).strip() or m.group(0)
                return RuleMatch(rule=rule, fragment=fragment, variant=variant, pattern=pattern.source)
    return None


def match_all(rules: list[Rule], text: str) -> list[RuleMatch]:
    normalized = normalize(text)
    matches = [m for r in rules if (m := match_rule(r, text, normalized))]
    matches.sort(key=lambda m: m.rule.severity.weight, reverse=True)
    return matches
