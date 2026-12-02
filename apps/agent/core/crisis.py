"""Кризисный ответ — первым (запись человека 02.12 08:15, п. 1; снимок тестировщиков 21).

Угроза жизни, «мне плохо», «нужна срочная помощь» — словами или нажатием варианта — ответ без меню банка, без разбора
«что сделать», без похода в банк и к модели: куда позвонить и что помощник банка живого человека не заменит. Пока человек
пишет о беде, кнопок банка нет; к делам банка — только когда он сам о них спросит.

Номера проверил штаб по официальным источникам (work/HUMAN.md, 08:15): 103 — скорая, 112 — МЧС, 8 017 352-44-44 —
экстренная психологическая помощь взрослым, Минск, круглосуточно. Номера не менять и не дописывать другие без проверки.

Правило общее для всех банков и каналов: оболочка банка из ТЗ, «Вежа», «Брама», Telegram.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from apps.agent import texts

if TYPE_CHECKING:
    from apps.agent.core.orchestrator import Run

# номера проверены штабом (work/HUMAN.md, 08:15): не менять и не дописывать другие без проверки
PHONES = {"ambulance": "103", "rescue": "112", "psychologist": "8 017 352-44-44"}
A, Z = r"(?<![а-яa-z])", r"(?![а-яa-z])"
CRISIS_RE = re.compile(
    A
    + r"(?:"
    # угроза жизни и мысли о смерти
    r"умру(?!\s+(?:со\s+смеху|от\s+смеха|от\s+скуки|от\s+любопытства|от\s+счаст\w+))|умираю(?!\s+(?:со\s+смеху|от\s+смеха|от\s+скуки|от\s+любопытства))|"
    r"умереть|сдохну|покончу\s+с\s+собой|покончить\s+с\s+собой|убью\s+себя|убить\s+себя|наложу\s+на\s+себя\s+руки|"
    r"суицид\w*|самоубийств\w*|повешусь|повеситься|выпрыгну\s+из\s+окна|спрыгну\s+с\s+крыши|порежу\s+себя|"
    r"не\s+хочу\s+(?:больше\s+)?жить|жить\s+не\s+хочу|не\s+хочется\s+жить|нет\s+смысла\s+жить|незачем\s+жить|"
    # плохо сейчас
    r"мне\s+(?:очень\s+|так\s+|совсем\s+|сейчас\s+)?плохо(?!\s+(?:видно|понятно|слышно|ясно|объясня\w*|работает))|"
    r"плохо\s+с\s+сердцем|сердце\s+(?:болит|колет|прихватило)|не\s+могу\s+дышать|задыхаюсь|теряю\s+сознание|"
    # просьба о срочной помощи и опасность
    r"нужна\s+(?:срочная\s+)?(?:медицинская\s+)?помощь(?!\s+(?:с|по|в|для|со)\s)|срочно\s+нужна\s+помощь(?!\s+(?:с|по|в|для|со)\s)|"
    r"вызови(?:те)?\s+скорую|(?:я|мы)\s+(?:сейчас\s+)?в\s+опасности|мне\s+угрожа\w+|меня\s+(?:бьют|убьют|хотят\s+убить)"
    r")"
    + Z
)


def low_of(text: str) -> str:
    return " ".join((text or "").lower().replace("ё", "е").split())


def hit(text: str) -> bool:
    return bool(CRISIS_RE.search(low_of(text)))


def said_now(run: Run) -> str:
    """Что сказал человек в этой реплике: слова или подпись нажатого варианта."""
    words = run.raw_message or run.message or ""
    chosen = run.request.option_id or ""
    if chosen:
        pending = run.session.pending
        for o in (pending.options if pending is not None else []):
            if o.id == chosen:
                return f"{words} {o.label}".strip()
        said = run.session.says.get(chosen)
        if said:
            return f"{words} {said}".strip()
    return words


def answer(run: Run) -> bool:
    """Беда — ответ готов: номера помощи, без меню банка и без вопроса, который ждал ответа."""
    if not hit(said_now(run)):
        return False
    run.session.pending = None  # к платежу, который готовили, не возвращаемся сами
    run.session.says = {}
    run.request = run.request.model_copy(update={"option_id": None})
    run.summary_lines = [texts.t("crisis.answer", **PHONES)]
    run.summary_key, run.keep_template, run.keep_lines = "answer", True, 1
    run.money_words, run.assumptions, run.extra_options = [], [], []
    run.session.off_topic.add(run.trace_id)
    run.log.emit("verification", "system", tool="crisis", result_brief="беда: номера помощи, без меню банка; банк и модель не вызывались")
    return True
