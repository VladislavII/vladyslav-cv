"""Нормализация текста против обхода фильтров.

Из одного сообщения строятся три варианта, и правила проверяются по каждому:

* original — исходный текст в нижнем регистре (без других изменений);
* cyr — нормализованный текст, латинские «двойники» заменены на кириллицу;
* lat — нормализованный текст, кириллические «двойники» заменены на латиницу.

Шаги нормализации (в этом порядке):

1. Unicode NFKC: полноширинные «１８＋», «⑱», «¹⁸⁺», «𝟏𝟖» превращаются в обычные «18+».
2. Нижний регистр.
3. Удаление невидимых символов: zero-width, soft hyphen, variation selectors,
   комбинируемые знаки (keycap «1️⃣» → «1», подчёркивания «1̲8̲» → «18»).
   Все виды пробелов приводятся к обычному пробелу.
4. Замена символов: «➕ ✚ ⊕» → «+», «🔞» → «18+», «ё» → «е».
5. Греческие и латинские/кириллические двойники (a/а, e/е, o/о, p/р, c/с, x/х, …).
6. Склейка одиночных символов, разделённых пробелами и знаками: «1 8 +», «1.8+»,
   «1-8-+», «к а з и н о» → «18+», «казино» (только цепочки из 3+ символов).
7. Схлопывание повторов (кроме цифр): «18+++» → «18+», «пооорно» → «порно».
8. Числа и слова: «восемнадцать» → «18», «eighteen» → «18», «плюс»/«plus» → «+».
9. Повторная склейка (для «1 8 плюс» → «1 8 +» → «18+») и сжатие пробелов.

Цифры не схлопываются (иначе «188» стал бы «18»), двоеточие и проценты не считаются
разделителями — поэтому «18:00» и «18%» не превращаются ни во что лишнее.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

# ---------------------------------------------------------------- таблицы

# Невидимые символы, которые не входят в категории Cf/Mn/Me.
_EXTRA_INVISIBLE = {
    "\u115f", "\u1160", "\u3164", "\uffa0",  # hangul fillers (выглядят как пустота)
    "\u2800",                                # braille blank
}

_SYMBOLS = {
    "➕": "+", "✚": "+", "✛": "+", "✜": "+", "✙": "+", "⊕": "+", "⨁": "+", "∔": "+",
    "🞡": "+", "🞢": "+", "🞣": "+", "🞤": "+", "🞥": "+", "🞦": "+", "🞧": "+",
    "🔞": " 18+ ",
    "ё": "е",
}

_GREEK_TO_LAT = {
    "α": "a", "β": "b", "ε": "e", "η": "n", "ι": "i", "κ": "k", "ν": "v", "ο": "o",
    "ρ": "p", "τ": "t", "υ": "u", "χ": "x", "ω": "w", "μ": "m",
}

# Латинские буквы, которые выглядят как кириллические (с учётом заглавных: B→В, H→Н, M→М, T→Т).
_LAT_TO_CYR = {
    "a": "а", "b": "в", "c": "с", "e": "е", "h": "н", "k": "к", "m": "м",
    "o": "о", "p": "р", "t": "т", "x": "х", "y": "у",
}

# Кириллические буквы, которые выглядят как латинские (включая украинские/македонские).
_CYR_TO_LAT = {
    "а": "a", "в": "b", "с": "c", "е": "e", "н": "h", "к": "k", "м": "m",
    "о": "o", "р": "p", "т": "t", "х": "x", "у": "y",
    "і": "i", "ї": "i", "ј": "j", "ѕ": "s", "ԁ": "d", "ԛ": "q", "ԝ": "w", "ӏ": "l", "һ": "h",
}

def _compose(first: dict[str, str], second: dict[str, str]) -> dict[str, str]:
    """Греческие → латиница → кириллица одной таблицей."""
    out = dict(second)
    for g, lat in first.items():
        out[g] = second.get(lat, lat)
    return out


_TABLE_CYR = str.maketrans(_compose(_GREEK_TO_LAT, _LAT_TO_CYR))
_TABLE_LAT = str.maketrans({**_GREEK_TO_LAT, **_CYR_TO_LAT})

# Разделители, которые вставляют между буквами/цифрами, чтобы обойти фильтр.
# Двоеточие и % сюда намеренно не входят («18:00», «18%»).
_SEP_ONLY = re.compile(r"[\s.,\-_*·•|/\\~'\"`^]*")
_TOKEN = re.compile(r"[^\W_]+|\+")
_REPEATS = re.compile(r"(\D)\1+")
_SPACES = re.compile(r"\s+")

_L = "a-zа-я"  # «буква» для границ слов в обоих алфавитах

_WORDS_CYR = [
    (re.compile(r"восемнадцат[а-я]*"), "18"),
    (re.compile(rf"(?<![{_L}])плюс(?![{_L}])"), "+"),
]
_WORDS_LAT = [
    (re.compile(r"eighte{0,2}n(?:th)?"), "18"),
    (re.compile(r"vosemn[a-z]*"), "18"),
    (re.compile(rf"(?<![{_L}])plus(?![{_L}])"), "+"),
]

VARIANT_LABELS = {
    "original": "исходный текст",
    "cyr": "нормализованный (кириллица)",
    "lat": "нормализованный (латиница)",
}


@dataclass(frozen=True)
class NormalizedText:
    original: str
    cyr: str
    lat: str

    @property
    def variants(self) -> dict[str, str]:
        return {"original": self.original, "cyr": self.cyr, "lat": self.lat}


# ---------------------------------------------------------------- шаги


def strip_invisible(text: str) -> str:
    out: list[str] = []
    for ch in text:
        if ch in _EXTRA_INVISIBLE:
            continue
        cat = unicodedata.category(ch)
        if cat in ("Cf", "Mn", "Me"):
            continue
        if cat == "Cc" or cat.startswith("Z"):
            out.append(" ")
            continue
        out.append(ch)
    return "".join(out)


def replace_symbols(text: str) -> str:
    for src, dst in _SYMBOLS.items():
        if src in text:
            text = text.replace(src, dst)
    return text


def join_spaced_chars(text: str, min_len: int = 3) -> str:
    """Склеить цепочки одиночных символов: «1 8 +» → «18+», «к.а.з.и.н.о» → «казино»."""
    tokens = list(_TOKEN.finditer(text))
    if len(tokens) < min_len:
        return text
    out: list[str] = []
    pos = 0
    i = 0
    while i < len(tokens):
        j = i
        if len(tokens[i].group()) == 1:
            while (
                j + 1 < len(tokens)
                and len(tokens[j + 1].group()) == 1
                and _SEP_ONLY.fullmatch(text, tokens[j].end(), tokens[j + 1].start())
            ):
                j += 1
        if j - i + 1 >= min_len:
            out.append(text[pos : tokens[i].start()])
            out.append("".join(t.group() for t in tokens[i : j + 1]))
            pos = tokens[j].end()
        i = j + 1
    out.append(text[pos:])
    return "".join(out)


def collapse_repeats(text: str) -> str:
    """Схлопнуть повторы любых символов, кроме цифр."""
    return _REPEATS.sub(r"\1", text)


def _replace_words(text: str, rules: list[tuple[re.Pattern[str], str]]) -> str:
    for pattern, repl in rules:
        text = pattern.sub(repl, text)
    return text


def base_normalize(text: str) -> str:
    """Общие шаги для обоих вариантов (до замены двойников)."""
    text = unicodedata.normalize("NFKC", text)
    text = text.lower()
    text = strip_invisible(text)
    text = replace_symbols(text)
    # NFKC ещё раз: после удаления комбинируемых знаков могли появиться новые составные формы.
    return unicodedata.normalize("NFKC", text)


def _finish(text: str, words: list[tuple[re.Pattern[str], str]]) -> str:
    text = join_spaced_chars(text)
    text = collapse_repeats(text)
    text = _replace_words(text, words)
    text = join_spaced_chars(text)
    text = collapse_repeats(text)
    return _SPACES.sub(" ", text).strip()


def to_cyrillic(text: str) -> str:
    return text.translate(_TABLE_CYR)


def to_latin(text: str) -> str:
    return text.translate(_TABLE_LAT)


def normalize(text: str) -> NormalizedText:
    base = base_normalize(text)
    return NormalizedText(
        original=text.lower(),
        cyr=_finish(to_cyrillic(base), _WORDS_CYR),
        lat=_finish(to_latin(base), _WORDS_LAT),
    )
