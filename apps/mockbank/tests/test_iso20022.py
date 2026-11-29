"""Платёж в ISO 20022 (docs/15, раздел 4): каждый учебный платёж выгружается в pain.001 и проходит схему XSD;
только свой документ; выгрузка документ не меняет; кодов подписи в файле нет."""

from __future__ import annotations

import re

import pytest

from apps.common.iso20022 import pain001
from apps.mockbank.tests.conftest import Bank


def payments(bank: Bank, who) -> list[dict]:
    r = bank.http.get("/v1/documents", headers=who.a, params={"limit": 200})
    assert r.status_code == 200, r.text
    return [d for d in r.json()["items"] if d["type"] in pain001.EXPORTABLE and d.get("amount")]


def test_every_demo_payment_exports_and_passes_schema(bank: Bank):
    me = bank.login()
    docs = payments(bank, me) + [bank.draft(me)]
    assert len(docs) >= 5
    schemas = [pain001.SCHEMA] + ([pain001.OFFICIAL] if pain001.OFFICIAL.exists() else [])
    for doc in docs:
        r = bank.http.get(f"/v1/documents/{doc['id']}/iso20022", headers=me.a)
        assert r.status_code == 200, (doc["number"], r.text)
        assert r.headers["content-type"].startswith("application/xml")
        for schema in schemas:
            assert pain001.validate(r.content, schema) == [], (doc["number"], schema.name)
        text = r.content.decode("utf-8")
        assert f"<PmtInfId>{doc['number']}</PmtInfId>" in text
        assert doc["payer"]["unp"] in text  # УНП плательщика — PmtInf/Dbtr/Id/OrgId/Othr/Id


def test_export_does_not_change_document_and_has_no_codes(bank: Bank):
    me = bank.login()
    doc = bank.draft(me)
    ch = bank.request_code(me, doc)
    code = bank.last_code(me)
    before = bank.get_doc(me, doc["id"])
    r = bank.http.get(f"/v1/documents/{doc['id']}/iso20022", headers=me.a)
    assert r.status_code == 200
    after = bank.get_doc(me, doc["id"])
    assert before["fingerprint"] == after["fingerprint"] and before["status"] == after["status"]
    assert code not in r.content.decode("utf-8") and ch["challenge_id"] not in r.content.decode("utf-8")


@pytest.mark.security
def test_only_own_document(bank: Bank):
    me = bank.login()
    other = bank.login("second")
    doc = bank.draft(me)
    r = bank.http.get(f"/v1/documents/{doc['id']}/iso20022", headers=other.a)
    assert r.status_code in (403, 404)


def test_mapping_table_names_national_rules():
    rows = {r.element: r.rule for r in pain001.mapping(_sample())}
    assert rows["PmtInf/Dbtr/Id/OrgId/Othr/Id"] == "СПР 3.02-1-2022"
    assert rows["CdtTrfTxInf/Cdtr/Id/OrgId/Othr/Id"] == "СПР 3.02-1-2022"
    assert rows["CdtTrfTxInf/Purp/Prtry"] == "СПР 3.02-1-2022"
    assert re.search(r"учебная выгрузка", pain001.label(), re.IGNORECASE)
    assert "сертифиц" not in pain001.label().lower()


def _sample():
    from datetime import datetime
    from decimal import Decimal

    from apps.common.bank import Counterparty, Document, Payer, PaymentDraftInput

    return Document(
        id="doc_1", number="58", type="payment_order", status="DRAFT",
        fields=PaymentDraftInput(from_account_id="acc", counterparty_id="cp", amount=Decimal("800.00"),
                                 purpose="Аренда"),
        payer=Payer(account_id="acc", iban="BY97XUCB30130000000100010001", name="ИП Кравченко О. Н.", unp="191234567"),
        payee=Counterparty(id="cp", name="ИП Ковалёв С. М.", unp="991000029", iban="BY44XUCB30130000000200010001",
                           bic="XUCBBY2X", bank_name="Банк Вежа"),
        amount=Decimal("800.00"), fingerprint="fp", created_at=datetime(2026, 11, 25, 10, 0),
    )  # fmt: skip
