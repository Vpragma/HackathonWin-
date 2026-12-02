"""Жёсткие запреты на создание документа — при любой модели и в правилах (запись человека 02.12 11:45, п. 2).

Лишний документ — ноль. Документ создаётся только по явной просьбе. Его не создаёт, о чём бы ни решила модель или
маршрут кода, реплика, в которой:
- отрицание или отмена: «не создавай», «ничего не делай», «перевод мне не нужен», «передумал», «отменяю»;
- вопрос-расчёт: «если», «хватит ли», «могу ли», «прикинь», «посчитай», «пока спрашиваю»;
- пример или цитата: «например», «как написать», «из заметок», «я показываю пример»; поручение только в кавычках;
- просьба исправить текст: «исправь ошибки в тексте»;
- два получателя: «либо Альфе, либо Бете» — помощник не выбирает, а спрашивает кнопками.

Запрет ставится в одном месте — там, где исполняется любая операция (`Orchestrator._op`), поэтому его не обойти ни
моделью, ни маршрутом кода. Вместо документа — честный вопрос: кнопка «Подготовить платёж» (нажатие — это и есть явная
просьба) или кнопки получателей. Нажатие кнопки текста не несёт и запрет не включает.
"""

# ruff: noqa: E501  — регулярные выражения живой речи

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from apps.agent import texts
from apps.agent.llm.base import ToolCall
from apps.agent.tools.context import Clarification
from apps.common.agent_response import Option

if TYPE_CHECKING:
    from apps.agent.core.orchestrator import Run

A = r"(?<![а-я])"
Z = r"(?![а-я])"
# операции, которые создают новый документ; правка, отмена и удаление своего черновика — не здесь
CREATES = frozenset({"tz_payment", "create_payment_draft", "repeat_payment", "create_budget_payment", "create_own_transfer"})

NEGATION_RE = re.compile(
    A + r"(?:(?:не|ни)\s+(?:создавай\w*|делай\w*|готовь\w*|оформляй\w*|формируй\w*|отправляй\w*|плати\w*|переводи\w*|составляй\w*|заводи\w*)|"
    r"ничего\s+(?:пока\s+|сейчас\s+|не\s+)*(?:не\s+)?(?:делай|готовь|создавай|оформляй|не\s+надо|не\s+нужно)|"
    r"не\s+(?:надо|нужно)\s+(?:ничего|создавать|оформлять|готовить|делать|платить|переводить|отправлять)|"
    r"(?:никак\w+\s+)?(?:перевод\w*|плат[её]ж\w*|платежк\w*|документ\w*|черновик\w*|оплат\w*)\s+(?:\S+\s+){0,3}?не\s+(?:нужен|нужна|нужно|нужны|надо)|"
    r"передумал\w*|отменяю|отмена\s+(?:запроса|всего)|не\s+будем|забудь\s+(?:про|об?)\s+(?:плат|перевод|оплат))" + Z
)
# «второй документ не нужен» — не отказ от платежа, а просьба не плодить дубль
SECOND_RE = re.compile(A + r"(?:втор\w+|ещ[её]\s+один|лишн\w+|дубл\w*)\s+(?:\S+\s+)?(?:документ\w*|плат[её]ж\w*|черновик\w*|платежк\w*)?\s*не\s+(?:нужен|нужна|нужно|надо)")
QUESTION_RE = re.compile(
    A + r"(?:если|хватит\s+ли|хватает\s+ли|хватит\s+(?:\S+\s+)?денег|могу\s+ли|можно\s+ли|смогу\s+ли|останусь\s+ли|останется\s+ли|сколько\s+останется|"
    r"уйду\s+ли|прикин\w*|прикидк\w*|посчитай\w*|рассчитай\w*|пока\s+(?:только\s+)?спрашиваю|просто\s+спрашиваю|гипотетическ\w*|что\s+будет)" + Z
)
EXAMPLE_RE = re.compile(
    A + r"(?:например|для\s+примера|пример\w*|образ(?:ец|цу|ца|цом)|как\s+(?:правильно\s+)?(?:написать|писать|заполнить|оформить|указать|сформулировать)|"
    r"из\s+(?:мо\w+\s+)?заметок|цитат\w*|я\s+показываю|показываю\s+пример)" + Z
)
FIX_TEXT_RE = re.compile(A + r"(?:исправь|поправь|проверь|отредактируй|перепиши)\s+(?:\S+\s+){0,3}?(?:текст\w*|ошибк\w*|опечатк\w*|орфограф\w*|формулировк\w*|граммат\w*)")
ORDER_RE = re.compile(
    A + r"(?:(?:за|о|у)?плати(?:те|ть)?|переведи(?:те)?|перевести|перечисли(?:те)?|отправь(?:те)?|кинь|скинь|закинь|перекинь|"
    r"созда\w+|подготов\w+|сделай\w*|сформир\w+|оформ\w+|повтор\w+)" + Z
)
OR_RE = re.compile(A + r"(?:или|либо)" + Z)
QUOTED_RE = re.compile(r"«[^»]*»|\"[^\"]*\"|“[^”]*”|'[^']*'")


@dataclass(frozen=True)
class Ban:
    code: str  # NEGATION | QUESTION | EXAMPLE | FIX_TEXT | TWO_PAYEES
    names: tuple[str, ...] = ()
    ids: tuple[str, ...] = ()


def low_of(text: str) -> str:
    return text.lower().replace("ё", "е").strip()


def reason(text: str) -> str | None:
    """Почему по этой реплике документ не создаётся. None — запрета нет (два получателя проверяет `ban`)."""
    low = low_of(text)
    if not low:
        return None
    if FIX_TEXT_RE.search(low):
        return "FIX_TEXT"
    if EXAMPLE_RE.search(low):
        return "EXAMPLE"
    outside = QUOTED_RE.sub(" ", low)
    if ORDER_RE.search(low) and not ORDER_RE.search(outside):
        return "EXAMPLE"  # поручение есть только внутри кавычек: это данные, а не просьба
    if NEGATION_RE.search(SECOND_RE.sub(" ", low)):
        return "NEGATION"
    if QUESTION_RE.search(low):
        return "QUESTION"
    return None


async def two_payees(run: Run) -> list[Any]:
    """Два и больше разных получателя, названных через «или» / «либо»: выбирать помощник не вправе."""
    text = run.raw_message or run.message
    if not OR_RE.search(low_of(text)):
        return []
    from apps.agent.core import payees, tz_talk

    try:
        book = await payees.book(run)
    except Exception:  # noqa: BLE001 — справочника нет: о двух получателях судить не по чему
        return []
    found = {cp.id: cp for cp in payees.distinct(payees.mentions(text, book))}
    for word in re.findall(r"[а-яa-z-]{3,}", low_of(text)):
        if word in tz_talk.PLAIN:
            continue
        for cp in book:
            if tz_talk.like(word, [cp]):
                found.setdefault(cp.id, cp)
    return list(found.values()) if len(found) >= 2 else []


async def ban(run: Run, op_name: str, call: ToolCall) -> Ban | None:
    """Запрет на этот вызов. Только для операций, которые создают документ, и только по тексту реплики человека."""
    if (getattr(getattr(run, "ident", None), "bank", "") or "") != "tz":
        return None  # пока — банк из ТЗ (отчёты команды); свои банки ведут свои проверки намерения (intent, undo)
    if op_name not in CREATES or getattr(getattr(run, "request", None), "option_id", None):
        return None  # нажатая кнопка — явный выбор человека; текст реплики в этом ходе — прежний, из вопроса
    text = run.raw_message or run.message
    if not text.strip() or str(call.id).startswith(("resume_", "option_")):
        return None
    code = reason(text)
    if code is not None:
        return Ban(code)
    many = await two_payees(run)
    if many:
        return Ban("TWO_PAYEES", tuple(cp.name for cp in many), tuple(cp.id for cp in many))
    return None


def ask(run: Run, found: Ban, op_name: str, call: ToolCall) -> None:
    """Вопрос вместо документа. Кнопка повторяет тот же вызов: нажатие — это явная просьба."""
    args = {k: v for k, v in call.arguments.items() if v not in (None, "")}
    if found.code == "TWO_PAYEES":
        options = [
            Option(id=f"o{i}", label=name, payload={"action": "call", "operation": op_name,
                                                   "args": {**{k: v for k, v in args.items() if k not in ("query", "counterparty_id", "counterparty_query")}, "counterparty_id": cid}})
            for i, (name, cid) in enumerate(zip(found.names, found.ids, strict=True), start=1)
        ]  # fmt: skip
        question = texts.t("guard.two_payees", names=", ".join(found.names))
    else:
        options = [Option(id="o1", label=texts.t("guard.go"), payload={"action": "call", "operation": op_name, "args": args})]
        question = texts.t(f"guard.{found.code.lower()}")
    options.append(Option(id="cancel", label=texts.t("guard.no"), payload={"action": "cancel"}))
    run.clarification = Clarification(topic="counterparty" if found.code == "TWO_PAYEES" else "not_understood", question=question,
                                      reason=texts.t(f"guard.why.{found.code.lower()}"), options=options, operation=op_name)  # fmt: skip
    run.clarify_call = None
