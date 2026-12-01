"""Условие рядом с «как в прошлый раз»: «только Новику на полтинник больше», «кроме Жук», «но на 20 больше».

Помощник готовил как в прошлый раз, а условие терял молча (пробное жюри 01.12): деньги ушли бы не те. Правило одно для
зарплаты, повтора и пакета: учёл — показал строкой; учесть не может — документа нет, один вопрос с кнопками.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal

from apps.agent.tools.payee_match import normalize, stem_forms

MARK_RE = re.compile(
    r"(?<![а-я])(?P<mark>только|лишь|но|однако|кроме|за\s+исключением|исключая|без|плюс|минус|толькi|толькі|тольки|але|акрамя|апрача)(?![а-я])\s+(?P<rest>\S.*)$",
    re.DOTALL,
)
SHIFT_RE = re.compile(r"(?<![а-я])(?:на\s+)?[+−-]?\s*\d[\d\s]*(?:[.,]\d{1,2})?\s*(?:byn|руб\w*|р\.?)?\s+(?:больше|меньше|сверху|побольше|поменьше|больш|менш)(?![а-я])")
# после «но / только / плюс» — другое дело или вопрос, а не условие: «плюс покажи остаток», «но сначала скажи сумму»
OTHER_DEED_RE = re.compile(
    r"(?:(?:сначала|потом|затем|еще|и|а)\s+)*(?:покаж|скаж|пришл|подскаж|напомн|закаж|вышл|скин|отправ|перевед|оплат|постав|подним|заблокир|сдела|узна|посмотр|сколько|какой|какая|какие|"
    r"когда|что\s|где|как\s|мои|мой|остат|баланс|курс|выписк|справк|реквизит)"
)
# не условие, а манера говорить
MANNER_RE = re.compile(r"(?:быстр\w*|срочно|скор\w*|пожалуйста|сегодня|сейчас|побыстрее|не\s+забудь|аккуратн\w*|осторожн\w*|я\s|мне\s|не\s+сразу)|(?:ндс|комисси\w*|подпис\w*|вопрос\w*|меня|ошибок|спешки|задерж\w*|проблем)(?![а-я])")
MINUS_RE = re.compile(r"(?<![а-я])(?:меньше|поменьше|менш|минус|убав\w*|урежь|снизь|вычт\w*)|[−-]\s*\d")
PLUS_RE = re.compile(r"(?<![а-я])(?:больше|побольше|больш|сверху|плюс|добав\w*|прибав\w*|накин\w*|преми\w*|надбавк\w*|бонус\w*)|\+\s*\d")
DROP_RE = re.compile(r"(?<![а-я])(?:кроме|за\s+исключением|исключая|без|акрамя|апрача)(?![а-я])|(?<![а-я])не\s+(?:плати\w*|надо|нужно|выплач\w*|трогай\w*|включ\w*)|(?<![а-я])(?:исключ\w*|пропуст\w*|убери|уберите)")
NOT_NAME_RE = re.compile(
    r"раньше|позже|после|до$|числ|завтра|послезавтра|недел|утр|вечер|днем|част|половин|треть|четверт|процент|перв|втор|трет|пят|шест|седьм|восьм|девят|десят|понедельник|вторник|сред|суббот|воскрес|"
    r"аванс|карт|счет|валют|доллар|евро|налич|остат|деньг|дн(?:я|ей)|нов(?:ый|ому|ого)|кто|что|чтоб|если|когда|пока"
)
ALL_RE = re.compile(r"(?<![а-я])(?:всем|каждому|каждой|каждого|обоим|обеим|усим)(?![а-я])")
GLUE = frozenset(
    "только лишь но однако кроме за исключением исключая без плюс минус на у для и а да с со же уж вот тогда пусть будет больше меньше побольше поменьше сверху рублей рубля рубль рублю руб р byn "
    "всем каждому каждой каждого обоим обеим зарплату зарплата зарплаты зп сумму сумма сумму суммой выплату выплата платеж добавь добавить добавьте прибавь прибавить накинь убавь убавить убери уберите сними дай дайте "
    "поставь поставьте заплати заплатите выплати выплатите начисли не надо нужно плати платить выплачивай трогай включай включать премию премия премии надбавку надбавка бонус его ее ей ему их им пожалуйста "
    "в во отправь отправьте отправить переведи переведите перечисли оплати оплатите подготовь подготовьте повтори повторите скинь кинь "
    "этот этом месяц месяце раз теперь сейчас толькі тольки але акрамя апрача больш менш исключи пропусти остальным остальные как обычно прошлый прошлом раньше все то же сделай сделать изменить измени то есть".split()
)


@dataclass
class Asked:
    """Что человек изменил: кому какая сумма (None — без выплаты). `unknown` — имя, которого нет; `clear` — понято целиком."""

    changes: dict[str, Decimal | None] = field(default_factory=dict)
    unknown: str = ""
    clear: bool = False


def tail(text: str) -> str:
    """Условие словами человека: от «только / но / кроме / без / плюс» до конца, либо «на N больше / меньше». Нет — пусто."""
    low = (text or "").lower().replace("ё", "е")
    start = 0
    while (m := MARK_RE.search(low, start)) is not None:
        rest = m.group("rest")
        if not OTHER_DEED_RE.match(rest) and not MANNER_RE.match(rest):
            return text[m.start() :].strip(" .!;,")
        start = m.start("rest")
    m = SHIFT_RE.search(low)
    if m is None:
        return ""
    head = max((i for i in (low.rfind(c, 0, m.start()) for c in ",;.") if i >= 0), default=-1) + 1
    return text[head:].strip(" .!;,")


def words(text: str) -> list[str]:
    return re.findall(r"[а-яa-z]+", (text or "").lower().replace("ё", "е"))


def same_word(word: str, name: str) -> bool:
    """Слово человека и часть имени — одно и то же, с точностью до падежа."""
    return len(word) >= 3 and any(len(p) >= 3 and stem_forms(word) & stem_forms(p) for p in normalize(name).split())


def left(cond: str, *names: str) -> list[str]:
    """Слова условия, которых код не понял: не имя, не служебное слово."""
    return [w for w in words(cond) if w not in GLUE and not any(same_word(w, n) for n in names)]


def relative(cond: str) -> bool:
    low = cond.lower().replace("ё", "е")
    return bool(PLUS_RE.search(low) or MINUS_RE.search(low)) and len(_amounts(cond)) == 1


def _amounts(text: str) -> list[Decimal]:
    from apps.agent.core import intent

    clean, _ = intent.normalize_money(text, about_money=True)
    return [a for a in intent.user_amounts(re.sub(r"[+−]|(?<!\d)-(?=\s*\d)|(?<![а-я])минус(?![а-я])", " ", clean)) if a > 0]


def shift(cond: str, base: Decimal) -> Decimal | None:
    """Новая сумма по словам «на 20 больше», «минус 50»; сумма без «больше / меньше» — сама сумма. Не понять — None."""
    said = _amounts(cond)
    if len(said) != 1:
        return None
    low = cond.lower().replace("ё", "е")
    plus, minus = bool(PLUS_RE.search(low)), bool(MINUS_RE.search(low))
    if plus and minus:
        return None
    new = base + said[0] if plus else base - said[0] if minus else said[0]
    return new if new > 0 else None


def genitive(word: str) -> str:
    """«Савицкому» → «Савицкого», «Ковалёву» → «Ковалёва»: чтобы сказать «… нет». Не дательный — как сказано."""
    for end, to in (("ому", "ого"), ("ему", "его"), ("у", "а"), ("ю", "я")):
        if word.lower().endswith(end) and len(word) - len(end) >= 3:
            return word[: -len(end)] + to
    return word


def people(cond: str, staff: list[tuple[str, str, Decimal]]) -> Asked:
    """Условие к ведомости: `staff` — (номер, имя, сумма прошлого раза). Понято не целиком — `clear=False`, ничего не меняем."""
    low = cond.lower().replace("ё", "е")
    hits: list[tuple[int, str]] = []
    for m in re.finditer(r"[а-я]+", low):
        if m.group(0) in GLUE:
            continue
        who = [n for n, name, _ in staff if same_word(m.group(0), name)]
        if len(who) == 1 and all(n != who[0] for _, n in hits):
            hits.append((m.start(), who[0]))
        elif len(who) > 1:
            return Asked()
    strange = left(cond, *[name for _, name, _ in staff])
    if strange:
        if any(NOT_NAME_RE.match(w) for w in strange):
            return Asked()
        said = re.search(rf"(?<![А-Яа-яЁё]){re.escape(strange[0])}(?![А-Яа-яЁё])", cond.replace("ё", "е").replace("Ё", "Е"), re.IGNORECASE)
        word = cond[said.start() : said.end()] if said is not None else strange[0]
        return Asked(unknown=(word if DROP_RE.search(low) else genitive(word)) if word[:1].isupper() or len(strange) == 1 and not hits else "")
    pay = {n: amount for n, _, amount in staff}
    out: dict[str, Decimal | None] = {}
    if not hits:
        if not ALL_RE.search(low):
            return Asked()
        for n, base in pay.items():
            if (new := shift(cond, base)) is None:
                return Asked()
            out[n] = new
    elif DROP_RE.search(low):
        if _amounts(cond):
            return Asked()
        out = {n: None for _, n in hits}
    else:
        ends = [p for p, _ in hits[1:]] + [len(cond)]
        for k, ((_, n), end) in enumerate(zip(hits, ends, strict=True)):
            part = cond[0 if k == 0 else hits[k][0] : end]
            if (new := shift(part, pay[n])) is None:
                return Asked()
            out[n] = new
    if all(pay[n] == v for n, v in out.items()) or all(out.get(n, 1) is None for n in pay):
        return Asked(clear=all(pay[n] == v for n, v in out.items()))
    return Asked(changes=out, clear=True)
