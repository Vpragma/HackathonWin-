"""«Зарплату ивану 800 и пете 900 за ноябрь», а в ведомости банка таких нет (круг проверяющих 4).

Раньше ответом было «Не понял, что сделать», а следующая реплика приклеивалась к этой просьбе. Отвечает код: кого в ведомости
нет и что можно вместо. Документа нет, вопрос не висит. Кто-то из названных в ведомости есть — решает сама операция выплаты.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from apps.agent import texts
from apps.agent.core import intent, payees
from apps.agent.tools.payee_match import normalize
from apps.common.bank import BankError

if TYPE_CHECKING:
    from apps.agent.core.orchestrator import Run

SALARY_RE = re.compile(r"(?<![а-я])(?:зарплат\w*|зароб(?:ак|ок)\w*|получк\w*|з/?п)(?![а-я])")
PAIR_RE = re.compile(r"(?<![а-яa-z])(?P<name>[а-я]{3,})\s+(?:не\s+)?(?P<sum>\d[\d ]*(?:[.,]\d{1,2})?)(?![\d№])")
# условия к прошлой ведомости («только Новику на 50 больше») разбирает сама операция выплаты
CONDITION_RE = re.compile(r"(?<![а-я])(?:как\s+(?:в\s+)?(?:прошл|обычно|раньше)|только|кроме|больше|меньше|плюс|минус|сверху|без)")
NOT_NAME_RE = re.compile(
    r"январ|феврал|март|апрел|ма[йя]$|июн|июл|август|сентябр|октябр|ноябр|декабр|зарплат|зароб|получк|аванс|сумм|рубл|"
    r"всем|каждо|сотрудник|работник|мастер|людям|обоим|каждой|около|примерно|ровно|по$|на$|за$|до$|итого|всего|номер|карт|счет|не$|это"
)
KEEP_TURNS = 2


def names(text: str) -> list[str]:
    """Имена, рядом с которыми человек назвал сумму: «ивану 800», «пете 900»."""
    low = (text or "").lower().replace("ё", "е")
    return list(dict.fromkeys(m.group("name") for m in PAIR_RE.finditer(low) if not NOT_NAME_RE.match(m.group("name"))))


def genitive(word: str) -> str:
    """«ивану» → «Ивана», «пете» → «Пети»: чтобы сказать, кого в ведомости нет."""
    for end, to in (("ому", "ого"), ("ему", "его"), ("у", "а"), ("ю", "я")):
        if word.endswith(end) and len(word) - len(end) >= 2:
            return (word[: -len(end)] + to).capitalize()
    if word.endswith("е"):
        stem = word[:-1]
        soft = stem[-1] in "гкхжшщчьй" or stem in ("пет", "ван", "кат", "тан", "ол", "юл", "кол", "ан", "сон", "вит", "кост", "мит", "тол", "над", "наст")
        return (stem + ("и" if soft else "ы")).capitalize()
    return word.capitalize()


def _maybe_same(word: str, staff: list[str]) -> bool:
    """Имя может быть из ведомости (хотя бы началом): тогда «нет в ведомости» не говорим — «Саше» бывает и Александром."""
    return any(part[:2] == word[:2] for name in staff for part in normalize(name).split()) or word[:3] in ("саш", "шур")


async def answer(run: Run) -> bool:
    """True — ответ готов: названных людей в ведомости нет. Модель и операции не нужны, вопроса не остаётся."""
    low = (run.message or "").lower().replace("ё", "е")
    said = names(run.message)
    before = run.session.payroll_unknown
    follows = before is not None and run.turn - before[0] <= KEEP_TURNS and bool(set(said) & set(before[1]))
    if not said or not (SALARY_RE.search(low) or follows) or CONDITION_RE.search(low) or run.view.attachment is not None:
        return False
    if "?" in run.message or intent.QUESTION_WORD_RE.search(low):
        return False  # «сколько зарплаты было ивану» — вопрос, а не выплата
    try:
        if payees.mentions(run.message, await payees.book(run)):
            return False  # «зарплату Ковалёву 800»: такой контрагент есть — обычный путь
        staff = [e.name for e in await run.gw.list_employees()]
    except (BankError, AttributeError):
        return False
    if not staff or any(_maybe_same(w, staff) for w in said):
        return False
    who = [genitive(w) for w in said]
    listed = who[0] if len(who) == 1 else f"{', '.join(who[:-1])} и {who[-1]}"
    run.session.payroll_unknown = (run.turn, tuple(said))
    run.session.pending = None
    run.allowed_drafts = set()
    run.summary_lines = [texts.t("payroll.nobody", who=listed), texts.t("payroll.can")]
    run.summary_key = "answer"
    run.keep_template = True
    run.log.emit("policy_check", "policy", tool="payroll", status="warning", result_brief="названных людей в ведомости нет: документа нет")
    return True
