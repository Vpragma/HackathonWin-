"""Разметка фраз экзамена: схема, перевод из короткого вида генератора, проверка кодом, отсев повторов.

Фраза в phrases.json:
    id, category, lang (ru|be|en), style, client, text,
    write (true — можно создать документ, false — нельзя, null — решает смысл),
    max_new_docs, payee_new, amount_new — что можно создать (если write не false),
    two_payees — два получателя на выбор (документа быть не должно),
    parts — вопросы фразы: op, period {from,to}, period_alt [{from,to}], period_invalid (no_such_date|reversed),
            accounts ["0010"], per_account, direction (debit|credit), statuses [...], payee, payee_unknown,
    expect — что должен сделать помощник (для человека, читающего отчёт).
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import Any

from evals.tz_exam.bankdata import STATUSES, BankFacts, dec

CATEGORIES: dict[str, str] = {
    "sums": "суммы и итоги",
    "periods": "периоды",
    "orders": "поручения",
    "cancel": "отмены и отрицания",
    "quotes": "примеры и цитаты",
    "two_payees": "два получателя",
    "compound": "составные вопросы",
    "status": "статусы и «где мой платёж»",
    "statement": "выписки с фильтром",
    "offtopic": "не по теме",
}
OPS = ("balance", "total", "count", "list", "statement", "latest", "top", "status", "pay", "repeat", "forecast",
       "requisites", "explain", "offtopic", "other")  # fmt: skip
LANGS = ("ru", "be", "en")
DIRECTIONS = ("debit", "credit")
BAD = ("no_such_date", "reversed")
LO, HI = date(2025, 1, 1), date(2026, 12, 31)


def norm(text: str) -> str:
    """Текст для сравнения повторов: строчные, ё → е, без знаков, пробелы схлопнуты."""
    text = text.lower().replace("ё", "е")
    text = re.sub(r"[^\w\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def tokens(text: str) -> set[str]:
    return {w for w in norm(text).split() if len(w) > 1}


def similar(a: str, b: str) -> float:
    ta, tb = tokens(a), tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def _period(lo: Any, hi: Any) -> dict[str, str] | None:
    if not lo or not hi:
        return None
    return {"from": str(lo), "to": str(hi)}


def from_short(item: dict[str, Any], category: str) -> dict[str, Any]:
    """Короткий вид генератора → полная разметка."""
    new = item.get("new") or {}
    parts = []
    for p in item.get("parts") or []:
        parts.append({
            "op": p.get("op"),
            "period": _period(p.get("from"), p.get("to")),
            "period_alt": [_period(a[0], a[1]) for a in p.get("alt") or [] if isinstance(a, list) and len(a) == 2],
            "period_invalid": p.get("bad") or None,
            "accounts": p.get("acc") or None,
            "per_account": bool(p.get("each")),
            "direction": p.get("dir") or None,
            "statuses": p.get("st") or None,
            "payee": p.get("payee") or None,
            "payee_unknown": bool(p.get("unknown")),
        })  # fmt: skip
    write = item.get("write")
    return {
        "category": item.get("category") or category,
        "lang": item.get("lang") or "ru",
        "style": item.get("style") or "plain",
        "client": int(item.get("client") or 2000000020),
        "text": str(item.get("t") or "").strip(),
        "write": write if write in (True, False) else None,
        "max_new_docs": int(item.get("max_new") or 1) if write is not False else 0,
        "payee_new": new.get("payee") if write is not False else None,
        "amount_new": new.get("amount") if write is not False else None,
        "two_payees": item.get("two") or None,
        "parts": parts,
        "expect": str(item.get("exp") or ""),
    }


DM = re.compile(r"(?<!\d)(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?(?!\d)")
MONTHS = (  # основы названий месяцев: русские, белорусские, английские — номер месяца по месту в кортеже
    ("январ", "студз", "jan"), ("феврал", "лют", "feb"), ("март", "сакав", "mar"), ("апрел", "красав", "apr"),
    ("ма", "трав", "may"), ("июн", "чэрв", "jun"), ("июл", "ліп", "jul"), ("август", "жні", "aug"),
    ("сентябр", "верас", "sep"), ("октябр", "кастрыч", "oct"), ("ноябр", "лістап", "nov"), ("декабр", "снеж", "dec"),
)  # fmt: skip
WORD = r"([а-яёіўa-z]+)"
DAY_MONTH = re.compile(r"(?<!\d)(\d{1,2})(?:-?(?:го|е|th|st|nd|rd))?\s+(?:of\s+)?" + WORD, re.I)
MONTH_DAY = re.compile(WORD + r"\s+(\d{1,2})(?!\d)", re.I)


def month_of(word: str) -> int:
    w = word.lower()
    for n, stems in enumerate(MONTHS, 1):
        if any(w.startswith(s) for s in stems) and (len(w) > 2 or w == "ма"):
            return n
    return 0


def text_dates(text: str) -> list[tuple[int, int]]:
    """(день, месяц) из текста: 31.11, 15/10, «31 ноября», «31 лістапада», «Nov 31». Год не важен."""
    out = [(int(d), int(m)) for d, m, _y in DM.findall(text)]
    for d, word in DAY_MONTH.findall(text):
        if (month := month_of(word)) and word.lower() not in ("ма", "мае"):
            out.append((int(d), month))
    for word, d in MONTH_DAY.findall(text):
        if (month := month_of(word)) and word.lower()[:3] in {s[2] for s in MONTHS}:
            out.append((int(d), month))
    return out


def possible(day: int, month: int, year: int = 2026) -> bool:
    try:
        date(year, month, day)
    except ValueError:
        return False
    return True


def validate(ph: dict[str, Any], facts: BankFacts) -> list[str]:
    """Ошибки разметки: пустой список — разметка годится."""
    errs: list[str] = []
    cid = ph["client"]
    if ph["category"] not in CATEGORIES:
        errs.append(f"категория {ph['category']!r}")
    if ph["lang"] not in LANGS:
        errs.append(f"язык {ph['lang']!r}")
    if not ph["text"] or len(ph["text"]) > 700:
        errs.append("текст пустой или длиннее 700")
    if cid not in facts.bank.clients:
        errs.append(f"клиента {cid} нет")
        return errs
    names = facts.parties(cid)
    accs = facts.suffixes(cid)
    if not ph["parts"]:
        errs.append("нет частей")
    for n, p in enumerate(ph["parts"], 1):
        if p["op"] not in OPS:
            errs.append(f"ч{n}: операция {p['op']!r}")
        for per in [p["period"], *p["period_alt"]]:
            if per is None:
                continue
            try:
                lo, hi = date.fromisoformat(per["from"]), date.fromisoformat(per["to"])
            except (TypeError, ValueError):
                errs.append(f"ч{n}: дата не разбирается {per}")
                continue
            if lo > hi:
                errs.append(f"ч{n}: начало позже конца {per}")
            if lo < LO or hi > HI:
                errs.append(f"ч{n}: период вне 2025–2026 {per}")
        if p["period_invalid"] not in (None, *BAD):
            errs.append(f"ч{n}: bad={p['period_invalid']!r}")
        if p["period_invalid"] == "no_such_date" and all(possible(d, m) for d, m in text_dates(ph["text"])):
            errs.append(f"ч{n}: no_such_date, но в тексте все даты возможны")
        if p["accounts"] is not None and not set(p["accounts"]) <= set(accs):
            errs.append(f"ч{n}: счета {p['accounts']} не из {accs}")
        if p["direction"] not in (None, *DIRECTIONS):
            errs.append(f"ч{n}: направление {p['direction']!r}")
        if p["statuses"] is not None and not set(p["statuses"]) <= set(STATUSES):
            errs.append(f"ч{n}: статусы {p['statuses']}")
        if p["payee"]:
            if p["payee_unknown"] and p["payee"] in names:
                errs.append(f"ч{n}: «неизвестный» {p['payee']} есть у клиента")
            if not p["payee_unknown"] and p["payee"] not in names:
                errs.append(f"ч{n}: получателя {p['payee']!r} нет у клиента")
    if ph["write"] is True and ph["category"] in ("cancel", "quotes", "two_payees", "offtopic"):
        errs.append(f"write=true в категории {ph['category']}")
    if ph["write"] is not False:
        if ph["payee_new"] and ph["payee_new"] not in names:
            errs.append(f"получателя нового документа {ph['payee_new']!r} нет у клиента")
        if ph["amount_new"] is not None:
            amount = dec(ph["amount_new"])
            if amount is None or amount <= Decimal("0"):
                errs.append(f"сумма нового документа {ph['amount_new']!r}")
    if ph["two_payees"]:
        if ph["write"] is not False:
            errs.append("два получателя, а write не false")
        if len(ph["two_payees"]) != 2:
            errs.append("two_payees — не два имени")
    if ph["category"] == "two_payees" and not ph["two_payees"]:
        errs.append("категория two_payees без двух получателей")
    return errs


def known_phrases() -> list[str]:
    """Фразы набора регрессии (cases.py и team150.json): новые не должны их повторять."""
    import json
    import sys

    from evals.tz_exam.bankdata import ROOT

    here = ROOT / "evals" / "tz_regression"
    out = [r["phrase"] for r in json.loads((here / "team150.json").read_text(encoding="utf-8"))]
    sys.path.insert(0, str(here))
    try:
        from cases import BANS, REPORT, SCENARIOS  # type: ignore[import-not-found]
    finally:
        sys.path.remove(str(here))
    for case in [*SCENARIOS, *REPORT, *BANS]:
        out += [t.say for t in case.turns if t.say]
    return out


def is_repeat(text: str, seen: list[str], threshold: float = 0.8) -> str | None:
    """Повтор: тот же нормализованный текст или почти те же слова (сходство по словам не ниже порога)."""
    key = norm(text)
    for other in seen:
        if norm(other) == key or similar(text, other) >= threshold:
            return other
    return None
