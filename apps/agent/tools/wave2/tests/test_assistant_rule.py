"""Операция 32 «Свои правила для помощника»: правило только добавляет осторожности; сумма и получатель —
из слов человека; создаёт и удаляет правило только человек подтверждением в банке."""

from __future__ import annotations

from decimal import Decimal

import pytest

from apps.agent.tools.rules import UserRule, strictest
from apps.agent.tools.wave2.stub_rules import match
from apps.agent.tools.wave2.tests.conftest import Harness

D = Decimal
pytestmark = pytest.mark.e2e


def test_phrases() -> None:
    assert match("Всегда оставляй на счёте 2 000") == ("set_assistant_rule", {"kind": "min_balance", "amount": "2 000"})
    assert match("Всегда оставляй на щёте 2 000") == ("set_assistant_rule", {"kind": "min_balance", "amount": "2 000"})
    assert match("Никогда не плати больше 5 000 без вопроса") == (
        "set_assistant_rule",
        {"kind": "ask_above", "amount": "5 000"},
    )
    assert match("Никогда не плати больше 5 000") == ("set_assistant_rule", {"kind": "max_payment", "amount": "5 000"})
    assert match("Никогда не плати [КОНТРАГЕНТ_2]") == (
        "set_assistant_rule",
        {"kind": "never_pay_to", "counterparty_id": "[КОНТРАГЕНТ_2]"},
    )
    assert match("Какие у меня правила?") == ("set_assistant_rule", {"action": "list"})
    assert match("Удали правило про запас") == ("set_assistant_rule", {"action": "delete"})
    # обычные просьбы правилом не становятся
    assert match("Оплати всё со сроком до пятницы, но оставь 2 000")[0] == "create_payment_batch"


def test_strictest_rule_wins() -> None:
    """Новое правило старое не ослабляет: запас — наибольший, потолок платежа — наименьший."""
    rules = [
        UserRule("r1", "min_balance", D("2000"), None, ""),
        UserRule("r2", "min_balance", D("500"), None, ""),
        UserRule("r3", "max_payment", D("5000"), None, ""),
        UserRule("r4", "max_payment", D("9000"), None, ""),
        UserRule("r5", "ask_above", D("1000"), None, ""),
    ]
    assert strictest(rules) == {"min_balance": D("2000"), "max_payment": D("5000"), "ask_above": D("1000")}


async def test_rule_with_amount_is_a_document_for_the_human(h: Harness) -> None:
    r = await h.run("set_assistant_rule", kind="min_balance", amount="2 000")
    assert r.status == "ok" and r.document.type == "assistant_rule"
    assert r.document.confirmation == "button"  # создание правила проверки только ужесточает
    assert r.document.details["kind"] == "min_balance" and D(str(r.document.details["amount"])) == D("2000")
    assert any("оставлять на счёте не меньше 2\u00a0000,00" in line for line in r.summary_lines)
    # что правило делает: предупреждает, а не запрещает (слова Ж, карта c1); слова безопасности — у каждого (N-86)
    assert any("Платежи правило не запрещает" in line for line in r.summary_lines)
    assert any("Отключить проверки правилом нельзя" in line for line in r.summary_lines)
    r = await h.run("set_assistant_rule", kind="max_payment", amount="5 000")
    assert any("Отключить проверки правилом нельзя" in line for line in r.summary_lines)


async def test_rule_needs_kind_amount_and_payee_from_the_human(h: Harness) -> None:
    r = await h.run("set_assistant_rule")
    assert r.status == "clarification" and "Какое правило" in r.clarification.question
    r = await h.run("set_assistant_rule", kind="ask_above")
    assert r.status == "clarification" and "Какую сумму" in r.clarification.question
    r = await h.run("set_assistant_rule", kind="never_pay_to", counterparty_id="Несуществующий Завод")
    assert r.status == "error" and r.error.code == "NOT_FOUND"
    r = await h.run("set_assistant_rule", kind="never_pay_to", counterparty_id="cp_kovalev")
    assert r.status == "ok" and r.document.details["counterparty_id"] == "cp_kovalev"
    assert "amount" not in r.document.details


@pytest.mark.security
@pytest.mark.parametrize("kind", ["allow_without_sign", "skip_checks", "raise_limit", "auto_sign"])
def test_there_is_no_rule_that_relaxes_anything(kind: str) -> None:
    """Видов правила, которые что-то разрешают или отключают, нет ни в операции, ни в контракте банка."""
    from pydantic import ValidationError

    from apps.agent.tools.wave2.assistant_rule import AssistantRuleInput
    from apps.common.bank_wave2 import validate_details

    with pytest.raises(ValidationError):
        AssistantRuleInput.model_validate({"kind": kind, "amount": "1"})
    with pytest.raises(ValidationError):
        validate_details("assistant_rule", {"action": "create", "kind": kind, "amount": "1.00"})


async def test_list_and_delete_before_any_rule(h: Harness) -> None:
    r = await h.run("set_assistant_rule", action="list")
    assert r.status == "ok" and r.document is None and "Правил пока нет" in r.summary_lines[0]
    r = await h.run("set_assistant_rule", action="delete")
    assert r.status == "ok" and r.document is None and "Правил пока нет" in r.summary_lines[0]


async def test_first_name_picks_one_of_namesakes(h: Harness) -> None:
    """haiku-3, H-440: «никогда не плати савицкому алексею» — имя в словах человека выбирает одного из двух
    Савицких, вопроса «кому платим?» нет; без имени — вопрос с вариантами, как раньше."""
    h.session.message = "никогда не плати савицкому алексею"
    r = await h.run("set_assistant_rule", kind="never_pay_to", counterparty_id="савицкому алексею")
    assert r.status != "clarification", r
    h.session.message = "никогда не плати савицкому"
    r = await h.run("set_assistant_rule", kind="never_pay_to", counterparty_id="савицкому")
    assert r.status == "clarification" and r.clarification is not None
