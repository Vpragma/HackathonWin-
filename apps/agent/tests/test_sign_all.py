"""«Ждут подписи»: у каждого документа — своё «останется», а сколько после всех — строкой над списком (круг 3, А10)."""

# ruff: noqa: E501  — длинные строки: фразы

from __future__ import annotations

from datetime import datetime
from decimal import Decimal as D
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from apps.agent import sign_all, texts
from apps.agent.admin.tests.test_button_chains import Talk
from apps.agent.admin.tests.test_button_chains_b import SiteB
from apps.common.bank import Account, Balance, FraudHold
from apps.common.clock import MINSK
from apps.common.money import format_money

NOW = datetime(2026, 12, 1, 10)


class Doc:
    """То, что нужно от документа банка: вид, сумма, плата, счёт."""

    def __init__(self, type="payment_order", amount="100.00", fee="1.20", account="acc_1", hold=None, total=None):
        self.type, self.fraud_hold = type, hold
        self.amount = D(amount) if amount is not None else None
        self.fee = D(fee) if fee is not None else None
        self.total_debit = D(total) if total else (self.amount + (self.fee or D(0)) if self.amount is not None else None)
        self.payer = SimpleNamespace(account_id=account) if account else None


def account(id="acc_1", title="Расчётный счёт BYN", currency="BYN", default=True):
    return Account(id=id, kind="current", title=title, iban="BY20XBRM30130000000000010001", currency=currency, is_default=default)


def balance(id="acc_1", available="1000.00", overdraft=None, currency="BYN"):
    return Balance(account_id=id, currency=currency, balance=D(available), available=D(available), overdraft=overdraft and D(overdraft), as_of=NOW)


def lines(docs, *accounts, **balances):
    found = sign_all.totals(docs, list(accounts), balances)
    return [sign_all.line(x, named=len(found) > 1) for x in found]


def test_sum_of_all_debits_with_fees():
    assert lines([Doc(), Doc(amount="20.90", fee="0.60")], account(), acc_1=balance()) == [
        {"text": texts.t("sign_all.after", after=format_money(D("877.30"), "BYN")), "tone": "calm"}
    ]


@pytest.mark.parametrize(("doc", "spent"), [
    (Doc("payment_schedule"), "0.00"),
    (Doc("payment_template"), "0.00"),
    (Doc("invoice_issue"), "0.00"),
    (Doc("card_action", amount=None, fee="0.00"), "0.00"),
    (Doc("request", amount=None, fee="5.00"), "5.00"),  # справка: суммы нет, плата есть
    (Doc("fx_order", amount="200.00", fee="0.00"), "200.00"),
    (Doc("salary", amount="900.00", fee="2.00"), "902.00"),
])  # fmt: skip
def test_what_each_kind_takes(doc, spent):
    assert sign_all.cost(doc) == D(spent)


def test_paused_by_the_bank_is_not_counted():
    assert sign_all.totals([Doc(hold=object()), Doc()], [account()], {"acc_1": balance()})[0].documents == 1


def test_not_enough_is_said_with_the_number():
    out = lines([Doc(amount="700.00"), Doc(amount="500.00")], account(), acc_1=balance(available="1000.00"))
    assert out == [{"text": texts.t("sign_all.short", short=format_money(D("202.40"), "BYN")), "tone": "warn"}]


@pytest.mark.parametrize(("amount", "key", "value"), [("100.00", "own", "297.60"), ("500.00", "debt", "102.40")])
def test_overdraft_is_not_own_money(amount, key, value):
    out = lines([Doc(amount=amount), Doc(amount="100.00")], account(), acc_1=balance(available="1500.00", overdraft="1000.00"))
    name = {"own": "own", "debt": "debt"}[key]
    assert out == [{"text": texts.t(f"sign_all.{key}", **{name: format_money(D(value), "BYN")}), "tone": "warn" if key == "debt" else "calm"}]


def test_two_accounts_are_named():
    usd = account("acc_2", "Валютный счёт USD", "USD", default=False)
    out = lines([Doc(), Doc(), Doc("fx_order", amount="50.00", fee="0.00", account="acc_2")], account(), usd, acc_1=balance(), acc_2=balance("acc_2", "80.00", currency="USD"))
    assert len(out) == 2 and "Расчётный счёт BYN" in out[0]["text"] and "Валютный счёт USD" in out[1]["text"]
    assert format_money(D("30.00"), "USD") in out[1]["text"]


# --- настоящие банки, гость сайта ---------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def both(tmp_path_factory):
    site = SiteB(tmp_path_factory.mktemp("signall"))
    site.bank_a = TestClient(site.banks["a"])
    with site.client:
        yield site


def talk(site: SiteB, bank: str) -> Talk:
    got = (site.bank_a if bank == "a" else site.bank_client).post("/v1/auth/guest-login", json={}).json()
    return Talk(site, got["access_token"], bank="b" if bank == "b" else "")


def call(site: SiteB, t: Talk, bank: str, path: str) -> dict:
    r = site.client.get(f"/v1{path}", headers={"Authorization": f"Bearer {t.token}", **({"X-Bank": "b"} if bank == "b" else {})})
    assert r.status_code == 200, (path, r.status_code, r.text[:200])
    return r.json()


def rest(checks: dict) -> list[str]:
    """Что карточка покажет как «Останется на счёте»: первый денежный факт со словом «остан» (SignatureCard.tsx)."""
    return [f["raw"] for f in checks["facts"] if f["kind"] == "money" and "остан" in f["label"].lower()]


WHO = {"a": ("ковалёву", "савицкому олегу"), "b": ("нить-связи", "лапа-фарм")}


@pytest.mark.parametrize("bank", ["a", "b"])
def test_each_document_of_one_phrase_has_its_own_rest(both, bank):
    """«переведи 100 себе и 50 ковалёву»: две карточки — два разных «останется», а не одно на двоих."""
    t = talk(both, bank)
    answer = t.send(f"переведи 100 себе на карту и 50 {WHO[bank][0]} за услуги")
    cards = answer["pending_actions"] or [answer["pending_action"]]
    if len(cards) < 2:
        pytest.skip("этот банк готовит такие просьбы по одной")
    shown = [rest(call(both, t, bank, f"/documents/{c['document_id']}/checks")) for c in cards]
    assert all(shown) and len({s[0] for s in shown}) == 2, shown


@pytest.mark.parametrize("bank", ["a", "b"])
def test_the_line_over_the_list_is_the_balance_minus_everything(both, bank):
    t = talk(both, bank)
    before = call(both, t, bank, "/to-sign")["documents"]  # у гостя уже есть неподписанные из его истории
    made = []
    for who, amount in zip(WHO[bank], ("40", "30"), strict=True):
        answer = t.send(f"заплати {who} {amount} рублей за услуги")
        while answer["kind"] == "clarification" and answer["options"]:
            answer = t.press(answer["options"][0]["id"])
        assert answer["kind"] == "confirmation_required", answer["summary"]
        made.append(answer["pending_action"]["document_id"])
        t.sid = None
    got = call(both, t, bank, "/to-sign")
    bank_client = both.bank_a if bank == "a" else both.bank_client
    head = {"Authorization": f"Bearer {t.token}"}
    docs = [d for d in bank_client.get("/v1/documents", params={"limit": 200}, headers=head).json()["items"] if d["status"] in ("DRAFT", "AWAITING_SIGNATURE") and not d.get("fraud_hold")]
    spent = sum((D(d["total_debit"]) for d in docs if d.get("total_debit") and d["type"] in sign_all.DEBITS), D(0))
    accounts = bank_client.get("/v1/accounts", headers=head).json()["items"]
    main = next(a for a in accounts if a["is_default"])
    bal = bank_client.get(f"/v1/accounts/{main['id']}/balance", headers=head).json()
    left = D(bal["available"]) - spent - D(bal.get("overdraft") or "0")
    assert got["documents"] == before + 2 and len(got["lines"]) == 1
    assert format_money(abs(left), "BYN") in got["lines"][0]["text"], (got, left)


@pytest.mark.security
def test_only_the_clients_own_pass_opens_it(svc):
    assert svc.client.get("/v1/to-sign").status_code == 401
    assert svc.client.get("/v1/to-sign", headers=svc.auth(svc.main.sign_token)).status_code == 401


def test_one_document_needs_no_line(svc):
    """Один документ — его остаток на карточке, второй строки не нужно; два — строка есть."""
    head = svc.auth(svc.main.access_token)
    docs = svc.bank.clients["cl_main"].documents
    docs.clear()
    svc.chat("Заплати Ковалёву 40 за аренду")
    assert svc.client.get("/v1/to-sign", headers=head).json() == {"documents": 1, "lines": []}
    first = next(iter(docs.values()))
    docs["doc_copy"] = first.model_copy(update={"id": "doc_copy", "number": "99"})
    got = svc.client.get("/v1/to-sign", headers=head).json()
    spent = sum((sign_all.cost(d) for d in docs.values()), D(0))
    assert got["documents"] == 2
    assert got["lines"] == [{"text": texts.t("sign_all.after", after=format_money(D("4870.40") - spent, "BYN")), "tone": "calm"}]


# --- карта: что делаем и с какой картой (А13) ------------------------------------------------------------------------------------
@pytest.mark.parametrize("bank", ["a", "b"])
def test_cancel_question_names_the_deed_and_the_card(both, bank):
    """«Отменить все документы: 3?» — «Действие с картой» трижды: блокировка это или лимит, было не понять."""
    t = talk(both, bank)
    t.send("заблокируй карту")
    t.send("поставь лимит по карте 500 в день")
    labels = " | ".join(o["label"] for o in t.send("отмени все")["options"]).replace(" ", " ")
    assert "Блокировка карты ••" in labels and "Лимит карты ••" in labels and "500,00 BYN в день" in labels
    assert "Действие с картой" not in labels and "Распоряжение" not in labels


# --- паспорт: с чего началось дело (А29) ------------------------------------------------------------------------------------------
@pytest.mark.parametrize("bank", ["a", "b"])
def test_words_of_the_deed_start_with_the_request_not_with_a_button(both, bank):
    """Шёл через кнопки — в паспорте была только надпись последней: «Услуги связи… — как в прошлый раз»."""
    t = talk(both, bank)
    answer, pressed = t.send("заплати 300"), []
    while answer["kind"] == "clarification" and len(pressed) < 5:
        option = next(o for o in answer["options"] if o["payload"].get("action") not in ("write", "other", "restart"))
        pressed.append(option["label"])
        answer = t.press(option["id"])
    assert answer["kind"] == "confirmation_required" and pressed, answer["summary"]
    got = call(both, t, bank, f"/chat/turns/{answer['trace_id']}/words")
    plain = [x.replace(" ", " ") for x in pressed]
    assert got["asked"] == "заплати 300" and [x.replace(" ", " ") for x in got["answers"]] == plain
    assert got["text"].replace(" ", " ") == plain[-1]


# --- «Ответьте на вопрос в карточке» — и карточка рядом (А37) ------------------------------------------------------------------
def test_status_of_an_unsigned_document_opens_its_card(svc):
    made = svc.chat("Заплати Ковалёву 40 за аренду")["pending_action"]
    answer = svc.chat(f"что с документом № {made['document_number']}")
    assert answer["kind"] == "answer" and made["document_number"] in answer["summary"]
    assert answer["view"]["link_url"] == f"/sign?doc={made['document_id']}"
    assert answer["view"]["link_label"] == f"Открыть карточку № {made['document_number']}"


def test_status_of_a_paused_document_opens_its_card(svc):
    made = svc.chat("Заплати Ковалёву 40 за аренду")["pending_action"]
    doc = svc.bank.clients["cl_main"].documents[made["document_id"]]
    held = FraudHold(signals=["new_payee"], set_at=datetime(2026, 11, 25, 10, tzinfo=MINSK), pause_s=60, seconds_left=60)
    svc.bank.clients["cl_main"].documents[doc.id] = doc.model_copy(update={"fraud_hold": held})
    answer = svc.chat(f"что с документом № {made['document_number']}")
    assert texts.t("doc_status.HOLD.hint") in answer["summary"] + " ".join(answer["view"].get("more_text", []))
    assert answer["view"]["link_url"] == f"/sign?doc={doc.id}"


def test_status_of_a_finished_document_needs_no_card(svc):
    made = svc.chat("Заплати Ковалёву 40 за аренду")["pending_action"]
    svc.chat(f"Отмени черновик № {made['document_number']}")
    answer = svc.chat(f"что с документом № {made['document_number']}")
    assert answer["kind"] == "answer" and not (answer["view"] or {}).get("link_url")
