"""Правила: обходы «18+», ложные срабатывания, whitelist, загрузка YAML."""

from pathlib import Path

import pytest

from bot.detectors import DetectionContext, KeywordDetector, Severity
from bot.detectors.rules import RulesError, load_rules, match_all, parse_rules

# Варианты обхода, которые ДОЛЖНЫ ловиться правилом «18+».
BYPASSES = [
    "18+",
    "Заходи, тут 18+ контент",
    "1 8 +",
    "1.8+",
    "1-8-+",
    "1_8_➕",
    "18➕",
    "18 +",
    "18 плюс",
    "восемнадцать плюс",
    "ВОСЕМНАДЦАТЬ+",
    "BOCEMHAДЦATЬ ПЛЮC",            # латинские буквы вперемешку с кириллицей
    "18 plus",
    "18plus",
    "18 рlus",                     # кириллическая «р» в plus
    "eighteen plus",
    "１８＋",                       # полноширинные символы
    "⑱+",
    "¹⁸⁺",
    "𝟏𝟖+",
    "1\u200b8\u200d+",             # zero-width внутри
    "1️⃣8️⃣➕",                      # эмодзи-цифры
    "🔞 только для взрослых",
    "18+++",
    "1 8 п л ю с",
    "18\u00a0+",                   # неразрывный пробел
    "l8+",                         # буква l вместо единицы
    "XVIII+",
    "пиши в лс, 18 + фото",
]

# То, что НЕ должно срабатывать.
CLEAN = [
    "в 18:00",
    "Встречаемся в 18:00 + берите ноутбуки",
    "18 человек",
    "до 18 лет курс не продаём",
    "Мне 18, плюс у меня есть опыт",
    "У курса 18 плюсов и 2 минуса",
    "18 + 2 = 20",
    "c 2018+ года",
    "+18 градусов на улице",
    "1B+ downloads",
    "Python 3.8+",
    "Java 1.8+ ещё поддерживается",
    "Скидка 18%",
    "18-й этаж",
    "привет всем",
]


@pytest.fixture(scope="module")
def rules():
    return load_rules(Path(__file__).resolve().parent.parent / "config" / "rules.yaml")


def test_at_least_15_bypasses() -> None:
    assert len(BYPASSES) >= 15


@pytest.mark.parametrize("text", BYPASSES)
def test_18plus_bypasses_detected(rules, text: str) -> None:
    matches = match_all(rules, text)
    assert matches, f"не сработало на {text!r}"
    assert matches[0].rule.name == "18+"


@pytest.mark.parametrize("text", CLEAN)
def test_clean_texts_not_detected(rules, text: str) -> None:
    assert match_all(rules, text) == [], f"ложное срабатывание на {text!r}"


def test_whitelist_cuts_only_its_fragment(rules) -> None:
    assert match_all(rules, "Java 1.8+") == []
    matches = match_all(rules, "Java 1.8+ и ещё 18+ девочки")
    assert matches and matches[0].fragment == "18+"


def test_plain_word_pattern_is_normalized() -> None:
    rules = parse_rules({"rules": [{"name": "Казино", "patterns": ["казино"], "severity": "low"}]})
    for text in ["КАЗИНО", "kaзинo", "к а з и н о", "каааззино", "ка\u200bзино"]:
        assert match_all(rules, text), text
    assert not match_all(rules, "магазин")


def test_regex_pattern_and_severity_order() -> None:
    rules = parse_rules(
        {
            "rules": [
                {"name": "low", "patterns": ["re:ставк[аи]"], "severity": "low"},
                {"name": "high", "patterns": ["казино"], "severity": "high", "auto_delete": True},
            ]
        }
    )
    matches = match_all(rules, "Ставки и казино тут")
    assert [m.rule.name for m in matches] == ["high", "low"]
    assert matches[0].rule.auto_delete is True


def test_disabled_rule_skipped(tmp_path: Path) -> None:
    p = tmp_path / "rules.yaml"
    p.write_text('rules:\n  - name: x\n    enabled: false\n    patterns: ["abc"]\n', encoding="utf-8")
    assert load_rules(p) == []


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({"rules": [{"patterns": ["x"]}]}, "name"),
        ({"rules": [{"name": "a", "patterns": []}]}, "patterns"),
        ({"rules": [{"name": "a", "patterns": ["re:("]}]}, "регулярке"),
        ({"rules": [{"name": "a", "patterns": ["x"], "severity": "medium"}]}, "severity"),
        ({"rules": [{"name": "a", "patterns": ["x"]}, {"name": "a", "patterns": ["y"]}]}, "дважды"),
    ],
)
def test_invalid_rules(data, message: str) -> None:
    with pytest.raises(RulesError, match=message):
        parse_rules(data)


def test_broken_yaml(tmp_path: Path) -> None:
    p = tmp_path / "rules.yaml"
    p.write_text("rules: [\n", encoding="utf-8")
    with pytest.raises(RulesError, match="YAML"):
        load_rules(p)


async def test_keyword_detector_check(keyword_detector: KeywordDetector) -> None:
    ctx = DetectionContext(chat_id=1, message_id=1)
    result = await keyword_detector.check("тут 1 8 + видео", ctx)
    assert result is not None
    assert result.rule_name == "18+"
    assert result.severity is Severity.HIGH
    assert result.detector == "keyword"
    assert result.matched_fragment == "18+"
    assert await keyword_detector.check("в 18:00 встреча", ctx) is None


async def test_reload_keeps_old_rules_on_error(tmp_path: Path) -> None:
    p = tmp_path / "rules.yaml"
    p.write_text('rules:\n  - name: a\n    patterns: ["abc"]\n', encoding="utf-8")
    det = KeywordDetector(p)
    assert det.reload() == 1
    p.write_text("rules: [", encoding="utf-8")
    with pytest.raises(RulesError):
        det.reload()
    assert len(det.rules) == 1
