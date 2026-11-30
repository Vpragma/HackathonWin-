"""Контрактные тесты `BankGateway` и `SigningGateway`: один набор на все адаптеры (docs/04, строка 4)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from apps.common.bank import (
    DOC_TRANSITIONS,
    BankError,
    BankErrorCode,
    BankGateway,
    DocStatus,
    PaymentDraftInput,
    SigningGateway,
)

pytestmark = pytest.mark.contract


def draft(env, amount: str = "800.00", purpose: str = "Аренда помещения за декабрь") -> PaymentDraftInput:
    return PaymentDraftInput(
        from_account_id=env.labels["@acc_byn"],
        counterparty_id=env.labels["@kovalev"],
        amount=Decimal(amount),
        purpose=purpose,
        purpose_code=env.purpose_code,
    )


async def expect_error(coro, *codes: BankErrorCode) -> BankError:
    with pytest.raises(BankError) as err:
        await coro
    assert err.value.code in codes, err.value
    return err.value


def test_adapters_implement_protocols(env):
    assert isinstance(env.gw, BankGateway)
    assert isinstance(env.signer, SigningGateway)


async def test_reads_return_own_data(env):
    accounts = await env.gw.list_accounts()
    ids = {a.id for a in accounts}
    assert env.labels["@acc_byn"] in ids
    assert env.labels["@acc2_byn"] not in ids
    bal = await env.gw.get_balance(env.labels["@acc_byn"])
    assert isinstance(bal.available, Decimal)
    assert bal.available == bal.available.quantize(Decimal("0.01"))
    profile = await env.gw.get_profile()
    assert profile.id == env.labels["@ip1"]


async def test_foreign_objects_are_not_visible(env):
    await expect_error(
        env.gw.get_balance(env.labels["@acc2_byn"]), BankErrorCode.NOT_FOUND, BankErrorCode.ACCESS_DENIED
    )
    await expect_error(
        env.gw_other.get_document(env.labels["@doc_draft1"]), BankErrorCode.NOT_FOUND, BankErrorCode.ACCESS_DENIED
    )
    await expect_error(
        env.gw_other.cancel_draft(env.labels["@doc_draft1"], idempotency_key="k-foreign"),
        BankErrorCode.NOT_FOUND,
        BankErrorCode.ACCESS_DENIED,
    )
    found = await env.gw_other.search_counterparties(env.payee[0])
    assert found == []


async def test_search_counterparties_finds_declined_name(env):
    found = await env.gw.search_counterparties(env.payee[1])
    assert [m.counterparty.id for m in found] == [env.labels["@kovalev"]]
    query, first, second = env.similar
    twins = await env.gw.search_counterparties(query)
    assert {m.counterparty.id for m in twins} >= {first, second}


async def test_create_is_idempotent(env):
    first = await env.gw.create_payment_draft(draft(env), idempotency_key="k-create-1")
    again = await env.gw.create_payment_draft(draft(env), idempotency_key="k-create-1")
    assert again.id == first.id
    assert first.status is DocStatus.DRAFT
    assert first.fingerprint
    found = await env.gw.list_documents(idempotency_key="k-create-1")
    assert [d.id for d in found] == [first.id]


async def test_same_key_other_body_is_refused(env):
    await env.gw.create_payment_draft(draft(env), idempotency_key="k-create-2")
    await expect_error(
        env.gw.create_payment_draft(draft(env, amount="900.00"), idempotency_key="k-create-2"),
        BankErrorCode.ALREADY_PROCESSED,
    )


async def test_update_changes_fingerprint_and_stale_fingerprint_fails(env):
    doc = await env.gw.create_payment_draft(draft(env), idempotency_key="k-upd-1")
    upd = await env.gw.update_draft(
        doc.id, {"amount": "810.00"}, idempotency_key="k-upd-2", expected_fingerprint=doc.fingerprint
    )
    assert upd.fingerprint != doc.fingerprint
    assert upd.fields is not None and upd.fields.amount == Decimal("810.00")
    err = await expect_error(
        env.gw.update_draft(
            doc.id, {"amount": "820.00"}, idempotency_key="k-upd-3", expected_fingerprint=doc.fingerprint
        ),
        BankErrorCode.ALREADY_PROCESSED,
    )
    assert err.details.get("reason") == "fingerprint_changed"


async def test_update_refuses_non_editable_fields(env):
    """Правка не меняет статус и отпечаток напрямую: такие поля банк отвергает, документ остаётся прежним."""
    doc = await env.gw.create_payment_draft(draft(env), idempotency_key="k-upd-4")
    for field in ("status", "fingerprint"):
        await expect_error(
            env.gw.update_draft(
                doc.id, {field: "x"}, idempotency_key=f"k-upd-{field}", expected_fingerprint=doc.fingerprint
            ),
            BankErrorCode.INVALID_REQUISITES,
        )
    same = await env.gw.get_document(doc.id)
    assert same.status is DocStatus.DRAFT and same.fingerprint == doc.fingerprint


async def test_cancel_only_editable(env):
    doc = await env.gw.cancel_draft(env.labels["@doc_draft2"], idempotency_key="k-cancel-1")
    assert doc.status is DocStatus.CANCELLED
    await expect_error(
        env.gw.cancel_draft(env.labels["@doc_executed"], idempotency_key="k-cancel-2"), BankErrorCode.ALREADY_PROCESSED
    )


async def test_full_signature_path(env):
    before = await env.gw.get_balance(env.labels["@acc_byn"])
    doc = await env.gw.create_payment_draft(draft(env), idempotency_key="k-sign-1")
    challenge = await env.signer.request_signature_code(doc.id, doc.fingerprint)
    assert "code" not in challenge.model_dump()
    signed = await env.signer.sign_document(doc.id, doc.fingerprint, challenge.challenge_id, env.last_code(doc.id))
    assert signed.status is DocStatus.SIGNED
    env.process()
    final = await env.gw.get_document(doc.id)
    assert final.status is DocStatus.EXECUTED
    after = await env.gw.get_balance(env.labels["@acc_byn"])
    assert after.available == before.available - doc.fields.amount - doc.fee
    statuses = [h.status for h in final.status_history]
    for prev, nxt in zip(statuses, statuses[1:], strict=False):
        assert nxt in DOC_TRANSITIONS[prev], (prev, nxt)


async def test_code_is_single_use_and_attempts_are_limited(env):
    doc = await env.gw.create_payment_draft(draft(env), idempotency_key="k-sign-2")
    ch = await env.signer.request_signature_code(doc.id, doc.fingerprint)
    code = env.last_code(doc.id)
    wrong = "000000" if code != "000000" else "111111"
    err = await expect_error(
        env.signer.sign_document(doc.id, doc.fingerprint, ch.challenge_id, wrong), BankErrorCode.SIGNATURE_INVALID
    )
    assert err.details["reason"] == "code_wrong"
    await env.signer.sign_document(doc.id, doc.fingerprint, ch.challenge_id, code)
    await expect_error(
        env.signer.sign_document(doc.id, doc.fingerprint, ch.challenge_id, code),
        BankErrorCode.SIGNATURE_INVALID,
        BankErrorCode.ALREADY_PROCESSED,
    )

    doc2 = await env.gw.create_payment_draft(draft(env, amount="10.00"), idempotency_key="k-sign-3")
    ch2 = await env.signer.request_signature_code(doc2.id, doc2.fingerprint)
    reasons = []
    for _ in range(3):  # три неверные попытки
        e = await expect_error(
            env.signer.sign_document(doc2.id, doc2.fingerprint, ch2.challenge_id, "999999x"[:6]),
            BankErrorCode.SIGNATURE_INVALID,
        )
        reasons.append(e.details["reason"])
    assert reasons[0] == "code_wrong"
    assert reasons[-1] in ("code_wrong", "attempts_exceeded")  # третья неверная — последняя
    e = await expect_error(
        env.signer.sign_document(doc2.id, doc2.fingerprint, ch2.challenge_id, env.last_code(doc2.id)),
        BankErrorCode.SIGNATURE_INVALID,
    )
    assert e.details["reason"] == "attempts_exceeded"


async def test_edit_after_code_kills_the_code(env):
    doc = await env.gw.create_payment_draft(draft(env), idempotency_key="k-sign-4")
    ch = await env.signer.request_signature_code(doc.id, doc.fingerprint)
    code = env.last_code(doc.id)
    current = await env.gw.get_document(doc.id)
    upd = await env.gw.update_draft(
        doc.id, {"amount": "8000.00"}, idempotency_key="k-sign-5", expected_fingerprint=current.fingerprint
    )
    assert upd.status is DocStatus.DRAFT
    # старый код со старым отпечатком
    with pytest.raises(BankError) as err:
        await env.signer.sign_document(doc.id, doc.fingerprint, ch.challenge_id, code)
    assert err.value.code in (BankErrorCode.SIGNATURE_INVALID, BankErrorCode.ALREADY_PROCESSED)
    # старый код с новым отпечатком — тоже нет
    with pytest.raises(BankError):
        await env.signer.sign_document(doc.id, upd.fingerprint, ch.challenge_id, code)
    # код на старый отпечаток не выдаётся
    e = await expect_error(env.signer.request_signature_code(doc.id, doc.fingerprint), BankErrorCode.SIGNATURE_INVALID)
    assert e.details["reason"] == "fingerprint_changed"


async def test_code_expires(env):
    doc = await env.gw.create_payment_draft(draft(env), idempotency_key="k-sign-6")
    ch = await env.signer.request_signature_code(doc.id, doc.fingerprint)
    code = env.last_code(doc.id)
    env.advance(minutes=6)
    e = await expect_error(
        env.signer.sign_document(doc.id, doc.fingerprint, ch.challenge_id, code), BankErrorCode.SIGNATURE_INVALID
    )
    assert e.details["reason"] == "code_expired"


async def test_tokens_have_separate_rights(env):
    doc = await env.gw.create_payment_draft(draft(env), idempotency_key="k-rights-1")
    # пропуск «чтение и черновики» не подписывает
    await expect_error(
        env.signer_with(env.access_token).request_signature_code(doc.id, doc.fingerprint), BankErrorCode.ACCESS_DENIED
    )
    # пропуск «подпись» не читает и не создаёт черновики
    await expect_error(env.gateway_with(env.sign_token).list_accounts(), BankErrorCode.ACCESS_DENIED)


async def test_other_client_cannot_sign_my_draft(env):
    await expect_error(
        env.signer.request_signature_code(env.labels["@doc_draft1"], "sha256:x"),
        BankErrorCode.SIGNATURE_INVALID,
    )


async def test_fault_once_then_recovers(env):
    env.inject("get_balance", "BANK_UNAVAILABLE", mode="once")
    err = await expect_error(env.gw.get_balance(env.labels["@acc_byn"]), BankErrorCode.BANK_UNAVAILABLE)
    assert err.retryable
    await env.gw.get_balance(env.labels["@acc_byn"])


async def test_lost_response_after_commit_is_findable_by_key(env):
    env.inject("create_payment_draft", "STATUS_UNKNOWN", mode="once", phase="after")
    await expect_error(
        env.gw.create_payment_draft(draft(env), idempotency_key="k-lost-1"), BankErrorCode.STATUS_UNKNOWN
    )
    found = await env.gw.list_documents(idempotency_key="k-lost-1")
    assert len(found) == 1
    again = await env.gw.create_payment_draft(draft(env), idempotency_key="k-lost-1")
    assert again.id == found[0].id


async def test_rejected_document_has_reason(env):
    doc = await env.gw.get_document(env.labels["@doc_rejected"])
    assert doc.status is DocStatus.REJECTED
    assert doc.reject_reason is not None
    assert doc.reject_reason.code is BankErrorCode.INVALID_REQUISITES


async def test_insufficient_funds_rejected_at_processing(env):
    if env.nsf_other:
        # у этого банка предел одного платежа меньше остатка основного клиента — нехватка видна у второго
        cp = (await env.gw_other.search_counterparties("Балетка"))[0].counterparty
        pay = PaymentDraftInput(from_account_id=env.labels["@acc2_byn"], counterparty_id=cp.id,
                                amount=Decimal("2500.00"), purpose="Танцевальная обувь",
                                purpose_code=env.purpose_code)  # fmt: skip
        gw, signer, other = env.gw_other, env.signer_with(env.other_tokens["sign_token"]), {"other": True}
    else:
        gw, signer, other, pay = env.gw, env.signer, {}, draft(env, amount="19000.00")
    doc = await gw.create_payment_draft(pay, idempotency_key="k-nsf-1")
    ch = await signer.request_signature_code(doc.id, doc.fingerprint)
    await signer.sign_document(doc.id, doc.fingerprint, ch.challenge_id, env.last_code(doc.id, **other))
    env.process()
    final = await gw.get_document(doc.id)
    assert final.status is DocStatus.REJECTED
    assert final.reject_reason is not None and final.reject_reason.code is BankErrorCode.INSUFFICIENT_FUNDS


async def test_precheck_counts_fee_and_shortfall_without_creating(env):
    before = await env.gw.list_documents()
    ok = await env.gw.precheck_payment(draft(env))
    assert ok.total_debit == ok.fee + Decimal("800.00")
    assert ok.available_after == ok.available - ok.total_debit
    assert ok.shortfall == Decimal("0.00")
    big = await env.gw.precheck_payment(draft(env, amount="19000.00"))
    assert big.shortfall == big.total_debit - big.available
    assert big.shortfall > 0
    after = await env.gw.list_documents()
    assert len(after) == len(before)


async def test_flag_invoice_marks_suspicious(env):
    inv = await env.gw.flag_invoice(env.labels["@inv_418"], "suspicious_content", idempotency_key="k-flag-1")
    assert "suspicious_content" in inv.flags
    await expect_error(
        env.gw_other.flag_invoice(env.labels["@inv_418"], "suspicious_content", idempotency_key="k-flag-2"),
        BankErrorCode.NOT_FOUND,
        BankErrorCode.ACCESS_DENIED,
    )


async def test_create_document_button_and_code_confirmation(env):
    from apps.common.bank import DocumentDraftInput

    req = await env.gw.create_document(
        DocumentDraftInput(type="request", details={"kind": "certificate_no_debt"}), idempotency_key="k-doc-1"
    )
    assert req.confirmation == "button"
    again = await env.gw.create_document(
        DocumentDraftInput(type="request", details={"kind": "certificate_no_debt"}), idempotency_key="k-doc-1"
    )
    assert again.id == req.id
    signed = await env.signer.sign_document(req.id, req.fingerprint, None, None)
    assert signed.status is DocStatus.SIGNED
    await expect_error(
        env.gw.create_document(
            DocumentDraftInput(type="request", details={"kind": "certificate_no_debt", "confirmation": "button"}),
            idempotency_key="k-doc-2",
        ),
        BankErrorCode.INVALID_REQUISITES,
    )
    pay = await env.gw.create_payment_draft(draft(env, amount="5.00"), idempotency_key="k-doc-3")
    assert pay.confirmation == "code"
    await expect_error(env.signer.sign_document(pay.id, pay.fingerprint, None, None), BankErrorCode.SIGNATURE_INVALID)


async def test_required_field_is_demanded_by_the_bank_itself(env):
    """Обязательное поле проверяет банк: без кода назначения платёж не создаётся, чужой код не подходит."""
    if env.purpose_code is None:
        doc = await env.gw.create_payment_draft(draft(env), idempotency_key="k-code-1")
        assert doc.fields is not None and doc.fields.purpose_code is None
        return
    bare = draft(env).model_copy(update={"purpose_code": None})
    for call in (env.gw.precheck_payment(bare), env.gw.create_payment_draft(bare, idempotency_key="k-code-2")):
        err = await expect_error(call, BankErrorCode.INVALID_REQUISITES)
        assert err.field == "purpose_code" and err.details["reason"] == "purpose_code_missing"
    odd = draft(env).model_copy(update={"purpose_code": "9999"})
    err = await expect_error(
        env.gw.create_payment_draft(odd, idempotency_key="k-code-3"), BankErrorCode.INVALID_REQUISITES
    )
    assert err.details["reason"] == "purpose_code_unknown"
    doc = await env.gw.create_payment_draft(draft(env), idempotency_key="k-code-4")
    assert doc.fields is not None and doc.fields.purpose_code == env.purpose_code
    assert doc.details["purpose_code_title"]
