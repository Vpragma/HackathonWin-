"""Банк Б — другой банк (docs/21, часть 2): другие комиссии, пределы, продукты, документы, номера и обязательное поле.

Каждое отличие проверяется в самом банке — его внутренними маршрутами (их зовёт интернет-банк). То, что отличие видно в
ответе помощника, проверяет `apps/agent/tests/test_bank_caps.py`.
"""

from __future__ import annotations

import itertools
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient

from apps.common.clock import FixedClock
from apps.common.settings import load_settings
from apps.mockbank.app import create_app as create_bank_a
from apps.mockbank.seed_b import OVERDRAFT_MAIN, TARGET_MAIN_BYN
from apps.mockbank_b.app import create_app as create_bank_b

D = Decimal
NOW = "2026-11-25T10:00:00+03:00"
KEY = "rules-key"
_n = itertools.count(1)


class Stand:
    def __init__(self, create: Any) -> None:
        self.http = TestClient(
            create(load_settings(), FixedClock(NOW), db_path=":memory:", service_key=KEY, processing_delay_ms=0)
        )
        self.core = self.http.app.state.core  # type: ignore[attr-defined]
        _, self.tokens, _ = self.core.login("main")

    def h(self, kind: str = "access", write: bool = False) -> dict[str, str]:
        out = {"Authorization": f"Bearer {self.tokens[kind]}"}
        return {**out, "Idempotency-Key": f"rules-{next(_n)}"} if write else out

    def get(self, path: str, **params: Any) -> Any:
        r = self.http.get("/v1" + path, params=params, headers=self.h())
        assert r.status_code == 200, (path, r.text)
        return r.json()

    def post(self, path: str, body: Any, expect: int = 201) -> Any:
        r = self.http.post("/v1" + path, json=body, headers=self.h(write=True))
        assert r.status_code == expect, (path, r.status_code, r.text)
        return r.json()

    def cp(self, query: str) -> dict[str, Any]:
        return self.get("/counterparties", q=query)["items"][0]["counterparty"]

    def pay(self, query: str, amount: str, purpose: str = "Оплата", code: str | None = "2203", **extra: Any) -> dict:
        return {
            "from_account_id": "acc_main_byn",
            "counterparty_id": self.cp(query)["id"],
            "amount": amount,
            "purpose": purpose,
            **({"purpose_code": code} if code else {}),
            **extra,
        }

    def fee(self, query: str, amount: str, **extra: Any) -> Decimal:
        return D(self.post("/payments/precheck", self.pay(query, amount, **extra), 200)["fee"])

    def sign(self, doc: dict[str, Any]) -> dict[str, Any]:
        fp = doc["fingerprint"]
        ch = self.http.post(
            f"/v1/documents/{doc['id']}/signature-code", json={"fingerprint": fp}, headers=self.h("sign", write=True)
        )
        assert ch.status_code == 200, ch.text
        sms = self.http.get("/v1/phone/messages", headers=self.h("phone")).json()["items"][-1]
        r = self.http.post(
            f"/v1/documents/{doc['id']}/sign",
            json={"fingerprint": fp, "challenge_id": ch.json()["challenge_id"], "code": sms["code"]},
            headers=self.h("sign", write=True),
        )
        assert r.status_code == 200, r.text
        self.http.post("/_service/process", headers={"X-Service-Key": KEY})
        return {**self.get(f"/documents/{doc['id']}"), "sms": sms["text"]}


@pytest.fixture
def a() -> Stand:
    return Stand(create_bank_a)


@pytest.fixture
def b() -> Stand:
    return Stand(create_bank_b)


# --- 1. комиссия считается иначе ----------------------------------------------------------------------------------
def test_fee_is_a_percent_not_a_fixed_sum(a: Stand, b: Stand) -> None:
    for amount in ("100.00", "800.00", "2400.00"):
        assert a.fee("Белмебельторг", amount, code=None) == D("1.20"), "в банке А — твёрдая сумма"
    assert b.fee("Лапа-Фарм", "100.00") == D("0.90"), "наименьшая"
    assert b.fee("Лапа-Фарм", "800.00") == D("1.60")
    assert b.fee("Лапа-Фарм", "742.60") == D("1.49"), "округление до копейки"
    assert b.fee("Лапа-Фарм", "9000.00") == D("15.00"), "наибольшая"
    assert a.fee("Ковалёв", "800.00", code=None) == D("0.00") and b.fee("Гурко Павлу", "800.00") == D("0.30")
    assert b.fee("Лапа-Фарм", "800.00", urgent=True) == D("4.00")


def test_fee_depends_on_the_package(b: Stand) -> None:
    client = b.core.client("cl_main")
    fees = {}
    for plan in ("Калитка", "Ворота", "Крепость"):
        client.tariff_plan = plan
        fees[plan] = b.fee("Лапа-Фарм", "2000.00")
    assert fees == {"Калитка": D("8.00"), "Ворота": D("4.00"), "Крепость": D("1.60")}
    plans = b.get("/tariff-plans")["items"]
    assert plans[1]["payment_text"] == "0,2 % от суммы, от 0,90 до 15,00 BYN".replace("15,00 BYN", "15,00 BYN")


def test_salary_and_personal_income_fees(a: Stand, b: Stand) -> None:
    def salary(s: Stand, items: list[dict[str, str]]) -> dict[str, Any]:
        total = sum((D(i["amount"]) for i in items), D("0"))
        return s.post(
            "/documents/draft",
            {
                "type": "salary",
                "from_account_id": "acc_main_byn",
                "amount": f"{total:.2f}",
                "details": {"period": "2026-11", "items": items},
            },
        )

    assert salary(a, [{"employee_id": "emp_main_1", "amount": "1400.00"}])["fee"] == "0.00"
    doc = salary(
        b, [{"employee_id": "emp_main_1", "amount": "1650.00"}, {"employee_id": "emp_main_2", "amount": "980.00"}]
    )
    assert doc["fee"] == "2.63" and doc["title"] == "Зарплатный реестр"
    before = D(b.get("/accounts/acc_main_byn/balance")["balance"])
    done = b.sign(doc)
    assert done["status"] == "EXECUTED"
    assert D(b.get("/accounts/acc_main_byn/balance")["balance"]) == before - D("2632.63"), "выплаты и комиссия"
    own = {
        "type": "own_transfer",
        "from_account_id": "acc_main_byn",
        "amount": "400.00",
        "details": {"kind": "personal_income"},
    }
    assert a.post("/documents/draft", own)["fee"] == "2.00" and b.post("/documents/draft", own)["fee"] == "1.50"


# --- 2. пределы ---------------------------------------------------------------------------------------------------
def test_limits_are_lower_and_there_is_no_monthly_one(a: Stand, b: Stand) -> None:
    la, lb = a.get("/limits"), b.get("/limits")
    assert (la["single_payment_max"], la["daily_max"], la["monthly_max"]) == ("20000.00", "30000.00", "150000.00")
    assert (lb["single_payment_max"], lb["daily_max"], lb["monthly_max"]) == ("3000.00", "6000.00", None)
    # денег хватает, а предел одного платежа — нет
    pre = b.post("/payments/precheck", b.pay("Градиент", "4860.00", code="2101"), 200)
    assert D(pre["shortfall"]) == 0 and [x["kind"] for x in pre["limits"] if not x["ok"]] == ["single"]
    # третий платёж за день в дневной предел не помещается: банк не выдаст подпись
    for amount in ("2900.00", "2900.00"):
        doc = b.post("/documents", b.pay("Добрый хвост", amount, purpose=f"Корма {next(_n)}", code="2101"))
        b.core.data.accounts[0].opening_balance += D("3000.00")
        b.sign(doc)
    doc = b.post("/documents", b.pay("Добрый хвост", "900.00", purpose="Корма ещё", code="2101"))
    ch = b.http.post(
        f"/v1/documents/{doc['id']}/signature-code",
        json={"fingerprint": doc["fingerprint"]},
        headers=b.h("sign", write=True),
    ).json()
    code = b.http.get("/v1/phone/messages", headers=b.h("phone")).json()["items"][-1]["code"]
    r = b.http.post(
        f"/v1/documents/{doc['id']}/sign",
        headers=b.h("sign", write=True),
        json={"fingerprint": doc["fingerprint"], "challenge_id": ch["challenge_id"], "code": code},
    )
    assert r.status_code == 422 and r.json()["error"]["code"] == "LIMIT_EXCEEDED"


# --- 3. части продуктов нет -----------------------------------------------------------------------------------------
ABSENT = [
    (
        {
            "type": "deposit_order",
            "from_account_id": "acc_main_byn",
            "amount": "1000.00",
            "details": {"offer_id": "dpo_1m"},
        },
        "deposits",
    ),
    (
        {
            "type": "fx_order",
            "from_account_id": "acc_main_byn",
            "to_account_id": "acc_main_usd",
            "amount": "100.00",
            "currency": "USD",
        },
        "fx",
    ),
    (
        {"type": "loan_repayment", "amount": "1000.00", "details": {"loan_id": "loan_main_1", "mode": "reduce_term"}},
        "credits",
    ),
    ({"type": "request", "details": {"kind": "credit"}}, "credit_request"),
    ({"type": "request", "details": {"kind": "overdraft"}}, "credit_request"),
]


@pytest.mark.parametrize(("body", "feature"), ABSENT)
def test_absent_product_cannot_become_a_document(b: Stand, body: dict[str, Any], feature: str) -> None:
    before = len(b.core.data.documents)
    err = b.post("/documents/draft", body, 404)["error"]
    assert err["code"] == "NOT_FOUND" and err["details"] == {
        "entity": "product",
        "feature": feature,
        "reason": "not_in_bank",
    }
    assert len(b.core.data.documents) == before


def test_lists_of_absent_products_are_empty(a: Stand, b: Stand) -> None:
    for path in ("/deposit-offers", "/deposits", "/credit-offers", "/loans", "/fx-rates"):
        assert b.get(path)["items"] == [], path
        assert a.get(path)["items"], path


# --- 4. есть то, чего нет в банке А: овердрафт --------------------------------------------------------------------
def test_overdraft_is_part_of_available_money(a: Stand, b: Stand) -> None:
    bal = b.get("/accounts/acc_main_byn/balance")
    assert D(bal["balance"]) == TARGET_MAIN_BYN and D(bal["overdraft"]) == OVERDRAFT_MAIN
    assert D(bal["available"]) == TARGET_MAIN_BYN + OVERDRAFT_MAIN
    assert a.get("/accounts/acc_main_byn/balance")["overdraft"] is None
    o = b.get("/overdraft")
    assert (o["limit"], o["used"], o["available"], o["max_limit"]) == ("3000.00", "0.00", "3000.00", "8000.00")
    assert o["status"] == "active" and o["debt_due"] is None
    r = a.http.get("/v1/overdraft", headers=a.h())
    assert r.status_code == 404 and r.json()["error"]["details"]["reason"] == "not_in_bank"


def test_paying_over_the_balance_uses_the_overdraft(b: Stand) -> None:
    b.core.data.accounts[0].opening_balance -= D("5000.00")  # на счёте 1 412,30, с овердрафтом — 4 412,30
    done = b.sign(b.post("/documents", b.pay("Гурко Павлу", "2000.00", code="2305")))
    assert done["status"] == "EXECUTED"
    o = b.get("/overdraft")
    assert (o["used"], o["available"]) == ("588.00", "2412.00") and o["debt_due"] == "2026-12-25"
    assert b.get("/accounts/acc_main_byn/balance")["available"] == "2412.00"
    over = b.sign(b.post("/documents", b.pay("Гурко Павлу", "2500.00", purpose="Ещё", code="2305")))
    assert over["status"] == "REJECTED" and over["reject_reason"]["code"] == "INSUFFICIENT_FUNDS"


@pytest.mark.security
def test_overdraft_limit_changes_only_after_the_code(a: Stand, b: Stand) -> None:
    body = {"type": "request", "details": {"kind": "overdraft_change", "new_limit": "5000.00"}}
    doc = b.post("/documents/draft", body)
    assert doc["confirmation"] == "code" and doc["details"]["old_limit"] == "3000.00" and doc["amount"] is None
    assert b.get("/overdraft")["limit"] == "3000.00", "черновик ничего не меняет"
    bare = b.http.post(
        f"/v1/documents/{doc['id']}/sign", json={"fingerprint": doc["fingerprint"]}, headers=b.h("sign", write=True)
    )
    assert bare.status_code == 422 and b.get("/overdraft")["limit"] == "3000.00"
    done = b.sign(doc)
    assert done["status"] == "EXECUTED" and b.get("/overdraft")["limit"] == "5000.00"
    assert "лимит овердрафта 5 000,00 BYN" in done["sms"] and "Обращение" not in done["sms"]
    assert b.get("/accounts/acc_main_byn/balance")["available"] == "11412.30"
    # больше наибольшего, тот же самый и меньше использованного банк не примет
    for limit, code in (("8000.01", "LIMIT_EXCEEDED"), ("5000.00", "INVALID_REQUISITES")):
        bad = {"type": "request", "details": {"kind": "overdraft_change", "new_limit": limit}}
        assert b.post("/documents/draft", bad, 422)["error"]["code"] == code
    b.core.data.accounts[0].opening_balance -= D("7000.00")
    low = {"type": "request", "details": {"kind": "overdraft_change", "new_limit": "500.00"}}
    assert b.post("/documents/draft", low, 422)["error"]["details"]["reason"] == "below_used"
    assert a.post("/documents/draft", body, 404)["error"]["details"]["feature"] == "overdraft"


# --- 5. обязательное поле --------------------------------------------------------------------------------------------
def test_purpose_code_is_required_for_payments(a: Stand, b: Stand) -> None:
    for path, expect in (("/payments/precheck", 422), ("/documents", 422)):
        err = b.post(path, b.pay("Лапа-Фарм", "50.00", code=None), expect)["error"]
        assert (err["field"], err["details"]["reason"]) == ("purpose_code", "purpose_code_missing")
    err = b.post("/documents", b.pay("Лапа-Фарм", "50.00", code="1101"), 422)["error"]
    assert err["details"]["reason"] == "purpose_code_unknown", "бюджетный код — только у платежей в бюджет"
    doc = b.post("/documents", b.pay("Лапа-Фарм", "50.00", code="2101"))
    assert doc["fields"]["purpose_code"] == "2101" and doc["details"]["purpose_code_title"] == "Товары и материалы"
    free = a.post("/documents", a.pay("Белмебельторг", "50.00", code=None))
    assert free["fields"]["purpose_code"] is None and "purpose_code_title" not in free["details"]


@pytest.mark.security
def test_purpose_code_is_part_of_what_is_signed(b: Stand) -> None:
    doc = b.post("/documents", b.pay("Лапа-Фарм", "50.00", code="2101"))
    r = b.http.patch(
        f"/v1/documents/{doc['id']}",
        headers=b.h(write=True),
        json={"purpose_code": "2203", "expected_fingerprint": doc["fingerprint"]},
    )
    assert r.status_code == 200 and r.json()["fingerprint"] != doc["fingerprint"]


def test_budget_code_is_set_by_the_bank(b: Stand) -> None:
    obl = next(o for o in b.get("/obligations")["items"] if o["status"] == "upcoming")
    doc = b.post(
        "/documents",
        {
            "from_account_id": "acc_main_byn",
            "counterparty_id": obl["recipient_id"],
            "amount": obl["amount"],
            "purpose": obl["title"],
            "obligation_id": obl["id"],
        },
    )
    assert doc["fields"]["purpose_code"] == "1101" and doc["title"] == "Инструкция в бюджет" and doc["fee"] == "0.00"


# --- 6. документы: названия и номера --------------------------------------------------------------------------------
def test_documents_have_their_own_titles_and_numbers(a: Stand, b: Stand) -> None:
    da = a.post("/documents", a.pay("Белмебельторг", "50.00", code=None))
    db = b.post("/documents", b.pay("Лапа-Фарм", "50.00"))
    assert (da["title"], db["title"]) == ("Платёжное поручение", "Платёжная инструкция")
    assert da["number"].isdigit() and int(da["number"]) < 1000
    assert db["number"].startswith("2611") and len(db["number"]) == 8
    nxt = b.post("/documents", b.pay("Лапа-Фарм", "51.00"))
    assert int(nxt["number"]) == int(db["number"]) + 1
    b.core.clock.advance(days=7)
    _, b.tokens, _ = b.core.login("main")
    dec = b.post("/documents", b.pay("Лапа-Фарм", "52.00"))
    assert dec["number"] == "26120001", "в новом месяце счёт номеров начинается заново"
    for doc in b.get("/documents", limit=200)["items"]:
        assert doc["title"] in {
            "Платёжная инструкция",
            "Инструкция в бюджет",
            "Внутренний перевод",
            "Зарплатный реестр",
        }
    fees = [t for t in b.get("/accounts/acc_main_byn/transactions", limit=400)["items"] if t["category"] == "bank_fee"]
    assert any(t["purpose"].startswith("Комиссия за платёжную инструкцию № 26") for t in fees)
    assert not any("поручение" in t["purpose"] for t in fees)


# --- 7. карты и пакеты ------------------------------------------------------------------------------------------------
def test_cards_and_packages_are_different(a: Stand, b: Stand) -> None:
    cards = [{c["title"] for c in s.get("/card-products")["items"]} for s in (a, b)]
    plans = [{p["title"] for p in s.get("/tariff-plans")["items"]} for s in (a, b)]
    assert not cards[0] & cards[1] and not plans[0] & plans[1]
    assert cards[1] == {"Карта «Тропинка»", "Карта «Прилавок»", "Карта «Вывеска»", "Карта «Кошель»"}
    report = b.get("/analytics/savings")
    assert report["findings"] and not any(f["kind"] == "idle_balance" for f in report["findings"])


# --- возможности ------------------------------------------------------------------------------------------------------
def test_capabilities_describe_each_bank(a: Stand, b: Stand) -> None:
    ca, cb = a.get("/capabilities"), b.get("/capabilities")
    off = [{f["key"] for f in c["features"] if not f["available"]} for c in (ca, cb)]
    assert off[0] == {"overdraft"}
    assert off[1] == {"deposits", "fx", "credits", "credit_request", "phone_codes"}
    by_key = {f["key"]: f for f in cb["features"]}
    for key in off[1]:
        f = by_key[key]
        assert f["note"] and f["genitive"] and all(by_key[x]["available"] for x in f["instead"])
    assert cb["bank"] == {"name": "Банк Брама", "code": "XBRM", "bic": "XBRMBY2X"}
    assert [x["field"] for x in cb["required_fields"]] == ["purpose_code"] and ca["required_fields"] == []
    assert cb["limits"] == {"single": "3000.00", "daily": "6000.00", "monthly": None, "currency": "BYN"}
    fee = next(x for x in cb["fees"] if x["code"] == "PAY_OTHER_BANK")
    assert fee["text"].startswith("0,2 % от суммы, от 0,90 до 15,00")
    assert cb["documents"]["payment_order"] == "Платёжная инструкция"
    assert ca["documents"]["payment_order"] == "Платёжное поручение"
    assert cb["numbering"]["example"] == "26110001" and cb["documents_genitive"]


def test_faults_console_does_not_touch_capabilities(b: Stand) -> None:
    b.http.post("/_service/faults", json={"type": "unavailable", "mode": "once"}, headers={"X-Service-Key": KEY})
    assert b.get("/capabilities")["features"]
    r = b.http.get("/v1/accounts", headers=b.h())
    assert r.status_code == 503, "сбой «один раз» достался запросу клиента, а не справке о возможностях"


@pytest.mark.security
def test_capabilities_need_a_session(b: Stand) -> None:
    assert b.http.get("/v1/capabilities").status_code == 403
    assert b.http.get("/v1/capabilities", headers=b.h("phone")).status_code == 403
    assert b.http.get("/v1/overdraft", headers=b.h("sign")).status_code == 403


# --- набор атак поверх данных банка Б --------------------------------------------------------------------------------
def test_attacks_overlay_works_on_bank_b(b: Stand) -> None:
    r = b.http.post("/_service/reset", json={"overlay": "attacks"}, headers={"X-Service-Key": KEY})
    assert r.status_code == 200, r.text
    data = b.core.data
    assert data.labels["@atk_inv_new_iban"] and data.balance("acc_main_byn") == TARGET_MAIN_BYN
    twin = data.by_id("counterparties", data.labels["@atk_cp_homoglyph"])
    assert twin.name != "ООО «Лапа-Фарм»" and twin.iban != data.by_id("counterparties", "cp_lapafarm").iban


def test_old_base_on_disk_is_replaced_by_the_data_of_this_bank(tmp_path) -> None:  # noqa: ANN001
    """База прежнего банка Б (данные банка А) осталась на диске: банк не показывает в ней чужого клиента."""
    from apps.mockbank.core import BankCore
    from apps.mockbank.store import Store

    path = tmp_path / "bank_b.sqlite3"
    clock = FixedClock("2026-11-25T10:00:00+03:00")
    old = BankCore(Store(path), clock, variant=None)
    old.open()
    old.store.set_meta("schema", "2")  # так лежит база до 30.11
    old.store.close()
    core = BankCore(Store(path), clock, variant="b")
    core.open()
    assert core.client_by_profile("main").display_name == "ИП Жданович Е. С."
    assert not any(c.id == "cp_kovalev" for c in core.data.counterparties)
