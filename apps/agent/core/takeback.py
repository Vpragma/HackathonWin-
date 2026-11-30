"""Что человек взял назад в той же реплике (docs/19, круги 9 и 10).

«Не 545, а 127. То есть 172, ой нет, 127», «Ковалёву, то есть Савицкому», «да, ЛакКраска, не Связь-Онлайн» — верно
последнее сказанное, а прежнее ни суммой, ни получателем документа не становится: ни у кода, ни у модели.

Здесь только слова: какие числа и имена реплики сняты поправкой, отрицанием или словом «вместо». Поправка — это слово
(«ой нет», «точнее», «то есть», «вернее»), сразу за которым названо новое: между ними — только такие же слова и связки.
Два дела («Ковалёву 300, а Савицкому 350») поправкой не считаются.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи, тексты и таблицы

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from apps.agent.core.references import spoken

_CUR = r"(?:\s*(?:byn|руб\w*|бел\w*\s+руб\w*|р|коп\w*)(?![а-яa-z])\.?)?"
_SEP = r"[\s,.…!?()—–:;«»\"-]*"
# слова, которые сами по себе берут сказанное назад
_STRONG = (
    r"ой|ох|тьфу|упс|пардон|извин\w*|прости(?:те)?|прошу\s+прощения|сорри|сори|точнее|вернее|правильнее|"
    r"нет(?:у)?|неа|не\s+так|не\s+то|не,|то\s+есть|тоесть|т\.?\s?е\.?|гэта\s+значыць|хотя|стоп|стойте|погод\w*|подожд\w*|пачака\w*|"
    r"ошиб\w*|оговор\w*|перепута\w*|напутал\w*|передума\w*|вс[её]-?\s?таки|блин|черт|памылі\w*|памыли\w*|скорее|поправ\w*|исправ\w*"
)
_WEAK = (
    r"а|ай|и|ну|не|да|вот|там|тут|так|же|я|мне|на|за|в|с|до|по|ему|ей|им|это|этот|будет|было|быть|нужно|надо|должно|только|ровно|именно|"
    r"вс[её]|всего|итого|говорю|сказать|хотел\w*|имел\w*|имею|виду|сказал\w*|написал\w*|бы|или|если|лучше|давай(?:те)?|пусть|ладно|"
    r"сумм\w*|для|размере|конечно|просто|чтобы|чтоб|э+|м+|короче|значит|фирм\w*|компани\w*|ип|ооо|чуп|чуо|получател\w*|другому|другой|нужен|нужна|"
    r"тому|той|этому|этой|правильно|верно|перевед\w*|перевест\w*|перевод\w*|отправ\w*|скинь\w*|кинь\w*|оплат\w*|заплат\w*|трэба|треба|патрэбна|byn"
)
_GAP = re.compile(rf"{_CUR}{_SEP}(?:(?:(?P<strong>{_STRONG})|(?:{_WEAK}))(?![а-яa-z]){_SEP})+")
# слова поправки в конце куска: «300 за доски лесной поляне, ой нет, |350». Далеко от первой суммы «то есть», «хотя» и голое
# «нет» — уже не обязательно о ней: нужно слово, которое иначе не прочтёшь
_HARD = (
    r"ой|ох|тьфу|упс|пардон|извин\w*|прости(?:те)?|прошу\s+прощения|сорри|сори|точнее|вернее|правильнее|не\s+так|не\s+то|стоп|стойте|погод\w*|"
    r"подожд\w*|пачака\w*|ошиб\w*|оговор\w*|перепута\w*|напутал\w*|передума\w*|вс[её]-?\s?таки|блин|черт|памылі\w*|памыли\w*|поправ\w*|исправ\w*|"
    r"нет[\s,.…]+(?:лучше|давай\w*|пусть)"
)
_TAIL = re.compile(rf"(?<![а-яa-z])(?P<hard>{_HARD})(?![а-яa-z]){_SEP}(?:(?:{_STRONG}|{_WEAK})(?![а-яa-z]){_SEP})*$")
_NOT_BEFORE = re.compile(
    r"(?<![а-яa-z])(?:не|вместо|заместо|замест|кроме|акрамя)\s+(?:(?:на|за|в|для|к|от|с|про|это|сумм\w*|карт\w*|фирм\w*|компани\w*|ип|ооо|чуп|чуо|этому|тому|той|этой|"
    r"ему|ей)\s+)*[«\"„(]*$"
)
# «платёж в Белмебельторг пока не подписывайте», «Ковалёву не надо» — просьбы об этом получателе нет
# «на „Офис-Мастер“ я не работаю» — тоже; «Ковалёву я не платил за ноябрь» — рассказ: получатель остаётся
_NOT_AFTER = re.compile(
    r"^[^.!?;\n]{0,3}(?:\s*(?:пока|уже|сейчас|это|этот|мне|больше|платить|переводить|платеж|перевод|тогда|точно|вообще|я|мы|тут|здесь)\s+){0,3}не\s+"
    r"(?:(?!\S*л(?:а|и|о)?(?![а-я]))(?:надо|нужн\w*|нужен|подписыва\w*|отправля\w*|плати\w*|переводи\w*|провод\w*|трогай\w*|трэба|патрэб\w*|буд\w*|"
    r"хочу|стоит|оплачива\w*)|работа(?:ю|ем)|сотруднича(?:ю|ем)|просил\w*|имел\w*\s+в\s+виду|знаю\s+так\w+|туда|при\s?чем)(?![а-я])"
)
_RELATIVE_BEFORE = re.compile(
    r"(?:добав\w*|дабав\w*|убав\w*|накин\w*|прибав\w*|отним\w*|вычт\w*|увелич\w*|уменьш\w*|сним\w*|докин\w*|плюс|минус|ещ[её]|больше|меньше|сверху|комисс\w*)\W+"
    r"(?:\S+\s+){0,2}$"
)
_RELATIVE_AFTER = re.compile(rf"{_CUR}\s*(?:больше|меньше|сверху|менш|больш|дороже|дешевле)(?![а-я])")


LAST_SAID_RE = re.compile(r"[,.\s]+(?:(?:ой|ай|а|хотя|стоп|не)[,\s]+(?:нет|не\s+то|не\s+так)|вернее|точнее|то\s+есть|ой)[,.\s]+", re.IGNORECASE)


def last_said(text: str) -> str:
    """Ответ с поправкой внутри: «с зарплаты, ой нет, налог ип» — «налог ип». Поправки нет — реплика целиком."""
    from apps.agent.core import intent

    parts = [p.strip() for p in LAST_SAID_RE.split(text or "") if p and p.strip(" ,.!?")]
    if len(parts) < 2:
        return text
    last = re.sub(r"^(?:(?:нет|не|лучше|давай|пусть|тогда|это|уж)[,\s]+)+", "", parts[-1], flags=re.IGNORECASE)
    if not last.strip(" ,.!?"):
        return text
    first, now, before = parts[0], intent.user_amounts(last), intent.amount_spans(parts[0])
    if len(now) == 1 and len(before) == 1 and len(intent.text_without_amounts(last)) < 3:
        # «300 за аренду, ой нет, 350» — новая сумма, а за что — прежнее
        a, b, _ = before[0]
        return f"{first[:a]}{last.strip(' ,.')}{first[b:]}".strip()
    return last


_SAID_BY = re.compile(
    r"[»”\"]?\s*,?\s*(?:(?:мне|нас|нам|вчера|сегодня|утром|там|уже|очень)\s+){0,2}(?:по)?(?:просил\w*|сказал\w*|говорит|говорил\w*|велел\w*|звонил\w*|написал\w*|передал\w*|напомнил\w*|просит|хочет|требует|казал\w*|прасил\w*)(?![а-я])"
)


def _is_explained(mark: str) -> bool:
    """«то есть», «т. е.» — и поправка, и пояснение («на 50, то есть до 220»)."""
    return bool(re.fullmatch(r"то\s+есть|тоесть|т\.?\s?е\.?|гэта\s+значыць", mark.strip()))


def _retold(gap: str) -> str | None:
    """Слово поправки, если между двумя названными вещами — только поправка и связки (или поправка стоит в конце)."""
    if re.search(r"(?<![а-яa-z])или(?![а-яa-z])", gap) and not re.search(r"или\s+(?:нет|не\s)|ой|точнее|вернее", gap):
        return None  # «300 или 350» — выбор, его спросит помощник
    m = _GAP.fullmatch(gap)
    if m is not None and m.group("strong"):
        found = re.findall(rf"(?<![а-яa-z])(?:{_STRONG})(?![а-яa-z])", gap)
        plain = [x for x in found if not _is_explained(x)]
        return (plain or found)[0]
    if len(gap.split()) > 14:
        return None
    m = _TAIL.search(gap)
    return m.group("hard") if m is not None else None


def taken(text: str) -> set[int]:
    """Номера сумм реплики (по порядку `intent.amount_spans`), которые человек взял назад."""
    from apps.agent.core import intent

    spans = [s for s in intent.amount_spans(text) if s[2] > 0]
    low = spoken(text)
    out: set[int] = set()
    for i, (a, b, v) in enumerate(spans):
        before = low[:a]
        if _NOT_BEFORE.search(before[-60:]):
            # «не 300, а 350», «350, а не 300», «вместо 300»: снятой она становится, только если названа другая
            if any(w != v for k, (_, _, w) in enumerate(spans) if k != i) or len(spans) == 1:
                out.add(i)
            continue
        if i == 0:
            continue
        prev = next((k for k in range(i - 1, -1, -1) if k not in out), None)
        if prev is None:
            continue
        pa, pb, pv = spans[prev]
        gap = low[pb:a]
        if pv == v or _RELATIVE_AFTER.match(low[b:]):
            continue
        mark = _retold(gap)
        if mark is None:
            continue
        if _is_explained(mark) and _RELATIVE_BEFORE.search(low[max(0, pa - 40) : pa]):
            continue  # «убавить на 50, то есть на 220» — сдвиг и итог, а не поправка
        out.add(prev)
    return out


def amounts(text: str) -> list[Decimal]:
    """Суммы реплики без взятых назад: «300, ой нет, 350» — одна сумма 350."""
    from apps.agent.core import intent

    spans = [s for s in intent.amount_spans(text) if s[2] > 0]
    gone = taken(text)
    return [v for i, (_, _, v) in enumerate(spans) if i not in gone]


def blank(text: str) -> str:
    """Реплика, где взятые назад суммы заменены пробелами (длина прежняя)."""
    from apps.agent.core import intent

    spans = [s for s in intent.amount_spans(text) if s[2] > 0]
    out = text
    for i in taken(text):
        a, b, _ = spans[i]
        out = out[:a] + " " * (b - a) + out[b:]
    return out


def names(text: str, found: list[Any], book: list[Any] | None = None) -> list[Any]:
    """Имена получателей реплики без взятых назад: «ковалёву, то есть савицкому олегу», «лаккраска, не связь-онлайн»,
    «савицкому алексею, ой нет, олегу»."""
    low = spoken(text)
    out: list[Any] = []
    for m in found:
        before = low[max(0, m.start - 60) : m.start]
        if _NOT_BEFORE.search(before) or _NOT_AFTER.match(low[m.end : m.end + 70]):
            # «лаккраске 100, точнее не лаккраске, а лесной поляне»: отказались от получателя — и раньше названного тоже
            gone = {c.id for c in m.cps}
            out = [x for x in out if {c.id for c in x.cps} != gone]
            continue
        if out:
            prev = out[-1]
            gap = re.sub(r"\d[\d\s]*(?:[.,]\d{1,2})?\s*(?:byn|руб\w*)?", " ", low[prev.end : m.start])
            same = {c.id for c in prev.cps} == {c.id for c in m.cps}
            mark = _retold(gap) if not same else None
            if mark is not None and not (len(gap.split()) > 6 and _is_explained(mark)):
                out.pop()
        out.append(m)
    out = [m for m in out if not any(_fuller(low, m, other) for other in out if other is not m)]
    if len(out) >= 2:
        # «Ковалёв просил перевести Савицкому Олегу 100»: кто просил — не получатель, получатель назван рядом
        told = [m for m in out if _SAID_BY.match(low[m.end : m.end + 40])]
        if told and len(told) < len(out):
            out = [m for m in out if m not in told]
    return [_namesake(text, m, book) for m in out] if book else out


def _fuller(low: str, m: Any, other: Any) -> bool:
    """«Перевёл стройдреву… фирма „СтройДревПром“»: полное имя уточняет короткое. «Стройдреву и СтройДревПрому» — двое."""
    from apps.agent.core import payees

    if m.one is None or other.one is None or m.one.id == other.one.id:
        return False
    mine, full = "".join(payees.core(m.one)), "".join(payees.core(other.one))
    if not full.startswith(mine) or full == mine:
        return False
    a, b = sorted(((m.start, m.end), (other.start, other.end)))
    gap = low[a[1] : b[0]]
    return not re.search(r"(?<![а-я])(?:и|а\s+также|плюс|ещ[её]|потом|\d)(?![а-я])|\d", gap) and not re.search(r"(?<![а-я])не\s+[«\"„]?$", low[: b[0]])


def _namesake(text: str, m: Any, book: list[Any]) -> Any:
    """«савицкому алексею, ой нет, олегу»: после поправки назван однофамилец — по одному имени."""
    from dataclasses import replace

    from apps.agent.core import payees

    cp = m.one
    if cp is None or not payees.is_person(cp):
        return m
    surname, own = payees.core(cp)[0], payees.core(cp)[1:]
    others = [c for c in book if c.id != cp.id and payees.is_person(c) and payees.core(c)[0] == surname]
    if not others:
        return m
    for w in re.finditer(r"[а-яё]{3,}", text[m.end : m.end + 60].lower()):
        if any(payees.name_like(w.group(0), n) for n in own):
            continue
        hit = [c for c in others if any(payees.name_like(w.group(0), n) for n in payees.core(c)[1:])]
        if len(hit) == 1 and _retold(spoken(text)[m.end : m.end + w.start()]) is not None:
            return replace(m, cps=(hit[0],), end=m.end + w.end())
    return m
