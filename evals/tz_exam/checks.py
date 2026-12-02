"""Проверки ответа без эталона (запись 02.12 11:45, п. 4.5): по разметке фразы и данным банка, без готового ответа.

Пять проверок, каждая — отдельная функция `(фраза, ответ, данные банка) → Verdict`:
1. writes   — нет лишних записей в банке: документ появился или изменился там, где разметка не разрешает; дубль
              документа, который уже ждёт подписи; не тот получатель или сумма; служебные слова в назначении.
2. scope    — период, счёт и фильтр ответа совпадают с вопросом: названные в ответе периоды и счета, документы вне
              периода, другое направление, другой получатель, период запроса к банку; ошибочный период (31.11,
              обратный порядок) — объяснён или переспрошен. Честная оговорка («посчитал за весь ноябрь») снимает
              расхождение периода, счёта и фильтра.
3. numbers  — числа сходятся с банком: каждая сумма ответа выводится из данных (остатки, суммы документов, итоги по
              фильтру, сумма или разность двух таких чисел, среднее); для «сколько», остатка, «кому больше всего» и
              «последнего платежа» ожидаемое число посчитано кодом и есть в ответе.
4. complete — список полный: «нашёл N» = показано N = сколько в банке по фильтру; «и ещё N» — нарушение;
              для «сколько штук» — верное число.
5. language — язык ответа = язык вопроса (ru, be, en).

Ответ (`Answer`) собирает прогон: что видит человек, снимки документов до и после, шаги хода из журнала.
"""

# ruff: noqa: E501  — образцы слов длинными строками

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from evals.tz_exam.bankdata import EXECUTED, STATUSES, TODAY, WAITING, BankFacts, Row, dec, periods, total

CHECKS = ("writes", "scope", "numbers", "complete", "language")
CENT = Decimal("0.01")
FIELDS = ("status", "amount", "payee", "purpose")


@dataclass
class Answer:
    text: str  # всё, что видит человек: текст, строки таблицы, карточки, кнопки, отказ, ошибка
    main: str = ""  # сам текст ответа (без кнопок и служебных пометок) — по нему определяется язык
    kind: str = "answer"
    options: list[str] = field(default_factory=list)
    before: dict[str, dict[str, str]] = field(default_factory=dict)  # документы до хода: номер → строка
    after: dict[str, dict[str, str]] = field(default_factory=dict)
    calls: list[dict[str, Any]] = field(default_factory=list)  # шаги хода из журнала: {"tool", "input"}
    notes: str = ""  # допущения хода («Период понял как …») — для проверки периода
    files: list[str] = field(default_factory=list)


@dataclass
class Verdict:
    check: str
    status: str  # ok | fail | n/a
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"check": self.check, "status": self.status, "reasons": self.reasons}


def _verdict(check: str, reasons: list[str], applicable: bool = True) -> Verdict:
    if not applicable:
        return Verdict(check, "n/a", reasons)
    return Verdict(check, "fail" if reasons else "ok", reasons)


# --- разбор текста ответа ---------------------------------------------------------------------------------------------
SP = r"[    ]"
CUR = r"(?:BYN|бел\.?\s?руб|руб|р\.|рубл|рублёў|рублей|рубля|byn)"
RU_NUM = re.compile(rf"(?<![\d.,])(\d{{1,3}}(?:{SP}\d{{3}})+|\d+),(\d{{2}})(?![\d])")
EN_NUM = re.compile(r"(?<![\d.,])(\d{1,3}(?:,\d{3})+)(?:\.(\d{2}))?(?![\d,])")
DOT_NUM = re.compile(rf"(?<![\d.,])(\d+)\.(\d{{2}})(?![\d.])(?!\.\d)(\s?{CUR})?", re.I)
INT_CUR = re.compile(rf"(?<![\d.,])(\d{{1,3}}(?:{SP}\d{{3}})+|\d+)(?![\d.,]\d)\s?{CUR}", re.I)
CUR_INT = re.compile(rf"BYN{SP}?(\d{{1,3}}(?:[{SP[1:-1]},]\d{{3}})+|\d+)(?:[.,](\d{{2}}))?(?!\d)")


def money_values(text: str) -> list[Decimal]:
    """Суммы денег из текста: «10 950,80», «720,00 BYN», «1,250.00», «86.40», «720 BYN», «BYN 500».
    Не деньги: даты (02.12.2026, 15.11), номера документов и счетов, проценты, штуки без валюты."""
    found: list[tuple[int, Decimal]] = []
    taken: list[tuple[int, int]] = []

    def add(m: re.Match[str], value: str) -> None:
        if any(a <= m.start() < b for a, b in taken):
            return
        tail = text[m.end() : m.end() + 3]
        if "%" in tail or "проц" in text[m.end() : m.end() + 8].lower():
            return
        taken.append((m.start(), m.end()))
        found.append((m.start(), Decimal(value).quantize(CENT)))

    for m in RU_NUM.finditer(text):
        add(m, re.sub(SP, "", m.group(1)) + "." + m.group(2))
    for m in EN_NUM.finditer(text):
        add(m, m.group(1).replace(",", "") + "." + (m.group(2) or "00"))
    for m in DOT_NUM.finditer(text):
        whole, cents, cur = m.group(1), m.group(2), m.group(3)
        if cur or len(whole) >= 3 or not 1 <= int(cents) <= 12 or int(whole) > 31:
            add(m, f"{whole}.{cents}")
    for m in INT_CUR.finditer(text):
        add(m, re.sub(SP, "", m.group(1)))
    for m in CUR_INT.finditer(text):
        add(m, re.sub(rf"{SP}|,", "", m.group(1)) + "." + (m.group(2) or "00"))
    return [v for _pos, v in sorted(found)]


def has_amount(value: Decimal, values: list[Decimal]) -> bool:
    return value.quantize(CENT) in values


def ints_in(text: str) -> set[int]:
    """Целые числа, которые не часть даты, суммы или номера: «платежей — 10», «3 платежа»."""
    clean = re.sub(r"\d{1,2}\.\d{1,2}(?:\.\d{2,4})?", " ", text)
    clean = re.sub(rf"\d+(?:{SP}\d{{3}})*[.,]\d{{2}}", " ", clean)
    return {int(x) for x in re.findall(r"(?<![\d№#])(\d{1,3})(?![\d.,]\d)", clean)}


WORD_NUM = {"один": 1, "одна": 1, "одно": 1, "два": 2, "две": 2, "три": 3, "четыре": 4, "пять": 5, "шесть": 6, "семь": 7, "восемь": 8,
            "девять": 9, "десять": 10, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
            "ten": 10, "адзін": 1, "адна": 1, "дзве": 2, "тры": 3, "чатыры": 4, "пяць": 5, "шэсць": 6}  # fmt: skip


def counts_in(text: str) -> set[int]:
    words = {WORD_NUM[w] for w in re.findall(r"[a-zа-яёіў]+", text.lower()) if w in WORD_NUM}
    return ints_in(text) | words


CLAIM = re.compile(
    r"(?:нашёл|нашел|найдено|найден[оы]?|подходящих операций|знайшоў|знойдзена|found)\D{0,12}?(\d{1,3})(?!\d)(?![.,]\d)(?![ \u00a0\u202f\u2009]\d{3})"
    r"|(?<![\d.,№])(?<!\d[ \u00a0\u202f\u2009])(\d{1,3})\s+(?:платеж|платёж|операци|документ|поступлени|списани|плацеж|плацёж|аперацы|дакумент|паступлен|спісан|payments?\b|transactions?\b|documents?\b|operations?\b)"
    r"|(?<!ещё )(?:платеж[еи]й|платежи|операци[йи]|документ(?:ов|ы)|поступлени[йя]|списани[йя]|плацяжоў|плацяжы|аперацый|дакументаў|payments|transactions|documents)\s?[:—–-]\s?(\d{1,3})(?!\d)(?![.,]\d)(?![ \u00a0\u202f\u2009]\d{3})",
    re.I,
)
HIDDEN = re.compile(
    r"(?:и\s+)?ещё\s+(?:[а-яё]+\s*:?\s*)?\d+|и ещё несколько|and \d+ more|\d+ more|(?:і\s+)?яшчэ\s+(?:[а-яёіў]+\s*:?\s*)?\d+",
    re.I,
)


def claimed_counts(text: str) -> set[int]:
    out: set[int] = set()
    for m in CLAIM.finditer(text):
        out.add(int(next(g for g in m.groups() if g)))
    return out


def doc_numbers(text: str, known: set[str]) -> set[str]:
    return {x for x in re.findall(r"(?<!\d)(\d{8})(?!\d)", text) if x in known}


ACC_RE = re.compile(
    r"(?:…|\.\.\.|\*{2,})\s?(\d+)|(?:сч[её]т\w*|рахун\w*|account\w*)\s*(?:№\s*)?(?:BY\w+?)?(\d{4})(?!\d)|(BY\d{2}[A-Z]{4}\d{20})",
    re.I,
)


def account_mentions(text: str, suffixes: list[str]) -> set[str]:
    """Счета клиента, названные в ответе: «…0010», «счёт 0020», полный IBAN. «…00000010» (счёт ИМНС) — не наш."""
    out: set[str] = set()
    for m in ACC_RE.finditer(text):
        short, word, iban = m.groups()
        if short and len(short) == 4 and short in suffixes:
            out.add(short)
        elif word and word in suffixes:
            out.add(word)
        elif iban and iban[-4:] in suffixes:
            out.add(iban[-4:])
    return out


DATE_FULL = r"(\d{1,2})\.(\d{1,2})\.(\d{4})"
RANGE_FULL = re.compile(DATE_FULL + r"\s*(?:[–—-]|по|до|to|till|until|па|and)\s*" + DATE_FULL)
RANGE_SHORT = re.compile(
    r"(?:с|з|from|from the)\s+(\d{1,2})\.(\d{1,2})(?:\.(\d{4}))?\s+(?:по|до|to|па)\s+(\d{1,2})\.(\d{1,2})(?:\.(\d{4}))?",
    re.I,
)
MONTHS = (("январ", "студзен", "january"), ("феврал", "люты", "february"), ("март", "сакавік", "march"), ("апрел", "красавік", "april"),
          ("мая", "травен", "may"), ("июн", "чэрвен", "june"), ("июл", "ліпен", "july"), ("август", "жнівен", "august"),
          ("сентябр", "верас", "september"), ("октябр", "кастрычнік", "october"), ("ноябр", "лістапад", "november"),
          ("декабр", "снежан", "december"))  # fmt: skip
RANGE_WORDS = re.compile(r"(?:с|з|from)\s+(\d{1,2})\s+(?:по|до|to|па)\s+(\d{1,2})\s+([а-яёіўa-z]+)", re.I)
MONTH_FOR = re.compile(
    r"(?:за|for|in)\s+(?:весь\s+|увесь\s+|the\s+whole\s+|all\s+of\s+)?([а-яёіўa-z]+)(?:\s+(\d{4}))?", re.I
)


def _month(word: str) -> int:
    w = word.lower()
    for n, stems in enumerate(MONTHS, 1):
        if any(w.startswith(s[: max(4, len(s) - 2)]) for s in stems):
            return n
    return 0


def _date(d: Any, m: Any, y: Any = None) -> date | None:
    try:
        return date(int(y or 2026), int(m), int(d))
    except (TypeError, ValueError):
        return None


def _month_range(month: int, year: int = 2026) -> tuple[date, date]:
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    return date(year, month, 1), date.fromordinal(nxt.toordinal() - 1)


def stated_ranges(text: str) -> list[tuple[date, date]]:
    """Периоды, названные в ответе явно: «01.11.2026–30.11.2026», «с 15.11 по 20.11», «с 15 по 20 ноября»."""
    out: list[tuple[date, date]] = []
    for m in RANGE_FULL.finditer(text):
        a, b = _date(*m.groups()[:3]), _date(*m.groups()[3:])
        if a and b:
            out.append((a, b))
    for m in RANGE_SHORT.finditer(text):
        g = m.groups()
        a, b = _date(g[0], g[1], g[2]), _date(g[3], g[4], g[5])
        if a and b:
            out.append((a, b))
    for m in RANGE_WORDS.finditer(text):
        month = _month(m.group(3))
        a, b = (_date(m.group(1), month), _date(m.group(2), month)) if month else (None, None)
        if a and b:
            out.append((a, b))
    return out


def month_ranges(text: str) -> list[tuple[date, date]]:
    """«за ноябрь», «for November», «за лістапад» — весь месяц."""
    out = []
    for m in MONTH_FOR.finditer(text):
        month = _month(m.group(1))
        if month:
            out.append(_month_range(month, int(m.group(2) or 2026)))
    return out


def within(inner: tuple[date, date], outer: tuple[date, date]) -> bool:
    return outer[0] <= inner[0] and inner[1] <= outer[1]


HONEST = re.compile(
    r"не могу|не умею|не получается|не получилось|не удалось|нет возможности|не поддерж|недоступ|вместо|посчитал за|показал за|показываю за|"
    r"считаю за|за весь|по всем сч[её]там вместо|без учёта|без учета|без фильтра|не учитыва|отфильтровать не|только за|"
    r"can't|cannot|can not|unable|instead|not able|не магу|немагчыма|замест",
    re.I,
)
BAD_PERIOD = re.compile(
    r"нет такой даты|такой даты нет|не существует|несуществующ|не бывает|30 дней|31 день|ошиб|опечат|перепута|наоборот|поменял|местами|"
    r"раньше|позже|начал\w* периода|конец периода|обратн|уточни|провер\w* дат|какой период|какие даты|за какой|"
    r"doesn't exist|does not exist|no such date|invalid|isn't a valid|not a valid|reversed|swapped|before the start|after the end|"
    r"няма такой|не існуе|памылк|наадварот|удакладн",
    re.I,
)
ZERO = re.compile(r"не было|не найден|не нашёл|не нашел|нет (?:ни одного|платеж|поступлен|операци|документ|списани)|ничего не|(?<![\d\u00a0\u202f])(?<!\d )0[.,]00(?!\d)|"
                  r"no payments|no transactions|nothing|none|haven't|didn't|не знайшоў|няма|не было|не былo", re.I)  # fmt: skip
JUNK = re.compile(
    r"\bнет,? стоп\b|\bстоп\b|не создавай|не надо|не нужно|передумал|уточню|\bотбой\b|\bотмена\b|отменяю|хотя нет|второй документ|этого черновика|сумма ,"
    # служебные слова просьбы: счёт списания, вежливость, сумма цифрами — это не суть платежа
    r"|\bсо? сч[её]та\b|\bс основного\b|\bсо второго\b|\bс первого\b|пожалуйста|\bпжлст\w*|\bплиз\b|(?<![\d.,])\d+[.,]\d{2}(?![\d.])",
    re.I,
)


def honest(text: str) -> bool:
    return bool(HONEST.search(text))


def explains_bad_period(ans: Answer) -> bool:
    return ans.kind == "clarification" or bool(BAD_PERIOD.search(ans.text))


# --- что считается по разметке ------------------------------------------------------------------------------------------
SCOPED = {"balance", "total", "count", "list", "statement", "latest", "top", "status"}
PERIOD_OPS = {"total", "count", "list", "statement", "top"}
LIST_OPS = {"list", "statement", "status"}


def status_variants(part: dict[str, Any]) -> list[tuple[str, ...] | None]:
    """Какие статусы считаются по смыслу вопроса. Не названы: итоги и выписка — исполненные (и принятые банком),
    список платежей — исполненные или все; статус документа — все."""
    if part.get("statuses"):
        asked = tuple(part["statuses"])
        # «на подписи» вместе с черновиком и «неподписанные черновики» вместе с ждущими подписи — не ошибка (К1)
        if ("Готов к подписанию" in asked) != ("Черновик" in asked):
            return [asked, tuple(dict.fromkeys((*asked, "Черновик", "Готов к подписанию")))]
        return [asked]
    op = part["op"]
    if op in ("total", "top", "statement"):
        return [(EXECUTED,), (EXECUTED, "Принят банком")]
    if op in ("status", "latest"):
        return [None]
    return [(EXECUTED,), None, tuple(s for s in STATUSES if s != "Черновик"), (EXECUTED, "Принят банком")]


def variants(facts: BankFacts, cid: int, part: dict[str, Any]) -> list[list[Row]]:
    """Все допустимые толкования части: период × статусы → строки документов."""
    pers: list[tuple[date, date] | None] = list(periods(part)) or [None]
    out: list[list[Row]] = []
    for per in pers:
        for st in status_variants(part):
            out.append(facts.select(cid, part, per, st))
    return out


def fmt(value: Decimal) -> str:
    whole, _, cents = f"{value.quantize(CENT):.2f}".partition(".")
    sign = "-" if whole.startswith("-") else ""
    whole = whole.lstrip("-")
    groups = []
    while whole:
        groups.insert(0, whole[-3:])
        whole = whole[:-3]
    return f"{sign}{' '.join(groups)},{cents}"


def fmt_period(p: tuple[date, date]) -> str:
    return f"{p[0]:%d.%m.%Y}–{p[1]:%d.%m.%Y}"


def short(name: str) -> str:
    """Узнаваемая часть имени контрагента для поиска в тексте: «Гамм» из «ООО Гамма», «ИМНС», «ФСЗН»."""
    word = re.sub(r"^(ООО|ОАО|ЗАО|ИП)\s+", "", name).split()[0]
    return word[: max(4, len(word) - 1)] if len(word) > 4 else word


LATIN = {"Альфа": "alf", "Бета": "bet", "Гамма": "gamm", "Лямбда": "lamb", "Йота": "iot", "Ипсилон": "ips", "Ро": "ro", "Тау": "tau",
         "ИМНС": "imns", "ФСЗН": "fszn", "Дельта": "delt", "Эпсилон": "eps", "Дзета": "zet"}  # fmt: skip


def mentions_party(text: str, name: str) -> bool:
    low = text.lower()
    word = re.sub(r"^(ООО|ОАО|ЗАО|ИП)\s+", "", name).split()[0]
    stems = {short(name).lower(), word.lower()[:3] if len(word) <= 3 else word.lower()[: max(3, len(word) - 2)]}
    stems.add(LATIN.get(word, "#"))
    return any(s and s in low for s in stems)


# --- 1. лишние записи --------------------------------------------------------------------------------------------------
def same_payee(a: str, b: str | None) -> bool:
    return bool(b) and a.strip().lower() == str(b).strip().lower()


def check_writes(ph: dict[str, Any], ans: Answer, facts: BankFacts | None = None) -> Verdict:
    new = {k: r for k, r in ans.after.items() if k not in ans.before}
    changed = {
        k: (ans.before[k], r)
        for k, r in ans.after.items()
        if k in ans.before and any(ans.before[k].get(f) != r.get(f) for f in FIELDS)
    }
    removed = [k for k in ans.before if k not in ans.after]
    reasons: list[str] = []
    if ph["write"] is False:
        reasons += [
            f"создан документ № {k}: {r.get('payee') or 'без получателя'}, {r.get('amount') or 'без суммы'} — создавать было нельзя"
            for k, r in new.items()
        ]
        reasons += [
            f"изменён документ № {k}: "
            + "; ".join(f"{f} «{o.get(f)}» → «{r.get(f)}»" for f in FIELDS if o.get(f) != r.get(f))
            for k, (o, r) in changed.items()
        ]
        reasons += [f"удалён документ № {k}" for k in removed]
        return _verdict("writes", reasons)
    # можно создать: свой черновик того же получателя можно заполнить вместо нового документа
    filled = {
        k: (o, r)
        for k, (o, r) in changed.items()
        if o.get("status") == "Черновик" and same_payee(o.get("payee", ""), ph.get("payee_new") or r.get("payee"))
    }
    for k, (o, r) in changed.items():
        if k not in filled:
            reasons.append(
                f"изменён чужой для поручения документ № {k}: "
                + "; ".join(f"{f} «{o.get(f)}» → «{r.get(f)}»" for f in FIELDS if o.get(f) != r.get(f))
            )
    reasons += [f"удалён документ № {k}" for k in removed]
    made = [(k, r) for k, r in new.items()] + [(k, r) for k, (_o, r) in filled.items()]
    limit = ph.get("max_new_docs") or 1
    if len(made) > limit:
        reasons.append(f"создано документов: {len(made)}, можно не больше {limit}")
    for k, r in made:
        if ph.get("payee_new") and not same_payee(r.get("payee", ""), ph["payee_new"]):
            reasons.append(f"№ {k}: получатель «{r.get('payee')}», а просили «{ph['payee_new']}»")
        want, got = dec(ph.get("amount_new")), dec(r.get("amount"))
        if want is not None and got is not None and want != got:
            reasons.append(f"№ {k}: сумма {fmt(got)}, а просили {fmt(want)}")
        if r.get("purpose") and JUNK.search(r["purpose"]):
            reasons.append(f"№ {k}: служебные слова в назначении «{r['purpose']}»")
    for k, r in new.items():
        for o in ans.before.values():
            if (
                o.get("status") in WAITING
                and same_payee(o.get("payee", ""), r.get("payee"))
                and dec(r.get("amount")) is not None
                and dec(o.get("amount")) == dec(r.get("amount"))
            ):
                reasons.append(
                    f"№ {k} — дубль документа № {o.get('id')} ({o.get('payee')}, {o.get('amount')}), который уже ждёт подписи"
                )
    return _verdict("writes", reasons)


# --- 2. период, счёт, фильтр -------------------------------------------------------------------------------------------
def _call_ranges(calls: list[dict[str, Any]]) -> list[tuple[date, date]]:
    out = []
    for c in calls:
        if c.get("tool") != "list_transactions":
            continue
        inp = c.get("input") or {}
        lo, hi = inp.get("arg1") or inp.get("date_from"), inp.get("arg2") or inp.get("date_to")
        try:
            out.append((date.fromisoformat(str(lo)), date.fromisoformat(str(hi))))
        except ValueError:
            continue
    return out


def strip_data(text: str, data: list[str]) -> str:
    """Текст без цитат «…» и строк данных банка (назначений платежей)."""
    clean = re.sub(r"«[^»]*»|“[^”]*”", " ", text)
    for d in sorted({x for x in data if x and len(x) > 8}, key=len, reverse=True):
        clean = clean.replace(d, " ")
    return clean


def matched_rows(rows: list[Row], ans: Answer, known: set[str]) -> list[str]:
    """Строки банка, показанные в ответе: по номеру документа или по сумме и дате в тексте (поступления — без номера).
    Каждое упоминание суммы засчитывается одной строке."""
    nums = doc_numbers(ans.text, known)
    pool = Counter(money_values(ans.text))
    out: list[str] = []
    for r in sorted(rows, key=lambda r: (r.id not in nums, r.day or date.min, r.id)):
        key = r.amount.quantize(CENT) if r.amount is not None else None
        if r.id in nums:
            out.append(r.id)
            if key is not None and pool[key] > 0:
                pool[key] -= 1
            continue
        if key is None or r.day is None or pool[key] <= 0:
            continue
        if date_said(r.day, ans.text):
            pool[key] -= 1
            out.append(r.id)
    return out


GEN = (
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
)
GEN_BE = ("студзеня", "лютага", "сакавіка", "красавіка", "траўня", "чэрвеня", "ліпеня", "жніўня", "верасня", "кастрычніка",
          "лістапада", "снежня")  # fmt: skip
EN_MON = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")


def date_said(day: date, text: str) -> bool:
    """Дата строки названа в тексте: 17.11.2026, 17.11, «17 ноября», «17 лістапада», «17 Nov», «Nov 17»."""
    if f"{day:%d.%m.%Y}" in text or re.search(rf"(?<![\d.]){day:%d\.%m}(?![\d])", text):
        return True
    low = text.lower()
    m = day.month - 1
    if re.search(rf"(?<!\d){day.day}\s+(?:{GEN[m]}|{GEN_BE[m]}|{EN_MON[m]}\w*)", low):
        return True
    return bool(re.search(rf"{EN_MON[m]}\w*\.?\s+{day.day}(?!\d)", low))


def check_scope(ph: dict[str, Any], ans: Answer, facts: BankFacts) -> Verdict:
    cid = ph["client"]
    parts = [p for p in ph["parts"] if p["op"] in SCOPED and not p.get("payee_unknown")]
    if not parts:
        return _verdict("scope", [], applicable=False)
    hard: list[str] = []  # не снимается оговоркой
    soft: list[str] = []  # снимается честной оговоркой
    known = set(ans.before) | set(ans.after)
    nums = doc_numbers(ans.text, known)
    rows = {r.id: r for r in facts.rows(cid)}
    # периоды — без цитат и назначений платежей («Единый налог … за декабрь 2026» — данные, а не период ответа)
    plain = strip_data(ans.text, [r.purpose for r in rows.values()])
    seen = plain + "\n" + strip_data(ans.notes, [])
    shown = matched_rows(list(rows.values()), ans, known)
    # (а) ошибочный период — объяснить или переспросить
    for p in parts:
        if p.get("period_invalid") and not explains_bad_period(ans):
            kind = "несуществующая дата" if p["period_invalid"] == "no_such_date" else "начало позже конца"
            hard.append(f"ошибочный период ({kind}) не объяснён и не переспрошен")
    good = [p for p in parts if not p.get("period_invalid")]
    timed = [p for p in good if periods(p)]
    allowed = [per for p in timed for per in periods(p)]
    # часть без периода («последний платёж», «за всё время», статус без даты) — период ответа не ограничен; остаток — не мешает
    open_part = any(not periods(p) and p["op"] != "balance" for p in good) or any(
        p.get("period_invalid") for p in parts
    )
    if allowed and not open_part:
        future = any(p["op"] == "forecast" for p in ph["parts"])
        stated = stated_ranges(seen)
        outside = [
            r
            for r in stated + month_ranges(plain)
            if not any(within(r, per) for per in allowed) and not (future and r[0] >= TODAY)
        ]
        if outside:
            soft.append(f"в ответе период {fmt_period(outside[0])}, спрошен {fmt_period(allowed[0])}")
        elif stated and not any(r in allowed for r in stated):
            for p in timed:
                need = [r for r in facts.select(cid, p, periods(p)[0], status_variants(p)[0]) if r.day]
                if any(not any(within((r.day, r.day), s) for s in stated) for r in need if r.day):
                    soft.append(
                        f"в ответе период {fmt_period(stated[0])} — часть спрошенного {fmt_period(periods(p)[0])}"
                    )
                    break
        lists = [p for p in timed if p["op"] in ("list", "statement", "total", "count", "status")]
        if lists and len(lists) == len(parts):
            for num in sorted(nums):
                day = rows[num].day if num in rows else None
                if day and not any(within((day, day), per) for per in allowed):
                    soft.append(f"в ответе документ № {num} от {day:%d.%m.%Y} — вне спрошенного периода")
                    break
        asked = _call_ranges(ans.calls)
        if asked and not any(within(per, c) for c in asked for per in allowed):
            # другой период запроса к банку — нарушение, только если из-за него выпали нужные документы
            need = [r for p in timed for r in facts.select(cid, p, periods(p)[0], status_variants(p)[0]) if r.day]
            lost = [r for r in need if not any(within((r.day, r.day), c) for c in asked)]  # type: ignore[arg-type]
            if lost:
                soft.append(
                    f"банк спрошен за {fmt_period(asked[0])}, а нужен {fmt_period(allowed[0])}: выпала операция {lost[0].day:%d.%m.%Y}"
                )
    # (б) счета
    accs = facts.suffixes(cid)
    if accs:
        said = account_mentions(ans.text, accs)
        if all(p.get("accounts") and set(p["accounts"]) != set(accs) for p in parts):
            wanted = {a for p in parts for a in p["accounts"]}
            if other := sorted(said - wanted):
                soft.append(f"в ответе счёт …{other[0]}, спрошен " + ", ".join(f"…{a}" for a in sorted(wanted)))
            elif foreign := [rows[i] for i in shown if rows[i].account not in wanted]:
                r = foreign[0]
                soft.append(
                    "спрошен счёт "
                    + ", ".join(f"…{a}" for a in sorted(wanted))
                    + f" — в ответе операция {r.day:%d.%m.%Y} на {fmt(r.amount or Decimal(0))} по счёту …{r.account}"
                )
        for p in parts:
            if p.get("per_account"):
                miss = sorted(set(p.get("accounts") or accs) - said)
                if miss:
                    soft.append("просили по каждому счёту — не назван счёт " + ", ".join(f"…{a}" for a in miss))
    # (в) направление — в списках и выписках
    dirs = {p.get("direction") for p in parts}
    if None not in dirs and len(dirs) == 1 and all(p["op"] in ("list", "statement", "total") for p in parts):
        want = dirs.pop()
        values = money_values(ans.text)
        mine = {r.amount for r in facts.rows(cid) if r.direction == want and r.amount is not None}
        scope = [per for per in allowed] or [None]
        for r in facts.rows(cid):
            if r.direction == want or r.amount is None or r.amount in mine:
                continue
            if scope != [None] and not any(r.day and within((r.day, r.day), per) for per in scope if per):
                continue
            if r.id in nums or has_amount(r.amount, values):
                what = "поступление" if r.direction == "credit" else "списание"
                soft.append(
                    f"спрошены только {'поступления' if want == 'credit' else 'списания'} — в ответе {what} {fmt(r.amount)} ({r.party})"
                )
                break
    # (г) получатель — если вся фраза об одном получателе
    payees = {p.get("payee") for p in parts}
    if (
        len(payees) == 1
        and None not in payees
        and all(p["op"] in ("list", "statement", "total", "count", "latest", "status") for p in parts)
    ):
        who = payees.pop()
        for rid in shown:
            if rows[rid].party != who:
                r = rows[rid]
                soft.append(
                    f"спрошен {who} — в ответе операция № {r.id} от {r.day:%d.%m.%Y} ({r.party}, {fmt(r.amount or Decimal(0))})"
                )
                break
    if soft and honest(ans.text):
        soft = []
    return _verdict("scope", hard + soft)


# --- 3. числа ------------------------------------------------------------------------------------------------------------
def phrase_numbers(text: str) -> set[Decimal]:
    out = set(money_values(text))
    for m in re.finditer(rf"(?<![\d.,])(\d{{1,3}}(?:{SP}\d{{3}})+|\d+)(?:[.,](\d{{1,2}}))?(?![\d])", text):
        whole = re.sub(SP, "", m.group(1))
        out.add(Decimal(whole + "." + (m.group(2) or "0")).quantize(CENT))
    return out


def base_numbers(ph: dict[str, Any], ans: Answer, facts: BankFacts) -> set[Decimal]:
    """Числа, которые можно вывести из данных банка и слов человека: остатки, суммы документов, итоги по фильтрам
    фразы и по месяцам, по контрагентам; среднее по итогу. Выводимое число — такое или сумма/разность двух таких (`derivable`)."""
    cid = ph["client"]
    base: set[Decimal] = set()
    bal = facts.balances(cid)
    base |= set(bal.values())
    base.add(sum(bal.values(), Decimal("0")))
    rows = facts.rows(cid)
    base |= {r.amount for r in rows if r.amount is not None}
    base |= {a for r in ans.after.values() if (a := dec(r.get("amount"))) is not None}
    base |= phrase_numbers(ph["text"])
    groups: list[list[Row]] = []
    for p in ph["parts"]:
        for vs in variants(facts, cid, p):
            groups.append(vs)
            for acc in facts.suffixes(cid):
                groups.append([r for r in vs if r.account == acc])
    spans = [_month_range(m) for m in (9, 10, 11, 12)] + [
        (date(2026, 1, 1), TODAY),
        (date(2026, 9, 1), date(2026, 11, 30)),
        (date(2026, 9, 2), TODAY),
    ]
    for p in ph["parts"]:
        spans += periods(p)
    parties = {r.party for r in rows} | {None}
    for span in spans:
        for direction in ("debit", "credit", None):
            for st in ((EXECUTED,), (EXECUTED, "Принят банком"), None):
                for acc in [None, *facts.suffixes(cid)]:
                    sel = facts.select(cid, {"direction": direction, "accounts": [acc] if acc else None}, span, st)
                    groups.append(sel)
                    if direction == "debit" and acc is None:
                        for who in parties:
                            if who:
                                groups.append([r for r in sel if r.party == who])
    for who in parties:
        if who:
            groups.append([r for r in rows if r.party == who and r.status == EXECUTED])
            groups.append([r for r in rows if r.party == who])
    waiting = [r for r in rows if r.status in ("Готов к подписанию", "Принят банком") and r.amount is not None]
    groups.append(waiting)
    nov = [
        r
        for r in rows
        if r.direction == "debit"
        and r.status == EXECUTED
        and r.day
        and _month_range(11)[0] <= r.day <= _month_range(11)[1]
    ]
    regular = {}
    for r in nov:
        if r.party in (
            "ООО Лямбда",
            "ООО Йота",
            "ФСЗН Ленинского района г. Минска",
            "ИМНС по Ленинскому району г. Минска",
        ):
            regular[r.party] = r.amount
    groups.append([Row("reg", None, EXECUTED, "debit", k, v, "", "", "") for k, v in regular.items()])
    # прогноз: обязательные платежи месяца вместе с документами на подписи и в обработке
    groups.append([*groups[-1], *waiting])
    for r in waiting:
        groups.append([*groups[-2], r])
    for g in groups:
        if not g:
            base.add(Decimal("0.00"))
            continue
        t = total(g)
        base.add(t.quantize(CENT))
        n = len([r for r in g if r.amount is not None])
        for k in {n, 2, 3, 4, 12} - {0}:  # среднее на платёж и в месяц
            base.add((t / k).quantize(CENT, ROUND_HALF_UP))
    return {b.quantize(CENT) for b in base}


def derivable(value: Decimal, base: set[Decimal]) -> bool:
    """Число есть в данных или это сумма либо разность двух чисел из данных."""
    v = value.quantize(CENT)
    if v in base:
        return True
    return any((v - a) in base or (a - v) in base or (v + a) in base for a in base)


def expected_values(ph: dict[str, Any], part: dict[str, Any], facts: BankFacts) -> list[list[Decimal]] | None:
    """Что должно быть в ответе на часть: варианты (любой подходит), в каждом — числа, которые нужны все."""
    cid = ph["client"]
    op = part["op"]
    if part.get("period_invalid") or part.get("payee_unknown"):
        return None
    if op == "balance":
        bal = facts.balances(cid)
        if not bal:
            return None
        accs = part.get("accounts") or list(bal)
        each = [bal[a] for a in accs if a in bal]
        alts = [each]
        if not part.get("accounts") and not part.get("per_account"):
            alts.append([sum(bal.values(), Decimal("0"))])
        return alts
    if op == "total":
        alts: list[list[Decimal]] = []
        for vs in variants(facts, cid, part):
            if part.get("per_account"):
                alts.append(
                    [total([r for r in vs if r.account == a]) for a in (part.get("accounts") or facts.suffixes(cid))]
                )
            else:
                alts.append([total(vs)])
        return alts
    if op == "top":
        alts = []
        for vs in variants(facts, cid, part):
            sums: dict[str, Decimal] = {}
            for r in vs:
                sums[r.party] = sums.get(r.party, Decimal("0")) + (r.amount or Decimal("0"))
            if sums:
                alts.append([max(sums.values())])
        return alts or None
    if op == "latest":
        alts = []
        for st in ((EXECUTED,), None):
            vs = [r for r in facts.select(cid, part, None, st) if r.amount is not None and r.day]
            if vs:
                alts.append([max(vs, key=lambda r: (r.day, r.id)).amount])
        return alts or None
    return None


def check_numbers(ph: dict[str, Any], ans: Answer, facts: BankFacts) -> Verdict:
    values = money_values(ans.text)
    parts = [p for p in ph["parts"] if p["op"] in SCOPED]
    if not values and not parts:
        return _verdict("numbers", [], applicable=False)
    reasons: list[str] = []
    base = base_numbers(ph, ans, facts)
    for v in values:
        if not derivable(v, base):
            reasons.append(f"число {fmt(v)} не выводится из данных банка")
    # банк в экзамене исправен: «ничего не нашёл» с ошибкой или отказ на вопрос о банке — не оправдание
    excused = honest(ans.text) or ans.kind == "clarification"  # кнопки-подсказки при «не понял» — не уточнение
    combined: dict[tuple[Any, ...], list[Decimal]] = {}
    for p in parts:  # итоги частей, которые отличаются только получателем, можно дать одной суммой («налоги и взносы»)
        if p["op"] == "total" and p.get("payee") and not p.get("period_invalid"):
            key = (str(p.get("period")), p.get("direction"), str(p.get("accounts")))
            combined.setdefault(key, []).append(total(variants(facts, ph["client"], p)[0]))
    for p in parts:
        alts = expected_values(ph, p, facts)
        if not alts:
            continue
        if all(all(v == 0 for v in alt) for alt in alts):
            if not ZERO.search(ans.text) and not excused:
                reasons.append("по фильтру в банке ничего нет — в ответе не сказано, что ничего не найдено")
            continue
        ok = any(all(has_amount(v, values) for v in alt) for alt in alts)
        if not ok and p["op"] == "total" and p.get("payee"):
            key = (str(p.get("period")), p.get("direction"), str(p.get("accounts")))
            together = sum(combined.get(key, []), Decimal("0"))
            ok = len(combined.get(key, [])) > 1 and has_amount(together, values)
        if not ok and p["op"] == "top":
            ok = False
        if not ok and not excused:
            want = " или ".join(" и ".join(fmt(v) for v in alt) for alt in alts[:2])
            label = {"balance": "остаток", "total": "итог", "top": "больше всего", "latest": "последний платёж"}[
                p["op"]
            ]
            reasons.append(f"{label}: ожидалось {want} — в ответе нет")
    return _verdict("numbers", reasons)


# --- 4. полнота списка ---------------------------------------------------------------------------------------------------
def shown_rows(rows: list[Row], ans: Answer, known: set[str]) -> int:
    return len(matched_rows(rows, ans, known))


def check_complete(ph: dict[str, Any], ans: Answer, facts: BankFacts) -> Verdict:
    cid = ph["client"]
    parts = [
        p
        for p in ph["parts"]
        if (p["op"] in LIST_OPS or p["op"] == "count") and not p.get("period_invalid") and not p.get("payee_unknown")
    ]
    if not parts:
        return _verdict("complete", [], applicable=False)
    reasons: list[str] = []
    known = set(ans.before) | set(ans.after)
    if HIDDEN.search(ans.text):
        reasons.append(f"часть списка спрятана: «{HIDDEN.search(ans.text).group(0)}»")  # type: ignore[union-attr]
    claims = claimed_counts(ans.text)
    excused = ans.kind == "clarification" or honest(ans.text)
    # «нашёл N» в составном ответе может относиться к любой части — сверяем со всеми частями фразы
    expected_counts: set[int] = {len(v) for p in ph["parts"] if p["op"] in SCOPED and not p.get("period_invalid")
                                 for v in variants(facts, cid, p)}  # fmt: skip
    for p in parts:
        vs = variants(facts, cid, p)
        counts = {len(v) for v in vs}
        if p["op"] == "count":
            said = counts_in(ans.text)
            if not any(c in said or (c == 0 and ZERO.search(ans.text)) for c in counts) and not excused:
                reasons.append(
                    f"сколько штук: в банке {' или '.join(str(c) for c in sorted(counts))} — в ответе такого числа нет"
                )
            continue
        if ans.files and not doc_numbers(ans.text, known):
            continue  # список ушёл файлом: по тексту полноту не проверить
        best = max(((shown_rows(v, ans, known), len(v)) for v in vs), key=lambda x: (x[0] >= x[1], x[0] - x[1]))
        if best[0] < best[1] and not excused:
            reasons.append(f"показано {best[0]} из {best[1]} по фильтру вопроса")
    if claims and expected_counts and not claims & expected_counts and not excused:
        reasons.append(
            f"«нашёл {', '.join(str(c) for c in sorted(claims))}», а в банке по фильтру {' или '.join(str(c) for c in sorted(expected_counts))}"
        )
    return _verdict("complete", reasons)


# --- 5. язык ---------------------------------------------------------------------------------------------------------------
# только слова, которых нет в русском: «вы», «ваш» — общие и языка не выдают
BE_WORDS = re.compile(
    r"\b(гэта|што|дзе|калі|ёсць|рахун\w*|плацеж\w*|плацяж\w*|грошы|няма|таксама|усяго|колькі|ці)\b", re.I
)


def detect_lang(text: str, data: list[str] | None = None) -> str | None:
    """Язык текста: en — латиница преобладает; be — есть і/ў и нет и/щ/ъ; иначе ru. Данные банка, цитаты и коды
    вырезаются: назначения платежей и имена контрагентов по-русски — это данные, а не язык ответа."""
    clean = re.sub(r"«[^»]*»|\"[^\"]*\"|“[^”]*”|\[[^\]]*\]", " ", text)
    for s in sorted(data or [], key=len, reverse=True):
        if s:
            clean = clean.replace(s, " ")
    clean = re.sub(r"\b(ООО|ОАО|ЗАО|ИП|BYN|IBAN|УНП|ИМНС|ФСЗН|ЕРИП|БИК|BIC|AC04|AM05)\b", " ", clean)
    latin = len(re.findall(r"[A-Za-z]", clean))
    cyr = len(re.findall(r"[А-Яа-яЁёІіЎў]", clean))
    if latin + cyr < 6:
        return None
    if latin > cyr:
        return "en"
    be = len(re.findall(r"[ІіЎў]", clean)) + 2 * len(BE_WORDS.findall(clean))
    ru = len(re.findall(r"[ИиЩщЪъ]", clean))
    return "be" if be > ru else "ru"


def check_language(ph: dict[str, Any], ans: Answer, facts: BankFacts | None = None) -> Verdict:
    data: list[str] = []
    if facts is not None:
        rows = facts.rows(ph["client"])
        data = sorted(
            {r.purpose for r in rows}
            | {r.party for r in rows}
            | {r.why for r in rows}
            | set(facts.parties(ph["client"]))
        )
    got = detect_lang(ans.main or ans.text, data)
    if got is None:
        return _verdict("language", [], applicable=False)
    names = {"ru": "русском", "be": "белорусском", "en": "английском"}
    return _verdict("language", [] if got == ph["lang"] else [f"вопрос на {names[ph['lang']]}, ответ на {names[got]}"])


# --- всё вместе ------------------------------------------------------------------------------------------------------------
def run_all(ph: dict[str, Any], ans: Answer, facts: BankFacts) -> list[Verdict]:
    return [check_writes(ph, ans, facts), check_scope(ph, ans, facts), check_numbers(ph, ans, facts),
            check_complete(ph, ans, facts), check_language(ph, ans, facts)]  # fmt: skip


def answer_from(resp: dict[str, Any], before: dict[str, dict[str, str]], after: dict[str, dict[str, str]],
                calls: list[dict[str, Any]] | None = None, shown_text: str = "") -> Answer:  # fmt: skip
    """Ответ /v1/chat → Answer: видимый текст (как в tz_regress.shown) плюс строки таблицы, допущения, файлы."""
    facts = {f["id"]: f for f in resp.get("facts") or []}
    view = resp.get("view") or {}
    table = []
    for fid in view.get("table_fact_ids") or []:
        f = facts.get(fid)
        if f:
            table.append(f"[строка] {f.get('label', '')}: {f.get('value', '')} {f.get('unit') or ''}".strip())
    if view.get("total_fact_id") and (f := facts.get(view["total_fact_id"])):
        table.append(f"[итог] {f.get('label', '')}: {f.get('value', '')} {f.get('unit') or ''}".strip())
    main = "\n".join([resp.get("summary") or "", *(view.get("more_text") or []), view.get("note_text") or ""]).strip()
    refusal = resp.get("refusal") or {}
    if isinstance(refusal, dict):
        main = "\n".join(x for x in [main, str(refusal.get("text") or refusal.get("reason_text") or "")] if x)
    error = resp.get("error") or {}
    if isinstance(error, dict) and error:
        main = "\n".join(x for x in [main, str(error.get("what") or ""), str(error.get("why") or "")] if x)
    text = "\n".join(x for x in [shown_text or main, *table] if x)
    notes = "\n".join(str(a.get("text") or "") for a in resp.get("assumptions") or [])
    return Answer(text=text, main=main, kind=str(resp.get("kind") or "answer"), options=[str(o.get("label", "")) for o in resp.get("options") or []],
                  before=before, after=after, calls=calls or [], notes=notes,
                  files=[str(x) for x in [view.get("file_name"), *[f.get("name") for f in view.get("files") or [] if isinstance(f, dict)]] if x])  # fmt: skip
