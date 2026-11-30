"""Какую карту или пакет из каталога выбрал человек — по его словам (docs/19, круги 6 и 7).

В одной реплике называют и то, что предложил помощник, и то, что хотят: «спасибо, про „Поездки“ понял, а мне нужен
„Обед“, оформите его». Поэтому имя не ищется во всей реплике сразу: каждое упоминание оценивается по словам рядом —
хотят его, отказались от него или просто упомянули. Названо двое и оба нужны — не угадываем: это вопрос.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи, тексты и таблицы

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from apps.agent.core import payees, references
from apps.agent.tools.payee_match import _distance_le1

WANT = re.compile(
    r"именно|лучше|все-?таки|хочу|хотел\w*|хотелось|нуж(?:ен|на|но|ны)|давай\w*|оформ\w*|аформ\w*|закаж\w*|заказ\w*|подключ\w*|падключ\w*|"
    r"возьму|беру|взять|вариант|подойд\w*|подход\w*|остановлюсь|выбираю|выбер\w*|пусть|сделай\w*|сделат\w*|зраби\w*|хачу|трэба|патрэб\w*|"
    r"перейти|перейд\w*|перевед\w*|смен\w*|поменя\w*|открой\w*|завед\w*|завести|нравит\w*|интересу\w*|возьмем|бери"
)
DENY_BEFORE = re.compile(r"(?<![а-я])(?:не(?:\s+(?:надо|нуж\w*|хочу|подход\w*|про|по|о|на|ту|эту|мне|вашу|ваши|ваш))*|вместо|заместо|замест|кроме|отказ\w*)$")
DENY_AFTER = re.compile(
    r"^(?:(?:мне|нам|это|я|пока|уже|все|совсем|точно)\s+)*(?:не\s+(?:надо|нуж\w*|хочу|подход\w*|падыход\w*|спрашивал\w*|интересу\w*|беру|трэба|"
    r"патрэб\w*|подойд\w*|нрав\w*|то)|отпада\w*|лишн\w*|ни\s+к\s+чему)"
)
# «про „поездки“ понял», «спасибо за „поездки“», «ага, „поездки“…» — услышал помощника, а не выбрал
HEARD_AFTER = re.compile(r"^(?:(?:я|это|уже|все|конечно)\s+)*(?:понял\w*|понятно|ясно|посмотрел\w*|видел\w*|хорош\w*|классно|интересно)")
HEARD_BEFORE = re.compile(r"(?:спасибо\s+(?:вам\s+)?за(?:\s+\S+)?|ага|понял\w*|понятно|слышал\w*\s+про|по\s+сравнению\s+с)$")
# вопрос-просьба: «а „Дорогу“ можете оформить?» — и вопрос о свойствах: «„Поездки“ это что вообще?»
POLITE = re.compile(
    r"(?<![а-я])(?:можно|можна|можешь|можете|можаце|сможешь|сможете|получится|давай\w*|оформ\w*|аформ\w*|закаж\w*|заказ\w*|подключ\w*|падключ\w*|"
    r"нельзя\s+ли|хочу|хачу|нужн\w*|возьму|беру)(?![а-я])"
)
ABOUT_AFTER = re.compile(r"(?:это\s+)?(?:что|шт[оа]|как|зачем|для\s+(?:чего|кого))(?![а-я])|это\s+(?:что|как|для)(?![а-я])|чем\s")
FIXED = re.compile(r"(?<![а-я])(?:ой|хотя|точнее|вернее|передумал\w*|нет,?\s+(?:лучше|давай|пусть))[\s,.…]+(?:нет[\s,]+)?")
COMMON = frozenset({"все", "бизнес", "карта", "банк"})


def _tokens(text: str) -> list[tuple[str, int, int]]:
    return [(t.text, t.start, t.end) for t in payees.tokens(text)]


def _word(said: str, name: str) -> bool:
    if references.same_word(said, name):
        return True
    # «уключана» — «включено», «абед» — «обед»: белорусское написание
    if len(name) >= 4 and payees.word_level(said, name) >= 2:
        return True
    return len(name) >= 7 and len(said) >= 7 and _distance_le1(payees.skeleton(said)[1:], payees.skeleton(name)[1:])


def mentions(text: str, items: Iterable[tuple[Any, str]]) -> list[tuple[Any, int, int]]:
    """Где в реплике названы продукты: (продукт, первое слово, последнее слово)."""
    toks = _tokens(text)
    out: list[tuple[Any, int, int]] = []
    for key, title in items:
        names = references.title_words(title)
        strong = [n for n in names if n not in COMMON]
        if not strong:
            continue
        for i, (word, _a, _b) in enumerate(toks):
            hit = next((n for n in strong if _word(word, n)), None)
            if hit is None:
                continue
            a = i - 1 if i and len(names) > 1 and any(_word(toks[i - 1][0], n) for n in names if n != hit) else i
            out.append((key, a, i))
    return out


def _want(text: str, toks: list[tuple[str, int, int]], a: int, b: int) -> int:
    """Что говорят слова рядом: 2 — хочет, 0 — просто упомянул, −1 — услышал, −2 — отказался."""
    low = references.spoken(text).replace("ё", "е")
    sentence_start = max((low.rfind(ch, 0, toks[a][1]) for ch in ".!?…\n"), default=-1) + 1
    ends = [i for i in (low.find(ch, toks[b][2]) for ch in ".!?…\n") if i >= 0]
    sentence_end = min(ends) if ends else len(low)
    asked = sentence_end < len(low) and low[sentence_end] == "?" and not POLITE.search(low[sentence_start:sentence_end])
    before = re.sub(r"[«»\"„“”,:;—–-]+", " ", low[sentence_start : toks[a][1]])
    after = re.sub(r"[«»\"„“”:;—–-]+", " ", low[toks[b][2] : sentence_end])
    before = re.sub(r"\s+", " ", before).strip()
    after = re.sub(r"\s+", " ", after).strip()
    before = re.sub(r"\s(?:карту|карта|карты|пакет|пакета|тариф|бизнес|вашу|ваши|ваш)$", "", before).strip()
    if DENY_BEFORE.search(before) or DENY_AFTER.match(after.lstrip(", ")):
        return -2
    if re.search(r"(?:^|\s)а\s+не$", before):
        return -2
    # «„Дорогу“ вы тоже можете оформить или только „Поездки“»: слова до «или» — о первой карте
    before = re.split(r"(?<![а-я])или(?![а-я])", before)[-1]
    after = re.split(r"(?<![а-я])или(?![а-я])", after)[0]
    near_before = " ".join(before.split()[-6:])
    near_after = " ".join(re.split(r",\s*(?:но|а)\s", after, maxsplit=1)[0].split()[:6])
    if asked or ABOUT_AFTER.match(after.lstrip(", ")):
        return 0  # «а „Поездки“ это что вообще, для бизнеса подходит?» — вопрос о карте, а не выбор
    if HEARD_AFTER.match(after.lstrip(", ")) or HEARD_BEFORE.search(before):
        return -1
    if re.search(r"(?:^|\s)(?:не)\s+\S+$", before) and not WANT.search(near_before):
        return -2
    if WANT.search(near_before) or WANT.search(near_after):
        return 2
    return 0


def chosen(text: str, items: Iterable[tuple[Any, str]]) -> Any | None:
    """Единственный продукт, который человек хочет. Никого или двое — None."""
    items = list(items)
    cut = FIXED.search(references.spoken(text))
    if cut is not None and mentions(text[cut.end() :], items):
        text = text[cut.end() :]  # «лучше по „поездкам“… ой, нет, „всё включено“»: верно последнее
    found = mentions(text, items)
    if not found:
        return None
    toks = _tokens(text)
    score: dict[Any, int] = {}
    for key, a, b in found:
        got = _want(text, toks, a, b)
        # отказ от продукта в одном месте не перебить нейтральным упоминанием в другом; «хочу» — перебивает, но только
        # сказанное позже: «нужна карта, а не про „Поездки“» после слов о «Поездках» — отказ
        if got == -2 and key in score:
            score[key] = -2
        else:
            score[key] = max(score[key], got) if key in score and (got > 0 or score[key] > 0) else min(score.get(key, got), got)
    wanted = [k for k, v in score.items() if v > 0]
    if len(wanted) == 1:
        return wanted[0]
    if wanted:
        return None
    neutral = [k for k, v in score.items() if v == 0]
    if len(neutral) == 1:
        return neutral[0]
    heard = [k for k, v in score.items() if v == -1]
    return heard[0] if not neutral and len(heard) == 1 and len(score) == 1 else None
