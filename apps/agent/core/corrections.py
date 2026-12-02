"""Поправка только что подготовленного документа живыми словами (docs/19, круг 1).

«Нет, не 190, а 453 руб.», «давай 287,28, а не 267», «исправь на 287,28 и скажи, сколько с комиссией», «переводить надо
не бухгалтеру, а офис-мастер», «назначение поменяйте на „за электричество“». Что поправлено — решает код: прежний
неподписанный черновик отменяется, новый готовится с тем же самым, кроме названных полей.

Новое дело («заплати Ковалёву 900») поправкой не считается: в нём нет слова-поправки и есть свой получатель.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи, тексты и таблицы

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from apps.agent.core import takeback
from apps.agent.core.references import spoken

CUE_RE = re.compile(
    r"(?<![а-я])(?:нет|не\s+то|не\s+та|не\s+так|не\s+тот|ошиб\w*|исправ\w*|поправ\w*|поменя\w*|помен\w*|измен\w*|замен\w*|передела\w*|"
    r"лучше|давай(?:те)?|пусть|сделай(?:те)?|стоп\w*|стойте|стой|погод\w*|вместо|а\s+не|точнее|вернее|ой|хотя|перепут\w*|"
    r"нов\w+\s+(?:\S+\s+){0,2}?на\s+\d|"
    r"не\s+\S+(?:\s+\S+){0,5}?\s*,?\s+а\s|нужно\s+было|надо\s+было|должно\s+быть|на\s+самом\s+деле|новый\s+плат\w*|"
    r"переправ\w*|выправ\w*|змян\w*|зман\w*|скорректир\w*|обнови\w*|не,)"
)
# просьба о другом деле рядом с поправкой: «…и заодно покажи остаток» — поправка остаётся поправкой
PURPOSE_RES = (
    re.compile(
        r"назначени\w*(?:\s+платежа)?\s*(?:(?:надо|нужно|лучше|пусть|давай|можно|мне|пожалуйста|просто)\s+)*"
        r"(?:поменя\w*|помен\w*|измен\w*|замен\w*|исправ\w*|сдела\w*|напиш\w*|укаж\w*|постав\w*|пусть\s+будет|будет|другое|такое|"
        r"переправ\w*|поправ\w*|должно\s+быть)?\s*(?:на|:|—|-|,)?\s*[«\"„]?(?P<p>[^«»\"“”.!?]{3,160})"
    ),
    re.compile(
        r"(?:поменя\w*|измен\w*|исправ\w*|замен\w*|помен\w*)\s+назначени\w*(?:\s+платежа)?\s*(?:на|:|—|-)?\s*[«\"„]?(?P<p>[^«»\"“”.!?]{3,160})"
    ),
    re.compile(
        r"в\s+назначени\w*\s+(?:напиш\w*|укаж\w*|постав\w*|пусть\s+будет|должно\s+быть)\s*[:«\"„-]*\s*(?P<p>[^«»\"“”.!?]{3,160})"
    ),
)
_STOP_TAIL = re.compile(
    r"[\s,]+(?:плиз|пожалуйста|пж|спасибо|пожалуй|если\s+можно|ладно|ок|ага|ну\s+то\s+есть|то\s+есть|а\s+не|вместо|мне\s+так|остальное|"
    r"сумм\w+|а\s+сумм\w+|получател\w+|и\s+всё|и\s+все|так\s+удобнее).*$"
)
# точка и запятая между цифрами («242.56») предложение не делят
_C = r"(?:[^.!?;]|(?<=\d)\.(?=\d))"
_W = r"(?:[^.!?;,]|(?<=\d)[.,](?=\d))"
NOT_X_A_Y = re.compile(r"(?<![а-я])не\s+(?P<x>" + _C + r"{1,70}?)[\s,]+а\s+(?:на\s+|для\s+|в\s+)?(?P<y>" + _C + r"{2,70})")
Y_A_NE_X = re.compile(r"(?P<y>" + _W + r"{2,70})[\s,]+а\s+не\s+(?P<x>" + _W + r"{1,70})")
# «то есть на 220 вместо 270», «итого 220», «в итоге выйдет 220» — новая сумма названа прямо
TOTAL_SAID = re.compile(
    r"(?:то\s+есть|т\.?\s?е\.?|итого|в\s+итоге|получится|получается|выйдет|выходит|выйдзе|всего|станет|будет|будзе|должна\s+быть|"
    r"передела\w*(?:,?\s+пожалуйста,?)?\s+на|исправ\w*(?:,?\s+пожалуйста,?)?\s+на)\s+(?:\S+\s+){0,2}?(?:на\s+)?(?P<y>\d[\d\s]*(?:[.,]\d{1,2})?)"
)
INSTEAD = re.compile(r"(?P<y>\d[\d\s]*(?:[.,]\d{1,2})?)\s*(?:byn\s*)?(?:вместо|заместо)\s+(?P<x>\d[\d\s]*(?:[.,]\d{1,2})?)")
# вопрос о сумме — не поправка: «почему списывается 445,20, а не 444?»
WHY_SENTENCE = re.compile(
    r"(?:(?<=[.!?\n])|^)\s*[^.!?\n]*(?<![а-я])(?:почему|откуда|зачем|из\s+чего|чего\s+это|с\s+чего|что\s+за|чаму|адкуль)"
    r"(?:[^.!?\n]|(?<=\d)[.](?=\d))*[.!?]?"
)
NEW_ON = re.compile(r"нов\w+\s+(?:\S+\s+){0,3}?на\s+(?P<y>\d[\d\s]*(?:[.,]\d{1,2})?)")
FIX_ON = re.compile(
    r"(?:исправ\w*|поменя\w*|помен\w*|измен\w*|замен\w*|сдела\w*|поправ\w*|давай\w*|пусть|выправ\w*|змян\w*|переправ\w*)\s+(?:\S+\s+){0,4}?"
    r"(?:на\s+|будет\s+)?(?P<y>\d[\d\s]*(?:[.,]\d{1,2})?)"
)
MUST_BE = re.compile(r"(?:нужно|надо|должно)\s+(?:было|быть)?\s*(?:\S+\s+){0,3}?(?P<y>\d[\d\s]*(?:[.,]\d{1,2})?)")
# «замени Альфу на Бету», «Альфу замени на Бету», «поменяй получателя с Альфы на Бету» — новый получатель после «на»
# (q141+142: раньше получателем становилось «Альфу на бету в этом черновике» — то есть прежний)
SWAP_XY = re.compile(r"(?:замени\w*|поменя\w*|измени\w*|исправ\w*)\s+(?:получател\w*\s+)?(?:с\s+)?(?P<x>[а-яё«»\"-]{3,40}?)\s+на\s+(?P<y>[^.!?;]{2,60})")
XY_SWAP = re.compile(r"(?P<x>[а-яё-]{3,40})\s+(?:замени\w*|поменя\w*|измени\w*)\s+на\s+(?P<y>[^.!?;]{2,60})")
NOT_PAYEE_X = re.compile(r"(?:сумм|назначени|основани|дат|сч[её]т|месяц|период|текст|коммент|срок|получател|счет)")
RECIPIENT_HEAD = re.compile(
    r"(?:получател\w*|адресат\w*)\s+(?:\S+\s+){0,3}?(?:поменя\w*|измен\w*|исправ\w*|замен\w*|другой|должен\s+быть|нужен|на|—|-|:)\s*(?:на\s+)?"
    r"(?P<y>[^.!?;,]{2,60})"
)
SAME_SUM_RE = re.compile(
    r"сумм\w*\s+(?:\S+\s+){0,2}?(?:та\s+же|такая\s+же|ту\s+же|такую\s+же|прежн\w+|не\s+меня\w*|остав\w*|тая\s+ж|такая\s+ж)|"
    r"(?:та|ту|такая|такую|той|такой)\s+же\s+(?:самая\s+|самую\s+)?сумм\w*|прежн\w+\s+сумм\w*"
)
FEE_SUM_RE = re.compile(
    r"\d[\d\s]*(?:[.,]\d{1,2})?\s*(?:BYN|руб\w*|р\.?)?\s*(?:\S+\s+)?комисс\w*|комисс\w*\s+(?:\S+\s+){0,2}?\d[\d\s]*(?:[.,]\d{1,2})?\s*(?:BYN|руб\w*|р\.?)?",
    re.IGNORECASE,
)
_PRONOUN_X = re.compile(r"^(?:ему|ей|им|тому|той|этому|этой|туда|ему\s+же|этим|тем)$")
WHEN_RE = re.compile(
    r"(?:перенеси|перенести|лучше|давай|на)\s+(?:на\s+)?(?P<w>завтра|послезавтра|понедельник|вторник|среду|четверг|пятницу|субботу|воскресенье|"
    r"через\s+\S+\s+\S+|\d{1,2}\s+(?:январ|феврал|март|апрел|ма[яй]|июн|июл|август|сентябр|октябр|ноябр|декабр)\w*|\d{1,2}\.\d{1,2}(?:\.\d{4})?)"
)


@dataclass
class Correction:
    amount: Decimal | None = None
    recipient: str = ""
    purpose: str = ""
    when: str = ""
    exact: bool = False  # назначение продиктовано после «назначение -/:» — дословно
    append: bool = False  # «добавь в назначение …»: прежнее назначение остаётся, слова — в конец

    def fields(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if self.amount is not None:
            out["amount"] = self.amount
        if self.recipient:
            out["recipient"] = self.recipient
        if self.purpose:
            out["purpose_add" if self.append else "purpose"] = self.purpose
            if self.exact:
                out["purpose_exact"] = True
        if self.when:
            out["when"] = self.when
        return out


def _amounts(text: str) -> list[Decimal]:
    from apps.agent.core import intent

    clean, _ = intent.normalize_money(text, about_money=True)
    return [a for a in intent.user_amounts(clean) if a > 0]


def _amount_fix(text: str, current: Decimal | None) -> Decimal | None:
    from apps.agent.core import intent

    clean, _ = intent.normalize_money(text, about_money=True)
    low = spoken(clean)
    if SAME_SUM_RE.search(low) and current is not None:
        return None  # «сумма та же, 78 рублей» — сумму не поправляют, сколько бы чисел ни было рядом
    for m in reversed(list(FEE_SUM_RE.finditer(clean))):
        # «и не забудьте про 1 рубль 20 копеек комиссии» — это комиссия, а не новая сумма
        clean = clean[: m.start()] + " " * (m.end() - m.start()) + clean[m.end() :]
    low = spoken(clean)
    all_amounts = [a for a in intent.user_amounts(clean) if a > 0]
    if not all_amounts:
        return None
    # «не 545, а 127… то есть 172, ой нет, 127»: взятое назад суммой не становится
    final = list(dict.fromkeys(takeback.amounts(clean)))
    if len(final) == 1 and len(set(all_amounts)) > 1:
        return final[0] if final[0] != current else None
    fresh = [a for a in dict.fromkeys(all_amounts) if a != current]
    # сумма сказана дважды («убавить на 50, то есть на 220 вместо 270»): верна та, что сходится с прежней
    for rx in (INSTEAD, TOTAL_SAID):
        m = rx.search(low)
        if m:
            y = [a for a in intent.user_amounts(clean[m.start("y") : m.end("y") + 1]) if a > 0]
            if y and y[0] != current and (rx is INSTEAD or len(fresh) > 1):
                return y[0]
    for rx in (NOT_X_A_Y, Y_A_NE_X):
        m = rx.search(low)
        if m:
            y = [a for a in intent.user_amounts(clean[m.start("y") : m.end("y")]) if a > 0]
            if y:
                pick = y[-1] if rx is Y_A_NE_X else y[0]
                return pick if pick != current else None
    for rx in (NEW_ON, FIX_ON, MUST_BE):
        m = rx.search(low)
        if m:
            y = [a for a in intent.user_amounts(clean[m.start("y") : m.end("y") + 1]) if a > 0]
            if y and y[0] != current and y[0] in fresh:
                return y[0]
    if len(fresh) == 1:
        return fresh[0]
    return None


def _recipient_fix(text: str) -> str:
    low = spoken(text).replace("«", "").replace("»", "").replace('"', "")
    for rx in (SWAP_XY, XY_SWAP, NOT_X_A_Y, Y_A_NE_X, RECIPIENT_HEAD):
        # поправился на ходу («не стройдреву, а Олегу… нет, не так: не Связь, а Алексей») — верна последняя поправка
        for m in reversed(list(rx.finditer(low))):
            y = re.sub(r"\d[\d\s.,]*(?:byn|руб\w*|р\.?|коп\w*)?", " ", m.group("y")).strip(" ,.-")
            x = (m.groupdict().get("x") or "").strip(" ,.-")
            if rx in (SWAP_XY, XY_SWAP):
                if NOT_PAYEE_X.match(x):
                    continue  # «замени сумму на 300», «поменяй назначение на …» — не получатель
                # «на Бету в этом черновике»: хвост о документе — не часть имени
                y = re.split(r"[,]|\s+(?:в|у)\s+(?:этом|данном|том|моём|моем)?\s*(?:черновик|документ|плат[её]ж|платежк)", y)[0].strip()
            if rx is Y_A_NE_X:
                y = y.split(" ", 12)[-1] if False else y
            y = re.sub(
                r"^(?:для|в|на|к|фирме|компании|ип|ооо|чуп|это|нужно|надо|переведи\w*|перевод\w*)\s+", "", y
            ).strip()
            y = re.sub(
                r"^(?:(?:то\s+есть|т\.?\s?е\.?|ноль\s+копеек|копе\w+|давай\w*|пусть|лучше|нужно|надо|сделай\w*|исправь\w*|поменяй\w*|измени\w*|на|будет|сумм\w+|нет|ой|точнее|вернее|"
                r"хочу|просил\w*|перевод\w*|платеж\w*|плат[её]ж)\s*)+(?![а-я])", "", y
            ).strip()
            if not y or not re.search(r"[а-яa-z]{3,}", y):
                continue
            if re.search(r"\d", m.group("y")) and not re.search(r"[а-я]{4,}", re.sub(r"(руб\w*|коп\w*|byn)", "", y)):
                continue  # «не 300, а 350» — сумма, а не получатель
            if re.match(r"(?:за|назначени\w*|сумм\w*|на\s+\d|с\s+комисси\w*|потом|завтра)", y):
                continue
            if x and not _PRONOUN_X.match(x) and re.match(r"за\s", x):
                continue  # «не за ключи, а за электричество» — назначение
            return y[:60]
    return ""


_POLITE = re.compile(r",?\s*(?:пожалуйста|пож|пжл?|плиз|будьте\s+добры|будь\s+добр\w*|если\s+можно|кали\s+ласка)\s*,?(?=[\s:.!?]|$)", re.IGNORECASE)


# «назначение не то, за доставку»: «не то» — о прежнем, в новое назначение не идёт (круг проверяющих 2)
_NOT_THAT = re.compile(
    r"^(?:(?:там|это|у\s+меня|у\s+тебя|вообще|стоит|написано|указано)\s+)*(?:не\s+(?:то|та|тот|так\w*|верн\w*|правильн\w*|подходит)|неправильн\w*|неверн\w*|"
    r"друго[ей]|ошибочн\w*|ошибка|исправ\w*|измени\w*|поменя\w*|замени\w*)[\s,.:;—–-]+(?:(?:на|а|нужно|надо|должно\s+быть|будет|пусть\s+будет|напиши\w*|укажи\w*)\s+)*",
    re.IGNORECASE,
)


# «назначение - оплата по счету 1183 от 24.11.2026»: после тире или двоеточия — дословно до конца реплики (круг 3, А8)
EXPLICIT_PURPOSE_RE = re.compile(r"(?:^|[\s,.;:(])(?:назначени[еяю]|прызначэнне)(?:\s+плат[её]жа|\s+плацяжу)?\s*[-–—:=]\s*(?P<p>\S.*)$", re.IGNORECASE | re.DOTALL)


def explicit_purpose(text: str) -> str:
    m = EXPLICIT_PURPOSE_RE.search(text or "")
    said = m.group("p").strip() if m is not None else ""
    if len(said) > 2 and (said[0], said[-1]) in (("«", "»"), ('"', '"'), ("„", "“")):
        said = said[1:-1].strip()
    return said[:210] if len(said) >= 3 else ""


def _purpose_fix(text: str) -> str:
    """Новое назначение из поправки — через того же сторожа, что и перед документом: «не аренда, а за воду» — «за воду»."""
    from apps.agent.core import purposes

    found = _purpose_said(text)
    return purposes.guard(found) if found else ""


# «назначение этого черновика на …»: ссылка на документ — не часть нового назначения (q139+140: «этого черновика на»)
_THIS_DOC = re.compile(r"(?<![а-яё])(?:у\s+|в\s+)?(?:этого|этот|эту|этой|этом|этому)\s+(?:черновик\w*|документ\w*|плат[её]ж\w*|платежк\w*|поручени\w*)\s*", re.I)


def _purpose_said(text: str) -> str:
    text = re.sub(r"\s+", " ", _POLITE.sub(" ", _THIS_DOC.sub(" ", text))).replace(" :", ":")
    low = spoken(text)
    for rx in PURPOSE_RES:
        m = rx.search(low)
        if m:
            start, end = m.start("p"), m.end("p")
            raw = text[start:end].strip(' «»"„“,-—:')
            cut = _STOP_TAIL.search(spoken(raw))
            if cut:
                raw = raw[: cut.start()].strip()
            raw = re.sub(r"^(?:на|будет|пусть\s+будет)\s+", "", raw, flags=re.IGNORECASE).strip(' «»"„“')
            # «вместо налога — за ремонт станка»: новое — после тире или «поставьте»
            m2 = re.match(r"(?:вместо|заместо)\s+[^—–:-]{2,40}?(?:\s*[—–:-]+\s*|\s+(?:поставь\w*|напиши\w*|укажи\w*)\s+)(?:за\s+)?(?P<p>.{3,})$", raw, re.IGNORECASE)
            raw = m2.group("p").strip(' «»"„“') if m2 else raw
            raw = _NOT_THAT.sub("", raw).strip(' «»"„“,-—:')
            if len(raw) >= 3 and not re.fullmatch(
                r"(?:то\s+же|тоже|прежнее|как\s+было|оставь\w*|не\s+трогай\w*|такое\s+же).*", spoken(raw)
            ):
                return raw[:200]
    m = re.search(r"(?<![а-я])не\s+за\s+[^,.]{2,40}[\s,]+а\s+за\s+(?P<p>[^,.!?]{3,80})", low)
    if m:
        return "Оплата за " + text[m.start("p") : m.end("p")].strip()
    return ""


_NUMBERED = re.compile(r"[,\s]*(?:по\s+)?(?:сч[её]т\w*|акт\w*|накладн\w*|договор\w*)?\s*№\s*[\w/-]+(?:\s+от\s+\d{1,2}\.\d{1,2}\.\d{2,4})?", re.IGNORECASE)
_MONTHS = r"(?:январ|феврал|март|апрел|ма[йя]|июн|июл|август|сентябр|октябр|ноябр|декабр)\w*"


# «по договору № 5-К от 16.01.2023»: договор у нового платежа тот же, в отличие от счёта, акта и накладной
_CONTRACT = re.compile(r"(?:по\s+)?договор\w*\s*(?:№\s*)?[\w/-]*\d[\w/-]*(?:\s+от\s+\d{1,2}\.\d{1,2}\.\d{2,4})?", re.IGNORECASE)


def without_number(purpose: str) -> str:
    """Прошлое назначение без номера счёта, даты и месяца: они относились к прошлому платежу."""
    kept = [m.group(0) for m in _CONTRACT.finditer(purpose or "")]
    out = _NUMBERED.sub("", _CONTRACT.sub("\x00", purpose or ""))
    out = re.sub(r"[,\s]*(?:за|от)\s+(?:\d{1,2}\.\d{1,2}\.\d{2,4}|" + _MONTHS + r"(?:\s+\d{4})?(?:\s*г(?:ода|\.)?)?)", "", out, flags=re.I)
    out = re.sub(r"\s+", " ", out).strip(" ,.;—-")
    out = re.sub(r"^(?:оплата|платеж|платёж|перевод)\s*[.;:—-]\s*(?=[А-ЯЁ])", "", out, flags=re.IGNORECASE)  # «Оплата. Услуги связи»
    for text in kept:
        out = out.replace("\x00", text, 1)
    return out if len(out.split()) >= 2 else ""


# «В т. ч. НДС 20 % — 23,33 BYN»: сумма налога считалась от прошлой суммы. «Без НДС» и ставка без суммы остаются
_VAT = r"[\s.,;—–-]*(?:(?:в\s+т(?:ом)?\.?\s*ч(?:исле)?\.?|включая)\s*)?НДС\s*"
_VAT_SUM = re.compile(
    _VAT + r"(?:\(?\d{1,2}\s*%\)?\s*[—–:,-]?\s*\d[\d\s]*(?:[.,]\d{1,2})?|[—–:-]?\s*\d[\d\s]*[.,]\d{2})(?!\s*%)\s*(?:BYN|бел\.?\s*руб\w*|руб\w*|р\.)?",
    re.IGNORECASE,
)


def without_vat_sum(purpose: str) -> str:
    """Прошлое назначение без суммы НДС: при другой сумме платежа она неверна."""
    return re.sub(r"\s{2,}", " ", _VAT_SUM.sub("", purpose or "")).strip(" ,.;—–-")


def again_purpose(purpose: str) -> str:
    """Прошлое назначение для нового платежа: без номера и даты прошлого счёта и без суммы прошлого НДС."""
    return without_number(without_vat_sum(purpose)) if _NUMBERED.search(purpose or "") or _VAT_SUM.search(purpose or "") else (purpose or "").strip()


# «тогда ещё одно: тот же перевод, только Савицкому», «и ему столько же» — второй платёж рядом с первым, а не поправка
ANOTHER_RE = re.compile(
    r"(?<![а-я])(?:ещ[её]\s+(?:один|одна|одно|одну|раз|перевод|плат[её]ж|столько|такой|такую|такая|по)|(?:а|и|тогда|теперь|потом)\s+ещ[её]|яшчэ|"
    r"также|тоже|таксама|(?:тот|такой|той|тый)\s+ж[еэ]?\s+(?:самый\s+)?(?:перевод|плат[её]ж|пераказ|плацеж)|то\s+же\s+самое|столько\s+же|"
    r"(?:ту|такую|та|такая)\s+же\s+(?:самую\s+|самая\s+)?сумм\w*|сумм\w*\s+(?:та|такая)\s+же|втор(?:ой|ую|ое)\s+(?:перевод|плат[её]ж|платежк)|"
    r"нов(?:ый|ую)\s+(?:перевод|плат[её]ж|платежк)|отдельн\w+\s+(?:перевод|плат[её]ж|платежк)|следующ\w+\s+(?:перевод|плат[её]ж)|теперь|затем)(?![а-я])"
)
# прежнего получателя отменяют: «не ему», «ошибся», «поменяй получателя», «вместо Ковалёва», «нет, лучше Савицкому»
NOT_HIM_RE = re.compile(
    r"(?<![а-я])(?:не\s+(?:ему|ей|им|тому|той|туда|этому|этой|тем|этим|то|так|тот|та)(?![а-я])|ошиб\w*|перепута\w*|напута\w*|вместо|заместо|замест|"
    r"исправ\w*|поправ\w*|поменя\w*|помен\w*|замен\w*|измени\w*|переделай\w*|змян\w*|нет[\s,.!]+(?:не|лучше|давай\w*|надо|нужно|это|пусть)|"
    r"другому\s+(?:человек\w*|получател\w*|чалавек\w*)|получател\w*\s+(?:другой|не\s+тот|поменя\w*|сменить))|^(?:ой|нет|не)(?![а-я])"
)


# явная поправка: без неё «заплати ковалёву 16 за аренду кинь давай быстрее» — новый платёж, а не замена прежнего
EXPLICIT_RE = re.compile(
    r"^(?:(?:ну|а|да|слушай|блин)[\s,.!]+)*(?:нет|не|неа|ой|стоп)(?![а-я])|(?<![а-я])(?:лучше|исправ\w*|поправ\w*|поменя\w*|помен\w*|измен\w*|замен\w*|передела\w*|вместо|заместо|ошиб\w*|перепут\w*|точнее|вернее|"
    r"надо\s+было|нужно\s+было|должно\s+быть|змян\w*|выправ\w*|не\s+то|не\s+так|не\s+тот|не\s+та)(?![а-я])|(?<![а-я])а\s+не\s|(?<![а-я])не\s+\S+(?:\s+\S+){0,5}?\s*,?\s+а\s"
)
FILLER_RE = re.compile(r"(?<![а-я])(?:ну|давай(?:те)?|тогда|пусть)(?![а-я])")


def filler_only(message: str, current: Decimal | None, total: Decimal | None = None) -> bool:
    """Вся «поправка» держится на слове-присказке: без «ну», «давай», «тогда» её в реплике нет (круг 3, Н14)."""
    low = spoken(message)
    if EXPLICIT_RE.search(low.strip()) or not FILLER_RE.search(low):
        return False
    return find(FILLER_RE.sub(" ", low).strip(), current, fresh=False, total=total) is None


# «ой не ему, пчёлке 45 рублей», «не туда, бинтснабу»: прежний получатель отвергнут — ему по такой реплике не платим никогда
NOT_THIS_PAYEE_RE = re.compile(r"(?<![а-я])не\s+(?:ему|ей|им|тому|той|туда|этому|этой|тем|этим|яму|ёй|таму)(?![а-я])")
_WHO_TAIL = re.compile(
    r"\d[\d\s]*(?:[.,]\d{1,2})?\s*(?:byn|руб\w*|р\.?|коп\w*)?|(?<![а-я])(?:а|ой|ну|да|нет|это|надо|нужно|давай\w*|лучше|переведи\w*|заплати\w*|отправь\w*|скинь\w*|фирме|компании|ооо|чуп|ип|же|пожалуйста|на|за\s+.*|byn)(?![а-я])|[,.!?;:—–-]"
)
OTHER_WHO_RE = re.compile(
    r"^\s*(?:ой|нет|неа|не|стоп|тьфу|ошибся|ошиблась|перепутал\w*|точнее|вернее|лучше|а\s+лучше|нет\s+лучше|хотя\s+лучше|исправь)[\s,.!:]+(?P<who>[а-я][а-я -]{2,40}?)"
    r"(?:\s+(?:же|надо\s+было|нужно\s+было|трэба\s+было|надо|нужно|вместо\s+(?:него|нее|этого|этой)))?[\s.!]*$"
)


def other_who(text: str) -> str:
    """Слова о новом получателе после «не ему»: «ой не ему, пчёлке 45 рублей» — «пчелке»."""
    low = spoken(text)
    m = NOT_THIS_PAYEE_RE.search(low)
    if m is None:
        return ""
    return re.sub(r"\s+", " ", _WHO_TAIL.sub(" ", low[m.end() :])).strip()[:60]


_VERB_WHO_RE = re.compile(
    r"(?<![а-я])(?:заплати|оплати|плати|переведи|перечисли|отправь|скинь|кинь|закинь|заплаци|перавядзи)(?:те|це)?\s+(?:(?:лучше|давай|тогда|теперь|пожалуйста|просто|сразу|только)\s+){0,2}"
    r"(?P<who>[а-яё][а-яё-]{3,}(?:\s+[а-яё][а-яё-]{2,})?)"
)
_NOT_WHO = frozenset({
    "лучше", "давай", "тогда", "теперь", "пожалуйста", "просто", "сразу", "только", "столько", "меньше", "больше", "половину", "остальное", "остаток", "полностью", "деньги", "рублей", "рубля", "рубль",
    "сумму", "другую", "другой", "другому", "этому", "этой", "тому", "тому же", "сегодня", "завтра", "послезавтра", "срочно", "быстро", "налог", "налоги", "взнос", "взносы", "счет", "счета", "зарплату", "туда",
    "обратно", "опять", "снова", "вместо", "всего", "ровно", "себе", "сейчас", "также", "тоже", "полтинник", "сотку", "тысячу", "пока", "хотя",
})  # fmt: skip


_PLAIN_WORD_RE = re.compile(
    r"(?:лучше|лишн|больш|меньш|поменьш|побольш|дешевл|дорож|исправ|поправ|помен|замен|измен|передел|ошиб|перепут|вместо|точн|верн|нужн|над[оа]|был|буд|должн|сдела|дава|хотел|хоч|сумм|плат|оплат|заплат|"
    r"перевод|перевед|перевес|отправ|скин|кин|получател|человек|друг|эт|тому|том|сам|мне|меня|себ|вс[ее]|еще|уже|тоже|также|просто|только|даже|короче|кароче|вообще|сразу|потом|пожалуйста|плиз|спасибо|конечно|"
    r"наверн|кажется|вроде|ладно|хорошо|блин|слуша|стой|погод|подожд|извин|прост|рубл|копе|процент|комисси|назначен|карт|сч[ее]т|белорус|столько|почему|зачем|сегодня|завтра|тысяч|тыщ|сотн|сотк|десятк|пятерк|"
    r"двадцатк|полтинник|половин|штук|копейк|такую|какую|каку|одн|перв|втор|трет|последн|общ|итог|правильн|неправильн|подписа|пиши|пусть|будет|получ|отдай|отда[йм]|плачу|нету|где|ваще|вапще|лишне)"
)
_LONE_RE = re.compile(r"(?:(?P<prep>(?<![а-я])(?:в|во|на|через|до|от|к|ко|по|из|с|со|о|об|при|для|без|под|над|за)\s+))?(?P<w>[а-яіў-]{4,})")


def stranger(text: str) -> str:
    """Имя, которого словарь имён не знает, в поправке без глагола: «нет, пчёлке 45», «лучше пупкину 45» — «пчелке», «пупкину»."""
    low = re.sub(r"(?<![а-я])(?:за|назначени[а-я]*|потому|чтобы|так\s+как)\s.*$", " ", spoken(text))
    low = re.sub(r"\d[\d\s]*(?:[.,]\d{1,2})?", " ", low)
    words = [m.group("w") for m in _LONE_RE.finditer(low) if not m.group("prep") and m.group("w") not in _NOT_WHO and not _PLAIN_WORD_RE.match(m.group("w"))]
    names = [w for w in words if re.search(r"(?:у|ю|е|ой|ей|ам|ям)$", w)]
    return " ".join(names[:2]) if names and len(words) <= 3 else ""


def who_after_verb(text: str) -> str:
    """Слова после глагола платежа, которые могут быть именем: «вместо этого заплати пчёлке 30 за учёт» — «пчелке»."""
    m = _VERB_WHO_RE.search(spoken(text))
    if m is None:
        return ""
    words = m.group("who").split()
    if words[0] in _NOT_WHO:
        return ""
    return " ".join(w for w in words if w not in _NOT_WHO)


EXPLAIN_RE = re.compile(r"(?<![а-я])(?:откуда|почему|чаму|адкуль|из\s+чего|объясн\w*|растолм\w*|поясн\w*|чего\s+это|с\s+чего)")
ORDER_FIX_RE = re.compile(
    r"(?<![а-я])(?:исправ\w*|поменя\w*|помен\w*|передела\w*|измен\w*|замен\w*|сделай\w*|зраби\w*|перепиши\w*|поправ\w*|выправ\w*|"
    r"перевед\w*|отправь\w*|змян\w*|перепроверь\s+и)"
)


_SUM = r"(?:на\s+)?\d[\d\s]*(?:[.,]\d{1,2})?\s*(?:byn|руб\w*|р\.?)?"
_ONLY = r"(?:просто|только|всего(?:\s+лишь)?|лишь|хотя\s+бы|толькі|проста)"
_SEND = r"(?:переведи|отправь|скинь|кинь|заплати|оплати|перечисли|аплаці|перавядзі)(?:те)?"
# «350», «просто сотку», «просто сотку переведи», «только 100, хватит» сразу после карточки: другая сумма того же платежа.
# «переведи 100» без «просто» — может быть и новым платежом: спросим, кому
LIGHT_SUM_RE = re.compile(
    r"(?:(?:ну|а|да|и|тогда|ладно|короче|слушай)[\s,]+){0,3}(?:(?:" + _ONLY + r"[\s,]+)?" + _SUM + r"|" + _ONLY + r"\s+" + _SEND + r"\s+" + _SUM + r"|"
    + _ONLY + r"\s+" + _SUM + r"\s*" + _SEND + r")(?:[\s,]+(?:хватит|достаточно|пожалуйста|и\s+все|и\s+хватит))*[\s.!]*"
)


# вопрос — не поправка: «а что за счета на 16 тысяч?» отменял готовый платёж и готовил новый на 16 000 (круг проверяющих 2)
QUESTION_HEAD = re.compile(
    r"^(?:(?:а|ну|и|так|эй|слушай(?:те)?|погоди(?:те)?|стоп|подожди(?:те)?|кстати|ой|да|вот)[\s,.!]+){0,3}(?:что|чё|че|чо|што|какие|какой|какая|какое|каких|каким|якия|"
    r"сколько|кольки|почему|чаму|откуда|адкуль|когда|кали|где|кто|кому|зачем|навошта|чего|чьи|чей|чья|за\s+что|на\s+что|из\s+чего|как(?!\s+(?:в\s+прошл|в\s+тот|обычно|всегда)))(?![а-я])"
)
MAY_FIX = re.compile(
    r"(?<![а-я])(?:можно|можешь|можете|может|мож|давай(?:те)?|лучше|сделай\w*|исправь\w*|поменяй\w*|измени\w*|переделай\w*|перепиши\w*|а\s+если|пусть|вместо|не\s+\d|не\s+(?:ему|ей|им|тому|той|то|так)|"
    r"надо\s+(?:было|же|на|\d)|нужно\s+(?:было|же|на|\d)|должно|хочу|зрабі|зраби|выправ|змяні)(?![а-я])"
)


def without_questions(text: str) -> str:
    """Реплика без вопросов: «почему 300? надо 350» → «надо 350»; «а что за счета на 16 тысяч?» → пусто. Вопрос-просьба
    («а можно 350?») остаётся."""
    keep = []
    for part in re.findall(r"(?:[^.!?…]|[.](?=\d))+[.!?…]*", text or ""):
        low = spoken(part).strip()
        asks = part.rstrip().endswith("?") or bool(QUESTION_HEAD.match(low))
        if not asks or MAY_FIX.search(low):
            keep.append(part)
    return " ".join(p.strip() for p in keep).strip()


def find(
    text: str, current: Decimal | None, *, fresh: bool, total: Decimal | None = None
) -> Correction | None:
    """Поправка документа или None. `fresh` — документ подготовлен прошлым ходом: тогда хватает и слабого знака.
    `total` — сумма к списанию: её человек называет, когда спрашивает о комиссии, а не когда поправляет."""
    if (added := add_purpose(text)) is not None:
        # «пусть будет 850 и добавь в назначение „за декабрь“»: остальная поправка — без этих слов
        said, rest = added
        other = find(rest, current, fresh=False, total=total) if rest else None
        amount = other.amount if other else None
        sums = [a for a in takeback.amounts(rest) if a > 0] if rest and amount is None else []
        if len(sums) == 1:
            amount = sums[0]  # «допиши в назначение: за декабрь, сумму поставь 850»: сумма рядом не теряется
        return Correction(amount=amount, recipient=other.recipient if other else "", purpose=said, append=True)
    if said := explicit_purpose(text):
        return Correction(purpose=said, exact=True)  # в явном назначении ни сумму, ни получателя не ищем: «счёт 1183» — его слова
    if EXPLAIN_RE.search(spoken(text)) and not ORDER_FIX_RE.search(spoken(text)):
        return None  # «я просил 177, а спишется 178,20 — откуда комиссия?» — вопрос, а не поправка
    text = WHY_SENTENCE.sub(lambda m: " " * len(m.group(0)), spoken(text)) if WHY_SENTENCE.search(spoken(text)) else text
    low = spoken(text).strip()
    if not low or len(low) > 800:
        return None
    out = Correction(purpose=_purpose_fix(text))
    cue = bool(CUE_RE.search(low))
    if cue:
        out.amount = _amount_fix(text, current)
        if total is not None and out.amount == total and not ORDER_FIX_RE.search(low):
            out.amount = None
        out.recipient = _recipient_fix(text)
        m = WHEN_RE.search(low)
        if m and fresh:
            out.when = m.group("w")
    elif fresh and LIGHT_SUM_RE.fullmatch(spoken(_norm(text)).strip()):
        out.amount = _amount_fix(text, current)  # одно число сразу после документа — новая сумма
    if out.purpose and out.recipient and spoken(out.recipient) in spoken(out.purpose):
        out.recipient = ""
    return out if out.fields() else None


_ADD = r"(?:добав(?:ь|ьте|ить|им|лю)|допиш(?:и|ите|ем)|дописать|дополни(?:те|ть)?|припиш(?:и|ите)|приписать|впиш(?:и|ите)|вставь(?:те)?|дадай(?:це)?|дапиш(?:ы|ыце))"
_SOME = r"(?:(?:ещё|еще|яшчэ|пожалуйста|там|туда|просто|слова|текст)\s+)*"
ADD_PURPOSE_RES = (
    re.compile(rf"(?<![а-яё]){_ADD}\s+{_SOME}(?:в|у|к|до)\s+назначени\w*(?:\s+плат\w+)?\s*{_SOME}[:,—–-]?\s*[«\"„“]?(?P<p>[^«»\"“”„\n]{{2,120}})[»\"”]?", re.IGNORECASE),
    re.compile(rf"(?<![а-яё])(?:в|у|к|до)\s+назначени\w*(?:\s+плат\w+)?\s+{_SOME}{_ADD}\s*{_SOME}[:,—–-]?\s*[«\"„“]?(?P<p>[^«»\"“”„\n]{{2,120}})[»\"”]?", re.IGNORECASE),
    re.compile(rf"(?<![а-яё])назначени\w*(?:\s+плат\w+)?\s+{_SOME}(?:дополни(?:те|ть)?|допиш(?:и|ите))\s*{_SOME}[:,—–-]?\s*[«\"„“]?(?P<p>[^«»\"“”„\n]{{2,120}})[»\"”]?", re.IGNORECASE),
)
_ADD_TAIL = re.compile(r"(?:[\s,]+(?:и|а|но)\s+|\s*[,;]\s*)(?:сумм|пусть|сдела|поставь|исправ|измен|поменя|заплат|оплат|перевед|получател|скаж|покаж).*$|[\s,]+(?:пожалуйста|плиз|спасибо|ладно|если\s+можно)[\s.!]*$", re.IGNORECASE)


def add_purpose(text: str) -> tuple[str, str] | None:
    """«добавь в назначение „за декабрь“» — что дописать и остальная реплика; просьбы дописать нет — None."""
    for rx in ADD_PURPOSE_RES:
        m = rx.search(text or "")
        if m is None:
            continue
        raw = m.group("p")
        tail = _ADD_TAIL.search(raw)
        said = (raw[: tail.start()] if tail else raw).strip(" .,;:!—–-")
        if "?" in raw or len(said) < 2:
            return None
        rest = f"{text[: m.start()]} {tail.group(0) if tail else ''} {text[m.end() :]}"
        return said, re.sub(r"\s+", " ", rest).strip(" ,.;и")
    return None


def joined_purpose(old: str, add: str) -> str:
    """Прежнее назначение и дописанное: «Оплата аренды» + «за декабрь» — «Оплата аренды за декабрь»."""
    old, add = old.strip().rstrip(" .,;"), add.strip(" .,;")
    if not old:
        return add
    space = re.match(r"(?:за|по|от|для|на|в|с|согласно|без|из)\s", add, re.IGNORECASE) and not re.search(r"\.\s", old)
    return f"{old}{' ' if space else ', '}{add}"[:210]


# сразу после карточки: «за доставку», «ну это за фурнитуру» — человек называет назначение, прежнего дела не меняет
SHORT_FOR_RE = re.compile(
    r"^\s*(?:(?:ну|а|и|это|да|нет|ой|короче|значит|просто|так|только|эта|гэта|ещё|еще)[\s,.]+)*(?:назначени\w*[\s:—-]+)?"
    r"(?:оплат\w+\s+|плат\w+\s+)?за\s+(?P<what>[а-яёіў«\"][^\n.!?]{2,90}?)(?:[\s,]+(?:пожалуйста|пож|плиз|если\s+что))?[\s.!…]*$",
    re.IGNORECASE,
)


def short_purpose(text: str) -> str:
    """«за доставку» следом за подготовленным платежом — его назначение. Период («за ноябрь»), вопрос, сумма — не оно."""
    from apps.agent.core import intent, purposes

    m = SHORT_FOR_RE.match(text or "")
    if m is None or "?" in text or intent.user_amounts(text):
        return ""
    what = m.group("what").strip(' «»"„“,.:;—-')
    low = spoken(what)
    if len(low.split()) > 6 or purposes.NOT_PURPOSE_RE.match(low) or intent.QUESTION_WORD_RE.search(low):
        return ""
    if intent.READ_WORDS_RE.search(low) or intent.CANCEL_RE.search(low) or intent.PAY_RE.search(low):
        return ""
    return what


SIDE_FIX_RE = re.compile(r"(?<!не )(?<![а-я])(?:(?P<sell>прода(?:ть|й\w*|м|ю|жа|жу)|прада(?:ць|й\w*)|сдать|отдать)|(?P<buy>купить|купи(?:те)?|куплю|покупк\w*|купиць))(?![а-я])")


def side_fix(text: str, current: str) -> str | None:
    """Обмен валюты в другую сторону: «нет, продать», «не купить, а продать», «наоборот»."""
    low = spoken(text).strip()
    if len(low.split()) > 12 or "?" in text or re.search(r"\d", low):
        return None
    if re.search(r"(?<![а-я])(?:наоборот|наадварот)", low):
        return "sell" if current == "buy" else "buy"
    said = {"sell" if m.group("sell") else "buy" for m in SIDE_FIX_RE.finditer(low)}
    return said.pop() if len(said) == 1 and current not in said else None


def _norm(text: str) -> str:
    from apps.agent.core import intent

    return intent.normalize_money(text, about_money=True)[0]
