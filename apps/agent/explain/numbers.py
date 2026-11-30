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


CURRENCY_AFTER_RE = re.compile(r"\s*(?:BYN|USD|EUR|руб|бел)", re.IGNORECASE)


def exact_values(facts: list[Fact]) -> set[Decimal]:
    """Числа фактов целиком — без кусков: из «187,42» это 187,42, а не 187 и 42. С ними сверяются деньги."""
    out: set[Decimal] = set()
    for f in facts:
        for source in (f.raw, f.value):
            stripped = ISO_DATE_RE.sub(" ", DATE_RE.sub(" ", normalize_spaces(source)))
            whole = _dec(stripped.strip())
            if whole is not None:
                out.add(whole)
            for m in NUMBER_RE.finditer(stripped):
                n = _dec(m.group(0))
                if n is not None:
                    out.add(n)
    return out


# «01.11», «25.11» — дата без года: так её пишут человек и модель, сверяется по дню и месяцу
SHORT_DATE_RE = re.compile(r"(?<![\d.,])(\d{1,2})\.(\d{1,2})(?![\d]|\.\d)")


def unverified_numbers(text: str, facts: list[Fact], extra: set[Decimal] | None = None) -> list[str]:
    """Числа и даты из текста, которых нет среди фактов. Пустой список — сверка прошла.

    `extra` — числа из журнала этого запроса, которые не стали фактами ответа: суммы, названные самим человеком
    в реплике, и номера документов этого разговора, которые банк вернул в прошлых ходах (модель видит их в
    подсказке). Остальное — только факты.
    """
    if not text:
        return []
    numbers, dates = allowed_values(facts)
    exact = exact_values(facts) | (extra or set())
    numbers |= extra or set()
    body = LABEL_RE.sub(" ", normalize_spaces(text))
    bad: list[str] = []
    for raw, d in _dates_in(body):
        if d is None or d not in dates:
            bad.append(raw)
    body = ISO_DATE_RE.sub(" ", DATE_RE.sub(" ", body))
    day_months = {(d.day, d.month) for d in dates}

    def short_date(m: re.Match[str]) -> str:
        day, month = int(m.group(1)), int(m.group(2))
        return " " if 1 <= month <= 12 and (day, month) in day_months else m.group(0)

    body = SHORT_DATE_RE.sub(short_date, body)
    for m in NUMBER_RE.finditer(body):
        n = _dec(m.group(0))
        money = m.group(2) is not None or CURRENCY_AFTER_RE.match(body, m.end()) is not None
        if n is None or n not in (exact if money else numbers):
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


# --- формат сумм в тексте модели: только как у фактов, «4 870,40» (Р-23) ------------------------------------
RAW_AMOUNT_RE = re.compile(r"(?<![\d.,])(?:\d{4,}[.,]\d{2}|\d{1,3}\.\d{2})(?![\d])")


def misformatted_amounts(text: str) -> list[str]:
    """Суммы в машинной записи («4870.40», «800.00»): человек видит такие числа только в формате «4 870,40»."""
    body = ISO_DATE_RE.sub(" ", DATE_RE.sub(" ", normalize_spaces(text or "")))
    return RAW_AMOUNT_RE.findall(body)


# --- утверждения о статусе документа: только если это есть в фактах хода --------------------------------------
CLAIMS: list[tuple[re.Pattern[str], frozenset[str]]] = [
    (
        re.compile(r"(?<!не )(?<!не\s)\b(подписал\w*|подписан\w*)", re.IGNORECASE),
        frozenset({"SIGNED", "ACCEPTED", "EXECUTED"}),
    ),
    (re.compile(r"(?<!не )\b(отменил\w*|отмен[её]н\w*)", re.IGNORECASE), frozenset({"CANCELLED"})),
    (
        # «списано», «списания», «оплачен» (о счёте), «переведено» — слова выписки и списка счетов, а не рассказ
        # о платеже: их здесь нет. О документе: «исполнен», «проведён», «оплатил», «отправил», «перевёл».
        re.compile(
            r"(?<!не )\b(исполн[её]н\w*|исполнил\w*|провед[её]н\w*|провёл|провел"
            r"|оплатил\w*|отправил\w*|перев[её]л(?![а-яё])|перевел[аи](?![а-яё])|деньги ушли|ушли деньги)",
            re.IGNORECASE,
        ),
        frozenset({"EXECUTED", "ACCEPTED"}),
    ),
]


def unverified_claims(text: str, facts: list[Fact]) -> list[str]:
    """«Подписал», «отменил», «исполнен» — только если в фактах хода есть такой статус документа."""
    statuses = {f.raw for f in facts if f.raw and f.raw.isupper()}
    bad: list[str] = []
    for rx, allowed in CLAIMS:
        for m in rx.finditer(text or ""):
            if not statuses & allowed:
                bad.append(m.group(0))
    return bad


# --- числа прописью: «восемьсот рублей» сверяется как 800 ----------------------------------------------------
UNITS = {
    "ноль": 0, "один": 1, "одна": 1, "одно": 1, "два": 2, "две": 2, "три": 3, "четыре": 4, "пять": 5, "шесть": 6,
    "семь": 7, "восемь": 8, "девять": 9, "десять": 10, "одиннадцать": 11, "двенадцать": 12, "тринадцать": 13,
    "четырнадцать": 14, "пятнадцать": 15, "шестнадцать": 16, "семнадцать": 17, "восемнадцать": 18,
    "девятнадцать": 19, "двадцать": 20, "тридцать": 30, "сорок": 40, "пятьдесят": 50, "шестьдесят": 60,
    "семьдесят": 70, "восемьдесят": 80, "девяносто": 90, "сто": 100, "двести": 200, "триста": 300,
    "четыреста": 400, "пятьсот": 500, "шестьсот": 600, "семьсот": 700, "восемьсот": 800, "девятьсот": 900,
    "двухсот": 200, "трехсот": 300, "четырехсот": 400, "пятисот": 500, "шестисот": 600, "семисот": 700,
    "восьмисот": 800, "девятисот": 900, "ста": 100,
}  # fmt: skip
SCALES = {"тысяча": 1000, "тысячи": 1000, "тысяч": 1000, "тысячу": 1000, "тыща": 1000, "тыщи": 1000,
          "тыщ": 1000, "тыщу": 1000, "миллион": 1_000_000,
          "миллиона": 1_000_000, "миллионов": 1_000_000}  # fmt: skip
WORD_RE = re.compile(r"[а-яё]+", re.IGNORECASE)


def word_numbers(text: str) -> list[tuple[str, Decimal]]:
    """Числа, записанные словами. Одиночные слова меньше десяти не считаются: «один из счетов» — не сумма."""
    out: list[tuple[str, Decimal]] = []
    words = [(m.group(0), m.group(0).lower().replace("ё", "е")) for m in WORD_RE.finditer(text or "")]
    i = 0
    while i < len(words):
        if words[i][1] not in UNITS and words[i][1] not in SCALES:
            i += 1
            continue
        total, current, span = 0, 0, []
        while i < len(words) and (words[i][1] in UNITS or words[i][1] in SCALES):
            w = words[i][1]
            if w in UNITS:
                current += UNITS[w]
            else:
                total += max(current, 1) * SCALES[w]
                current = 0
            span.append(words[i][0])
            i += 1
        value = total + current
        if value >= 10 or len(span) > 1:
            out.append((" ".join(span), Decimal(value)))
    return out


def unverified_word_numbers(text: str, facts: list[Fact]) -> list[str]:
    numbers, _ = allowed_values(facts)
    return [raw for raw, value in word_numbers(text) if value not in numbers]


# --- суммы в тексте модели — в принятом виде «2 000,00 BYN» (класс К8 разбора корпуса 29.11) -----------------
# Модель пишет «2000 BYN», «500 USD», «800 рублей», «1 250 руб.». Числа сверены с фактами (Р-17); здесь
# меняется только запись: разряды, копейки, код валюты. Белорусский рубль — «BYN». Машинная запись с точкой
# («4870.40») не переписывается: это сырое значение из данных, такой текст отвергает проверка формата (Р-23, E-27).
_CURRENCY_WORDS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"BYN|бел\.?\s*руб(?:лей|ля|ль)?\.?|руб(?:лей|ля|ль)?\.?|р\.(?!\w)", re.IGNORECASE), "BYN"),
    (re.compile(r"USD|долл(?:аров|ара|ар)?\.?|\$", re.IGNORECASE), "USD"),
    (re.compile(r"EUR|евро|€", re.IGNORECASE), "EUR"),
]
_MONEY_IN_TEXT_RE = re.compile(
    r"(?<![\w.,])(?P<num>\d{1,3}(?:[   ]\d{3})+|\d+)(?:[.,](?P<frac>\d{1,2}))?(?![\w.,]\d)"
    r"(?P<gap>[   ]?)"
    r"(?P<cur>BYN|USD|EUR|бел\.?\s*руб(?:лей|ля|ль)?\.?|руб(?:лей|ля|ль)?\.?|р\.(?!\w)|долл(?:аров|ара|ар)?\.?|евро)"
    r"(?![а-яёa-z])",
    re.IGNORECASE,
)


def normalize_amounts(text: str) -> str:
    """«2000 BYN» → «2 000,00 BYN», «500 USD» → «500,00 USD», «800 рублей» → «800,00 BYN»."""
    from apps.common.money import format_money

    def fix(m: re.Match[str]) -> str:
        if m.group("frac") is not None and m.string[m.start("frac") - 1] == ".":
            return m.group(0)  # «4870.40» — машинная запись: её отвергает misformatted_amounts
        digits = re.sub(r"[   ]", "", m.group("num"))
        if len(digits) > 12:
            return m.group(0)
        frac = (m.group("frac") or "").ljust(2, "0")
        value = _dec(f"{digits}.{frac}" if frac else digits)
        if value is None:
            return m.group(0)
        cur = m.group("cur").strip()
        code = next((c for rx, c in _CURRENCY_WORDS if rx.fullmatch(cur)), None)
        if code is None:
            return m.group(0)
        out = format_money(value, code)
        # «…800 руб.» в конце предложения: точка сокращения была и точкой предложения — её оставляем
        rest = m.string[m.end() :]
        if cur.endswith(".") and (not rest.strip() or rest.lstrip()[:1].isupper() or rest.startswith(chr(10))):
            out += "."
        return out

    return _MONEY_IN_TEXT_RE.sub(fix, text or "")
