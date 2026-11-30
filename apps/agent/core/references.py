"""Ссылки человека на показанное выше (docs/19, «Что починить сразу», пункты 4 и 5).

«Скинь этим ребятам», «ему же», «туда же», «вторую», «последнюю», «ту же сумму», «подключи дорогу» — человек
говорит о том, что видел в прошлом ответе. Что он видел, помнит код (`Session.shown`, `Session.focus`), и ссылку
разбирает код до модели: вопроса человеку это не стоит, а рекомендация помощника в выборе не участвует.

Здесь только разбор слов: ни банка, ни модели.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи, тексты и таблицы

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from apps.agent.tools.context import Shown
from apps.agent.tools.payee_match import _distance_le1, stem_forms
from apps.agent.tools.payee_match import normalize as norm_name
from apps.common.money import format_amount


@dataclass(frozen=True)
class Reference:
    """Что человек назвал ссылкой: получатель, сумма или строка прошлого ответа."""

    phrase: str = ""
    start: int = -1
    end: int = -1
    item: Shown | None = None


def spoken(text: str) -> str:
    """Нижний регистр, «ё» как «е», белорусские «і» и «ў» как «и» и «у». Длина строки не меняется."""
    return (text or "").lower().replace("ё", "е").replace("і", "и").replace("ў", "у")


# слово, с которого начинается просьба или вопрос
_ASK_START = re.compile(
    r"(?<![а-я])(?:скажи|подскажи|покажи|назови|напомни|сообщи|ответь|заплати|переведи|оплати|отправь|скинь|кинь|подготовь|сделай|оформи|посмотри|глянь|проверь|найди|пакажы|скажы|падкажы)"
    r"(?:те|це)?(?![а-я])|(?<![а-я])(?:сколько|скока|скок|кольки|какой|какая|какие|каков|хочу|нужно|надо|прошу|трэба|можешь|можете)(?![а-я])"
)
LONG_WORDS = 14


def asked_part(text: str) -> str:
    """Часть реплики, в которой просят: у короткой реплики — вся, у длинного рассказа — последнее предложение с просьбой, а если
    знаков препинания нет — от последнего слова просьбы. «Вчера» и «ему» из остального рассказа к просьбе не относятся."""
    text = text or ""
    if len(text.split()) <= LONG_WORDS:
        return text
    parts = [p for p in re.split(r"(?<=[.!?…])\s+|\n+", text.strip()) if p.strip()]
    hit = next((p for p in reversed(parts) if _ASK_START.search(spoken(p))), None)
    if hit is None:
        return text
    if len(hit.split()) <= LONG_WORDS:
        return hit
    starts = [m.start() for m in _ASK_START.finditer(spoken(hit))]
    tail = [s for s in starts if len(hit[s:].split()) <= LONG_WORDS]
    return hit[tail[0] if tail else starts[-1] :]


# --- ссылка на получателя ------------------------------------------------------------------------------------------
_WHO = (
    r"(?:ребят\w*|парн\w*|товарищ\w*|людям|господам|чувак\w*|мужик\w*|деятел\w*|фирмам|конторам|друзьям|"
    r"фирме|конторе|компании|организации|шараге|ип|ооо|контрагенту|контрагентам|поставщику|поставщикам|получателю|"
    r"получателям|человеку|предпринимателю|челу|парню|мужику|дядьке|тетке|типу|типам|хлопцам|хлопцу|людзям)"
)
# «этим ребятам», «этой фирме», «тому ип», «тем же товарищам», «этому», «ему же», «туда же»
PAYEE_REF_RE = re.compile(
    r"(?<![а-я])(?:"
    r"(?:вот\s+)?(?:этим|этой|этому|тем|той|тому|гэтым|гэтай|гэтаму|данному|указанному)(?:\s+(?:же|самым|самому|самой))*"
    r"\s+" + _WHO + r"|"
    r"(?:ему|ей|им|тому|той|тем|яму|ей)\s+ж[еэ]?(?![а-я])(?:\s+(?:самому|самым|самой))?|"
    r"туда\s+ж[еэ]|туды\s+ж|тому\s+же\s+получателю|на\s+тот\s+же\s+счет|на\s+(?:их|его|ее)\s+счет|по\s+тем\s+же\s+реквизитам|"
    r"тому\s+самому|тем\s+самым|той\s+самой"
    r")(?![а-я])"
)
# короткие местоимения: ссылка, только если в реплике действие с получателем («скинь им 300»), а имени нет
# «на этой неделе», «по этому счёту», «с этой карты» — не получатель (круг проверяющих 2: «этой» понял как ИП Ковалёв)
_THING = (
    r"(?:недел|тыдн|месяц|квартал|полугод|год|дн[еюя]|день|дат|числ|раз|карт|счет|рахун|сумм|платеж|плацеж|перевод|операци|документ|черновик|поручени|"
    r"повод|тем[еуы]|вопрос|кредит|вклад|депозит|пакет|тариф|услуг|покупк|причин|строк|курс|цен|файл|фото|налог|взнос|аренд|трат|категори|выписк|справк)"
)
PAYEE_PRONOUN_RE = re.compile(
    r"(?<![а-я])(?:(?:этим|этому|этой)(?!\s+" + _THING + r")|ему|ей|им|яму|туда|туды)(?![а-я])(?!\s+же)"
)
# вопрос о нём же: «сколько я им заплатил», «когда платил ему», «что у него за реквизиты»
PAYEE_ABOUT_RE = re.compile(
    r"(?<![а-я])(?:этим\s+ребятам|этих\s+ребят|у\s+них|у\s+него|у\s+нее|с\s+ними|с\s+ним|с\s+ней|от\s+них|от\s+него|"
    r"их|его|ее)(?![а-я])"
)


def payee_reference(text: str) -> Reference | None:
    """Слова-ссылка на получателя прошлого ответа: «этим ребятам», «ему же», «туда же». Имени в них нет."""
    low = spoken(text)
    m = PAYEE_REF_RE.search(low)
    if m is None:
        span = _fuzzy_reference(low)
        return Reference(phrase=text[span[0] : span[1]], start=span[0], end=span[1]) if span else None
    return Reference(phrase=text[m.start() : m.end()], start=m.start(), end=m.end())


_DET = ("этим", "этой", "этому", "тем", "той", "тому", "гэтым", "гэтай")
_NOUN_REF = ("ребятам", "ребятами", "фирме", "конторе", "компании", "парням", "людям", "поставщику", "организации", "товарищам", "хлопцам", "чувакам")


def _fuzzy_reference(low: str) -> tuple[int, int] | None:
    """«этим ребяятам», «этимреятам», «этим рбеятам» — ссылка с опечаткой или слипшаяся."""
    words = [(m.group(0), m.start(), m.end()) for m in re.finditer(r"[а-я]+", low)]
    for i, (w, a, b) in enumerate(words):
        if w in _DET and i + 1 < len(words):
            nxt, _, end = words[i + 1]
            if len(nxt) >= 4 and any(abs(len(nxt) - len(n)) <= 1 and nxt[0] == n[0] and _distance_le1(nxt, n) for n in _NOUN_REF):
                return a, end
        head = next((d for d in _DET if w.startswith(d) and len(w) - len(d) >= 4), None)
        if head and any(_distance_le1(w[len(head) :], n) for n in _NOUN_REF):
            return a, b
    return None


def payee_pronoun(text: str) -> Reference | None:
    """«скинь им 300», «переведи ему ещё 20» — местоимение вместо получателя."""
    low = spoken(text)
    m = PAYEE_PRONOUN_RE.search(low)
    if m is None:
        return None
    return Reference(phrase=text[m.start() : m.end()], start=m.start(), end=m.end())


# --- ссылка на строку списка ---------------------------------------------------------------------------------------
_ORDINALS = (
    (r"перв", 0), (r"втор", 1), (r"друг", 1), (r"трет", 2), (r"четверт", 3), (r"пят", 4), (r"шест", 5),
    (r"последн", -1), (r"апошн", -1), (r"предпоследн", -2),
)  # fmt: skip
_ORD_END = r"(?:ый|ий|ой|ое|ее|ая|яя|ую|юю|ому|ему|ого|его|ым|им|ом|ем|ье|ья|ью|ьей|ьему|ьего|ые|ие|ых|их)"
_NOUN = (
    r"(?:\s+(?:карт[ауые]|строк[ауе]|позици[юяи]|счет[ау]?|операци[юяи]|трат[ауы]|вариант\w*|пункт\w*|пакет\w*|"
    r"депозит\w*|вклад\w*|платеж\w*|документ\w*|из\s+(?:списка|них|этих|этого)|в\s+списке|по\s+списку|сверху|снизу))?"
)
ORDINAL_RE = re.compile(
    r"(?<![а-я])(?P<ord>предпоследн|последн|апошн|перв|втор|трет|четверт|пят(?=ы|у|о|а)|шест(?=о|у))"
    + _ORD_END
    + _NOUN
    + r"(?![а-я])"
)
NUMBERED_RE = re.compile(
    r"(?<![а-я\d])(?:номер|вариант|пункт|под\s+номером|№|no)\s*(?P<n>[1-9])(?![\d.,])"
    r"|(?<![\d.,])(?P<n2>[1-9])\s*(?:-?(?:ю|й|я|е|ую|ый|ой|го|му))(?![а-я])"
)


def ordinal(text: str) -> tuple[int, int, int] | None:
    """«вторую», «последнюю карту», «вариант 2» — номер строки (с нуля; −1 — последняя) и место в реплике."""
    low = spoken(text)
    m = next((x for x in ORDINAL_RE.finditer(low) if not re.match(r"\s+раз(?![а-я])", low[x.end() :])), None)  # «первый раз вижу»
    if m is not None:
        stem = m.group("ord")
        n = next(v for k, v in _ORDINALS if stem.startswith(k)) if not stem.startswith("предпосл") else -2
        return n, m.start(), m.end()
    m = NUMBERED_RE.search(low)
    if m is not None:
        return int(m.group("n") or m.group("n2")) - 1, m.start(), m.end()
    return None


def pick_ordinal(text: str, shown: list[Shown]) -> Reference | None:
    got = ordinal(text)
    if got is None or not shown:
        return None
    n, a, b = got
    if n >= len(shown) or n < -len(shown):
        return None
    return Reference(phrase=text[a:b], start=a, end=b, item=shown[n])


# --- названное по имени ---------------------------------------------------------------------------------------------
_TITLE_STOP = frozenset(
    "бизнес карта карты карту пакет услуг депозит вклад счет счёт на по за для и в с от до ооо ип чуп оао зао уп "
    "банк плюс мебели изготовление договору подряда услуги оплата".split()
)


def title_words(title: str) -> list[str]:
    """Значимые слова названия: имя в кавычках, иначе все слова, кроме общих («карта», «пакет»)."""
    quoted = re.findall(r"[«\"„]([^»\"“]{2,60})[»\"“]", title or "")
    source = " ".join(quoted) if quoted else title or ""
    words = [w for w in norm_name(source).split() if len(w) >= 3 and w not in _TITLE_STOP]
    return words or [w for w in norm_name(source).split() if len(w) >= 2]


def same_word(a: str, b: str) -> int:
    """Одно слово в разных падежах — 3 («дорогу» и «дорога»), начало слова — 2, опечатка в одну букву — 1, нет — 0."""
    fa, fb = stem_forms(a), stem_forms(b)
    if fa & fb and max(map(len, fa & fb)) >= 3:
        return 3
    n = 0
    for x, y in zip(a, b, strict=False):
        if x != y:
            break
        n += 1
    short = min(len(a), len(b))
    if n >= 4 and n >= short - 1 and abs(len(a) - len(b)) <= 3:
        return 2
    if n >= 5 and n == min(map(len, fa)) and len(b) > n:
        return 2  # «стройдрев» — начало «стройдревпром»
    close = any(_distance_le1(x, y) for x in fa for y in fb if min(len(x), len(y)) >= 4)
    return 1 if len(a) >= 5 and len(b) >= 5 and close else 0


def named_in(text: str, candidates: Iterable[tuple[Any, str]]) -> list[Any]:
    """Какие из вещей назвал человек: по имени целиком или по части, в любом падеже. Кто назван полнее — тот и есть:
    «всё включено» — пакет «Всё включено», а не каждая вещь, где есть слово «всё»."""
    said = [w for w in norm_name(text).split() if len(w) >= 3]
    if not said:
        return []
    scored: list[tuple[int, int, Any]] = []
    for key, title in candidates:
        words = title_words(title)
        # номер сравнивается только целиком: «26110010» — не «26110012» с опечаткой
        points = [max(int(s == w) * 2 if s.isdigit() or w.isdigit() else same_word(s, w) for s in said) for w in words]
        if any(points):
            scored.append((sum(points), -len(words), key))
    if not scored:
        return []
    best = max((h, n) for h, n, _ in scored)
    return list(dict.fromkeys(k for h, n, k in scored if (h, n) == best))


def pick_named(text: str, shown: list[Shown]) -> Reference | None:
    """Строка прошлого ответа, которую человек назвал по имени или части имени. Назвал две — None: это вопрос."""
    keys = named_in(text, [(i, s.title or s.counterparty_name) for i, s in enumerate(shown)])
    if len(keys) != 1:
        return None
    return Reference(item=shown[keys[0]])


# --- та же сумма ----------------------------------------------------------------------------------------------------
SAME_AMOUNT_RE = re.compile(
    r"(?<![а-я])(?:на\s+)?(?:(?:ту|тую)\s+ж[еэ]?(?:\s+самую)?\s+сумм?у|такую\s+ж[еэ]?(?:\s+самую)?\s+сумм?у|(?:та|такая)\s+ж[еэ]?(?:\s+самая)?\s+сумм?а|"
    r"сумма\s+(?:та|такая|тая)\s+ж[еэ]?(?:\s+самая)?|столько\s+же|сколько\s+же|стольки\s+ж[еэ]?)(?![а-я])"
)


def same_amount(text: str, amount: Decimal | None) -> tuple[str, str] | None:
    """«ту же сумму», «столько же» → сумма цифрами. Возвращает (новая реплика, слова-ссылка)."""
    if amount is None:
        return None
    low = spoken(text)
    m = SAME_AMOUNT_RE.search(low)
    if m is None:
        return None
    phrase = text[m.start() : m.end()]
    return f"{text[: m.start()]}{format_amount(amount)} BYN{text[m.end() :]}", phrase


# --- относительная поправка: «на 20 больше», «добавь ещё 50», «вдвое меньше» ------------------------------------------
PLUS_RE = re.compile(
    r"(?<![а-я])(?:добавь|накинь|прибавь|увеличь\s+на|плюс|еще\s+плюс|докинь|на\s+(?P<a>[\d\s.,]+)\s*(?:byn)?\s*больше)"
)
MINUS_RE = re.compile(
    r"(?<![а-я])(?:убавь|отними|вычти|уменьши\s+на|минус|сними|скинь\s+с\s+суммы|на\s+(?P<a>[\d\s.,]+)\s*(?:byn)?\s*меньше)"
)
DOUBLE_RE = re.compile(r"(?<![а-я])(?:вдвое|в\s+два\s+раза|в\s+2\s+раза)\s+(?P<d>больше|меньше)(?![а-я])")


_MORE = r"(?:добав\w*|добвь|дабав\w*|накин\w*|прибав\w*|докин\w*|увелич\w*|плюс|больше|дадай\w*)"
_LESS = r"(?:убав\w*|отним\w*|вычт\w*|уменьш\w*|минус|сним\w*|убер\w*|меньше|менш|адымі\w*|адыми\w*)"
SHIFT_RE = re.compile(
    r"(?<![а-я])(?P<dir>" + _MORE + "|" + _LESS + r")\s+(?:(?:еще|ещё|к|сумме|этой|на|сверху|туда|с|от|суммы|нее|неё|рублей)\s+){0,4}(?P<n>\d[\d\s]*(?:[.,]\d{1,2})?)"
    r"|(?<![а-я])на\s+(?P<n2>\d[\d\s]*(?:[.,]\d{1,2})?)\s*(?:byn|руб\w*|рубд\w*|р\.?)?\s*(?P<dir2>больше|меньше|менш|дарож\w*|дешевл\w*)"
)


def _last_shift(low: str, amount: Decimal, said: list[Decimal]) -> Decimal | None:
    """«добавь ещё 20… ой нет, не 20, а 30… нет, всё-таки 20», «сумма меньше на 10», «не 470, а на 50 меньше»: разница —
    последняя названная; прежняя сумма среди чисел разницей не считается."""
    found = list(SHIFT_RE.finditer(low))
    if not found:
        return None
    m = found[-1]
    word = m.group("dir") or m.group("dir2") or ""
    less = bool(re.match(_LESS, word))
    raw = (m.group("n") or m.group("n2") or "").replace(" ", "").replace(",", ".").strip(".")
    try:
        step = Decimal(raw)
    except (ArithmeticError, ValueError):
        return None
    after = [a for a in said if a != amount]
    if not after or step not in said:
        return None
    if re.search(r"(?:ой|нет|точнее|вернее|все-таки)", low[m.end() :]) and after[-1] != step:
        step = after[-1]  # поправился после: верно последнее число
    total = amount - step if less else amount + step
    others = {a for a in after if a != step}
    if others and others != {total} and not re.search(r"(?:ой|нет|точнее|вернее|все-таки|передумал)", low):
        return None  # чисел больше, чем нужно, — не угадываем
    return total if total > 0 else None


def relative_amount(text: str, amount: Decimal | None, said: list[Decimal]) -> Decimal | None:
    """Новая сумма из поправки относительно прежней: «добавь ещё 50», «на 20 меньше», «вдвое больше»."""
    if amount is None:
        return None
    low = spoken(text)
    m = DOUBLE_RE.search(low)
    if m:
        return amount * 2 if m.group("d") == "больше" else (amount / 2)
    if re.search(r"(?:добав|дабав|впиш|допиш)\w*\s+(?:\S+\s+){0,2}?(?:назначени|получател|комментари|номер)", low):
        return None  # «добавь в назначение номер счёта 418» — не сумма
    said = [a for a in said if a > 0]
    shift = _last_shift(low, amount, said)
    if shift is not None:
        return shift
    if len(said) == 1:
        if PLUS_RE.search(low):
            return amount + said[0]
        if MINUS_RE.search(low):
            return amount - said[0]
    # «надо добавить ещё 15, так что выходит 345», «не 440, а на 10 больше»: сдвиг и (если назван) итог
    plus, minus = SHIFT_PLUS_RE.search(low), SHIFT_MINUS_RE.search(low)
    if not (plus or minus) or not said:
        return None
    for m, sign in ((plus, 1), (minus, -1)):
        if m is None:
            continue
        raw = re.sub(r"[\s ]", "", m.group("a") or m.group("b") or "").replace(",", ".")
        try:
            delta = Decimal(raw)
        except ArithmeticError:
            continue
        if delta <= 0 or delta not in said:
            continue
        new = amount + sign * delta
        rest = [a for a in said if a not in (delta, amount, new)]
        if new in said or not rest:
            return new if new > 0 else None
    return None


_NUM = r"\d{1,3}(?:[  ]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?"
SHIFT_PLUS_RE = re.compile(
    r"(?<![а-я])(?:добав\w*|дабав\w*|дада\w*|накин\w*|прибав\w*|увелич\w*|докин\w*|плюс)\s+(?:\S+\s+){0,3}?(?:на\s+)?(?P<a>" + _NUM + r")"
    r"|(?<![а-я])на\s+(?P<b>" + _NUM + r")\s*(?:byn|руб\w*|р\.?)?\s*(?:больше|больш|побольше|павялич\w*)"
)
SHIFT_MINUS_RE = re.compile(
    r"(?<![а-я])(?:убав\w*|отним\w*|вычт\w*|вычест\w*|уменьш\w*|зменш\w*|сним\w*|минус|скинь\s+с\s+суммы)\s+(?:\S+\s+){0,3}?(?:на\s+)?(?P<a>"
    + _NUM + r")|(?<![а-я])на\s+(?P<b>" + _NUM + r")\s*(?:byn|руб\w*|р\.?)?\s*(?:меньше|менш|поменьше)"
)
