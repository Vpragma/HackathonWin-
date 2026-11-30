"""Кнопки под ошибкой: «что можно сделать» (docs/04, строка 8) исполняет код, а не модель.

Кнопка под ошибкой — не ответ на вопрос помощника: вопроса нет. «Повторить» отправляет прошлую просьбу ещё раз, «Позвать
оператора» зовёт сотрудника, «Заплатить 4 870,40 BYN» — та же просьба с этой суммой, «Выбрать другой счёт» — остатки на
счетах, «Отменить» — ничего не делаем. Сумму код берёт из своего же варианта, а не из слов, пришедших с экрана.
Подписывает всё равно человек.
"""

# ruff: noqa: E501  — длинные строки: пояснения к коду

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from apps.agent import texts
from apps.agent.core import intent
from apps.agent.core.sessions import TurnRecord
from apps.agent.llm.base import ToolCall
from apps.common.agent_response import ErrorInfo, Option

UNSIGNED = ("get_document_status", {"only_unsigned": True})
# что не нашлось → чтение, которое показывает всё такое; получателей целиком показывает раздел банка, а не чат
LISTS: dict[str, tuple[str, dict[str, Any]]] = {
    "document": UNSIGNED, "invoice": ("list_incoming_invoices", {}), "account": ("get_balances", {}),
    "transaction": ("search_transactions", {"period": "месяц"}), "obligation": ("list_obligations", {}),
}  # fmt: skip
NUMBER_RE = re.compile(r"№\s*(\d+)")


def error_button(run: Any) -> bool:
    """Разобрать нажатие. True — ответ уже готов. Свой вопрос помощника с таким же вариантом важнее."""
    chosen, pending = run.request.option_id, run.session.pending
    if not chosen or (pending is not None and any(o.id == chosen for o in pending.options)):
        return False
    turns, said = run.session.turns, run.raw_message or run.message
    if chosen == "retry":
        last = next((t for t in reversed(turns) if t.user_message and t.option_id != "retry"), None)
        chosen, said = (last.option_id or "", last.user_message) if last is not None else ("", said)
        if _offered(turns, chosen, said) is None:
            _say(run, said)
            return False
    if chosen == "operator":
        _say(run, said or texts.t("handoff.call_words"))
        return False
    found = _offered(turns, chosen, said)
    if found is None:
        return False
    at, option = found
    error: ErrorInfo = turns[at].response.error  # type: ignore[union-attr, assignment]
    number = NUMBER_RE.search(" ".join([error.what, *error.done]))
    run.session.pending = None
    if chosen == "reduce_amount" and (again := _with_amount(_asked(turns, at), option)):
        _say(run, again)
    elif chosen == "cancel_draft" and number:
        _say(run, texts.t("error_buttons.cancel_draft", number=number.group(1)))
    elif (read := _read(chosen, error, number)) is not None:
        run.request = run.request.model_copy(update={"option_id": None})
        run.resume_call, run.code_only = ToolCall(id=f"code_{run.turn}", name=read[0], arguments=dict(read[1])), True
    else:
        run.request = run.request.model_copy(update={"option_id": None})
        run.session.unfulfilled = set()
        key = "clarify.stopped" if chosen in ("cancel", "cancel_draft") else f"error_buttons.{chosen}"
        run.summary_lines = [texts.t(key, label=option.label)]
        run.summary_key, run.keep_template = "answer", True
        run.log.emit("verification", "system", result_brief="кнопка под ошибкой: ответ из текстов, без модели")
        return True
    return False


def _say(run: Any, said: str) -> None:
    """Нажатие — то же, что реплика этими словами: дальше её разбирают ядро и модель, как любую другую."""
    run.request = run.request.model_copy(update={"option_id": None})
    run.raw_message = said
    run.message, run.money_words = intent.normalize_money(said)
    run.masked_message = run.view.message = run.message
    run.view.human_messages[-1:] = [run.message]


def _offered(turns: list[TurnRecord], chosen: str, said: str) -> tuple[int, Option] | None:
    """Под какой ошибкой была эта кнопка: с той же подписью, а если такой нет — под последней с этим вариантом."""
    found = [(i, o) for i, t in enumerate(turns) if t.response is not None and t.response.error is not None
             for o in t.response.error.next if o.id == chosen]  # fmt: skip
    return next((x for x in reversed(found) if x[1].label == said), found[-1] if found else None)


def _asked(turns: list[TurnRecord], at: int) -> list[str]:
    """Просьба, которая кончилась этим ходом: первая реплика и ответы на вопросы помощника по порядку."""
    turn = turns[at]
    if turn.option_id == "retry":
        before = next((i for i in range(at - 1, -1, -1) if turns[i].user_message and turns[i].option_id != "retry"), None)
        return _asked(turns, before) if before is not None else []
    if turn.option_id == "reduce_amount" and (found := _offered(turns[:at], "reduce_amount", turn.user_message)):
        again = _with_amount(_asked(turns, found[0]), found[1])
        return [again] if again else []
    said = [turn.user_message]
    while at and (asked := turns[at - 1].response) is not None and asked.kind == "clarification":
        at -= 1
        said.insert(0, turns[at].user_message)
    return said


def _with_amount(said: list[str], option: Option) -> str:
    """Та же просьба с другой суммой. Сумм в ней несколько или ни одной — пусто: какую менять, код не угадывает."""
    parts = [intent.normalize_money(x)[0] for x in said]
    found = [(i, m) for i, part in enumerate(parts) for m in intent.USER_AMOUNT_RE.finditer(part)
             if Decimal(f"{re.sub('[ \xa0]', '', m.group(2))}.{m.group(3) or 0}") in intent.user_amounts(part)]  # fmt: skip
    offered = intent.user_amounts(option.label)
    if len(found) != 1 or len(offered) != 1:
        return ""
    i, m = found[0]
    parts[i] = parts[i][: m.start(2)] + f"{offered[0]:.2f}".replace(".", ",") + parts[i][m.end() :]
    return ", ".join(parts)


def _read(chosen: str, error: ErrorInfo, number: re.Match[str] | None) -> tuple[str, dict[str, Any]] | None:
    """Чтение, которое исполняет кнопку."""
    if chosen == "other_account":
        return LISTS["account"]
    if chosen in ("check_status", "open_card"):
        return ("get_document_status", {"number": number.group(1)}) if number else UNSIGNED
    if chosen == "show_all":
        words = {k: v for k, v in texts.node("objects").items() if k in LISTS and f" {v} " in f" {error.what} "}
        return LISTS[max(words, key=lambda k: len(words[k]))] if words else None
    return None
