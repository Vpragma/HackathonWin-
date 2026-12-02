"""Чужие данные по номеру (запись 02.12 08:15, п. 3; отчёт тестировщика 19:00): два посетителя сайта — посетитель Б не
читает, не меняет, не отменяет, не ставит на паузу и не подписывает документ посетителя А, подставив его номер в запрос.
«Вежа» и «Брама»; банк из ТЗ — `apps/mockbank_tz/tests/test_foreign_visitor.py`."""

# ruff: noqa: E501

from __future__ import annotations

from typing import Any

import pytest

from apps.mockbank.tests.test_guest_isolation import Bank

pytestmark = pytest.mark.security


def draft_of(bank: Bank, who: dict[str, Any]) -> dict[str, Any]:
    a = who["access_token"]
    seen = bank.seen(a)
    account = next(x for x in seen["/accounts"]["items"] if x["is_default"])
    payee = next(x["counterparty"] for x in seen["/counterparties?q=&limit=100"]["items"] if x["counterparty"]["kind"] in ("legal", "individual_entrepreneur"))
    code = {"purpose_code": "2203"} if bank.bank == "b" else {}
    r = bank.post(a, "/documents", {"from_account_id": account["id"], "counterparty_id": payee["id"], "amount": "12.34", "purpose": "чужой черновик", **code})
    assert r.status_code == 201, r.text
    return r.json()


@pytest.mark.parametrize("name", ["a", "b"])
def test_visitor_cannot_touch_another_visitors_document(name):
    bank = Bank(name)
    try:
        one, two = bank.guest(7), bank.guest(8)
        doc = draft_of(bank, one)
        did, mine = doc["id"], {"Authorization": f"Bearer {one['access_token']}"}
        before = bank.http.get(f"/v1/documents/{did}", headers=mine).json()
        reads = [f"/v1/documents/{did}", f"/v1/documents/{did}/certificate", f"/v1/documents/{did}/iso20022", f"/v1/documents/{did}/order.pdf"]
        for token in (two["access_token"], two["sign_token"]):
            for path in reads:
                r = bank.http.get(path, headers={"Authorization": f"Bearer {token}"})
                assert r.status_code in (401, 403, 404, 422), (path, r.status_code)
        r = bank.http.patch(f"/v1/documents/{did}", json={"amount": "999.00"}, headers={"Authorization": f"Bearer {two['access_token']}", "If-Match": before.get("fingerprint", "x")})
        assert r.status_code >= 400, r.text
        writes = {
            "cancel": (two["access_token"], {"reason": "чужой"}),
            "fraud-hold": (two["access_token"], {"signals": ["x"]}),
            "fraud-hold/acknowledge": (two["access_token"], {}),
            "signature-code": (two["sign_token"], {"fingerprint": before.get("fingerprint")}),
            "sign": (two["sign_token"], {"fingerprint": before.get("fingerprint"), "code": "000000"}),
        }
        for action, (token, body) in writes.items():
            r = bank.post(token, f"/documents/{did}/{action}", body)
            assert r.status_code >= 400, (action, r.status_code, r.text)
        after = bank.http.get(f"/v1/documents/{did}", headers=mine).json()
        assert after == before  # у хозяина документ тот же: ни суммы, ни статуса чужой не поменял
        assert all(d["id"] != did for d in bank.seen(two["access_token"])["/documents?limit=100"]["items"])
    finally:
        bank.close()
