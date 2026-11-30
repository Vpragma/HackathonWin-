"""Слова человека к приложенной ведомости: «только Ковалёву», «всем, кроме Савицкого», «строки 2 и 5», сумма в реплике.

Файл отвечает на «кому и сколько», а реплика может это сузить. Не понять отбор и заплатить всем — худшее, что можно
сделать, поэтому: назван получатель или строка — в пакет идут только они; сказано «кроме» или «не плати» — все, кроме
них; отбор назван, а по кому, не понять, — один вопрос. Имя с опечаткой не угадывается: тоже вопрос.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

from apps.agent.core import intent, payees
from apps.common.bank import Counterparty

ONLY_RE = re.compile(r"(?<![а-я])(?:только|лишь|тольки|тольк|отдельн\w*)(?![а-я])")
# «кроме Ковалёва, Савицкого и Росток» — всё, что дальше в этой фразе
EXCEPT_RE = re.compile(r"(?<![а-я])(?:кроме|окромя|исключая|за\s+исключением|без|акрамя|апроч)(?![а-я])")
# «Ковалёву не плати», «Савицкого убери» — только в своей части фразы
NOT_RE = re.compile(
    r"(?<![а-я])(?:не\s+(?:плати|платить|оплачива\w*|плаци\w*|аплачва\w*|переводи\w*|надо|нужно|трэба|трогай|проводи\w*)|"
    r"убери|убрать|исключи\w*|пропусти\w*|вычеркни)(?![а-я])"
)
# «без НДС», «без комиссии» — не отбор получателей; остальные слова без имени рядом — отбор, которого не понять
STRICT_EXCEPT_RE = re.compile(
    r"(?<![а-я])(?:кроме|окромя|исключая|за\s+исключением|акрамя|апроч|исключи|вычеркни)(?![а-я])"
)
ALL_RE = re.compile(r"(?<![а-я])(?:всем|всех|все|усим|усих|усе|целиком|полностью)(?![а-я])")
ROWS_RE = re.compile(
    r"(?<![а-я])(?:строк[аиуе]?|строч\w+|радк\w*|радок)\s+(?:№\s*)?(\d{1,4}(?:\s*(?:,|и|-|–|—|по)\s*\d{1,4})*)"
)
ROW_WORD_RE = re.compile(r"(?<![а-я])(?:строк[аиуе]?|строч\w+|радк\w*|радок)(?![а-я])")
RANGE_RE = re.compile(r"(\d{1,4})\s*(?:-|–|—|по)\s*(\d{1,4})")
CLAUSE_RE = re.compile(r"[,;.!?\n]|\s(?:а|но|але)\s")
END_RE = re.compile(r"[;.!?\n]")
# «за стекло», «от бухгалтера» — о чём платёж и от кого файл, а не кому платить
ASIDE_RE = re.compile(r"(?<![а-я])(?:за|на|от|по|про|из|с|со|ад)\s+(?:(?:ип|ооо|одо|чуп|уп|фирм[аеуы])\s+)?[«„\"]?$")
FROM_RE = re.compile(r"(?<![а-я])(?:от|ад)\s+(?:ип\s+)?$")
# незнакомое имя — отбор, только когда речь о том, кому платить: «Пупкину», «ООО „Северный ветер“», но не «от Марины»
TO_WHOM_RE = re.compile(r"(?:у|ю|е|ой|ей|ому|ему|ам|ям)$")
LEGAL_RE = re.compile(r"(?<![а-я])(?:ооо|одо|оао|зао|чуп|чтуп|уп|чуо|ип)(?![а-я])")
PLACE_RE = re.compile(
    r"(?<![а-я])(?:от|ад|из|з|с|со|в|у|на|за|по|про|для)\s+(?:(?!таблиц|файл|ведомост|спис|эксел|реестр)[а-я]+\s+)?$"
)
NOT_NAME_RE = re.compile(
    r"(?:csv|xlsx?|excel|эксел|ексел|byn|pdf|ведомост|ведамасц|таблиц|файл|спис|реестр|рээстр|платеж|плацеж|январ|феврал|"
    r"март|апрел|ма[йея]$|июн|июл|август|сентябр|октябр|ноябр|декабр|студзен|лют|сакавик|красавик|чэрв|липен|жнив|верас|"
    r"кастрыч|листапад|снеж|унп|ип|ооо|одо|чуп|фсзн|имнс|ндс|помощник|писарь)"
)


@dataclass(frozen=True)
class Words:
    """Что реплика говорит о строках таблицы. Пусто — платим по всем."""

    only: frozenset[str] = frozenset()  # получатели, которым платить
    skip: frozenset[str] = frozenset()  # получатели, которым не платить
    rows_only: frozenset[int] = frozenset()
    rows_skip: frozenset[int] = frozenset()
    unclear: bool = False  # отбор назван, а по кому, не понять
    amounts: tuple[Decimal, ...] = ()

    @property
    def picks(self) -> bool:
        return bool(self.only or self.skip or self.rows_only or self.rows_skip)

    def takes(self, row: int, payees_: set[str]) -> bool:
        """Идёт ли строка в пакет по словам человека. `payees_` — кем может быть получатель строки."""
        if row in self.rows_skip or (payees_ and payees_ <= self.skip):
            return False
        if self.only or self.rows_only:
            return row in self.rows_only or bool(payees_ & (self.only - self.skip))
        return True


def _low(text: str) -> str:
    """Та же длина, что у реплики: места имён и слов сравниваются по знакам."""
    return text.lower().replace("ё", "е").replace("і", "и").replace("ў", "у")


def _numbers(said: str) -> set[int]:
    out: set[int] = set()
    for a, b in RANGE_RE.findall(said):
        if int(a) <= int(b) and int(b) - int(a) <= 200:
            out |= set(range(int(a), int(b) + 1))
    return out | {int(x) for x in re.findall(r"\d{1,4}", said)}


def _against(low: str, start: int, end: int) -> bool:
    """Сказано ли «кроме» или «не плати» об этом месте реплики."""
    head = END_RE.split(low[:start])[-1]
    if EXCEPT_RE.search(head):
        return True
    before = CLAUSE_RE.split(low[:start])[-1]
    after = CLAUSE_RE.split(low[end:], maxsplit=1)[0]
    return bool(NOT_RE.search(f"{before} {after}"))


def _aside(text: str, low: str, m: payees.Mention) -> bool:
    """Слово совпало с названием, но речь не о том, кому платить: «за стекло», «ведомость от бухгалтера»."""
    person = all(payees.is_person(cp) for cp in m.cps)
    if (FROM_RE if person else ASIDE_RE).search(low[: m.start]):
        return True
    said = _low(text[m.start : m.end])
    return " " not in said and "-" not in said and any(said.startswith(w) for w in payees.WEAK)


def _line(text: str, book: list[Counterparty]) -> Words:
    low = _low(text)
    only: set[str] = set()
    skip: set[str] = set()
    rows_only: set[int] = set()
    rows_skip: set[int] = set()
    typo = False
    for m in payees.mentions(text, book):
        if _aside(text, low, m):
            continue
        if not payees.sure(text, m):
            typo = True
            continue
        (skip if _against(low, m.start, m.end) else only).update(cp.id for cp in m.cps)
    for m in ROWS_RE.finditer(low):
        (rows_skip if _against(low, m.start(), m.end()) else rows_only).update(_numbers(m.group(1)))
    rest = ROWS_RE.sub(" ", low)
    asked = bool(ONLY_RE.search(low) or STRICT_EXCEPT_RE.search(low) or ROW_WORD_RE.search(rest) or typo)
    named = bool(only or skip or rows_only or rows_skip)
    unknown = any(_stranger(x, text, book) for x in capitalized(text)) or (not named and bool(LEGAL_RE.search(low)))
    unclear = (asked and not named) or typo or unknown
    amounts = tuple(x for x in intent.user_amounts(ROWS_RE.sub(" ", text)) if x > 0)
    return Words(frozenset(only), frozenset(skip), frozenset(rows_only), frozenset(rows_skip), unclear, amounts)


def capitalized(text: str) -> list[str]:
    """Слова с большой буквы не в начале предложения: так пишут фамилии и названия. Служебные слова — не имена."""
    from apps.agent.tools.wave2.stub_rules import names

    found = [x for part in re.split(r"[.!?\n]\s*", text) for x in names(part)]
    return [x for x in found if not x.startswith("[") and not x.isupper() and not NOT_NAME_RE.match(_low(x))]


def _stranger(word: str, text: str, book: list[Counterparty]) -> bool:
    """Имя, которого нет в справочнике, названо как получатель: «Пупкину»."""
    low = _low(word)
    if not TO_WHOM_RE.search(low) or payees.mentions(word, book):
        return False
    stem = low[: max(4, len(low) - 2)]
    if any(stem in _low(cp.name) for cp in book):
        return False
    at = text.find(word)
    return not PLACE_RE.search(_low(text[:at]))


def read(message: str, book: list[Counterparty]) -> Words:
    """Реплика и ответы на вопросы: последние слова человека важнее прежних, «всем» в ответе снимает отбор."""
    lines = [x for x in (message or "").split("\n") if x.strip()]
    found = [_line(x, book) for x in lines]
    amounts = found[0].amounts if found else ()
    for i in range(len(lines) - 1, -1, -1):
        words, low = found[i], _low(lines[i])
        if i and ALL_RE.search(low) and not words.picks:
            return Words(amounts=amounts)
        if words.picks or words.unclear:
            return Words(words.only, words.skip, words.rows_only, words.rows_skip, words.unclear, amounts)
    return Words(amounts=amounts)


__all__ = ["Words", "read"]
