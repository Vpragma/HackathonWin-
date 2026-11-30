"""Опечатка в слове дела — то же слово: «запрлату» — «зарплату», «креиту» — «кредиту», «подянть» — «поднять» (круг c2).

Правится только слово из короткого списка дел и только когда ошибка внутри слова: переставлены, пропущены, удвоены или
задеты соседние буквы. Начало и конец слова те же, поэтому падеж остаётся человеку, а обычные слова («справа», «понять»,
«карат») не трогаются. Имена (с заглавной буквы и в кавычках), номера и сокращения не правятся. Реплика человека в журнале
остаётся как есть: исправленную читают только правила и модель.
"""

# ruff: noqa: E501  — длинные строки: таблицы слов

from __future__ import annotations

import re

_A = ("а", "ы", "е", "у", "ой", "ам", "ами", "ах", "")
_M = ("", "а", "у", "ом", "е", "ы", "ов", "ам", "ами", "ах")
_K = ("а", "и", "е", "у", "ой", "ам", "ами", "ах")
_NOUNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("зарплат", _A), ("кредит", _M), ("овердрафт", _M), ("депозит", _M), ("справк", _K), ("выписк", _K), ("карточк", _K), ("реквизит", _M),
    ("платеж", ("", "а", "у", "ом", "е", "и", "ей", "ам", "ами", "ах")), ("напоминани", ("е", "я", "ю", "ем", "и", "й", "ям", "ями", "ях")),
)  # fmt: skip
_WORDS = (
    "справок выписок карточек поднять подними поднимите увеличить увеличь увеличьте повысить повысь повысьте выплатить выплати выплатите погасить погаси погасите оформить оформи "
    "оформите подключить подключи подключите заблокировать заблокируй заблокируйте разблокировать разблокируй разблокируйте выгрузить выгрузи выгрузите"
).split()
# короткие слова дела: только перестановка и удвоение — «крату», «счте», «крус»; пропуск и замена дают обычные слова
_SHORT = tuple(stem + end for stem, ends in (("карт", _A[:-1]), ("счет", _M), ("курс", _M)) for end in ends)
FORMS = frozenset(stem + end for stem, ends in _NOUNS for end in ends) | frozenset(_WORDS) | frozenset(_SHORT)
# обычные слова в одной правке от слов дела: их не трогаем
KEEP = frozenset(
    "справа справу справе справи справила справка карат карате карата каратом катар кат карт кара кары кару каре карий корт корта кварта кварту каска маска понять подмять зарыть отрыть повесить "
    "выпуска выпуске выпуск прописка кредитка кредитку кредитки кредитор кредиторов кредо плата плату платы плате платок платье платьем плетеж счеты счесть сеть счастье учет расчет отчет зачет "
    "курица курсы крут круг кросс кур куры пакет депо депутат напоминает напоминаю напоминаем напоминал выплата выплату выплаты выплате выплавить погашение оформление увеличение поднят поднял "
    "крат картошка картошку картошки картошкой подвинуть обнять платеже креатив креветка справиться отправка правка поправка заправка".split()
)
_ROWS = ("йцукенгшщзхъ", "фывапролджэ", "ячсмитьбю")
_NEAR: dict[str, frozenset[str]] = {}
for _r, _row in enumerate(_ROWS):
    for _i, _ch in enumerate(_row):
        near = {_row[j] for j in (_i - 1, _i + 1) if 0 <= j < len(_row)}
        for _other in (_r - 1, _r + 1):
            if 0 <= _other < len(_ROWS):
                near |= {_ROWS[_other][j] for j in (_i - 1, _i, _i + 1) if 0 <= j < len(_ROWS[_other])}
        _NEAR[_ch] = frozenset(near)
_VOWELS = ({"а", "о"}, {"е", "и"}, {"е", "э"}, {"и", "ы"})


def _like(a: str, b: str) -> bool:
    """Одну букву задели вместо соседней или написали на слух."""
    return b in _NEAR.get(a, ()) or any({a, b} <= pair for pair in _VOWELS)


def _steps(a: str, b: str, limit: int, short: bool) -> bool:
    """«а» получается из «b» не больше чем `limit` описками внутри слова: первая и последняя буквы те же."""
    if a == b:
        return True
    if limit == 0 or abs(len(a) - len(b)) > limit:
        return False
    i = next((k for k in range(min(len(a), len(b))) if a[k] != b[k]), min(len(a), len(b)))
    if a[i + 1 : i + 2] and a[i : i + 2] == b[i : i + 2][::-1] and _steps(a[i + 2 :], b[i + 2 :], limit - 1, short):
        return True  # «запрлату»
    doubled = i > 0 and i < len(a) and (a[i] == a[i - 1] or a[i] == b[i - 1])
    if i < len(a) and (doubled or (not short and i > 0 and _like(a[i], a[i - 1]))) and _steps(a[i + 1 :], b[i:], limit - 1, short):
        return True  # «оввердрафт», «крнедит»
    if short:
        return False
    if i < len(b) and _steps(a[i:], b[i + 1 :], limit - 1, short):
        return True  # «креиту», «плаеж»
    return i < len(a) and i < len(b) and _like(a[i], b[i]) and _steps(a[i + 1 :], b[i + 1 :], limit - 1, short)


_BY_HEAD: dict[str, list[str]] = {}
for _form in sorted(FORMS, key=len):
    _BY_HEAD.setdefault(_form[:1], []).append(_form)


def like_deed(word: str) -> str:
    """Слово дела, в котором опечатка, или пусто. «запрлату» → «зарплату»."""
    w = word.lower().replace("ё", "е")
    if len(w) < 4 or w in FORMS or w in KEEP:
        return ""
    for form in _BY_HEAD.get(w[:1], ()):
        short = form in _SHORT
        limit = 2 if form.startswith(("овердрафт", "напоминани")) else 1
        if abs(len(w) - len(form)) > limit or w[-1:] != form[-1:] or (len(form) >= 7 and w[-2:] != form[-2:]):
            continue
        if _steps(w, form, limit, short):
            return form
    return ""


_WORD = re.compile(r"[А-Яа-яЁё]{4,}")
_QUOTED = re.compile(r"«[^»]*»|\"[^\"]*\"|„[^“]*“|\[[^\]]*\]")


def fix_deeds(text: str) -> str:
    """Реплика, где опечатки в словах дела исправлены. Имена и слова в кавычках — как написал человек."""
    quoted = [m.span() for m in _QUOTED.finditer(text or "")]

    def fix(m: re.Match[str]) -> str:
        word, at = m.group(0), m.start()
        if any(a <= at < b for a, b in quoted):
            return word
        before = text[:at].rstrip()
        starts = not before or before[-1] in ".!?…:;\n"
        if not word.islower() and not (starts and word[1:].islower()):
            return word  # имя или сокращение
        good = like_deed(word)
        return word if not good else good[:1].upper() + good[1:] if word[:1].isupper() else good

    return _WORD.sub(fix, text or "")
