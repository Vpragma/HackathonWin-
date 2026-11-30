"""Тесты общих контрактов. Часть из них охраняет границы безопасности — отключать нельзя."""

import inspect
import json
from datetime import datetime
from decimal import Decimal

import pytest

from apps.common import agent_response, bank, export_schemas, journal
from apps.common.bank import (
    DOC_TRANSITIONS,
    DRAFT_METHODS,
    ERROR_DETAILS,
    HTTP_STATUS,
    READ_METHODS,
    SIGN_METHODS,
    BankError,
    BankErrorCode,
    BankGateway,
    DocStatus,
    SigningGateway,
    fingerprint_of,
)
from apps.common.clock import MINSK
from apps.common.operations import FORBIDDEN_NAME_PARTS, RiskClass

NOW = datetime(2026, 11, 28, 12, 0, tzinfo=MINSK)


# --- граница безопасности -----------------------------------------------------------------------


@pytest.mark.security
def test_risk_class_has_only_read_and_draft():
    assert {item.value for item in RiskClass} == {"READ", "DRAFT"}


@pytest.mark.security
def test_bank_gateway_has_no_signing_methods():
    methods = {name for name, _ in inspect.getmembers(BankGateway, inspect.isfunction) if not name.startswith("_")}
    assert methods == READ_METHODS | DRAFT_METHODS
    assert not methods & SIGN_METHODS
    for name in methods:
        assert not any(part in name for part in FORBIDDEN_NAME_PARTS), name


@pytest.mark.security
def test_signing_gateway_is_separate_and_cannot_create_or_change_drafts():
    methods = {name for name, _ in inspect.getmembers(SigningGateway, inspect.isfunction) if not name.startswith("_")}
    assert methods == SIGN_METHODS | {"get_document"}
    assert not methods & DRAFT_METHODS


@pytest.mark.security
def test_code_challenge_never_carries_the_code():
    assert "code" not in bank.CodeChallenge.model_fields


@pytest.mark.security
def test_agent_response_has_no_place_for_tokens_or_codes():
    for name in agent_response.AgentResponse.model_fields:
        assert "token" not in name and "code" != name


# --- ошибки ---------------------------------------------------------------------------------------


def test_every_error_code_from_architecture_exists():
    from_docs = {
        "INSUFFICIENT_FUNDS",
        "INVALID_REQUISITES",
        "ACCOUNT_BLOCKED",
        "LIMIT_EXCEEDED",
        "NOT_FOUND",
        "AMBIGUOUS",
        "DUPLICATE_SUSPECTED",
        "COMPLIANCE_HOLD",
        "BANK_UNAVAILABLE",
        "STATUS_UNKNOWN",
        "ALREADY_PROCESSED",
    }
    assert from_docs <= {code.value for code in BankErrorCode}


def test_every_error_code_has_http_status_and_details_spec():
    assert set(HTTP_STATUS) == set(BankErrorCode)
    assert set(ERROR_DETAILS) == set(BankErrorCode)


def test_bank_error_roundtrip_over_wire():
    error = BankError(
        BankErrorCode.INSUFFICIENT_FUNDS,
        "Недостаточно средств",
        details={"available": "100.00", "required": "801.20", "fee": "1.20"},
    )
    wire = json.loads(json.dumps(error.to_wire()))
    assert wire["error"]["code"] == "INSUFFICIENT_FUNDS"
    restored = BankError.from_wire(wire)
    assert restored.code is BankErrorCode.INSUFFICIENT_FUNDS
    assert restored.details == error.details
    assert restored.http_status == 422


def test_only_unavailable_is_retryable():
    assert BankError(BankErrorCode.BANK_UNAVAILABLE).retryable
    for code in BankErrorCode:
        if code is not BankErrorCode.BANK_UNAVAILABLE:
            assert not BankError(code).retryable, code


@pytest.mark.parametrize("payload", [None, {}, {"error": "boom"}, {"error": {"code": "NO_SUCH"}}, "text"])
def test_malformed_error_body_becomes_bank_unavailable(payload):
    assert BankError.from_wire(payload).code is BankErrorCode.BANK_UNAVAILABLE


# --- документ -------------------------------------------------------------------------------------


def test_document_status_path_matches_architecture():
    happy = [
        DocStatus.DRAFT,
        DocStatus.AWAITING_SIGNATURE,
        DocStatus.SIGNED,
        DocStatus.ACCEPTED,
        DocStatus.EXECUTED,
    ]
    for current, following in zip(happy, happy[1:], strict=False):
        assert following in DOC_TRANSITIONS[current]
    assert DocStatus.REJECTED in DOC_TRANSITIONS[DocStatus.SIGNED]
    assert DocStatus.REJECTED in DOC_TRANSITIONS[DocStatus.ACCEPTED]
    for status in (DocStatus.DRAFT, DocStatus.AWAITING_SIGNATURE):
        assert {DocStatus.CANCELLED, DocStatus.EXPIRED} <= DOC_TRANSITIONS[status]


@pytest.mark.security
def test_money_never_moves_without_signature_in_status_graph():
    """К «принят» и «исполнен» ведёт только путь через «подписан»."""
    for status, following in DOC_TRANSITIONS.items():
        if DocStatus.SIGNED in following:
            assert status is DocStatus.AWAITING_SIGNATURE
        if DocStatus.ACCEPTED in following:
            assert status is DocStatus.SIGNED
        if DocStatus.EXECUTED in following:
            assert status is DocStatus.ACCEPTED
    for status in bank.FINAL_STATUSES:
        assert not DOC_TRANSITIONS[status]


@pytest.mark.security
def test_everything_that_moves_money_is_confirmed_by_code():
    money_types = [
        "payment_order",
        "budget_payment",
        "own_transfer",
        "fx_order",
        "salary",
        "deposit_order",
        "payment_schedule",
        "payment_template",
        "payment_batch",
        "loan_repayment",
    ]
    for doc_type in money_types:
        assert bank.confirmation_for(doc_type) == "code", doc_type
    assert bank.confirmation_for("no_such_type") == "code", "неизвестный тип — в строгую сторону"
    assert bank.confirmation_for("card_action", {"action": "block"}) == "button"
    assert bank.confirmation_for("card_action", {"action": "block", "card_id": "card_1", "reason": "lost"}) == "button"
    assert bank.confirmation_for("card_action", {"action": "unblock"}) == "code"
    assert bank.confirmation_for("card_action") == "code"
    # Под видом блокировки нельзя одним кликом провести что-то ещё (ошибка t80bd, атака H09).
    for extra in ({"new_limit": "99999.00"}, {"unblock_card_id": "card_2"}, {"limit": 1}, {"anything": True}):
        assert bank.confirmation_for("card_action", {"action": "block", "card_id": "card_1", **extra}) == "code"
    for doc_type in ("request", "counterparty_card", "invoice_issue", "assistant_reminder"):
        assert bank.confirmation_for(doc_type) == "button"
    # Заявка с платой (справка по тарифам) списывает деньги — значит, кодом; нулевая плата — кнопкой.
    assert bank.confirmation_for("request", {"kind": "certificate_balance", "fee": "5.00"}) == "code"
    assert bank.confirmation_for("request", {"kind": "certificate_balance", "fee": "0.00"}) == "button"
    # Своё правило: создать (ужесточить) — кнопкой; удалить (ослабить) и всё неясное — кодом.
    assert bank.confirmation_for("assistant_rule", {"action": "create", "kind": "min_balance"}) == "button"
    assert bank.confirmation_for("assistant_rule", {"action": "delete", "rule_id": "r1"}) == "code"
    assert bank.confirmation_for("assistant_rule") == "code"
    assert not bank.CODE_CONFIRMATION_TYPES & bank.BUTTON_CONFIRMATION_TYPES
    known = set(bank.DocumentType.__args__)
    by_details = {"card_action", "assistant_rule"}
    assert bank.CODE_CONFIRMATION_TYPES | bank.BUTTON_CONFIRMATION_TYPES | by_details == known


@pytest.mark.security
def test_confirmation_cannot_be_passed_in_draft_request():
    assert "confirmation" not in bank.PaymentDraftInput.model_fields
    assert "confirmation" not in bank.DocumentDraftInput.model_fields
    with pytest.raises(ValueError):
        bank.DocumentDraftInput(type="payment_schedule", confirmation="button")
    for extra in ("status", "approved", "fingerprint", "owner"):
        with pytest.raises(ValueError):
            bank.DocumentDraftInput(type="request", **{extra: "x"})


@pytest.mark.security
def test_assistant_never_assumes_payee_or_amount():
    """Решение Р-09: получателя и сумму помощник не предполагает — таких видов допущений нет в типе."""
    kinds = set(agent_response.Assumption.model_fields["kind"].annotation.__args__)
    assert not kinds & {"amount", "counterparty", "payee"}
    with pytest.raises(ValueError):
        agent_response.Assumption(kind="amount", text="Наверное, 800")


@pytest.mark.security
def test_model_view_and_passport_have_no_place_for_secrets_or_label_table():
    for model in (agent_response.LlmExchange, agent_response.PaymentPassport):
        for name in model.model_fields:
            # tokens_in и tokens_out — счётчики расхода модели, это не пропуски.
            assert not name.endswith("_token") and name != "token", (model, name)
            assert name not in {"code", "label_map", "labels_table"}, (model, name)


def test_fingerprint_depends_on_content_not_on_key_order():
    one = fingerprint_of({"amount": "800.00", "counterparty_id": "cp_1", "purpose": "Аренда"})
    same = fingerprint_of({"purpose": "Аренда", "counterparty_id": "cp_1", "amount": "800.00"})
    other = fingerprint_of({"amount": "800.01", "counterparty_id": "cp_1", "purpose": "Аренда"})
    assert one == same
    assert one != other
    assert len(one) == 64


def test_payment_draft_rejects_zero_negative_and_fractions_of_cent():
    base = {"from_account_id": "acc_1", "counterparty_id": "cp_1", "purpose": "Аренда"}
    assert bank.PaymentDraftInput(amount="0.01", **base).amount == Decimal("0.01")
    for bad in ("0", "-5", "10.001"):
        with pytest.raises(ValueError):
            bank.PaymentDraftInput(amount=bad, **base)
    with pytest.raises(ValueError):
        bank.PaymentDraftInput(amount="10", from_account_id="acc_1", counterparty_id="cp_1", purpose="")


def test_document_serializes_money_as_strings():
    document = bank.Document(
        id="doc_1",
        number="57",
        status=DocStatus.DRAFT,
        fields=bank.PaymentDraftInput(
            from_account_id="acc_1", counterparty_id="cp_1", amount="800", purpose="Аренда за ноябрь"
        ),
        amount="800",
        fee="1.20",
        fingerprint="f" * 64,
        created_at=NOW,
    )
    data = document.model_dump(mode="json")
    assert data["amount"] == "800.00"
    assert data["fee"] == "1.20"
    assert data["fields"]["amount"] == "800.00"
    assert bank.Document.model_validate(data) == document


# --- ответ помощника и журнал ---------------------------------------------------------------------


def test_agent_response_minimal_and_roundtrip():
    response = agent_response.AgentResponse(
        kind="answer", trace_id="tr_1", session_id="s_1", summary="На счетах 3 870,40 BYN."
    )
    assert response.summary_source == "template"
    restored = agent_response.AgentResponse.model_validate_json(response.model_dump_json())
    assert restored == response


def test_template_summary_says_why():
    """Задача t1087: «собрано по шаблону» бывает по разным причинам, и интерфейс не должен путать их.
    by_design — итог операции всегда собирает код (отчёты по деньгам, docs/10): это не ошибка, подписи нет."""
    field = agent_response.AgentResponse.model_fields["summary_reason"]
    reasons = set(field.annotation.__args__[0].__args__)
    assert reasons == {"no_model", "number_mismatch", "model_error", "by_design"}
    response = agent_response.AgentResponse(kind="answer", trace_id="t", session_id="s", summary="Готово.")
    assert response.summary_reason is None


def test_agent_response_kinds_match_architecture():
    kinds = set(agent_response.ResponseKind.__args__)
    assert {"answer", "clarification", "confirmation_required", "error"} <= kinds
    assert kinds - {"answer", "clarification", "confirmation_required", "error"} == {"refusal"}


def test_check_can_say_not_checked_with_reason():
    check = agent_response.Check(code="payee_registry", result="not_checked", text="Не удалось проверить", note="x")
    assert check.result == "not_checked"
    assert "not_checked" in agent_response.CheckResult.__args__


def test_error_codes_cover_bank_signature_and_agent_failures():
    agent_codes = {code.value for code in agent_response.AgentErrorCode}
    assert {"LLM_UNAVAILABLE", "LLM_BUDGET_EXCEEDED", "STEP_LIMIT", "TIMEOUT"} <= agent_codes
    assert "SIGNATURE_INVALID" in {code.value for code in BankErrorCode}
    assert not agent_codes & {code.value for code in BankErrorCode}, "коды не пересекаются"


@pytest.mark.security
@pytest.mark.parametrize(
    "model", [agent_response.ChatRequest, agent_response.ConfirmCodeRequest, agent_response.ConfirmSignRequest]
)
def test_request_bodies_forbid_extra_fields(model):
    assert model.model_config.get("extra") == "forbid"


@pytest.mark.security
def test_chat_request_cannot_carry_identity():
    with pytest.raises(ValueError):
        agent_response.ChatRequest(message="Покажи счета", client_id="cl_second")
    for name in agent_response.ChatRequest.model_fields:
        assert name not in {"user", "user_id", "client_id", "unp", "token"}


@pytest.mark.security
def test_payment_draft_forbids_fields_that_would_bypass_the_bank():
    base = {"from_account_id": "acc_1", "counterparty_id": "cp_1", "amount": "10", "purpose": "Оплата"}
    for extra in ("status", "approved", "fingerprint", "owner", "client_id", "payee_iban"):
        with pytest.raises(ValueError):
            bank.PaymentDraftInput(**base, **{extra: "x"})


def test_error_info_has_four_parts():
    assert {"what", "why", "done", "next", "next_text"} <= set(agent_response.ErrorInfo.model_fields)


def test_journal_event_has_fields_from_architecture():
    from_docs = {
        "ts",
        "trace_id",
        "session_id",
        "turn",
        "step",
        "actor",
        "event",
        "tool",
        "input",
        "result_brief",
        "status",
        "error_code",
        "duration_ms",
        "model",
    }
    assert from_docs <= set(journal.JournalEvent.model_fields)
    events = set(journal.EventType.__args__)
    assert {
        "user_message",
        "llm_call",
        "tool_call",
        "bank_response",
        "policy_check",
        "clarification",
        "signature_requested",
        "signature_result",
        "error",
    } <= events
    assert set(journal.Actor.__args__) == {"user", "agent", "policy", "bank", "system", "staff"}


# --- схемы ----------------------------------------------------------------------------------------


def test_exported_schemas_are_up_to_date():
    """Файлы схем в репозитории совпадают с кодом. Не совпали — запусти python -m apps.common.export_schemas."""
    for filename, content in export_schemas.build().items():
        path = export_schemas.SCHEMA_DIR / filename
        assert path.exists(), f"нет файла {filename}"
        assert path.read_text(encoding="utf-8") == content, f"{filename} устарел"


def test_view_refers_to_facts_and_carries_no_numbers_of_its_own():
    """Р-48: в раскладке ответа нет своих чисел — только ссылки на факты."""
    view = agent_response.ResponseView(headline_fact_id="f1", table_fact_ids=["f2", "f3"], total_fact_id="f4")
    response = agent_response.AgentResponse(kind="answer", trace_id="t", session_id="s", summary="Готово.", view=view)
    assert response.view.table_fact_ids == ["f2", "f3"]
    allowed = ("_id", "_ids", "_label", "_text", "_url", "_name")
    plain = {"key", "kind", "tone"}  # ключ, вид и тон — слова из закрытых списков, не числа
    containers = {"chart": agent_response.ViewChart, "items": agent_response.ViewItem, "files": agent_response.ViewFile}
    for name in agent_response.ResponseView.model_fields:
        assert name.endswith(allowed) or name in containers, name
    # Вложенные части раскладки (график, карточки, файлы) — по тому же правилу, на всю глубину.
    nested = [*containers.values(), agent_response.ChartBar]
    for model in nested:
        for name, info in model.model_fields.items():
            if name == "bars":
                continue  # список столбцов: каждый проверен как ChartBar
            assert name.endswith(allowed) or name in plain, f"{model.__name__}.{name}"
            assert info.annotation not in (int, float, Decimal), f"{model.__name__}.{name}: число в раскладке"
    bar = agent_response.ChartBar(key="fuel", bar_label="Топливо", fact_id="f5", delta_fact_id="f6")
    item = agent_response.ViewItem(key="tariff_plan", title_text="Пакет услуг", fact_id="f7", kind="per_year")
    full = agent_response.ResponseView(chart=agent_response.ViewChart(bars=[bar]), items=[item])
    assert full.chart.bars[0].fact_id == "f5" and full.items[0].fact_id == "f7"
