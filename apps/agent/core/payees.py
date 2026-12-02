"""Кого из справочника назвал человек — по всей реплике сразу, кодом (docs/19, круг 2).

Модель получает метки вместо имён и иногда не узнаёт в «Савицком Олеге» найденного «ИП Савицкого Олега Петровича».
Здесь имя ищется в самой реплике: в любом падеже, с опечаткой в букву, транслитом, по-белорусски («Стройдрэў»,
«Алег»), из двух слов вместо одного («лак краска»). Частые слова («мастер», «дом», «связь») сами по себе именем не
считаются: у названия из нескольких слов должны найтись все.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи, тексты и таблицы

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from apps.agent.core.references import spoken
from apps.agent.privacy.labeler import fix_homoglyphs
from apps.agent.tools.payee_match import FLEETING, _distance_le1, is_contraction, normalize, stem_forms, to_cyrillic
from apps.common.bank import Counterparty

TOKEN_RE = re.compile(r"[A-Za-zА-Яа-яЁёІіЎў]+")
QUOTED_RE = re.compile(r"[«„“\"]([^«»„“”\"]+)[»“”\"]")
LEGAL = frozenset("ип ооо одо оао зао чуп чтуп уп чуо уо ао тдо".split())
# слова, из-за которых одинокое совпадение — не имя: «мастер по дереву», «дом», «связь с клиентом»
WEAK = frozenset("мастер офис дом связь онлайн центр детский лесная лесной поляна уютный профи бухгалтер".split())


@dataclass(frozen=True)
class Named:
    """Получатель из вариантов вопроса: для поиска имени хватает названия."""

    id: str
    name: str


@dataclass(frozen=True)
class Mention:
    """Имя в реплике: кто подходит (один — понятно, несколько — однофамильцы), где стоит и насколько точно."""

    cps: tuple[Counterparty, ...]
    start: int
    end: int
    level: int

    @property
    def one(self) -> Counterparty | None:
        return self.cps[0] if len(self.cps) == 1 else None


def skeleton(word: str) -> str:
    """Костяк слова без разницы русского и белорусского написания: «Алег» и «Олег», «Стройдрэў» и «Стройдрев»."""
    w = (word or "").lower().replace("ў", "в").replace("і", "и").replace("ё", "е")
    w = re.sub(r"[^а-я]", "", w)
    w = re.sub(r"^сув(?=[яе])", "св", w)  # «Сувязь» — «Связь»
    w = w.replace("дз", "д").replace("ць", "т").replace("ц", "т")
    w = w.replace("о", "а").replace("я", "э").replace("е", "э").replace("ы", "и")
    return re.sub(r"[йьъ']", "", w)


def core(cp: Counterparty) -> list[str]:
    """Слова, по которым узнают получателя: имя в кавычках («Росток»), у человека — фамилия, имя, отчество."""
    quoted = QUOTED_RE.findall(cp.name)
    source = quoted[-1] if quoted else cp.name
    return [t for t in normalize(source).split() if len(t) >= 3 and t not in LEGAL]


def is_person(cp: Counterparty) -> bool:
    return cp.name.startswith("ИП ") and len(core(cp)) >= 2


def _known_by_name(cp: Counterparty) -> bool:
    """Фирма с именем в кавычках. Инспекция и отдел ФСЗН — не имя: на «отдал деньги» они отзываться не должны."""
    return bool(QUOTED_RE.search(cp.name))


def forms(word: str) -> set[str]:
    """Основы слова, в том числе у фамилий и прилагательных: «савицкому» и «савицкий» — «савицк»."""
    out = set(stem_forms(word))
    w = normalize(word)
    for end in ("ий", "ый", "ои", "ая", "ее", "ое"):
        if w.endswith(end) and len(w) - len(end) >= 4:
            out.add(w[: -len(end)])
    return out


def word_level(said: str, name: str) -> int:
    """3 — слово названия в любом падеже; 2 — белорусское написание или «а» вместо «о»; 1 — опечатка в букву."""
    a, b = forms(said), forms(name)
    if said == name or name in a or any(len(x) >= 4 for x in a & b):
        return 3
    if len(name) == 4 and len(said) in (4, 5) and any(len(x) == 3 for x in a & b) and said[:3] == name[:3]:
        return 3  # короткое название в другом падеже: «Бету», «Бете» — Бета (общая основа «бет» короче четырёх букв)
    if len(name) >= 5 and name.endswith(("ок", "ек")) and re.fullmatch(re.escape(name[:-2]) + "к(?:а|у|ом|е|и)", said):
        return 3  # беглая гласная: «росток» — «ростку»
    if name in FLEETING and re.fullmatch(re.escape(FLEETING[name]) + "(?:а|у|ом|ем|е|ю)", said):
        return 3  # «Павлу» — Павел, «Льву» — Лев
    if any(len(x) >= 4 for x in {skeleton(x) for x in a} & {skeleton(x) for x in b}):
        return 2
    if len(said) >= 5 and len(name) >= 5 and said[0] == name[0]:
        if any(len(x) >= 5 and len(y) >= 5 and _distance_le1(x, y) for x in a for y in b):
            return 1
    return 0


@dataclass(frozen=True)
class _Token:
    text: str
    start: int
    end: int


# «Добрый день» — не «Добрый хвост», «доброе утро» — не название
GREETING_RE = re.compile(
    r"(?i)(?<![а-яёіў])добр(?:ый|ого|ай|ы|ое|ая|ага|аго)\s+(?:день|дня|дзень|дня|вечер|вечера|вечар|вечара|утро|утра|ранак|раницы|ранку|ночи|ноч|время|времени)|(?<![а-яёіў])будьте\s+добры|"
    r"(?<![а-яёіў])будзьце\s+ласкав\w*"
)


def tokens(text: str) -> list[_Token]:
    out: list[_Token] = []
    text = GREETING_RE.sub(lambda m: " " * len(m.group(0)), text or "")
    for m in TOKEN_RE.finditer(fix_homoglyphs(text or "")):
        raw = m.group(0)
        low = raw.lower()
        # «ў» для костяка важна: normalize её теряет, поэтому имя хранится в двух видах
        if re.fullmatch(r"[a-z]+", low):
            low = to_cyrillic(low)
        out.append(_Token(normalize(low.replace("ў", "в")).replace(" ", ""), m.start(), m.end()))
    return [t for t in out if t.text]


def name_like(said: str, name: str) -> bool:
    """Имя рядом с фамилией: «олгеу» — «Олег»: рядом с фамилией хватает и короткого имени с перестановкой букв."""
    if word_level(said, name) >= 1:
        return True
    return len(said) >= 4 and len(name) >= 4 and said[0] == name[0] and any(
        len(x) >= 3 and _distance_le1(x, name) for x in forms(said)
    )


def _person(cp: Counterparty, toks: list[_Token]) -> list[tuple[int, int, int, int]]:
    """Где в реплике названа фамилия: (первое слово, последнее слово, точность, сколько ещё слов имени рядом)."""
    names = core(cp)
    out = []
    for i, t in enumerate(toks):
        level = word_level(t.text, names[0])
        if not level or len(t.text) < 4:
            continue
        a = b = i
        extra = 0
        for j in (i - 1, i + 1, i + 2, i - 2):
            if 0 <= j < len(toks) and any(name_like(toks[j].text, n) for n in names[1:]):
                if j in (a - 1, b + 1):
                    a, b = min(a, j), max(b, j)
                    extra += 1
        out.append((a, b, level, extra))
    return out


def _contradicts(cp: Counterparty, toks: list[_Token], a: int, b: int, others: list[Counterparty]) -> bool:
    """Рядом с фамилией названо имя однофамильца: «Савицкому Алексею» — не Олег."""
    own = core(cp)[1:]
    for other in others:
        if other.id == cp.id:
            continue
        for j in (a - 1, b + 1):
            if not 0 <= j < len(toks):
                continue
            if any(name_like(toks[j].text, n) for n in core(other)[1:]) and not any(name_like(toks[j].text, n) for n in own):
                return True
    return False


# частые имена: «Ковалёву Ивану» при Ковалёве Сергее — другой человек, а не он
FIRST_NAMES = tuple(
    "александр алексей анатолий андрей антон аркадий артем артур борис вадим валентин валерий василий виктор виталий владимир владислав всеволод "
    "вячеслав геннадий георгий глеб григорий давид даниил данила денис дмитрий евгений егор захар иван игнат игорь илья кирилл константин лев леонид "
    "максим марк матвей михаил никита николай олег павел петр роман руслан святослав семен сергей станислав степан тарас тимофей тимур федор филипп "
    "эдуард юрий ян ярослав алена алина алиса алла анастасия анна валентина валерия вера вероника виктория галина дарья диана ева евгения екатерина "
    "елена жанна зинаида зоя инна ирина карина кристина лариса лидия любовь людмила маргарита марина мария надежда наталья нина оксана ольга полина "
    "раиса светлана софия татьяна юлия яна алесь янка микола пятро василь".split()
)
PATRONYMIC_RE = re.compile(r"[а-я]{3,}(?:ович|евич|ьич|инич|овна|евна|инична)(?:у|а|ем|ом|е|ы|ой|ей)?")


def personal_name(word: str) -> bool:
    """Слово — имя или отчество человека, в любом падеже."""
    return bool(PATRONYMIC_RE.fullmatch(word)) or any(
        word[0] == n[0] and word_level(word, n) == 3 for n in FIRST_NAMES if len(word) >= 3
    )


def _other_person(cp: Counterparty, toks: list[_Token], a: int, b: int) -> bool:
    """Рядом с фамилией — чужое имя или отчество («Ковалёву Ивану», «Савицкому Олегу Ивановичу»): может быть другой человек."""
    own = core(cp)
    for j in (a - 1, b + 1, b + 2):
        if 0 <= j < len(toks) and not any(name_like(toks[j].text, n) for n in own) and personal_name(toks[j].text):
            # «Ковалёву за аренду, Олегу за доставку» — имя относится к другому: между ними есть слова
            if j != b + 2 or any(name_like(toks[b + 1].text, n) for n in own) or personal_name(toks[b + 1].text):
                return True
    return False


SURNAME_RE = re.compile(
    r"[а-я]{2,}(?:ов|ев|ин|ын|ский|цкий|ской|цкой|енко|юк|чук|ич|ко|ак|як|ец|ко|ань|ша|ова|ева|ина|ская|цкая)(?:у|а|ым|ом|е|ой|ому|ого|ую)?"
)


def doubtful(text: str, cp: Counterparty) -> bool:
    """Получатель найден, но в словах человека рядом с его именем — чужое: «Кузнецову Алексею» при Савицком Алексее,
    «мастеру» при «Офис-Мастере». Такого код не выбирает сам, а переспрашивает."""
    toks = tokens(text)
    names = core(cp)
    if not names:
        return False
    if is_person(cp):
        hits = [i for i, t in enumerate(toks) if len(t.text) >= 3 and any(name_like(t.text, n) for n in names)]
        if not hits:
            return False
        surname = [i for i in hits if word_level(toks[i].text, names[0])]
        if surname:
            return all(_other_person(cp, toks, i, i) for i in surname)
        # фамилии нет, есть только имя: «Кузнецову Алексею» — рядом чужая фамилия
        for i in hits:
            for j in (i - 1, i + 1):
                if 0 <= j < len(toks) and j not in hits and SURNAME_RE.fullmatch(toks[j].text) and toks[j].text not in NOT_SURNAMES:
                    return True
        return False
    if len(names) < 2:
        return False
    found = {n for n in names for t in toks if len(t.text) >= 3 and (word_level(t.text, n) or word_level(t.text, "".join(names)))}
    joined = any(word_level(t.text, "".join(names)) for t in toks)
    said_weak = {n for n in found if n in WEAK}
    # назван только общий кусок имени: «мастеру», «дому», «поляне»
    return bool(found) and not joined and found == said_weak and len(found) < len(names) and not any(
        is_contraction(t.text, cp.name) for t in toks if len(t.text) >= 5 and t.text not in WEAK
    )


NOT_SURNAMES = frozenset("деньги денег платежа платеж перевода перевод счета счет рублей рубля сегодня завтра срочно тоже пока всего сразу только можно нужно".split())


def _company(cp: Counterparty, toks: list[_Token]) -> list[tuple[int, int, int]]:
    """Где в реплике названа фирма: (первое слово, последнее слово, точность)."""
    names = core(cp)
    if not names:
        return []
    joined = "".join(names)
    out = []
    for i, t in enumerate(toks):
        # одним словом: «белмебельторгу», «лаккраска», «офисмастер»
        level = word_level(t.text, joined) if len(t.text) >= max(4, len(joined) - 2) else 0
        if level:
            out.append((i, i, level))
            continue
        # тем же словом, но раздельно: «лак краска», «стекло декор»
        for n in (2, 3):
            if i + n <= len(toks):
                glued = "".join(x.text for x in toks[i : i + n])
                lv = word_level(glued, joined) if len(glued) >= 6 else 0
                if lv >= 2:
                    out.append((i, i + n - 1, lv))
                    break
        else:
            if len(names) > 1:
                first = word_level(t.text, names[0])
                if first and len(t.text) >= 3:
                    last, worst, ok = i, first, True
                    for k, nm in enumerate(names[1:], start=1):
                        if i + k < len(toks) and (lv := word_level(toks[i + k].text, nm)):
                            last, worst = i + k, min(worst, lv)
                        else:
                            ok = False
                            break
                    if ok:
                        out.append((i, last, worst))
                        continue
            if len(t.text) >= 6 and t.text not in WEAK and is_contraction(t.text, cp.name):
                out.append((i, i, 2))
    return out


def _prefix(word: str, book_: list[Counterparty]) -> Counterparty | None:
    """«белмебелю» — начало единственного названия («Белмебельторг»)."""
    stems = sorted((f for f in forms(word) if len(f) >= 6), key=len)
    if not stems or word in WEAK:
        return None
    hits = [
        cp for cp in book_
        if _known_by_name(cp) and any(len(n) - len(stems[0]) >= 3 and n.startswith(stems[0]) for n in ["".join(core(cp))])
    ]  # fmt: skip
    return hits[0] if len(hits) == 1 else None


def mentions(text: str, book: list[Counterparty]) -> list[Mention]:
    """Имена получателей в реплике по порядку. Однофамильцы без имени — одно упоминание с несколькими людьми."""
    toks = tokens(text)
    people = [cp for cp in book if is_person(cp)]
    found: dict[tuple[int, int], list[tuple[int, int, Counterparty]]] = {}
    for cp in people:
        for a, b, level, extra in _person(cp, toks):
            if _contradicts(cp, toks, a, b, people):
                continue
            if _other_person(cp, toks, a, b):
                level = 1  # «Ковалёву Ивану»: имя чужое — помощник переспросит
            found.setdefault((a, b), []).append((level, extra, cp))
    for cp in book:
        if not _known_by_name(cp):
            continue
        for a, b, level in _company(cp, toks):
            found.setdefault((a, b), []).append((level, 0, cp))
    covered = {i for a, b in found for i in range(a, b + 1)}
    for i, t in enumerate(toks):
        if i not in covered and (cp := _prefix(t.text, book)) is not None:
            found.setdefault((i, i), []).append((3, 0, cp))
    # вложенное упоминание уступает более полному: «Савицкий Олег» — не отдельно «Савицкий»
    spans = sorted(found, key=lambda s: (-(s[1] - s[0]), s[0]))
    taken: list[tuple[int, int]] = []
    out: list[Mention] = []
    for a, b in spans:
        if any(not (b < x or a > y) for x, y in taken):
            continue
        rows = found[(a, b)]
        best = max((lv, ex) for lv, ex, _ in rows)
        cps = tuple({cp.id: cp for lv, ex, cp in rows if (lv, ex) == best}.values())
        taken.append((a, b))
        out.append(Mention(cps, toks[a].start, toks[b].end, best[0]))
    out.sort(key=lambda m: m.start)
    return out


def distinct(found: list[Mention]) -> list[Counterparty]:
    """Разные получатели, названные однозначно."""
    return list({m.one.id: m.one for m in found if m.one is not None}.values())


BELARUS_RE = re.compile(r"[іў]|(?<![а-яё])(?:калі|трэба|мне\s+трэба|дзень|дзякуй|зрабі|пераказ|грошы|рублёў|хачу|каб|гэта)(?![а-яё])", re.IGNORECASE)


def sure(text: str, m: Mention) -> bool:
    """Имя названо точно. Опечатка («Кавалёву») — не точно: платёж по ней сам не готовится, помощник переспросит
    (docs/13, раздел 6). Белорусское написание («Савіцкі Алег») — точно: это другой язык, а не опечатка."""
    return m.level == 3 or (m.level == 2 and bool(BELARUS_RE.search(text)))


async def book(run: Any) -> list[Counterparty]:
    """Справочник клиента: один раз за ход."""
    cached = getattr(run, "book", None)
    if cached is None:
        cached = await run.gw.directory()
        run.book = cached
    return cached


GLUED_VERB_RE = re.compile(
    r"(?i)(?<![а-яё])(заплатите|заплати|оплатите|оплати|переведите|переведи|отправьте|отправь|скиньте|скинь|перечислите|перечисли)(?=[а-яё]{4,})(?!ть(?![а-яё])|те(?![а-яё]))"
)
GLUED_MONEY_RE = re.compile(r"(?i)(рублей|рубля|рубль|руб|byn)(за|на|по)(?=[а-яё]{4,})")


def unglue(text: str) -> str:
    """Реплика без пробелов: «заплатиковалёву50рублейзааренду» → «заплати ковалёву 50 рублей за аренду»."""
    if not re.search(r"(?i)[а-яё]{8,}\d+[а-яё]{2,}", text or ""):
        return text
    out = GLUED_VERB_RE.sub(r"\1 ", text)
    out = re.sub(r"(?i)(?<=[а-яё])(?=\d)|(?<=\d)(?=[а-яё])", " ", out)
    return GLUED_MONEY_RE.sub(r"\1 \2 ", out)


def glued_name(text: str, book_: list[Any]) -> str:
    """«оплатитьлаккраске», «надооплатитьстройдрев» — имя, слипшееся с глаголом: ставим пробел. «савицкомуолегу» — тоже."""
    out = text
    for cp in book_:
        if is_person(cp):
            names = core(cp)
            surname = min((f for f in forms(names[0]) if len(f) >= 4), key=len, default=names[0])
            first = min((f for f in forms(names[1]) if len(f) >= 3), key=len, default=names[1])
            ends = r"(?:а|у|ым|ом|е|ой|ому|ого|ий|им)?"
            out = re.sub(rf"(?i)(?<![а-яё])({re.escape(surname)}{ends})({re.escape(first)}[а-яё]{{0,3}})(?![а-яё])", r"\1 \2", out)
            out = re.sub(rf"(?i)(?<![а-яё])({re.escape(first)}(?:а|у|ю|ем|ом|е|я|й)?)({re.escape(surname)}{ends})(?![а-яё])", r"\1 \2", out)
        for word in core(cp):
            if len(word) < 6:
                continue
            stem = word[:-1]
            out = re.sub(rf"(?i)(?<=[а-яё]{{4}})({re.escape(stem)}[а-яё]{{0,3}})(?![а-яё])",
                         lambda m: " " + m.group(1) if GLUE_HEAD_RE.search(out[: m.start()]) else m.group(1), out)  # noqa: B023
    return out


GLUE_HEAD_RE = re.compile(r"(?i)(?:платить|плати|платим|перевести|переведи|отправить|отправь|скинуть|скинь|закинуть|надо|нужно|счёт|счет|от|для|фирме|фирма)$")


def said_of(text: str, m: Mention) -> str:
    """Слова человека, которыми назван получатель."""
    return text[m.start : m.end]


def namesakes(cp: Counterparty, others: list[Counterparty]) -> list[Counterparty]:
    """Однофамильцы этого человека среди других."""
    if not is_person(cp):
        return []
    return [c for c in others if c.id != cp.id and is_person(c) and core(c)[0] == core(cp)[0]]


def exact_said(text: str, cp: Counterparty) -> bool:
    """Получатель назван официально — с формой собственности и в кавычках: «ООО „Стройдрев“». Двойник с более длинным
    именем («СтройДревПром») так не называется: вопроса «кого из них» не нужно."""
    quoted = QUOTED_RE.findall(cp.name)
    if not quoted:
        return False
    legal = r"(?:ооо|оао|зао|одо|чуп|чтуп|уп|чуо|уо|ао|ип|фирм\w*|компани\w*)"
    return bool(re.search(legal + r"\s*[«„“\"]\s*" + re.escape(spoken(quoted[-1])) + r"\s*[»“”\"]", spoken(text)))


def twins(cp: Counterparty, found: list[Counterparty]) -> bool:
    """Есть похожее название с тем же началом: «Стройдрев» и «СтройДревПром» — защита от двойников (docs/13)."""
    mine = "".join(core(cp))
    for other in found:
        if other.id == cp.id:
            continue
        name = "".join(core(other))
        if name != mine and (name.startswith(mine) or _distance_le1(spoken(name), spoken(mine))):
            return True
    return False
