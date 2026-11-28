"""Сверка чисел (Р-17): каждое число в тексте ответа обязано совпасть с фактом из журнала запроса.

Не совпало — текст модели не показывается, итог собирается из шаблона кодом. Здесь же — разбиение итога
на куски и ссылки на факты (`summary_parts`, Р-18): каждая цифра в ответе кликабельна.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation

from apps.agent.privacy.labeler import LABEL_RE
from apps.common.agent_response import Fact, SummaryPart
from apps.common.money import normalize_spaces

DATE_RE = re.compile(r"(?<!\d)(\d{1,2})\.(\d{1,2})\.(\d{4})(?!\d)")
ISO_DATE_RE = re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)")
# «1 250,00», «1250.50», «800», «0,1»; разряды — обычным или неразрывным пробелом
NUMBER_RE = re.compile(r"(?<![\w.,])(\d{1,3}(?:[   ]\d{3})+|\d+)(?:[.,](\d+))?(?![\w])")


def _dec(text: str) -> Decimal | None:
    clean = normalize_spaces(text).replace(" ", "").replace(",", ".")
    try:
        return Decimal(clean)
    except (InvalidOperation, ValueError):
        return None


def _dates_in(text: str) -> list[tuple[str, date | None]]:
    out: list[tuple[str, date | None]] = []
    for m in DATE_RE.finditer(text):
        try:
            out.append((m.group(0), date(int(m.group(3)), int(m.group(2)), int(m.group(1)))))
        except ValueError:
            out.append((m.group(0), None))
    for m in ISO_DATE_RE.finditer(text):
        try:
            out.append((m.group(0), date(int(m.group(1)), int(m.group(2)), int(m.group(3)))))
        except ValueError:
            out.append((m.group(0), None))
    return out


def allowed_values(facts: list[Fact]) -> tuple[set[Decimal], set[date]]:
    numbers: set[Decimal] = set()
    dates: set[date] = set()
    for f in facts:
        for source in (f.raw, f.value):
            for _, d in _dates_in(source):
                if d is not None:
                    dates.add(d)
            stripped = ISO_DATE_RE.sub(" ", DATE_RE.sub(" ", normalize_spaces(source)))
            whole = _dec(stripped.strip())
            if whole is not None:
                numbers.add(whole)
            for m in NUMBER_RE.finditer(stripped):
                n = _dec(m.group(0))
                if n is not None:
                    numbers.add(n)
            for digits in re.findall(r"\d+", stripped):
                numbers.add(Decimal(digits))
    return numbers, dates


def unverified_numbers(text: str, facts: list[Fact]) -> list[str]:
    """Числа и даты из текста, которых нет среди фактов. Пустой список — сверка прошла."""
    if not text:
        return []
    numbers, dates = allowed_values(facts)
    body = LABEL_RE.sub(" ", normalize_spaces(text))
    bad: list[str] = []
    for raw, d in _dates_in(body):
        if d is None or d not in dates:
            bad.append(raw)
    body = ISO_DATE_RE.sub(" ", DATE_RE.sub(" ", body))
    for m in NUMBER_RE.finditer(body):
        n = _dec(m.group(0))
        if n is None or n not in numbers:
            bad.append(m.group(0))
    return bad


def summary_parts(text: str, facts: list[Fact]) -> list[SummaryPart]:
    """Текст → куски и ссылки на факты. Ищутся показанные значения фактов-чисел и дат."""
    if not text:
        return []
    candidates: list[tuple[str, str]] = []
    for f in facts:
        if f.kind in ("money", "date", "count", "rate", "percent") and f.value:
            candidates.append((normalize_spaces(f.value), f.id))
            if f.kind == "money" and f.unit:
                candidates.append((normalize_spaces(f"{f.value} {f.unit}"), f.id))
    candidates.sort(key=lambda c: -len(c[0]))
    norm = normalize_spaces(text)
    spans: list[tuple[int, int, str]] = []
    for value, fact_id in candidates:
        start = 0
        while True:
            idx = norm.find(value, start)
            if idx < 0:
                break
            end = idx + len(value)
            before_ok = idx == 0 or not (norm[idx - 1].isdigit() or norm[idx - 1] in ",.")
            after_ok = end >= len(norm) or not norm[end].isdigit()
            overlap = any(not (end <= s or idx >= e) for s, e, _ in spans)
            if before_ok and after_ok and not overlap:
                spans.append((idx, end, fact_id))
            start = end
    spans.sort()
    parts: list[SummaryPart] = []
    pos = 0
    for s, e, fact_id in spans:
        if s > pos:
            parts.append(SummaryPart(text=text[pos:s]))
        parts.append(SummaryPart(text=text[s:e], fact_id=fact_id))
        pos = e
    if pos < len(text):
        parts.append(SummaryPart(text=text[pos:]))
    return parts
