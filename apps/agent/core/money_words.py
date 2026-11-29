"""Суммы словами человека (docs/13, раздел 2): «две с половиной тысячи», «тыщу двести», «полторы тыщи»,
«2,5 тыс», «1.5к», «восемьсот», «800 рублей 50 копеек», «косарь», «пятихатку»; по-русски и по-белорусски.

Разбор — код до модели: модель получает реплику, где сумма уже записана цифрами, а человек видит в
«Предположил», что понято из слов. Деньги — только Decimal.

Решения:
- одиночное слово меньше десяти («один из счетов», «две карты») суммой не считается;
- «полторы», «с половиной» — только при множителе («тысячи») или рядом со словом о деньгах;
- число перед словами о времени и штуках («два дня», «пять раз», «25-го числа») — не сумма.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

UNITS: dict[str, int] = {
    # русский
    "ноль": 0, "один": 1, "одна": 1, "одну": 1, "одно": 1, "два": 2, "две": 2, "три": 3, "четыре": 4,
    "пять": 5, "шесть": 6, "семь": 7, "восемь": 8, "девять": 9,
    "десять": 10, "одиннадцать": 11, "двенадцать": 12, "тринадцать": 13, "четырнадцать": 14, "пятнадцать": 15,
    "шестнадцать": 16, "семнадцать": 17, "восемнадцать": 18, "девятнадцать": 19,
    # белорусский
    "адзін": 1, "адна": 1, "адну": 1, "дзве": 2, "дзва": 2, "тры": 3, "чатыры": 4, "пяць": 5, "шэсць": 6,
    "сем": 7, "восем": 8, "дзевяць": 9, "дзесяць": 10,
}  # fmt: skip
TENS: dict[str, int] = {
    "двадцать": 20, "тридцать": 30, "сорок": 40, "пятьдесят": 50, "шестьдесят": 60, "семьдесят": 70,
    "восемьдесят": 80, "девяносто": 90,
    "дваццаць": 20, "трыццаць": 30, "сорак": 40, "пяцьдзесят": 50, "шэсцьдзесят": 60, "семдзесят": 70,
    "восемдзесят": 80, "дзевяноста": 90,
}  # fmt: skip
HUNDREDS: dict[str, int] = {
    "сто": 100, "двести": 200, "триста": 300, "четыреста": 400, "пятьсот": 500, "шестьсот": 600,
    "семьсот": 700, "восемьсот": 800, "девятьсот": 900,
    "дзвесце": 200, "трыста": 300, "чатырыста": 400, "пяцьсот": 500, "шэсцьсот": 600, "семсот": 700,
    "восемсот": 800, "дзевяцьсот": 900,
}  # fmt: skip
THOUSAND_WORDS = frozenset(
    {"тысяча", "тысячи", "тысяч", "тысячу", "тыща", "тыщи", "тыщ", "тыщу", "тыс", "тысячы", "тысячай"}
)
HALF_WORDS = {"полторы": Decimal("1.5"), "полтора": Decimal("1.5"), "паўтары": Decimal("1.5")}
SLANG: dict[str, int] = {
    "косарь": 1000, "косаря": 1000, "косарей": 1000, "штука": 1000, "штуку": 1000,
    "пятихатка": 500, "пятихатку": 500, "пятисотка": 500, "пятисотку": 500, "полтысячи": 500,
    "сотка": 100, "сотку": 100, "сотня": 100, "сотню": 100, "полтинник": 50, "полтос": 50,
    "двадцатку": 20, "десятку": 10, "червонец": 10,
}  # fmt: skip

# Что идёт сразу после числа и значит, что это не деньги
NOT_MONEY_NEXT = re.compile(
    r"\s*(?:-?(?:го|е|й)\s+)?(?:дн|ден|сут|недел|месяц|мес\b|год|лет|раз|час|минут|числ|процент|%|штук(?!а\b|у\b)|"
    r"человек|сотрудник|карт|сч[её]т(?:а|ов)\b|операц|позиц|пункт|шаг)",
    re.IGNORECASE,
)
MONEY_NEXT = re.compile(r"\s*(?:бел\w*\.?\s*)?(?:рубл|руб|р\.|р(?![а-яё])|byn|бун)", re.IGNORECASE)
KOPECKS = re.compile(r"\s*(?:рубл\w*|руб\.?|р\.?)\s+(?P<kop>\d{1,2})\s*(?:копе\w*|коп\.?)(?![а-яё])", re.IGNORECASE)

TOKEN_RE = re.compile(r"\d+(?:[.,]\d+)?|[а-яёіўa-z]+", re.IGNORECASE)


@dataclass(frozen=True)
class Found:
    start: int
    end: int
    text: str
    value: Decimal
    words: bool  # записано словами (а не только цифрами с «к» или «тыс»)


def _norm(word: str) -> str:
    return word.lower().replace("ё", "е")


def _num(token: str) -> Decimal | None:
    try:
        return Decimal(token.replace(",", "."))
    except InvalidOperation:
        return None


def find_amounts(text: str) -> list[Found]:
    """Все суммы словами и сокращениями («2 тыс», «1.5к»); голые числа цифрами сюда не входят."""
    tokens = [(m.start(), m.end(), m.group(0)) for m in TOKEN_RE.finditer(text or "")]
    out: list[Found] = []
    i = 0
    while i < len(tokens):
        found = _parse_at(text, tokens, i)
        if found is None:
            i += 1
            continue
        item, nxt = found
        out.append(item)
        i = nxt
    return out


def _parse_at(text: str, tokens: list[tuple[int, int, str]], i: int) -> tuple[Found, int] | None:
    start = tokens[i][0]
    w0 = _norm(tokens[i][2])

    # жаргон: «косарь», «пятихатку»
    if w0 in SLANG:
        end = tokens[i][1]
        return Found(start, end, text[start:end], Decimal(SLANG[w0]), True), i + 1

    # «полторы тысячи», «паўтары тысячы»
    if w0 in HALF_WORDS:
        if i + 1 < len(tokens) and _norm(tokens[i + 1][2]) in THOUSAND_WORDS:
            end = tokens[i + 1][1]
            value = HALF_WORDS[w0] * 1000
            return _with_tail(text, tokens, i + 2, Found(start, end, text[start:end], value, True))
        return None

    # «1.5к», «2к»: «к» вплотную к числу
    if (
        tokens[i][2][0].isdigit()
        and i + 1 < len(tokens)
        and _norm(tokens[i + 1][2]) in {"к", "k"}
        and tokens[i][1] == tokens[i + 1][0]
    ):
        value = _num(tokens[i][2])
        if value is None:
            return None
        end = tokens[i + 1][1]
        return _with_tail(text, tokens, i + 2, Found(start, end, text[start:end], value * 1000, False))
    # «2 тыс», «2,5 тысячи», «2 тыс. 500»
    if tokens[i][2][0].isdigit():
        if i + 1 < len(tokens) and _norm(tokens[i + 1][2]) in THOUSAND_WORDS and _gap_ok(text, tokens, i):
            value = _num(tokens[i][2])
            if value is None:
                return None
            j = i + 2
            # «2 тыс. 500» → 2500
            end = tokens[i + 1][1]
            if j < len(tokens) and tokens[j][2].isdigit() and len(tokens[j][2]) <= 3 and _gap_ok(text, tokens, j - 1):
                value = value * 1000 + Decimal(tokens[j][2])
                end = tokens[j][1]
                j += 1
            else:
                value = value * 1000
            return _with_tail(text, tokens, j, Found(start, end, text[start:end], value, False))
        return None

    # числа словами: «две с половиной тысячи», «тыщу двести», «тысяча двести пятьдесят», «восемьсот»
    j = i
    total = Decimal(0)
    current = Decimal(0)
    seen = 0
    half = False
    end = start
    while j < len(tokens):
        w = _norm(tokens[j][2])
        if j > i and not _gap_ok(text, tokens, j - 1):
            break
        if w in HUNDREDS:
            current += HUNDREDS[w]
        elif w in TENS:
            current += TENS[w]
        elif w in UNITS:
            current += UNITS[w]
        elif w == "с" and j + 1 < len(tokens) and _norm(tokens[j + 1][2]) in {"половиной", "паловай"} and seen:
            half = True
            end = tokens[j + 1][1]
            j += 2
            continue
        elif w in THOUSAND_WORDS:
            base = current if current else Decimal(1)
            if half:
                base += Decimal("0.5")
                half = False
            total += base * 1000
            current = Decimal(0)
        else:
            break
        seen += 1
        end = tokens[j][1]
        j += 1
    if seen == 0:
        return None
    if half:
        current += Decimal("0.5")
    value = total + current
    raw = text[start:end]
    if seen == 1 and value < 10 and w0 not in THOUSAND_WORDS:
        return None  # «один из счетов», «две карты»
    return _with_tail(text, tokens, j, Found(start, end, raw, value, True))


def _gap_ok(text: str, tokens: list[tuple[int, int, str]], k: int) -> bool:
    """Между токеном k и следующим — только пробелы: «тыщу, двести» — уже два разных слова."""
    if k + 1 >= len(tokens):
        return False
    gap = text[tokens[k][1] : tokens[k + 1][0]]
    return gap.strip("  .") == ""


def _with_tail(text: str, tokens: list[tuple[int, int, str]], j: int, found: Found) -> tuple[Found, int]:
    """Копейки после рублей: «800 рублей 50 копеек» → 800.50 (для сумм словами — то же)."""
    m = KOPECKS.match(text, found.end)
    if m:
        value = found.value + Decimal(m.group("kop")) / 100
        end = m.end()
        nxt = j
        while nxt < len(tokens) and tokens[nxt][0] < end:
            nxt += 1
        return Found(found.start, end, text[found.start : end], value, found.words), nxt
    return found, j


def plain_kopecks(text: str) -> list[Found]:
    """Цифрами с копейками словами: «800 рублей 50 копеек» → 800.50."""
    out: list[Found] = []
    for m in re.finditer(r"(?<![\d.,])(?P<rub>\d{1,3}(?:[  ]\d{3})+|\d+)(?=\s*(?:рубл|руб|р\.))", text or ""):
        tail = KOPECKS.match(text, m.end())
        if tail:
            rub = Decimal(re.sub(r"[  ]", "", m.group("rub")))
            value = rub + Decimal(tail.group("kop")) / 100
            out.append(Found(m.start(), tail.end(), text[m.start() : tail.end()], value, False))
    return out


# «двадцать пятого числа», «тридцать первое» — порядковое числительное дальше: это дата, а не сумма
ORDINAL_NEXT = re.compile(r"\s+[а-яё]+(?:ого|ое|ому|ым|ой|ая|ый|ий)(?![а-яё])", re.IGNORECASE)


def is_money_context(text: str, found: Found, about_money: bool) -> bool:
    """Слово-число — сумма, если речь о деньгах: рядом «рублей», просьба заплатить или ответ на «сколько?»."""
    tail = text[found.end :]
    if NOT_MONEY_NEXT.match(tail) or (found.words and ORDINAL_NEXT.match(tail)):
        return False
    if not found.words:
        return True  # «2 тыс», «1.5к» — сокращения сумм
    return about_money or bool(MONEY_NEXT.match(tail))
