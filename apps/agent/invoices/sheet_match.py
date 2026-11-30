"""Кто получатель строки ведомости — по справочнику клиента (docs/20, часть 2, п. 4). Без банка и без модели.

Порядок доверия: счёт и УНП из файла — точные признаки, название — только когда их нет. Реквизиты платежа всегда из
справочника банка. Признаки спорят между собой (название одного, УНП другого; счёт в файле не тот, что в справочнике) —
это сомнение, а не повод выбрать. Похожих несколько или имя написано с опечаткой — варианты для вопроса человеку.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from apps.agent.core import payees
from apps.agent.invoices.sheet import SheetRow
from apps.agent.tools.payee_match import LEGAL_FORMS, normalize
from apps.common.bank import Counterparty
from apps.common.requisites_check import compact

# буквы, неотличимые на глаз: «Белмебeльторг» с латинской «e» — не Белмебельторг
LOOKALIKE = str.maketrans("aceopxykmthbABCEHKMOPTXY", "асеорхукмтнвАВСЕНКМОРТХУ")
LETTERS_RE = re.compile(r"[A-Za-zА-Яа-яЁёІіЎў]+")


@dataclass(frozen=True)
class Found:
    """Итог по строке: получатель — или код сомнения, или варианты для вопроса."""

    cp: Counterparty | None = None
    problem: str = ""  # код причины, по которой строка не идёт в пакет
    options: tuple[Counterparty, ...] = field(default=())  # кого из них — решает человек


def _plain(name: str) -> str:
    """Название для точного сравнения: регистр, «ё», вид кавычек и пробелы не важны, буквы — важны."""
    text = unicodedata.normalize("NFKC", name or "").lower().replace("ё", "е")
    text = re.sub(r"[«»„“”\"']", "", text)
    return re.sub(r"\s+", " ", re.sub(r"[.,]", " ", text)).strip()


def _folded(name: str) -> str:
    """То же, но латинские двойники букв приравнены к русским: по нему видно подделку названия."""
    return _plain(unicodedata.normalize("NFKC", name or "").translate(LOOKALIKE))


def mixed_script(name: str) -> bool:
    """В одном слове и русские, и латинские буквы — так подделывают названия."""
    return any(
        re.search(r"[А-Яа-яЁё]", w) and re.search(r"[A-Za-z]", w)
        for w in LETTERS_RE.findall(unicodedata.normalize("NFKC", name or ""))
    )


def _words(name: str) -> list[str]:
    return [w for w in normalize(name).split() if w not in LEGAL_FORMS and not w.isdigit()]


def fits(name: str, cp: Counterparty) -> bool:
    """Название из файла не спорит со справочником: каждое слово нашлось в названии получателя, инициалы — первые буквы
    его слов. «Ковалёв С. М.» подходит Ковалёву Сергею Михайловичу, «Ковалёв Иван» — нет."""
    own = _words(cp.name)
    joined = "".join(payees.core(cp))
    said = _words(name)
    full = [w for w in said if len(w) > 1]
    if not full:
        return False
    glued = "".join(full)
    if glued == joined or payees.word_level(glued, joined) >= 3:
        return True
    for w in said:
        if len(w) == 1:
            if not any(n.startswith(w) for n in own):
                return False
        elif not any(payees.word_level(w, n) >= 2 for n in (*own, joined)):
            return False
    return True


def _by_name(name: str, book: list[Counterparty]) -> Found:
    same = [c for c in book if _plain(c.name) == _plain(name)]
    if len(same) == 1:
        # полное название буква в букву; рядом такое же на вид — выбирать не нам
        twins = [c for c in book if c.id != same[0].id and _folded(c.name) == _folded(name)]
        return Found(options=(same[0], *twins)) if twins else Found(cp=same[0])
    if len(same) > 1:
        return Found(options=tuple(same))
    if mixed_script(name):
        return Found(problem="mixed_script")
    initials = [w for w in _words(name) if len(w) == 1]
    mentions = payees.mentions(name, book)
    close = list({c.id: c for m in mentions for c in m.cps}.values())
    good = [c for c in close if fits(name, c) and _initials_fit(initials, c)]
    if len(good) == 1 and not (len(mentions) == 1 and not initials and payees.twins(good[0], book)):
        # имя в любом падеже — он; опечатка, белорусское написание или другая форма собственности — вопрос «это он?»
        exact = any(m.level == 3 for m in mentions if good[0] in m.cps) and _same_form(name, good[0])
        return Found(cp=good[0]) if exact else Found(options=(good[0],))
    if len(good) == 1:
        # «Стройдрев» без формы собственности, а рядом есть «СтройДревПром»
        alike = [c for c in book if c.id != good[0].id and payees.twins(good[0], [c])]
        return Found(options=(good[0], *alike))
    if len(good) > 1:
        return Found(options=tuple(good[:4]))
    if close and all(payees.is_person(c) and payees.doubtful(name, c) for c in close):
        return Found(problem="name_differs")  # фамилия знакомая, а имя или отчество чужие: это другой человек
    if close and all(m.level < 3 for m in mentions):
        return Found(options=tuple(close[:4]))
    if close:
        return Found(problem="name_differs")  # похоже на знакомое, но слово или инициал другие
    return Found(problem="not_in_book")


def _form(name: str) -> str:
    m = re.match(r"\s*(ип|ооо|одо|оао|зао|чуп|чтуп|чуо|уп|ао)(?![а-я])", _plain(name))
    return m.group(1) if m else ""


def _same_form(name: str, cp: Counterparty) -> bool:
    """ООО и ЧУП с одним названием — разные фирмы. Форма не указана — не спорим."""
    return not _form(name) or not _form(cp.name) or _form(name) == _form(cp.name)


def _initials_fit(initials: list[str], cp: Counterparty) -> bool:
    """«О. П.» — первые буквы имени и отчества по порядку."""
    if not initials:
        return True
    own = payees.core(cp)[1:]
    return len(own) >= len(initials) and all(n.startswith(i) for n, i in zip(own, initials, strict=False))


def find(row: SheetRow, book: list[Counterparty]) -> Found:
    """Получатель строки. В справочнике счёт и УНП — данные банка; в файле — то, что написал неизвестно кто."""
    by_iban = [c for c in book if row.iban and compact(c.iban) == row.iban]
    by_unp = [c for c in book if row.unp and (c.unp or "") == row.unp]
    if row.iban and by_iban:
        cp = by_iban[0]
        if row.unp and (cp.unp or "") != row.unp:
            return Found(problem="unp_iban")
        if row.payee and not fits(row.payee, cp):
            return Found(problem="name_requisites")
        return Found(cp=cp)
    if row.unp and by_unp:
        if row.payee and not any(fits(row.payee, c) for c in by_unp):
            return Found(problem="name_requisites")
        if row.iban:
            return Found(cp=by_unp[0], problem="iban_changed")  # знакомый получатель, а счёт в файле другой
        return Found(cp=by_unp[0]) if len(by_unp) == 1 else Found(options=tuple(by_unp[:4]))
    named = _by_name(row.payee, book) if row.payee else Found(problem="not_in_book")
    if row.unp or row.iban:
        # реквизитов из файла в справочнике нет: имя знакомое — реквизиты подменены или перепутаны, иначе — новый
        if named.cp is not None or named.options:
            known = named.cp or (named.options[0] if len(named.options) == 1 else None)
            return Found(cp=known, problem="iban_changed" if row.iban else "unp_differs")
        return Found(problem="not_in_book")
    return named
