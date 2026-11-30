"""Кнопки под ошибкой работают все: «что можно сделать» — не украшение (docs/04, строка 8).

До этого любая кнопка под ошибкой отвечала «Сообщение пустое или слишком длинное»: код искал вопрос, которого не задавал.
"""

# ruff: noqa: E501  — длинные строки: живая речь и тексты

from __future__ import annotations

import asyncio
from decimal import Decimal
from types import SimpleNamespace

import pytest

from apps.agent import texts
from apps.agent.admin.error_buttons import _asked, _with_amount, error_button
from apps.agent.admin.tests.test_admin import Desk
from apps.common.agent_response import ChatRequest, ErrorInfo, Option
from apps.common.money import format_money

TOO_MUCH = "Заплати Ковалёву 100000 за аренду"


def press(svc, first: dict, option_id: str, label: str | None = None) -> dict:
    option = next(o for o in first["error"]["next"] if o["id"] == option_id)
    return svc.chat(label or option["label"], session_id=first["session_id"], option_id=option_id)


def document(svc, done: dict):
    """Черновик, который подготовил помощник, — таким, каким его видит банк."""
    (card,) = done["pending_actions"]
    return next(d for d in svc.documents().values() if d.id == card["document_id"])


def offered(first: dict) -> str:
    return next(o["label"] for o in first["error"]["next"] if o["id"] == "reduce_amount")


def every_button() -> set[str]:
    found: set[str] = set()

    def walk(node):
        if isinstance(node, dict):
            found.update(o["id"] for o in node.get("options") or [])
            for value in node.values():
                walk(value)

    walk(texts.node("errors"))
    return found


def fake_turn(said: str, option_id: str | None = None, *buttons: Option) -> SimpleNamespace:
    error = ErrorInfo(code="X", what="Не нашёл документ № 12.", why="", next=list(buttons))
    response = SimpleNamespace(error=error, kind="error", steps=[], facts=[], options=[], pending_actions=[])
    return SimpleNamespace(user_message=said, option_id=option_id, response=response)


async def nothing() -> list:
    return []


def pressed(run: SimpleNamespace) -> bool:
    return asyncio.run(error_button(run))


def button(option_id: str, label: str = "Кнопка") -> Option:
    return Option(id=option_id, label=label, payload={"action": option_id})


def fake_run(option_id: str, *turns: SimpleNamespace) -> SimpleNamespace:
    return SimpleNamespace(
        request=ChatRequest(message="Кнопка", option_id=option_id), session=SimpleNamespace(pending=None, turns=list(turns), unfulfilled={"create_payment_draft"}),
        raw_message="Кнопка", message="Кнопка", money_words=[], masked_message="", view=SimpleNamespace(message="", human_messages=["Кнопка"]),
        log=SimpleNamespace(emit=lambda *a, **k: None), turn=2, resume_call=None, code_only=False, direct=None, clarification=None,
        gw=SimpleNamespace(directory=nothing, list_documents=nothing, list_accounts=nothing), facts=None,
    )  # fmt: skip


@pytest.mark.parametrize("option_id", sorted(every_button()))
def test_every_button_of_every_error_is_understood(option_id):
    """Редактор добавил кнопку в тексты ошибок — у неё обязан быть исполнитель."""
    run = fake_run(option_id, fake_turn("Заплати Ковалёву 100 за аренду", None, button(option_id, "Заплатить 50,00 BYN")))
    ready = pressed(run)
    assert run.request.option_id is None, f"кнопка «{option_id}» осталась без исполнителя"
    assert (ready and run.summary_lines[0]) or run.resume_call is not None or run.message


def test_smaller_sum_keeps_everything_else(svc):
    first = svc.chat(TOO_MUCH)
    assert first["error"]["code"] == "INSUFFICIENT_FUNDS"
    done = press(svc, first, "reduce_amount")
    assert done["kind"] == "confirmation_required"
    doc = document(svc, done)
    assert format_money(doc.amount) in offered(first)
    assert "Ковалёв" in doc.payee.name and "ренд" in str(doc.fields)  # получатель и назначение — из той же просьбы


def test_sum_is_taken_from_the_button_and_not_from_the_screen(svc):
    """Экран может прислать любые слова: сумму код берёт из своего же варианта."""
    first = svc.chat(TOO_MUCH)
    doc = document(svc, press(svc, first, "reduce_amount", "Заплатить 9,00 BYN"))
    assert format_money(doc.amount) in offered(first) and doc.amount != Decimal("9.00")


def test_smaller_sum_after_a_question(svc):
    """Сумму человек назвал ответом на вопрос помощника — просьба всё равно та же."""
    asked = svc.chat("Заплати Ковалёву за аренду")
    first = svc.chat("99999", session_id=asked["session_id"])  # шесть цифр подряд — код из SMS, а не сумма
    assert first["error"]["code"] == "INSUFFICIENT_FUNDS"
    doc = document(svc, press(svc, first, "reduce_amount"))
    assert "Ковалёв" in doc.payee.name and format_money(doc.amount) in offered(first)


def test_which_of_two_sums_is_not_guessed():
    said = ["Заплати Ковалёву 100000 за аренду и 200000 за воду"]
    assert _with_amount(said, button("reduce_amount", "Заплатить 50,00 BYN")) == ""
    run = fake_run("reduce_amount", fake_turn(said[0], None, button("reduce_amount", "Заплатить 50,00 BYN")))
    assert pressed(run) and run.summary_lines == ["Заплатить 50,00 BYN: напишите, кому и за что, — подготовлю."]
    # суммы в просьбе не было («оплати счёт») — с этой суммой
    assert _with_amount(["Оплати счёт Белмебельторга"], button("reduce_amount", "Заплатить 50,00 BYN")) == "Оплати счёт Белмебельторга, 50,00 BYN"
    assert _with_amount(["Заплати Ковалёву сто тысяч за аренду"], button("reduce_amount", "Заплатить 50,00 BYN")) == "Заплати Ковалёву 50,00 за аренду"
    # номер счёта и дата — не сумма
    again = _with_amount(["Оплати счёт № 418 от 17.11.2026 Белмебельторгу на 90000"], button("reduce_amount", "Заплатить 50,00 BYN"))
    assert "№ 418 от 17.11.2026" in again and again.endswith("50,00")


def test_button_under_a_button():
    """Уменьшил сумму, а банк остановил на лимите: следующая кнопка меняет ту же исходную просьбу, а не слова кнопки."""
    first, second = button("reduce_amount", "Заплатить 4 870,40 BYN"), button("reduce_amount", "Заплатить 1 000,00 BYN")
    turns = [fake_turn(TOO_MUCH, None, first), fake_turn(first.label, "reduce_amount", second), fake_turn("Повторить", "retry", second)]
    assert _with_amount(_asked(turns, 0), first) == "Заплати Ковалёву 4870,40 за аренду"
    assert _with_amount(_asked(turns, 1), second) == "Заплати Ковалёву 1000,00 за аренду"
    assert _with_amount(_asked(turns, 2), second) == "Заплати Ковалёву 1000,00 за аренду"


def test_other_account_says_there_is_none(svc):
    """Платить больше не с чего — так и сказано, с остатками; платёж сам не создаётся."""
    done = press(svc, svc.chat(TOO_MUCH), "other_account")
    assert done["kind"] == "answer" and done["pending_actions"] == []
    assert "Другого счёта" in done["summary"] and "Расчётный счёт BYN" in done["summary"] and "4 870,40" in done["summary"].replace(" ", " ")


def test_other_account_offers_the_ones_that_fit(svc):
    """Есть второй расчётный счёт с деньгами — он в вариантах, выбор продолжает тот же платёж с него."""
    data = svc.bank.clients["cl_main"]
    first = svc.chat("Заплати Ковалёву 5000 за аренду")
    source = next(a for a in data.accounts.values() if a.kind == "current")
    balance = source.balance.model_copy(update={"available": Decimal("9000.00"), "booked": Decimal("9000.00")}) if source.balance else None
    second = source.model_copy(update={"id": "acc_byn2", "title": "Второй счёт BYN", "is_default": False, "balance": balance})
    data.accounts["acc_byn2"] = second
    if "acc_byn" in getattr(data, "balances", {}):
        data.balances["acc_byn2"] = data.balances["acc_byn"].model_copy(update={"available": Decimal("9000.00")})
    asked = press(svc, first, "other_account")
    assert asked["kind"] == "clarification" and [o["payload"].get("from_account_id") for o in asked["options"]] == ["acc_byn2", None]
    done = svc.chat(asked["options"][0]["label"], session_id=first["session_id"], option_id="o1")
    assert document(svc, done).fields.from_account_id == "acc_byn2"


def test_cancel_does_nothing(svc):
    """«Отменить» под ошибкой — ничего не делать: чужой неподписанный черновик от этого не отменяется."""
    sid = svc.chat("Заплати Ковалёву 800 за аренду")["session_id"]
    first = svc.chat(TOO_MUCH, session_id=sid)
    done = press(svc, first, "cancel")
    assert done["kind"] == "answer" and done["steps"] == [] and "ничего не делаю" in done["summary"].lower()
    assert not [d for d in svc.documents().values() if d.status.value == "CANCELLED"]


def test_not_found_shows_the_list_or_says_where_it_is(svc):
    documents = press(svc, svc.chat("отмени документ № 999999"), "show_all")
    assert documents["kind"] == "clarification" and all("№" in o["label"] for o in documents["options"][:-1])
    payees = press(svc, svc.chat("найди контрагента Пупкинзон"), "show_all")  # банк в памяти справочник целиком не отдаёт
    assert payees["kind"] == "answer" and "«Контрагенты»" in payees["summary"]
    words = press(svc, svc.chat("найди контрагента Пупкинзон"), "rephrase")
    assert words["kind"] == "answer" and "Напишите" in words["summary"]


def test_button_of_an_older_error_still_works(svc):
    first = svc.chat(TOO_MUCH)
    svc.chat("найди контрагента Пупкинзон", session_id=first["session_id"])
    assert "Ковалёв" in document(svc, press(svc, first, "reduce_amount")).payee.name


def test_stop_tap_is_stronger_than_a_button(svc):
    """Подготовка документов остановлена: «Заплатить …» документа не даёт, чтение работает; выключен — не работает ничего."""
    first = svc.chat(TOO_MUCH)
    desk = Desk(svc, "st_security")
    desk.set("stop.level", 1)
    assert press(svc, first, "reduce_amount")["pending_actions"] == []
    assert press(svc, first, "other_account")["kind"] == "answer"
    desk.set("stop.level", 2)
    assert press(svc, first, "other_account")["refusal"]["code"] == "assistant_disabled"


def test_operator_leads_the_talk_and_gets_the_words(svc):
    first = svc.chat(TOO_MUCH)
    sid, desk = first["session_id"], Desk(svc, "st_operator")
    svc.chat("Позовите человека", session_id=sid)
    hid = desk.get("/handoffs")["items"][0]["id"]
    desk.post(f"/handoffs/{hid}/take")
    for option_id in ("reduce_amount", "other_account", "cancel"):
        done = press(svc, first, option_id)
        assert done["pending_actions"] == [] and done["steps"] == [] and "Передал сотруднику" in done["summary"]
    said = [m["text"] for m in desk.get(f"/handoffs/{hid}")["messages"] if m["author"] == "client"]
    assert said[-1] == "Отменить" and "Выбрать другой счёт" in said


def test_strange_button_is_still_refused(svc):
    """Кнопка, которой не было: ничего не делается, но и не «сообщение пустое» — разговор мог начаться заново."""
    sid = svc.chat("Сколько у меня денег?")["session_id"]
    for option_id in ("reduce_amount", "cancel", "o9"):
        done = svc.chat("Заплатить 100,00 BYN", session_id=sid, option_id=option_id)
        assert done["kind"] == "answer" and done["steps"] == [] and done["pending_actions"] == [] and "уже закрыт" in done["summary"]

