"""Запрещённые термины в тексте для человека (BUG-010, t2-priv): чистая функция по texts/banned_terms.txt.

Модель может написать термин из списка уровня ban — российскую реалию, которой в продукте нет (CLAUDE.md, п. 5).
`find_banned_terms(text)` находит их по списку редактора; вызывающий код заменяет такой ответ шаблоном.
Правила сравнения — как в texts/check_texts.py: word-cs / word-ci — целое слово, sub-ci — подстрока; все виды
пробелов — обычный пробел, «ё» не трогаем.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from apps.common.settings import ROOT

BANNED_FILE = ROOT / "texts" / "banned_terms.txt"
LEVELS = ("ban", "brand", "style")
MATCHES = ("word-cs", "word-ci", "sub-ci")
# Уровни, при которых ответ модели не показывается: российские реалии и названия настоящих банков.
BLOCKING = ("ban", "brand")
SPACES = re.compile("[\u00a0\u2007\u202f\u2009\u2002\u2003\u2004\u2005\u2006\u2008\u200a\u205f\u3000]")


@dataclass(frozen=True)
class BannedRule:
    level: str
    term: str
    pattern: re.Pattern[str]
    replacement: str


@dataclass(frozen=True)
class BannedHit:
    level: str  # ban | brand | style
    term: str  # как записан в списке
    found: str  # как написан в тексте
    replacement: str  # чем заменить, по словам редактора («—» — убрать)
    start: int
    end: int


@lru_cache(maxsize=2)
def load_rules(path: str = str(BANNED_FILE)) -> tuple[BannedRule, ...]:
    """Правила из списка редактора. Строка не по формату — ошибка: список проверяет и texts/check_texts.py."""
    rules: list[BannedRule] = []
    for n, raw in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split(" | ")]
        if len(parts) != 5 or parts[0] not in LEVELS or parts[2] not in MATCHES:
            raise ValueError(f"{Path(path).name}:{n}: строка не по формату «уровень | термин | сравнение | замена | …»")
        level, term, match, replacement, _note = parts
        escaped = re.escape(term)
        pattern = rf"(?<!\w){escaped}(?!\w)" if match.startswith("word") else escaped
        flags = re.IGNORECASE if match.endswith("ci") else 0
        rules.append(BannedRule(level, term, re.compile(pattern, flags), replacement))
    return tuple(rules)


def find_banned_terms(text: str | None, levels: tuple[str, ...] = LEVELS) -> list[BannedHit]:
    """Все вхождения запрещённых терминов нужных уровней, по порядку в тексте."""
    if not text:
        return []
    norm = SPACES.sub(" ", text)  # замена один к одному: позиции совпадают с исходным текстом
    hits = [
        BannedHit(rule.level, rule.term, m.group(0), rule.replacement, m.start(), m.end())
        for rule in load_rules()
        if rule.level in levels
        for m in rule.pattern.finditer(norm)
    ]
    return sorted(hits, key=lambda h: (h.start, -h.end))


def has_blocking_terms(text: str | None) -> bool:
    """Есть ли термин, из-за которого ответ модели заменяется шаблоном (ban, brand); style — только предупреждение."""
    return bool(find_banned_terms(text, BLOCKING))
