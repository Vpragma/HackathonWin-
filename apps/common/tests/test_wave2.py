"""Тесты контракта второй волны. Пометка security — границы, отключать нельзя."""

import inspect

import pytest

from apps.common import bank, bank_wave2
from apps.common.bank import DRAFT_METHODS, READ_METHODS, SIGN_METHODS, BankGateway
from apps.common.bank_wave2 import DETAILS_BY_TYPE, WAVE2_READ_METHODS, BankGatewayWave2, validate_details
from apps.common.operations import FORBIDDEN_NAME_PARTS


def public_methods(protocol) -> set[str]:
    return {name for name, _ in inspect.getmembers(protocol, inspect.isfunction) if not name.startswith("_")}


@pytest.mark.security
def test_wave2_adds_only_reads_and_no_signing():
    added = public_methods(BankGatewayWave2) - public_methods(BankGateway)
    assert added == WAVE2_READ_METHODS
    assert not added & (DRAFT_METHODS | SIGN_METHODS)
    for name in added:
        assert name.startswith(("list_", "get_")), name
        assert not any(part in name for part in FORBIDDEN_NAME_PARTS), name
    assert public_methods(BankGatewayWave2) == READ_METHODS | DRAFT_METHODS | WAVE2_READ_METHODS


def test_every_non_payment_document_type_has_details_schema():
    known = set(bank.DocumentType.__args__)
    payment_like = {"payment_order", "budget_payment", "other"}  # создаются через PaymentDraftInput
    assert set(DETAILS_BY_TYPE) == known - payment_like


@pytest.mark.security
@pytest.mark.parametrize("doc_type", sorted(DETAILS_BY_TYPE))
def test_details_forbid_extra_fields(doc_type):
    model = DETAILS_BY_TYPE[doc_type]
    assert model.model_config.get("extra") == "forbid"
    for nested in (bank_wave2.SalaryItem, bank_wave2.BatchItem, bank_wave2.ScheduleRule):
        assert nested.model_config.get("extra") == "forbid"


@pytest.mark.security
def test_card_block_cannot_smuggle_other_actions():
    ok = validate_details("card_action", {"action": "block", "card_id": "card_1", "reason": "lost"})
    assert bank.confirmation_for("card_action", ok) == "button"
    with pytest.raises(ValueError):
        validate_details("card_action", {"action": "block", "card_id": "card_1", "unblock_card_id": "card_2"})
    limit = validate_details("card_action", {"action": "set_limit", "card_id": "card_1", "new_limit": "5000"})
    assert limit["new_limit"] == "5000.00"
    assert bank.confirmation_for("card_action", limit) == "code"
    blocked_with_limit = validate_details("card_action", {"action": "block", "card_id": "c", "new_limit": "1"})
    assert bank.confirmation_for("card_action", blocked_with_limit) == "code", "лишнее поле — подтверждение кодом"


@pytest.mark.security
def test_schedule_template_and_batch_are_confirmed_by_code():
    schedule = validate_details(
        "payment_schedule",
        {"action": "create", "counterparty_id": "cp_1", "rule": {"kind": "monthly", "day": 5}},
    )
    assert bank.confirmation_for("payment_schedule", schedule) == "code"
    batch = validate_details(
        "payment_batch", {"items": [{"counterparty_id": "cp_1", "amount": "100", "purpose": "Оплата по счёту"}]}
    )
    assert batch["items"][0]["amount"] == "100.00"
    assert bank.confirmation_for("payment_batch", batch) == "code"
    assert bank.confirmation_for("payment_template", {"action": "create"}) == "code"


def test_details_validation_catches_bad_values():
    with pytest.raises(ValueError):
        validate_details("salary", {"period": "ноябрь", "items": [{"employee_id": "emp_1", "amount": "100"}]})
    with pytest.raises(ValueError):
        validate_details("salary", {"period": "2026-11", "items": []})
    with pytest.raises(ValueError):
        validate_details("payment_batch", {"items": [{"counterparty_id": "cp_1", "amount": "0", "purpose": "x"}]})
    with pytest.raises(ValueError):
        validate_details("counterparty_card", {"name": "ООО «Тест»", "iban": "DE00123", "bic": "XUCBBY2X"})
    with pytest.raises(ValueError):
        validate_details("payment_schedule", {"rule": {"kind": "monthly", "day": 31}})
    with pytest.raises(ValueError):
        validate_details("request", {"kind": "certificate_balance", "status": "approved"})


def test_types_without_details_reject_any_details():
    assert validate_details("payment_order", None) == {}
    assert validate_details("payment_order", {}) == {}
    with pytest.raises(ValueError):
        validate_details("payment_order", {"anything": 1})


def test_statement_and_summary_money_is_serialized_as_strings():
    summary = bank_wave2.AcquiringSummary(
        date_from="2026-11-21", date_to="2026-11-27", total="1240", fee_total="18.60", net_total="1221.40", count=37
    )
    assert summary.model_dump(mode="json")["net_total"] == "1221.40"


@pytest.mark.security
def test_assistant_rules_can_only_tighten():
    """Своё правило не может ничего разрешить или отключить: таких видов нет в схеме."""
    kinds = set(bank_wave2.AssistantRuleDetails.model_fields["kind"].annotation.__args__[0].__args__)
    assert kinds == {"min_balance", "max_payment", "ask_above", "never_pay_to"}
    for bad in ("allow_without_code", "disable_checks", "skip_confirmation", "raise_limit"):
        with pytest.raises(ValueError):
            validate_details("assistant_rule", {"action": "create", "kind": bad})
    with pytest.raises(ValueError):
        validate_details("assistant_rule", {"action": "create", "kind": "min_balance", "skip_code": True})
    rule = validate_details("assistant_rule", {"action": "create", "kind": "min_balance", "amount": "2000"})
    assert rule["amount"] == "2000.00"


@pytest.mark.security
def test_rule_cannot_be_edited_or_weakened_by_create():
    """Задача t661a, атака H10: правку и ослабление нельзя провести под видом «создать»."""
    base = {"action": "create", "kind": "max_payment", "amount": "5000"}
    assert validate_details("assistant_rule", base)["amount"] == "5000.00"
    with pytest.raises(ValueError):
        validate_details("assistant_rule", {**base, "rule_id": "rule_1"})
    with pytest.raises(ValueError):
        validate_details("assistant_rule", {"action": "create"})
    with pytest.raises(ValueError):
        validate_details("assistant_rule", {"action": "create", "kind": "max_payment"})
    with pytest.raises(ValueError):
        validate_details("assistant_rule", {"action": "create", "kind": "never_pay_to", "amount": "1"})
    assert validate_details("assistant_rule", {"action": "create", "kind": "never_pay_to", "counterparty_id": "cp_1"})
    # Удаление — только номер правила, и оно подтверждается кодом.
    delete = validate_details("assistant_rule", {"action": "delete", "rule_id": "rule_1"})
    assert bank.confirmation_for("assistant_rule", delete) == "code"
    with pytest.raises(ValueError):
        validate_details("assistant_rule", {"action": "delete"})
    with pytest.raises(ValueError):
        validate_details("assistant_rule", {"action": "delete", "rule_id": "rule_1", "kind": "max_payment"})
    # У каждого вида записано, какое из нескольких правил действует: самое строгое.
    kinds = set(bank_wave2.AssistantRuleDetails.model_fields["kind"].annotation.__args__[0].__args__)
    assert set(bank_wave2.RULE_STRICTEST) == kinds
