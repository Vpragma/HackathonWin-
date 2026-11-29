"""Совпадение названия контрагента со словами человека: что банк нашёл и что помощник готов принять.

Банк ищет по-своему и может вернуть «уверенное» совпадение по одному общему слову: на «Отдел ФСЗН Ленинского
района г. Минск» — инспекцию МНС того же района. Платёж не тому получателю хуже, чем лишний вопрос, поэтому
слой доступа отбрасывает совпадения, которые противоречат словам человека:

- аббревиатура из запроса (ФСЗН, ИМНС) обязана быть в названии или коротком названии найденного;
- совпадение только по общим словам («район», «Минск», «отдел», «инспекция») — не совпадение.

Совпадения по УНП и счёту не трогаем: это точные реквизиты.
"""

from __future__ import annotations

import re
from typing import Any

LEGAL_FORMS = {"ООО", "ОАО", "ЗАО", "ЧУП", "ОДО", "ЧТУП", "СООО", "УНП", "BYN", "ЕРИП", "IBAN"}
GENERIC_STEMS = (
    "район",
    "город",
    "минск",
    "област",
    "отдел",
    "инспекц",
    "управлен",
    "филиал",
    "республик",
    "беларус",
    "компани",
    "фирм",
    "банк",
)
ABBR_RE = re.compile(r"(?<![A-Za-zА-Яа-яЁё])[A-ZА-ЯЁ]{3,6}(?![A-Za-zА-Яа-яЁё])")
WORD_RE = re.compile(r"[a-zа-я0-9]+")
SKIP_WORDS = {"ооо", "оао", "зао", "чуп", "одо", "для", "при", "под", "над", "или"}


def _low(text: str) -> str:
    return (text or "").lower().replace("ё", "е")


def _stem(word: str) -> str:
    return word[:-2] if len(word) > 6 else word[:-1] if len(word) > 4 else word


def abbreviations(text: str) -> list[str]:
    """Аббревиатуры в словах человека: «ФСЗН», «ИМНС». Правовые формы и «УНП» — не в счёт."""
    return [a for a in ABBR_RE.findall(text or "") if a not in LEGAL_FORMS]


def agrees(query: str, name: str, short_name: str = "") -> bool:
    """Название не противоречит запросу. Запрос — слова человека (или модели), название — данные банка."""
    haystack = _low(f"{name} {short_name}")
    for abbr in abbreviations(query):
        if _low(abbr) not in haystack:
            return False
    name_words = [w for w in WORD_RE.findall(haystack) if len(w) >= 3]
    hits = [
        w
        for w in WORD_RE.findall(_low(query))
        if len(w) >= 3
        and w not in SKIP_WORDS
        and any(n.startswith(_stem(w)) or w.startswith(_stem(n)) for n in name_words)
    ]
    return not (hits and all(any(w.startswith(g) for g in GENERIC_STEMS) for w in hits))


def refine_matches(query: str, matches: Any) -> Any:
    """Оставить только те совпадения по названию, которые не противоречат запросу."""
    if not isinstance(matches, list) or not query:
        return matches
    kept = []
    for m in matches:
        cp = getattr(m, "counterparty", None)
        if cp is None or getattr(m, "matched_by", "name") in ("unp", "iban"):
            kept.append(m)
        elif agrees(query, cp.name, getattr(cp, "short_name", "") or ""):
            kept.append(m)
    return kept
