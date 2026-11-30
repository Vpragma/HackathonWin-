"""Круг проверяющих 2 (30.11): повтор, двойная оплата, овердрафт, реестры, сумма человека — на обоих банках, как на сайте.

Снимки проверяющих — п. 50, 51, 54, 55 (А) и 2, 10, 13, 14, 18 (Б). Здесь каждая жалоба повторена словами человека.
"""

# ruff: noqa: E501  — длинные строки: живая речь и тексты

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from apps.agent.admin.tests.test_button_chains import Talk
from apps.agent.app import create_app as create_agent
from apps.agent.gateway.payee_registry import LocalPayeeRegistry
from apps.agent.llm.stub import StubProvider
from apps.agent.tools.wave2.common import rest_text
from apps.common.clock import FixedClock
from apps.common.settings import load_settings
from apps.mockbank.app import create_app as create_bank_a
from apps.mockbank_b.app import create_app as create_bank_b

PASSWORD = "only-for-this-test-3"  # noqa: S105 — пароль придуман для теста
NOW = "2026-11-30T12:00:00+03:00"
BOTH = pytest.mark.parametrize("bank", ["a", "b"])
LANDLORD = {"a": "Ковалёву", "b": "Гурко Павлу"}
TELECOM = {"a": "связь-онлайн", "b": "нить-связи"}


class Both:
    """Сайт с двумя банками; в каждый входит гость."""

    def __init__(self, tmp: Any) -> None:
        clock = FixedClock(NOW)
        public = {"HW_PUBLIC": True, "HW_GUESTS_OPEN": True, "HW_PASSWORD_CLIENT": PASSWORD, "HW_PASSWORD_ADMIN": PASSWORD,
                  "HW_GUESTS_MAX": 500, "HW_PUBLIC_GUEST_LOGINS_PER_HOUR": 100000}  # fmt: skip
        banks = load_settings(HW_DATA_DIR=str(tmp / "banks"), **public)
        self.banks = {k: create(banks, clock, db_path=":memory:", service_key="k", processing_delay_ms=0)
                      for k, create in (("a", create_bank_a), ("b", create_bank_b))}  # fmt: skip
        settings = load_settings(HW_DATA_DIR=str(tmp / "agent"), AGENT_BANK_ADAPTER="a", AGENT_BANK_URL="http://a.test",
                                 AGENT_BANK_B_URL="http://b.test", HW_GUEST_GAP_S=0, HW_GUEST_MESSAGES=100000, **public)  # fmt: skip
        self.registry = LocalPayeeRegistry(clock)
        app = create_agent(settings, clock, provider=StubProvider(), payee_registry=self.registry, read_backoff_s=(0,),
                           bank_transport=httpx.ASGITransport(app=self.banks["a"]),
                           bank_b_transport=httpx.ASGITransport(app=self.banks["b"]))  # fmt: skip
        self.client = TestClient(app)
        self.entry = {k: TestClient(b) for k, b in self.banks.items()}

    def talk(self, bank: str) -> Talk:
        got = self.entry[bank].post("/v1/auth/guest-login", json={}).json()
        talk = Talk(self, got["access_token"], bank=bank)  # type: ignore[arg-type]
        talk.client_id = got["client"]["id"]  # type: ignore[attr-defined]
        return talk

    def documents(self, talk: Talk) -> list[Any]:
        rows = self.banks[talk.bank].state.core.data.documents
        return [d for d in rows if d.client_id == talk.client_id]  # type: ignore[attr-defined]

    def document(self, talk: Talk, a: dict[str, Any]) -> Any:
        (card,) = a["pending_actions"]
        return next(d for d in self.documents(talk) if d.id == card["document_id"])

    def card(self, talk: Talk, a: dict[str, Any]) -> dict[str, Any]:
        (action,) = a["pending_actions"]
        head = {"Authorization": f"Bearer {talk.token}", "X-Bank": talk.bank}
        return self.client.get(f"/v1/documents/{action['document_id']}/checks", headers=head).json()


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    s = Both(tmp_path_factory.mktemp("round2"))
    with s.client:
        yield s


def check(a: dict[str, Any], code: str) -> dict[str, Any]:
    found = [c for c in a["checks"] if c["code"] == code]
    assert len(found) == 1, [(c["code"], c["text"]) for c in a["checks"]]
    return found[0]


def text_of(a: dict[str, Any]) -> str:
    view = a.get("view") or {}
    return "\n".join([a["summary"], *(view.get("more_text") or [])]).replace("\xa0", " ")


# --- 50: последний платёж ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("bank", "payee"), [("a", "Бухгалтер-Профи"), ("b", "Теплодом")])
@pytest.mark.parametrize("said", ["повтори последний платеж", "Повтори, пожалуйста, последний платёж", "паўтары апошні плацеж"])
def test_the_last_payment_is_the_latest_by_date(site, bank, payee, said):
    if said.startswith("Повтори, "):
        said = said.replace(", пожалуйста,", "")
    talk = site.talk(bank)
    a = talk.send(said)
    assert a["kind"] == "confirmation_required", a["summary"]  # без вопроса «кому платим? названия похожи»
    doc = site.document(talk, a)
    assert payee in doc.payee_name
    assert any("налоги, взносы" in x["text"] for x in a["assumptions"])  # почему не взносы, которые ушли позже


@BOTH
def test_last_payment_with_another_sum(site, bank):
    talk = site.talk(bank)
    doc = site.document(talk, talk.send("повтори последний платёж на 12 рублей"))
    assert str(doc.amount) == "12.00"


@BOTH
def test_a_named_payee_is_not_the_last_payment(site, bank):
    talk = site.talk(bank)
    doc = site.document(talk, talk.send(f"повтори последний платёж {LANDLORD[bank]}"))
    assert str(doc.amount) == "800.00"


# --- 51: второй раз за тот же месяц --------------------------------------------------------------------------------------
@BOTH
def test_rent_repeated_in_the_same_month_warns(site, bank):
    talk = site.talk(bank)
    a = talk.send(f"повтори платёж {LANDLORD[bank]}")
    doc = site.document(talk, a)
    dup = check(a, "duplicate_30d")
    assert dup["result"] == "warning" and "в этом месяце платёж уже был" in dup["text"]
    assert "уже платили" in a["summary"]  # сразу в ответе, а не под «Подробнее»
    assert "за декабрь 2026" in doc.purpose and "за ноябрь" not in doc.purpose and "договор" in doc.purpose
    assert any("следующим периодом" in x["text"] for x in a["assumptions"])


@BOTH
def test_schedule_of_the_same_rent_warns(site, bank):
    talk = site.talk(bank)
    a = talk.send(f"плати {LANDLORD[bank]} по 800 рублей за аренду каждый месяц 5-го числа")
    assert a["kind"] == "confirmation_required"
    assert any(c["code"] == "duplicate_30d" and "уже действует" in c["text"] for c in a["checks"])
    assert "уже действует" in text_of(a)


@BOTH
def test_salary_is_not_paid_twice_for_the_same_month(site, bank):
    talk = site.talk(bank)
    a = talk.send("выплати зарплату как в прошлом месяце")
    doc = site.document(talk, a)  # за октябрь уже выплачено — готовим за ноябрь и говорим почему
    assert doc.details["period"] == "2026-11" and any("октябрь 2026" in x["text"] for x in a["assumptions"])
    again = talk.send("выплати зарплату за ноябрь")  # такая выплата уже ждёт подписи: вопрос, а не второй документ молча
    assert again["kind"] == "clarification" and "ждёт подписи" in again["summary"] and str(doc.number) in again["summary"]
    again = talk.press("o1")
    assert check(again, "salary_month")["result"] == "warning" and "ждёт подписи" in text_of(again)
    asked = talk.send("выплати зарплату за октябрь")
    assert asked["kind"] == "clarification" and "уже выплатили" in asked["summary"] and "Всё равно готовить" in asked["summary"]
    done = talk.press("again")
    assert site.document(talk, done).details["period"] == "2026-10" and check(done, "salary_month")["result"] == "warning"


def test_salary_for_another_month_is_offered(site):
    talk = site.talk("a")
    talk.send("выплати зарплату за октябрь")
    assert site.document(talk, talk.press("o1")).details["period"] == "2026-11"


def test_monthly_invoice_with_a_new_number_is_not_a_repeat(site):
    """Счёт за связь приходит каждый месяц на одну сумму: новый номер — не двойная оплата."""
    talk = site.talk("a")
    a = talk.send("оплати всё со сроком до пятницы, но оставь 1000")
    assert a["kind"] == "confirmation_required"
    assert not any(c["code"] == "duplicate_30d" for c in a["checks"]), [c["text"] for c in a["checks"]]


# --- 55: у нового получателя своё назначение ----------------------------------------------------------------------------------
@BOTH
def test_another_payee_after_a_repeat_asks_what_for(site, bank):
    talk = site.talk(bank)
    old = site.document(talk, talk.send(f"повтори платёж {LANDLORD[bank]}"))
    a = talk.send(f"ой не ему, {TELECOM[bank]} 45 рублей")
    assert a["kind"] == "clarification" and "назначени" in a["summary"].lower(), a["summary"]
    assert next(d for d in site.documents(talk) if d.id == old.id).status == "DRAFT"  # отменится, когда новый будет готов (круг 3, Н8)
    last = next(o["label"] for o in a["options"] if "как в прошлый раз" in o["label"])
    assert "№" not in last and "октябр" not in last and "2026" not in last  # тот счёт уже оплачен
    doc = site.document(talk, talk.send("за интернет"))
    assert str(doc.amount) == "45.00" and "интернет" in doc.purpose and "№" not in doc.purpose
    assert next(d for d in site.documents(talk) if d.id == old.id).status == "CANCELLED"


@BOTH
def test_repeat_of_an_invoice_takes_no_old_number(site, bank):
    talk = site.talk(bank)
    doc = site.document(talk, talk.send(f"повтори платёж {TELECOM[bank]}"))
    assert "№" not in doc.purpose and "октябр" not in doc.purpose and len(doc.purpose) > 10


# --- 54: свои деньги и овердрафт ---------------------------------------------------------------------------------------------
def test_rest_is_the_persons_own_money_in_the_bank_with_overdraft(site):
    talk = site.talk("b")
    a = talk.send("заплати нить-связи 45 рублей за интернет")
    said = text_of(a)
    own, with_loan = (re.search(p + r" ([\d ]+,\d\d) BYN", said) for p in ("Своих денег останется", "с овердрафтом доступно"))
    assert own and with_loan, said
    money = [Decimal(m.group(1).replace(" ", "").replace(",", ".")) for m in (own, with_loan)]
    assert money[1] - money[0] == Decimal("3000.00")
    # карточка и паспорт берут те же числа: первый факт «остан…» — свои деньги
    facts = site.card(talk, a)["facts"]
    first = next(f for f in facts if f["kind"] == "money" and "остан" in f["label"].lower())
    assert Decimal(first["raw"]) == money[0] and first["label"] == "Останется своих денег"
    assert any(Decimal(f["raw"]) == money[1] for f in facts if f["kind"] == "money")
    assert "Своих денег хватает" in check(a, "balance_with_fee")["text"]


def test_bank_without_overdraft_says_as_before(site):
    talk = site.talk("a")
    a = talk.send("заплати ковалёву 45 рублей за воду")
    assert "На счёте останется" in text_of(a) and "овердрафт" not in text_of(a).lower()


def test_text_when_own_money_is_not_enough():
    said = rest_text(Decimal("1000.00"), overdraft=Decimal("3000.00")).replace("\xa0", " ")
    assert "Своих денег не останется" in said and "2 000,00" in said and "1 000,00" in said
    assert rest_text(Decimal("1000.00")).startswith("На счёте останется")


def test_a_payment_on_borrowed_money_is_a_warning(site):
    """Своих 6 412,30, предел платежа 3 000: третий платёж пошёл бы из овердрафта — это видно до подписи."""
    talk = site.talk("b")
    core = site.banks["b"].state.core
    acc = next(x for x in core.data.accounts if x.client_id == talk.client_id and x.currency == "BYN" and x.overdraft_limit > 0)
    acc.opening_balance -= Decimal("6000.00")
    a = talk.send("заплати нить-связи 1500 рублей за интернет")
    c = check(a, "balance_with_fee")
    assert c["result"] == "warning" and "Из овердрафта уйдёт" in c["text"]
    assert "долг по овердрафту" in text_of(a)


# --- 18: «все деньги» — свои ---------------------------------------------------------------------------------------------------
def test_all_money_is_own_money(site):
    talk = site.talk("b")
    core = site.banks["b"].state.core
    acc = next(x for x in core.data.accounts if x.client_id == talk.client_id and x.currency == "BYN" and x.overdraft_limit > 0)
    acc.opening_balance -= Decimal("5000.00")  # своих остаётся меньше предела одного платежа
    own = core.booked(acc) - core.reserved(acc)
    a = talk.send("переведи все деньги пчёлке за бухгалтерию")
    doc = site.document(talk, a)
    assert doc.amount + doc.fee == own
    assert any("Овердрафт не трогаю" in x["text"] for x in a["assumptions"])


# --- 14: предел одного платежа не обновляется ----------------------------------------------------------------------------------
def test_limit_of_one_payment_does_not_wait_for_tomorrow(site):
    talk = site.talk("b")
    a = talk.send("заплати лапа-фарм 4000 за лекарства")
    said = a["error"]["next_text"]
    assert "не обновляется" in said and "несколько платежей" in said and "2026" not in said


# --- 2: реестры — в каждом платеже -------------------------------------------------------------------------------------------------
def test_red_payee_is_seen_in_an_ordinary_payment(site):
    talk = site.talk("a")
    a = talk.send("заплати Савицкому Олегу 163,70 за доставку")
    item = check(a, "payee_registry")
    assert item["result"] == "failed" and item["registry"]["level"] == "red"
    assert "исключении" in a["summary"]  # видно сразу, а не только в карточке
    fraud = check(a, "fraud_risk")
    assert "не нашли" not in fraud["text"] and "запись в реестре" in fraud["text"]
    doc = site.document(talk, a)
    assert doc.status == "DRAFT" and not doc.fraud_hold  # знакомый получатель, обычная сумма: предупреждение, а не «стоп»
    assert check(site.card(talk, a), "payee_registry")["result"] == "failed"
    head = {"Authorization": f"Bearer {talk.token}", "X-Bank": "a"}
    why = site.client.get(f"/v1/traces/{a['trace_id']}", params={"level": 2}, headers=head).json()
    assert any(c["code"] == "payee_registry" and c["result"] == "failed" and "исключении" in c["text"] for c in why["checks"])


def test_red_payee_and_unusual_sum_is_still_a_stop(site):
    talk = site.talk("a")
    a = talk.send("заплати Савицкому Олегу 4800 за доставку")
    assert (a.get("fraud") or {}).get("level") == 2


@pytest.mark.parametrize(("bank", "said", "result"), [
    ("a", "повтори платёж Савицкому Олегу", "failed"),
    ("a", "плати савицкому олегу 100 за доставку каждый месяц 7-го числа", "failed"),
    ("a", "оплати всё со сроком до пятницы, но оставь 1000", "warning"),
    ("b", "заплати ЗооНовации 120 за корм", "warning"),
    ("b", "заплати лапа-фарм 100 за лекарства", "passed"),
    ("b", "повтори платёж Теплодому", "passed"),
])  # fmt: skip
def test_registries_are_asked_for_every_payment(site, bank, said, result):
    talk = site.talk(bank)
    a = talk.send(said)
    assert a["kind"] == "confirmation_required", a["summary"]
    assert check(a, "payee_registry")["result"] == result
    if result == "passed":
        assert check(a, "fraud_risk")["text"] == "Признаков обмана не нашли"


@pytest.mark.security
@BOTH
def test_not_found_is_said_only_after_the_registries(site, bank):
    """Реестр не ответил — не «признаков не нашли», а честно: получателя проверить не смог."""
    talk = site.talk(bank)
    site.registry.down = True
    try:
        a = talk.send(f"заплати {TELECOM[bank]} 45 рублей за интернет")
    finally:
        site.registry.down = False
    assert check(a, "payee_registry")["result"] == "not_checked"
    fraud = check(a, "fraud_risk")["text"]
    assert "проверить не смог" in fraud and "не нашли" not in fraud


# --- 10: сумма человека главнее календаря -----------------------------------------------------------------------------------------
@BOTH
def test_the_persons_sum_beats_the_calendar(site, bank):
    talk = site.talk(bank)
    assert talk.send("заплати подоходный")["kind"] == "clarification"
    asked = talk.send("111")
    assert "111,00" in asked["summary"]
    a = talk.press("o1")
    doc = site.document(talk, a)
    assert str(doc.amount) == "111.00" and doc.obligation_id is None
    differs = check(a, "calendar_amount")
    assert differs["result"] == "warning" and "111,00" in differs["text"]
    # код назначения платежу в бюджет ставит сам банк: «Услуги и работы» из «зарплаты работников» — неправда
    assert not any("Код назначения" in x["text"] for x in a["assumptions"])
    assert "взял из календаря" not in text_of(a) and "В календаре" in text_of(a)


@BOTH
def test_without_a_sum_the_calendar_is_the_source(site, bank):
    talk = site.talk(bank)
    talk.send("заплати подоходный")
    a = talk.press("o1")
    doc = site.document(talk, a)
    assert doc.obligation_id and doc.amount != Decimal("111.00") and "взял из календаря" in text_of(a)


# --- 13: «уже платили» — только проведённое и подписанное ---------------------------------------------------------------------------
@BOTH
def test_unsigned_draft_is_not_a_payment(site, bank):
    talk = site.talk(bank)
    first = site.document(talk, talk.send(f"заплати {LANDLORD[bank]} 15 рублей за воду"))
    a = talk.send(f"заплати {LANDLORD[bank]} 15 рублей за кофе")
    second = site.document(talk, a)
    dup = check(a, "duplicate_30d")
    assert second.id != first.id and dup["result"] == "warning"
    assert "ждёт подписи" in dup["text"] and str(first.number) in dup["text"] and "платили" not in dup["text"]


@BOTH
def test_the_document_does_not_warn_about_itself(site, bank):
    talk = site.talk(bank)
    said = f"заплати {LANDLORD[bank]} 16 рублей за воду"
    first = site.document(talk, talk.send(said))
    a = talk.send(said)
    assert site.document(talk, a).id == first.id  # точный повтор: второго черновика нет
    dup = check(a, "duplicate_30d")
    assert dup["result"] == "passed" and str(first.number) in dup["text"] and "платили" not in dup["text"]


# --- 13 (средние): список неподписанных ---------------------------------------------------------------------------------------------
def test_paused_document_is_counted_apart_and_called_paused(site):
    talk = site.talk("a")
    held = site.document(talk, talk.send("заплати Савицкому Олегу 4800 за доставку"))
    plain = site.document(talk, talk.send("заплати ковалёву 150 рублей за воду"))
    a = talk.send("какие документы не подписаны")
    said = text_of(a)
    waiting = [d for d in site.documents(talk) if d.status in ("DRAFT", "AWAITING_SIGNATURE")]
    assert f"документы: {len(waiting) - 1}." in said and "На паузе: 1." in said
    rows = {str(d.number): line for d in (held, plain) for line in said.split("\n") if f"№ {d.number} " in line}
    assert "На паузе" in rows[str(held.number)] and "Черновик" in rows[str(plain.number)]
    total = f"{plain.amount + plain.fee:.2f}".replace(".", ",")
    assert total in rows[str(plain.number)]  # сумма — та же, что в меню: вместе с комиссией
    assert "На паузе" in text_of(talk.send(f"что с платежом № {held.number}"))


# --- 18 (средние): код назначения ------------------------------------------------------------------------------------------------------
def test_new_purpose_means_a_new_code(site):
    talk = site.talk("b")
    assert site.document(talk, talk.send("заплати нить-связи 45 рублей за интернет")).purpose_code == "2407"
    a = talk.send("назначение поменяй на нитки швейные")
    if a["kind"] == "clarification":
        assert "код" in a["summary"].lower()
        a = talk.press("o1")
    doc = site.document(talk, a)
    assert doc.purpose_code != "2407" and "нитки швейные" in doc.purpose


# --- слово «заплати» вариант не выбирает ------------------------------------------------------------------------------------------------
@BOTH
def test_pay_is_not_salary(site, bank):
    """«Какой обязательный платёж?» → «заплати … 100 за воду»: слово «заплати» совпадало с «зарплаты», и готовился налог."""
    talk = site.talk(bank)
    assert talk.send("заплати подоходный")["kind"] == "clarification"
    a = talk.send(f"заплати {LANDLORD[bank]} 100 рублей за воду")
    made = [d for d in site.documents(talk) if d.status == "DRAFT" and d.obligation_id]
    assert not made, [d.purpose for d in made]
    if a["kind"] == "confirmation_required":
        assert str(site.document(talk, a).amount) == "100.00"


@BOTH
def test_option_is_picked_by_its_own_words(site, bank):
    talk = site.talk(bank)
    talk.send("заплати подоходный")
    doc = site.document(talk, talk.send("заплати налог ип"))
    assert "ИП" in doc.purpose and "зарплаты" not in doc.purpose
