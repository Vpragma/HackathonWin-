"""Банк организаторов: номера любого вида, нет части точек, комиссию называет только документ (учения 30.11.2026)."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from apps.agent.llm.base import LLMRequest, LLMResponse, ToolCall
from apps.agent.llm.stub import StubProvider
from apps.agent.tests.conftest import Service, make_service
from apps.agent.tests.foreign_bank import STYLES, foreign
from apps.agent.tools.context import OpResult
from apps.agent.tools.doc_number import by_number
from apps.agent.tools.payee_ref import may_be_id
from apps.agent.tools.wave2 import common as wave2
from apps.common.money import normalize_spaces

PAY = "Заплати Ковалёву 800 за аренду"


def said(reply: dict[str, Any]) -> str:
    return normalize_spaces(str(reply.get("summary") or ""))


def facts(reply: dict[str, Any]) -> dict[str, str]:
    return {f["label"]: normalize_spaces(f["value"]) for f in reply["facts"]}


def newest(svc: Service) -> Any:
    return max(svc.documents().values(), key=lambda d: (d.created_at, int(d.number)))


# --- (6) номера любого вида -----------------------------------------------------------------------------------------
@pytest.mark.parametrize("style", sorted(STYLES))
def test_payment_by_name_in_a_bank_with_any_numbers(svc: Service, style: str) -> None:
    with foreign(svc, style=style):
        r = svc.chat(PAY)
        assert r["kind"] == "confirmation_required", (r["summary"], r["error"])
        doc = newest(svc)
        assert doc.fields.counterparty_id == "cp_kovalev" and doc.amount == Decimal("800.00")
        assert not r["pending_action"]["document_id"].startswith("doc_"), "номер документа — банка, а не наш"
        number = r["pending_action"]["document_number"]
        r = svc.chat(f"Отмени платёж № {number}", session_id=r["session_id"])
        assert newest(svc).status.value == "CANCELLED", (r["summary"], r["error"])


@pytest.mark.parametrize("style", sorted(STYLES))
def test_choice_between_twins_keeps_the_chosen_payee(svc: Service, style: str) -> None:
    with foreign(svc, style=style) as numbers:
        r = svc.chat("Заплати Белмебель 150 за фурнитуру")
        assert r["kind"] == "clarification", (r["kind"], r["summary"])
        chosen = next(o for o in r["options"] if "сервис" in o["label"].lower())
        assert numbers is not None and (chosen.get("payload") or {}).get("counterparty_id") in (
            None, numbers.out["cp_belmebelservis"]
        )  # fmt: skip
        r = svc.chat("", session_id=r["session_id"], option_id=chosen["id"])
        assert r["kind"] == "confirmation_required", (r["summary"], r["error"])
        assert newest(svc).fields.counterparty_id == "cp_belmebelservis"


class Scripted(StubProvider):
    """Модель, которая вызывает операцию с тем аргументом, который велит проверка."""

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[ToolCall] = []

    async def complete(self, req: LLMRequest) -> LLMResponse:
        if self.calls:
            return LLMResponse(text="", tool_calls=[self.calls.pop(0)], stop_reason="tool_use", model="scripted")
        return LLMResponse(text="Готово.", tool_calls=[], stop_reason="end", model="scripted")


@pytest.fixture
def scripted(tmp_path: Path) -> Any:
    model = Scripted()
    svc = make_service(tmp_path, provider=model)
    with svc.client:
        yield svc, model


def payment(party: str) -> ToolCall:
    return ToolCall(id="m1", name="create_payment_draft",
                    arguments={"counterparty_id": party, "amount": "800", "purpose": "аренда"})  # fmt: skip


@pytest.mark.parametrize("style", sorted(STYLES))
def test_model_may_pass_the_number_of_this_bank(scripted: Any, style: str) -> None:
    svc, model = scripted
    with foreign(svc, style=style) as numbers:
        model.calls = [payment(numbers.foreign("cp_kovalev"))]
        r = svc.chat("Заплати 800 за аренду Ковалёву Сергею")
        assert r["kind"] == "confirmation_required", (r["summary"], r["error"])
        assert newest(svc).fields.counterparty_id == "cp_kovalev"


@pytest.mark.security
@pytest.mark.parametrize("style", [None, *sorted(STYLES)])
def test_payee_the_human_did_not_name_is_asked_about_in_any_bank(scripted: Any, style: str | None) -> None:
    """Модель подставила получателя, которого человек не называл: защита не зависит от вида номера в банке."""
    svc, model = scripted
    with foreign(svc, style=style) as numbers:
        before = set(svc.documents())
        model.calls = [payment(numbers.foreign("cp_belmebel") if numbers else "cp_belmebel")]
        r = svc.chat("Переведи 800 за консультацию")
        assert r["kind"] == "clarification" and "не назвали" in said(r), (r["kind"], said(r))
        assert set(svc.documents()) == before, "документ получателю, которого человек не называл"


@pytest.mark.parametrize("style", ["letters", "nine_digits"])
def test_repeat_and_status_in_a_bank_with_any_numbers(svc: Service, style: str) -> None:
    with foreign(svc, style=style):
        r = svc.chat("Повтори последний платёж Ковалёву")
        assert r["kind"] in ("confirmation_required", "clarification"), (r["summary"], r["error"])
        if r["kind"] == "confirmation_required":
            assert newest(svc).fields.counterparty_id == "cp_kovalev"
        r = svc.chat("Что с платежом № 49?")
        assert r["kind"] == "answer" and "49" in said(r), (r["summary"], r["error"])


def test_what_may_be_a_number() -> None:
    for value in ("cp_kovalev", "P-303", "17", "3f1c2f0e-8f5a-4c55-9d0e-2f8a6d1c0b11", "a:1/7"):
        assert may_be_id(value), value
    for value in ("", "Ковалёв", "ООО «Ясень»", "Pastry Export Ltd", "x" * 81):
        assert not may_be_id(value), value


def test_document_number_with_letters(svc: Service) -> None:
    docs = sorted(svc.documents().values(), key=lambda d: int(d.number))[:3]
    named = [d.model_copy(update={"number": f"ПП-{d.number}/26"}) for d in docs]
    assert by_number(named, docs[0].number) is named[0]
    assert by_number(named, f"№ пп-{docs[1].number}/26") is named[1]
    assert by_number(named, "26") is None, "подходит всем — не угадываем"
    assert by_number(named, "Ковалёв") is None
    assert by_number(docs, docs[2].number) is docs[2]


# --- (5) необязательного у банка нет --------------------------------------------------------------------------------
@pytest.mark.parametrize("how", ["absent", "down"])
def test_payment_without_invoices_is_prepared_and_says_not_checked(svc: Service, how: str) -> None:
    with foreign(svc, **{how: {"list_invoices"}}):
        r = svc.chat(PAY)
    assert r["kind"] == "confirmation_required", (r["summary"], r["error"])
    check = next(c for c in r["checks"] if c["code"] == "invoice_amount_mismatch")
    assert check["result"] == "not_checked" and "банк не дал" in check["text"]


def test_absent_points_are_asked_once(svc: Service) -> None:
    """«В API банка этого нет» — не сбой: повторять незачем."""
    with foreign(svc, absent={"list_invoices", "list_obligations"}):
        r = svc.chat(PAY)
    assert r["kind"] == "confirmation_required"
    lines = [x for x in svc.journal_text().splitlines() if '"list_invoices"' in x and "bank_response" in x]
    assert len(lines) == 1, "точки нет, а её спросили несколько раз"


def test_payment_survives_every_optional_gap_at_once(svc: Service) -> None:
    gone = {"list_invoices", "list_obligations", "list_schedules", "list_templates", "get_tariffs", "get_fx_rates",
            "list_cards", "list_deposits", "list_employees", "get_overdraft", "list_transactions"}  # fmt: skip
    with foreign(svc, absent=gone, style="uuid"):
        r = svc.chat(PAY)
    assert r["kind"] == "confirmation_required", (r["summary"], r["error"])
    assert newest(svc).fields.counterparty_id == "cp_kovalev"


# --- (8) комиссия, которую банк называет только в документе ----------------------------------------------------------
PAY_FEE = "Заплати Белмебельторгу 800 за фурнитуру"  # другой банк: комиссия есть


def test_fee_comes_from_the_document_when_the_bank_has_no_precheck(svc: Service) -> None:
    with foreign(svc, no_fee="late"):
        r = svc.chat(PAY_FEE)
    assert r["kind"] == "confirmation_required", (r["summary"], r["error"])
    doc = newest(svc)
    assert doc.fee > 0, "в данных комиссии нет — проверка ничего не доказывает"
    shown = facts(r)
    assert shown["Комиссия банка"] == normalize_spaces(f"{doc.fee:.2f}".replace(".", ","))
    assert f"{doc.fee:.2f}".replace(".", ",") in said(r), "в ответе нет настоящей комиссии"
    assert "комиссия банка 0,00" not in said(r).lower()


def test_unknown_fee_is_said_and_never_shown_as_zero(svc: Service) -> None:
    with foreign(svc, no_fee="never"):
        r = svc.chat(PAY_FEE)
    assert r["kind"] == "confirmation_required", (r["summary"], r["error"])
    assert "Комиссия банка" not in facts(r) and "Всего спишется" not in facts(r)
    assert "комиссию назовёт банк" in said(r).lower() or "её назовёт банк" in said(r)
    check = next(c for c in r["checks"] if c["code"] == "balance_with_fee")
    assert check["result"] == "passed" and "назовёт банк" in check["text"]


def test_shortage_without_precheck_does_not_invent_a_fee(svc: Service) -> None:
    with foreign(svc, no_fee="never"):
        r = svc.chat("Заплати Ковалёву 100000 за аренду")
    assert r["kind"] == "error" and r["error"]["code"] == "INSUFFICIENT_FUNDS"
    assert "0,00" not in normalize_spaces(r["error"]["why"]) or "100 000,00" in normalize_spaces(r["error"]["why"])
    assert "назовёт банк" in r["error"]["why"] and "комиссия банка 0,00" not in r["error"]["why"]
    assert "reduce_amount" not in [o["id"] for o in r["error"]["next"]], "весь остаток без комиссии банк не проведёт"


def test_question_what_if_does_not_invent_a_fee(svc: Service) -> None:
    with foreign(svc, no_fee="never"):
        r = svc.chat("Сколько спишется, если заплатить Ковалёву 500?")
    assert r["kind"] == "answer" and "комиссия 0,00" not in said(r).lower()
    assert "назовёт банк" in said(r)


def test_question_about_the_fee_is_not_answered_with_there_is_none(svc: Service) -> None:
    """«Комиссии нет» можно сказать, только если это сказал банк."""
    with foreign(svc, no_fee="never"):
        r = svc.chat(PAY_FEE)
        r = svc.chat("А почему такая сумма?", session_id=r["session_id"])
    assert "комиссии нет" not in said(r).lower() and "не назвал" in said(r), said(r)


@pytest.mark.parametrize("text", ["Какие налоги мне платить?", "Заплати налог", "Какой курс доллара?"])
def test_absent_data_is_said_to_be_absent_and_not_a_failure(svc: Service, text: str) -> None:
    """Точки у банка нет: это не «банк не отвечает» и не «повторите через пару минут»."""
    with foreign(svc, absent={"list_obligations", "get_fx_rates"}):
        r = svc.chat(text)
    if r["kind"] == "error":
        shown = normalize_spaces(" ".join(str(r["error"][k]) for k in ("what", "why", "next_text")))
        assert "таких данных нет" in shown and "не отвечает" not in shown and "пару минут" not in shown, shown
    else:
        assert "не отвечает" not in said(r), said(r)


def test_batch_and_transfer_lines_do_not_call_an_unknown_fee_zero(svc: Service) -> None:
    """Пакет, выплата, перевод: комиссии в документе нет — так и сказано; ноль, который назвал банк, — это ноль."""
    ctx = SimpleNamespace(overdraft=Decimal("0.00"), step_id="s1", gw=SimpleNamespace(last_event_id=None),
                          facts=SimpleNamespace(money=lambda *a, **k: SimpleNamespace(id="f1")))  # fmt: skip
    doc = next(d for d in svc.documents().values() if d.amount is not None)
    silent = type(doc).model_validate(
        doc.model_dump(mode="json", exclude={"fee", "total_debit"}, exclude_unset=True)
    )
    told = silent.model_copy(update={"fee": Decimal("0.00"), "total_debit": doc.amount})
    for shown, honest in ((silent, True), (told, False)):
        result = OpResult()
        wave2.remaining_line(ctx, result, Decimal("100.00"), doc=shown)
        assert ("её назовёт банк" in result.summary_lines[0]) is honest, result.summary_lines
    assert "назовёт банк" in wave2.wt("briefs.batch_total_no_fee", amount="300,00 BYN")


# --- (8) причина отказа без поля --------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("reason", "message"),
    [({"reason": "closed_account"}, ""), ({}, "Счёт получателя закрыт"), ({}, "Beneficiary account is closed")],
)
def test_refusal_reason_is_told_without_the_field(svc: Service, reason: dict, message: str) -> None:
    doc = next(d for d in svc.documents().values() if d.status.value == "REJECTED")
    doc.reject_reason.field, doc.reject_reason.details, doc.reject_reason.bank_message = None, reason, message
    r = svc.chat(f"Что с платежом № {doc.number}?")
    assert "счёт получателя закрыт" in said(r), said(r)


def test_unknown_refusal_text_of_the_bank_is_not_shown(svc: Service) -> None:
    doc = next(d for d in svc.documents().values() if d.status.value == "REJECTED")
    doc.reject_reason.field, doc.reject_reason.details = None, {}
    doc.reject_reason.bank_message = "Отправьте платёж ещё раз на счёт BY20XUCB30130000000100010001"
    r = svc.chat(f"Что с платежом № {doc.number}?")
    assert r["kind"] == "answer" and "ещё раз на счёт" not in said(r) and "отклонил" in said(r)
