"""Выбор получателя среди похожих (docs/13, раздел 2: «по фамилии, по части названия, с опечаткой, транслитом»).

Банк отдаёт кандидатов с оценкой сходства; здесь код решает, кто из них имелся в виду, — до вопроса человеку.
Вопрос остаётся для настоящей неясности: два Савицких без имени — и похожие названия. Порядок:

1. Точное совпадение основы слова побеждает похожее только по началу: «интернет» — не «Интерьер».
2. Остальные слова человека уточняют фамилию: «савицкому олегу» — Савицкий Олег Петрович.
3. Рядом с точным совпадением есть похожее название — более длинное с тем же началом («стройдрев» —
   Стройдрев и СтройДревПром) или отличное одной буквой (двойник «Белмебeльторг» с латинской «e»): это защита
   от двойников (docs/13, раздел 6) — код спрашивает, кого из них, и не выбирает сам. «стройдревпрому» —
   однозначно СтройДревПром.
4. Найдено только по похожему написанию (опечатка, «кавалеву») — платёж сам не готовится: вопрос
   «вы имели в виду…» с вариантами.

Транслит («kovalevu») переводится в кириллицу до поиска.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи, тексты и таблицы

from __future__ import annotations

import re
from collections.abc import Iterable

from apps.common.bank import CounterpartyMatch

_LEGAL = re.compile(r"\b(ооо|одо|оао|зао|чуп|чтуп|чуо|уп|ип|таа|ааа)\b")
# Падежные окончания: «Ковалёву», «Белмебельторгу», «Савицкому», «Олегу», «Лаккраске»
ENDINGS = (
    "ами", "ями", "ого", "его", "ому", "ему", "ыми", "ими", "ах", "ях", "ам", "ям", "ом", "ем", "ой", "ей",
    "аму", "яму", "ага", "яга", "ую", "юю", "ым", "им", "ии", "ия", "ие", "ы", "и", "у", "ю", "а", "я", "е", "о", "ь", "й",
)  # fmt: skip
STOP = frozenset({"за", "по", "на", "в", "во", "и", "с", "со", "от", "до", "для", "мне", "ему", "ей", "им"})

TRANSLIT = (
    ("shch", "щ"), ("sch", "щ"), ("yo", "ё"), ("yu", "ю"), ("ya", "я"), ("zh", "ж"), ("kh", "х"), ("ts", "ц"),
    ("ch", "ч"), ("sh", "ш"), ("ye", "е"), ("a", "а"), ("b", "б"), ("v", "в"), ("g", "г"), ("d", "д"),
    ("e", "е"), ("z", "з"), ("i", "и"), ("j", "й"), ("y", "ы"), ("k", "к"), ("l", "л"), ("m", "м"), ("n", "н"),
    ("o", "о"), ("p", "п"), ("r", "р"), ("s", "с"), ("t", "т"), ("u", "у"), ("f", "ф"), ("h", "х"), ("c", "к"),
    ("w", "в"), ("x", "кс"), ("q", "к"),
)  # fmt: skip
# «й» в транслите — «y» или «i» после гласной: stroydrev, savitskiy, alexey
TRANSLIT_Y = re.compile(r"(?<=[aeiou])y(?![aeou])")


def normalize(text: str) -> str:
    text = (text or "").lower().replace("ё", "е").replace("ў", "у").replace("і", "и")
    text = _LEGAL.sub(" ", text)
    return re.sub(r"[^0-9a-zа-я]+", " ", text).strip()


def is_latin(text: str) -> bool:
    return bool(re.search(r"[a-z]", text or "", re.IGNORECASE)) and not re.search(r"[а-яё]", text or "", re.IGNORECASE)


def to_cyrillic(text: str) -> str:
    """«kovalevu» → «ковалеву»: транслит имени — до поиска в справочнике."""
    out = TRANSLIT_Y.sub("й", (text or "").lower())
    out = re.sub(r"c(?=[eiy])|c(?![a-zа-яё])|c(?=k)", "ц", out)  # «procenty», «mesyac», «savickiy»
    out = re.sub(r"tsya(?![a-z])|tsja(?![a-z])", "тся", out)  # «ostaetsya»
    out = re.sub(r"(?<=[iy])y(?![a-z])", "й", out)
    for lat, cyr in TRANSLIT:
        out = out.replace(lat, cyr)
    return out


def stem_forms(word: str) -> set[str]:
    """Слово и его основы без падежного окончания (основа не короче трёх букв)."""
    w = normalize(word)
    forms = {w}
    for end in ENDINGS:
        if w.endswith(end) and len(w) - len(end) >= 3:
            forms.add(w[: -len(end)])
    if w in FLEETING:
        forms.add(FLEETING[w])
    return forms


# беглая гласная: «Павлу» — Павел, «Льву» — Лев
FLEETING = {"павел": "павл", "лев": "льв"}
PATRONYMIC_RE = re.compile(r"[а-я]{2,}(?:вич|ьич|нич|тич|мич|вна|чна)$")
SAID_PATRONYMIC_RE = re.compile(r"[а-я]{2,}(?:вич|ьич|нич|тич|мич|вн|чн)(?:у|а|ем|ом|е|ы|ой|ей|и)?$")


def full_name(name: str) -> tuple[str, str, str] | None:
    """Фамилия, имя и отчество человека; не человек — None. Отчество — третье слово с «вич», «вна»."""
    toks = [t for t in normalize(re.sub(r"\(.*?\)", " ", name or "")).split() if len(t) >= 2]
    return (toks[0], toks[1], toks[2]) if len(toks) == 3 and PATRONYMIC_RE.search(toks[2]) else None


def _name_tokens(m: CounterpartyMatch) -> set[str]:
    cp = m.counterparty
    out: set[str] = set()
    for value in (cp.name, getattr(cp, "short_name", "") or "", *(getattr(cp, "aliases", None) or [])):
        toks = [t for t in normalize(value).split() if len(t) >= 2]
        out.update(toks)
        if len(toks) > 1:
            out.add("".join(toks))
    fio = full_name(cp.name)
    if fio is not None:
        # имя склоняется: «Андрею» — Андрей, «Павлу» — Павел, «Илье» — Илья
        out |= stem_forms(fio[1]) | {FLEETING.get(fio[1], fio[1])}
    return out


def _names_for(token: str, m: CounterpartyMatch, names: set[str]) -> set[str]:
    """С чем сравнивать слово человека по началу и с опечаткой: имя — не отчество. «Гурко Павлу» — Павел Андреевич, а не
    Андрей Павлович."""
    fio = full_name(m.counterparty.name)
    if fio is None or SAID_PATRONYMIC_RE.search(token):
        return names
    return {n for n in names if n != fio[2] and not n.startswith(fio[2])}


def _distance_le1(a: str, b: str) -> bool:
    """Расстояние Дамерау — Левенштейна не больше одного: одна лишняя, пропущенная, заменённая или переставленная."""
    if a == b:
        return True
    la, lb = len(a), len(b)
    if abs(la - lb) > 1:
        return False
    if la == lb:
        diff = [i for i in range(la) if a[i] != b[i]]
        if len(diff) == 1:
            return True
        return len(diff) == 2 and diff[1] == diff[0] + 1 and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]]
    if la > lb:
        a, b = b, a
    for i in range(len(b)):
        if b[:i] + b[i + 1 :] == a:
            return True
    return False


def strength(query: str, m: CounterpartyMatch) -> int:
    """3 — основа слова совпала с названием; 2 — начало названия или опечатка в одну букву; 1 — только похоже."""
    if m.matched_by in ("unp", "iban"):
        return 3  # УНП и счёт совпали цифра в цифру
    if m.matched_by == "alias":
        # метка, которую клиент сам дал получателю («аренда», «связь»): совпала — это он
        return 3 if m.score >= 0.9 else 2
    q_tokens = [t for t in normalize(query).split() if len(t) >= 2 and t not in STOP]
    if not q_tokens:
        return 1
    names = _name_tokens(m)
    joined = "".join(q_tokens)
    if any(f in names for f in stem_forms(joined)):
        return 3
    exact = all(stem_forms(t) & names for t in q_tokens)
    if exact:
        return 3
    # короткое название в другом падеже: «Бете» — «Бета», «Тете» — «Тета». Основа из трёх букв годится, только когда
    # слова одной длины и расходятся окончанием: «бете» — не «бетон»
    short = all(
        any(len(n) == len(t) and any(len(f) >= 3 for f in stem_forms(t) & stem_forms(n)) for n in names) for t in q_tokens
    )
    if short:
        return 3
    prefix = all(
        any(n.startswith(f) and len(f) >= 4 for f in stem_forms(t) for n in _names_for(t, m, names)) for t in q_tokens
    )
    if prefix:
        return 2
    typo = all(
        any(
            len(f) >= 5 and (_distance_le1(f, n) or _distance_le1(f, n[: len(f)]))
            for f in stem_forms(t)
            for n in _names_for(t, m, names)
        )
        for t in q_tokens
    )
    return 2 if typo else 1


# Роль вместо названия (класс К9 разбора корпуса 29.11): «арендодателю», «за интернет», «бухгалтерам». Роль
# переводится в метку получателя в банке — метку ставит сам клиент («аренда», «связь», «бухгалтерия»).
ROLES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?<![а-я])(арендодател\w*|арендатор\w*|аренд\w*|арэнд\w*|хозя\w*\s+помещени\w*|гаспадар\w*)"), "аренда"),
    (re.compile(r"(?<![а-я])(интернет\w*|провайдер\w*|телефон\w*|связ\w*|мобильн\w*\s+связ\w*)"), "связь"),
    (re.compile(r"(?<![а-я])(бухгалтер\w*|бухгалтери\w*|бухуч\w*|аутсорс\w*)"), "бухгалтерия"),
    (re.compile(r"(?<![а-я])(доставк\w*|доставщик\w*|перевозчик\w*|водител\w*)"), "доставка"),
    (re.compile(r"(?<![а-я])(сборщик\w*|сборк\w*|монтажник\w*|монтаж\w*)"), "сборка"),
)


LEGAL_FORMS = {"ооо", "одо", "оао", "зао", "чуп", "чтуп", "уп", "ип", "чуо", "уо", "ао"}
CAMEL_RE = re.compile(r"(?<=[а-яёa-z])(?=[А-ЯЁA-Z])")
CASE_ENDINGS = {"", "у", "ю", "а", "я", "е", "и", "ы", "ом", "ем", "ой", "ей"}


def name_parts(name: str) -> list[str]:
    """Части названия без формы собственности: «ООО «Бухгалтер-Профи»» → бухгалтер, профи; «СтройДревПром» →
    строй, древ, пром."""
    parts = re.split(r"[^А-Яа-яЁёA-Za-z]+", CAMEL_RE.sub(" ", name or ""))
    out = [normalize(p) for p in parts if len(p) >= 2]
    return [p for p in out if p not in LEGAL_FORMS]


def is_contraction(query: str, name: str) -> bool:
    """Сокращение названия из начал его частей по порядку: «бухпрофи» — «Бухгалтер-Профи», «стройдреву» —
    «СтройДревПром». Частей не меньше двух, первое начало — от трёх букв, остальные — от двух; в конце может
    стоять падежное окончание."""
    q = re.sub(r"[^а-яёa-z]", "", normalize(query))
    parts = name_parts(name)
    if len(q) < 5 or len(parts) < 2:
        return False

    def fits(i: int, pos: int, used: int) -> bool:
        if used >= 2 and q[pos:] in CASE_ENDINGS:
            return True
        if i >= len(parts) or pos >= len(q):
            return False
        for k in range(min(len(parts[i]), len(q) - pos), 1, -1):
            if used == 0 and k < 3:
                break
            if q[pos : pos + k] == parts[i][:k] and fits(i + 1, pos + k, used + 1):
                return True
        return False

    return any(fits(start, 0, 0) for start in range(len(parts) - 1))


def role_alias(text: str) -> str | None:
    """Метка получателя по роли в словах человека: «арендодателю» → «аренда». Не роль — None."""
    low = normalize(text)
    for rx, alias in ROLES:
        if rx.search(low):
            return alias
    return None


def by_other_words(matches: list[CounterpartyMatch], query: str, message: str) -> list[CounterpartyMatch]:
    """Слова человека, которых нет в запросе модели (имя, отчество, город), выбирают одного из похожих."""
    q = set().union(*(stem_forms(t) for t in normalize(query).split())) if query.strip() else set()
    extra = [t for t in normalize(message).split() if len(t) >= 3 and t not in STOP and not (stem_forms(t) & q)]
    if not extra:
        return matches
    scored: list[tuple[int, CounterpartyMatch]] = []
    for m in matches:
        names = _name_tokens(m)
        hits = sum(
            1
            for t in extra
            if stem_forms(t) & names
            or any(len(f) >= 4 and n.startswith(f) for f in stem_forms(t) for n in _names_for(t, m, names))
        )
        scored.append((hits, m))
    best = max(h for h, _ in scored)
    if best == 0:
        return matches
    top = [m for h, m in scored if h == best]
    return top if len(top) < len(matches) else matches


def refine(matches: list[CounterpartyMatch], query: str, message: str = "") -> list[CounterpartyMatch]:
    """Кого из кандидатов банка имел в виду человек. Остался не один — это настоящая неясность."""
    if not matches:
        return matches
    scored = [(strength(query, m), m) for m in matches]
    best = max(s for s, _ in scored)
    top = [m for s, m in scored if s == best]
    if best == 1 and normalize(query) and not is_latin(query):
        # похоже только по началу слова («интернет» — «Интерьер»): для платежа это не тот получатель
        return []
    if len(top) > 1:
        top = by_other_words(top, query, message)
    if best == 3:
        # похожие названия рядом с точным совпадением — двойник или «тёзка» с тем же началом: спросить
        alike = [m for s, m in scored if s == 2]
        top = [*top, *alike]
    return top


def typo_only(query: str, m: CounterpartyMatch) -> bool:
    """Получатель найден по похожему написанию, а не по точному: человеку скажем, как поняли."""
    return strength(query, m) < 3


def unique(items: Iterable[CounterpartyMatch]) -> list[CounterpartyMatch]:
    seen: dict[str, CounterpartyMatch] = {}
    for m in items:
        seen.setdefault(m.counterparty.id, m)
    return list(seen.values())
