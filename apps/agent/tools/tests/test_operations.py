"""Операции первой волны на банке в памяти: факты с источником, вопросы вместо догадок, черновик один раз."""

from __future__ import annotations

from decimal import Decimal

from apps.agent import texts
from apps.common.bank import DocStatus
from apps.common.money import normalize_spaces


def fact_by_label(h, label_part: str):
    return [f for f in h.facts.facts if label_part in f.label]


async def test_balances_for_all_accounts_with_sources(h):
    res = await h.run("get_balances")
    assert res.status == "ok"
    avail = fact_by_label(h, "Доступно")
    assert {f.raw for f in avail} == {"4870.40", "1200.00"}
    for f in avail:
        assert f.source_step_id == "s1"
        ev = h.journal.get(f.source_event_id)
        assert ev is not None and ev.event == "bank_response"
    assert "4 870,40" in normalize_spaces(" ".join(res.summary_lines))
    assert {r["account_id"] for r in res.data_for_model["accounts"]} == {"acc_byn", "acc_usd"}


async def test_search_debit_45_yesterday(h):
    res = await h.run("search_transactions", period="вчера", amount="45", direction="debit")
    assert res.data_for_model["count"] == 1
    assert res.data_for_model["transactions"][0]["transaction_id"] == "tx_45"
    assert res.data_for_model["date_from"] == res.data_for_model["date_to"] == "2026-11-24"
    assert any("24.11.2026" in a.text for a in res.assumptions)


async def test_search_by_counterparty_name_in_any_case(h):
    res = await h.run("search_transactions", period="за квартал", query="Ковалёву")
    assert res.data_for_model["count"] >= 1
    assert all("Ковалёв" in t["counterparty"] for t in res.data_for_model["transactions"])


async def test_find_one_counterparty_is_a_fact(h):
    res = await h.run("find_counterparty", query="Ковалёву")
    assert res.status == "ok"
    assert [m["counterparty_id"] for m in res.data_for_model["matches"]] == ["cp_kovalev"]
    assert h.session.last_counterparty_id == "cp_kovalev"
    assert any(f.value == "ИП Ковалёв Сергей Михайлович" for f in h.facts.facts)


async def test_find_many_counterparties_is_a_question(h):
    res = await h.run("find_counterparty", query="Белмебель")
    assert res.status == "clarification"
    assert res.clarification is not None
    ids = [o.payload.get("counterparty_id") for o in res.clarification.options]
    assert {"cp_belmebel", "cp_belmebelservis"} <= set(ids)
    assert res.clarification.reason


async def test_find_counterparty_by_label(h):
    h.labeler.register_counterparty("ИП Ковалёв Сергей Михайлович")
    res = await h.run("find_counterparty", query="[КОНТРАГЕНТ_1]")
    assert [m["counterparty_id"] for m in res.data_for_model["matches"]] == ["cp_kovalev"]


async def test_payment_draft_created_once_on_repeat(h):
    args = dict(counterparty_id="cp_kovalev", amount="800", purpose="Оплата за аренду")
    first = await h.run("create_payment_draft", **args)
    assert first.status == "ok", first.error
    assert first.document is not None and first.document.status is DocStatus.DRAFT
    second = await h.run("create_payment_draft", **args)
    assert second.document.id == first.document.id
    docs = [
        d for d in h.bank.clients["cl_main"].documents.values() if d.fields and d.fields.counterparty_id == "cp_kovalev"
    ]
    assert len([d for d in docs if d.status is DocStatus.DRAFT]) == 1
    codes = {c.code: c.result for c in first.checks}
    assert codes["balance_with_fee"] == "passed"
    assert codes["amount_positive"] == "passed"
    after = [f for f in h.facts.facts if f.label == "Останется на счёте"]
    assert after and after[0].source == "calc" and after[0].derived_from


async def test_two_balances_have_two_names(h):
    """Круг 2, Б-17: «Останется на счёте» стояло в паспорте дважды с разными числами."""
    await h.run("create_payment_draft", counterparty_id="cp_kovalev", amount="120.00", purpose="Аренда")
    labels = [f.label for f in h.facts.facts]
    assert labels.count("Останется на счёте") == 1
    assert texts.label("balance_after_obligation") in labels or "Не хватает" in labels


async def test_insufficient_funds_no_draft_and_shortfall_named(h):
    before = len(h.bank.clients["cl_main"].documents)
    res = await h.run("create_payment_draft", counterparty_id="cp_belmebel", amount="4870.40", purpose="Оплата за ткань")
    assert res.status == "error"
    assert res.error is not None and res.error.code == "INSUFFICIENT_FUNDS"
    assert len(h.bank.clients["cl_main"].documents) == before
    short = [f for f in h.facts.facts if f.label == "Не хватает"]
    assert short and Decimal(short[0].raw) == Decimal("4.87")  # 0,1 % комиссия другого банка
    assert "4,87" in normalize_spaces(res.error.why)
    assert any(o.payload.get("amount") for o in res.error.next)


async def test_missing_amount_is_a_question_not_a_guess(h):
    before = len(h.bank.clients["cl_main"].documents)
    res = await h.run("create_payment_draft", counterparty_id="cp_kovalev", purpose="Аренда")
    assert res.status == "clarification"
    assert res.clarification.topic == "amount"
    assert any(o.payload.get("amount") == "800.00" for o in res.clarification.options)
    assert len(h.bank.clients["cl_main"].documents) == before


async def test_zero_and_negative_amount_refused(h):
    for bad in ("0", "-5"):
        res = await h.run("create_payment_draft", counterparty_id="cp_kovalev", amount=bad, purpose="Аренда")
        assert res.status == "error"
        assert res.error.code == "INVALID_REQUISITES"


async def test_status_and_reject_reason(h):
    res = await h.run("get_document_status", number="49")
    assert res.status == "ok"
    assert res.data_for_model["document"]["status"] == "REJECTED"
    assert "отклонил" in res.brief
    status = await h.run("get_document_status", counterparty_query="Ковалёву")
    assert status.data_for_model["document"]["document_id"] == "doc_executed"


async def test_unsigned_list(h):
    res = await h.run("get_document_status", only_unsigned=True)
    assert {d["document_id"] for d in res.data_for_model["documents"]} == {"doc_draft1", "doc_draft2"}


async def test_cancel_draft_and_refuse_executed(h):
    ok = await h.run("cancel_document", number="52")
    assert ok.status == "ok"
    assert h.bank.clients["cl_main"].documents["doc_draft2"].status is DocStatus.CANCELLED
    bad = await h.run("cancel_document", number="48")
    assert bad.status == "error"
    assert bad.error.code == "ALREADY_PROCESSED"
    assert "Исполнен" in bad.error.what
    assert h.bank.clients["cl_main"].documents["doc_executed"].status is DocStatus.EXECUTED


async def test_lost_create_response_is_found_by_key(h):
    h.bank.inject("create_payment_draft", "STATUS_UNKNOWN", mode="once", phase="after")
    res = await h.run("create_payment_draft", counterparty_id="cp_kovalev", amount="800", purpose="Аренда")
    assert res.status == "ok"
    drafts = [
        d
        for d in h.bank.clients["cl_main"].documents.values()
        if d.fields and d.fields.counterparty_id == "cp_kovalev" and d.status is DocStatus.DRAFT
    ]
    assert len(drafts) == 1
    calls = [name for name, _ in h.gw.calls]
    assert calls.count("create_payment_draft") == 1
    assert "list_documents" in calls
