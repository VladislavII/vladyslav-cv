import pytest

from bot.detectors.normalizer import (
    collapse_repeats,
    join_spaced_chars,
    normalize,
    strip_invisible,
    to_cyrillic,
    to_latin,
)


def test_nfkc_fullwidth_and_circled() -> None:
    assert normalize("１８＋").cyr == "18+"
    assert normalize("⑱+").cyr == "18+"
    assert normalize("¹⁸⁺").cyr == "18+"
    assert normalize("𝟏𝟖+").cyr == "18+"


def test_lowercase() -> None:
    assert normalize("ПРИВЕТ").cyr == "привет"


def test_zero_width_removed() -> None:
    assert strip_invisible("1\u200b8\u200c\u200d\u2060\ufeff+") == "18+"
    assert normalize("п\u00adо\u200bрно").cyr == "порно"


def test_keycap_emoji_digits() -> None:
    assert normalize("1️⃣8️⃣➕").cyr == "18+"


def test_whitespace_variants_become_space() -> None:
    assert normalize("a\u00a0\u2003\tb").lat == "a b"


def test_homoglyphs_to_cyrillic() -> None:
    # латинские a, o, p, c, e, x, B, H, M, T
    assert to_cyrillic("paccxod") == "рассхоd"
    assert normalize("ВОСЕМНАДЦАТЬ").cyr == normalize("BOCEMHAДЦATЬ").cyr


def test_homoglyphs_to_latin() -> None:
    # кириллические р, о, с
    assert to_latin("рlus") == "plus"
    assert to_latin("саsinо") == "casino"


def test_greek_lookalikes() -> None:
    assert normalize("καzinο").lat == "kazino"


def test_join_spaced_chars() -> None:
    assert join_spaced_chars("1 8 +") == "18+"
    assert join_spaced_chars("к.а.з.и.н.о") == "казино"
    assert join_spaced_chars("смотри 1-8-+ тут") == "смотри 18+ тут"


def test_join_needs_three_chars() -> None:
    assert join_spaced_chars("я и ты") == "я и ты"


def test_join_does_not_touch_time() -> None:
    assert join_spaced_chars("в 18:00") == "в 18:00"


def test_collapse_repeats_keeps_digits() -> None:
    assert collapse_repeats("пооооррно!!!") == "порно!"
    assert collapse_repeats("18+++") == "18+"
    assert collapse_repeats("1888 год") == "1888 год"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("восемнадцать плюс", "18 +"),
        ("Восемнадцати", "18"),
        ("18 плюс", "18 +"),
    ],
)
def test_number_words_cyr(text: str, expected: str) -> None:
    assert normalize(text).cyr == expected


@pytest.mark.parametrize(("text", "expected"), [("eighteen plus", "18 +"), ("18plus", "18+"), ("18 PLUS", "18 +")])
def test_number_words_lat(text: str, expected: str) -> None:
    assert normalize(text).lat == expected


def test_plus_inside_word_not_replaced() -> None:
    assert "плюсов" in normalize("18 плюсов").cyr
    assert "surplus" in normalize("surplus").lat


def test_emoji_18() -> None:
    assert normalize("🔞").cyr == "18+"


def test_original_is_preserved_lowercased() -> None:
    n = normalize("Java 1.8+")
    assert n.original == "java 1.8+"
