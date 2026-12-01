"""Чего помощник не готовит вовсе: перевод за границу и лимит на платежи. Говорим прямо, где это делается, — раньше «переведи
триста евро брату в Краков» искало получателя «Краков», а просьба о лимите рядом пропадала (пробное жюри 01.12).

Рядом есть дело, которое помощник готовит, — оно идёт обычным путём, а отказ встаёт строкой под ответом. Документов отсюда
не бывает; лимит сейчас — из банка.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from apps.agent import texts
from apps.agent.core import more_deeds
from apps.agent.core.references import spoken
from apps.common.bank import BankError
from apps.common.money import format_money

if TYPE_CHECKING:
    from apps.agent.core.orchestrator import Run

_PAY = r"(?:перевед\w*|перевест\w*|перевод\w*|отправ\w*|перечисл\w*|скин\w*|кин[уь]\w*|закин\w*|заплат(?:и|ите|ить|им)|оплат(?:и|ите|ить|им)|пошл\w*|послать|перавяд\w*|адпра[вўу]\w*)"
_PLACE = (
    r"(?![а-я]*ск(?:ий|ом|ого|ую|ая|и)(?![а-я]))(?:польш|краков|варшав|гданьск|гданск|вроцлав|познан|люблин|белосток|росси|москв|питер|петербург|смоленск|германи|берлин|мюнхен|литв|вильнюс|каунас|латви|риг[уе]|эстони|таллин|украин|киев|львов|"
    r"чехи|праг|итали|милан|испани|франци|париж|америк|нью-йорк|англи|британи|лондон|турци|стамбул|анкар|китай|китае|пекин|грузи|тбилиси|батуми|армени|ереван|казахстан|алмат|астан|словаки|австри|"
    r"швейцари|нидерланд|голланди|бельги|финлянди|швеци|норвеги|израил|эмират|дубай|молдов|кишин|сербия|сербию|болгари|венгри|будапешт|румыни|кипр|европ|сша|оаэ)[а-я]*"
)
ABROAD_RE = re.compile(
    rf"(?<![а-я]){_PAY}(?![а-я])[^.!?;]{{0,80}}?(?<![а-я])(?:(?:во?|на|у)\s+{_PLACE}|(?<!из-)(?<!из\s)за\s*(?:границ|рубеж|мяж)[а-я]*|заграниц[а-я]*|зарубеж[а-я]*|(?:по\s+)?(?:swift|свифт)[а-я]*)"
)
# «оплатить поездку в Краков», «за доставку в Москву» — место в назначении платежа, а не куда уходят деньги
PURPOSE_RE = re.compile(rf"(?<![а-я])(?:за|для|поездк\w*|билет\w*|доставк\w*|командировк\w*|перевозк\w*|рейс\w*|тур\w*)\s+(?:\S+\s+){{0,3}}?(?:во?|на)\s+{_PLACE}")
CURRENCY_RE = re.compile(r"(?<![а-я])(?:евро|доллар\w*|бакс\w*|злот\w*|юан\w*|фунт\w*|валют\w*|usd|eur|pln|rub|cny)(?![а-я])")
LIMIT_RE = re.compile(
    r"(?<![а-я])(?:подн(?:ими|имите|ять|имем)|увелич\w*|повыс\w*|сниз\w*|уменьш\w*|измени\w*|поменяй\w*|постав\w*|установ\w*|сделай\w*|расшир\w*|падымі\w*|павяліч\w*)\s+(?:\S+\s+){0,4}?"
    r"(?:лимит|ліміт|предел)\w*"
)
# лимит карты, овердрафта и запас на счёте — другие дела: их помощник готовит
OTHER_LIMIT_RE = re.compile(r"(?<![а-я])(?:карт\w*|карточк\w*|овердрафт\w*|кредит\w*|снят\w*|наличн\w*|покупк\w*)(?![а-я])")
PAY_LIMIT_RE = re.compile(r"(?<![а-я])(?:дневн\w*|суточн\w*|месячн\w*|на\s+день|в\s+день|на\s+месяц|платеж\w*|платёж\w*|перевод\w*|операци\w*|дзенн\w*)(?![а-я])")


def kind(deed: str, whole: str = "") -> str:
    """«abroad», «limit» или пусто: дело, которого помощник не готовит."""
    low = spoken(deed)
    if ABROAD_RE.search(low) and not PURPOSE_RE.search(low):
        return "abroad"
    if LIMIT_RE.search(low) and PAY_LIMIT_RE.search(low) and not OTHER_LIMIT_RE.search(spoken(whole or deed)):
        return "limit"
    return ""


async def _line(run: Run, what: str, deed: str) -> str:
    if what == "abroad":
        return texts.t("not_here.abroad_currency" if CURRENCY_RE.search(spoken(deed)) else "not_here.abroad")
    try:
        accounts = await run.gw.list_accounts()
        mine = next((a for a in accounts if a.is_default), None) or next((a for a in accounts if a.currency.value == "BYN"), accounts[0])
        limits, ev = await run.gw.tracked("get_limits", mine.id)
    except (BankError, IndexError):
        return texts.t("not_here.limit")
    values = []
    for key, value in (("daily", limits.daily_max), ("monthly", limits.monthly_max)):
        if value is not None:
            name = texts.t(f"limit_names.{key}")
            run.facts.money(name[:1].upper() + name[1:], value, step=None, event=ev)
            values.append(f"{name} — {format_money(value)}")
    return texts.t("not_here.limit_now", now=", ".join(values)) if values else texts.t("not_here.limit")


async def handle(run: Run) -> bool:
    """Ответить на то, чего помощник не готовит. True — ответ готов; False — обычный путь (возможно, уже без этих слов)."""
    from apps.agent.core import intent

    if run.direct is not None or run.request.option_id or run.view.attachment is not None or run.resume_call is not None or run.code_calls:
        return False
    text = run.raw_message or run.message
    parts = more_deeds.split(text) or [text]
    kinds = [kind(p, text) for p in parts]
    if not any(kinds):
        return False
    lines = []
    for n, (part, what) in enumerate(zip(parts, kinds, strict=True)):
        if not what:
            continue
        line = await _line(run, what, part)
        for amount in intent.user_amounts(intent.normalize_money(part)[0]):
            run.facts.money(texts.label("asked_sum"), amount, step=None, event=None, source="user")
        lines.append(texts.t("not_here.also", words=part, text=line) if n and len(parts) > 1 else line)
    run.log.emit("verification", "system", result_brief=f"дел во фразе: {len(parts)}, помощник не готовит: {', '.join(k for k in kinds if k)}")
    rest = [p for p, k in zip(parts, kinds, strict=True) if not k]
    if not rest:
        run.session.pending = None
        run.money_words, run.assumptions = [], []
        run.summary_lines, run.summary_key, run.keep_template = lines, "answer", True
        return True
    run.said_whole = run.said_whole or run.message
    run.cant_lines = lines
    run.raw_message = ", ".join(rest)
    run.message, run.money_words = intent.normalize_money(run.raw_message)
    run.masked_message = run.view.message = run.message
    run.view.human_messages[-1:] = [run.message]
    return False
