"""Кнопки в банке Б (А1, 30.11): те же требования — код назначения, пределы, овердрафт, «этого в банке нет», отказ по инструкции.

Банк Б другой: платёж без кода назначения он не примет, один платёж — не больше 3 000, депозитов, валюты и кредитов нет, есть
овердрафт. Каждая кнопка, которую показывает помощник, нажимается запросом и потоком — гостем банка Б.
"""

# ruff: noqa: E501  — длинные строки: живая речь и тексты

from __future__ import annotations

from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from apps.agent.admin.tests.test_button_chains import Talk, in_the_queue, number
from apps.agent.app import create_app as create_agent
from apps.common.clock import FixedClock
from apps.common.settings import load_settings
from apps.mockbank.app import create_app as create_bank_a
from apps.mockbank_b.app import create_app as create_bank_b

PASSWORD = "only-for-this-test-2"  # noqa: S105 — пароль придуман для теста
STREAM = pytest.mark.parametrize("stream", [False, True], ids=["plain", "stream"])


class SiteB:
    """Сайт с двумя банками, гость входит в банк Б."""

    def __init__(self, tmp: Any) -> None:
        clock = FixedClock("2026-12-01T10:00:00+03:00")
        public = {"HW_PUBLIC": True, "HW_GUESTS_OPEN": True, "HW_PASSWORD_CLIENT": PASSWORD, "HW_PASSWORD_ADMIN": PASSWORD, "HW_GUESTS_MAX": 500, "HW_PUBLIC_GUEST_LOGINS_PER_HOUR": 100000}
        banks = load_settings(HW_DATA_DIR=str(tmp / "banks"), **public)
        self.banks = {k: create(banks, clock, db_path=":memory:", service_key="k", processing_delay_ms=0) for k, create in (("a", create_bank_a), ("b", create_bank_b))}
        settings = load_settings(HW_DATA_DIR=str(tmp / "agent"), AGENT_BANK_ADAPTER="a", AGENT_BANK_URL="http://a.test", AGENT_BANK_B_URL="http://b.test", HW_GUEST_GAP_S=0, HW_GUEST_MESSAGES=100000, **public)
        app = create_agent(settings, clock, bank_transport=httpx.ASGITransport(app=self.banks["a"]), bank_b_transport=httpx.ASGITransport(app=self.banks["b"]), read_backoff_s=(0,))
        self.client = TestClient(app)
        self.bank_client = TestClient(self.banks["b"])
        self.core = self.banks["b"].state.core

    def talk(self, stream: bool = False) -> Talk:
        got = self.bank_client.post("/v1/auth/guest-login", json={}).json()
        talk = Talk(self, got["access_token"], stream=stream, bank="b")  # type: ignore[arg-type]
        talk.client_id = got["client"]["id"]
        return talk

    def document(self, a: dict[str, Any]) -> Any:
        (card,) = a["pending_actions"]
        return next(d for d in self.core.data.documents if d.id == card["document_id"])


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    s = SiteB(tmp_path_factory.mktemp("site_b"))
    with s.client:
        yield s


CODE = "Заплати ЗооНовации 120 за членский билет"  # код из слов не понять: банк требует его выбрать
KINDS = [
    (CODE, "o1", "confirmation_required"), (CODE, "o5", "confirmation_required"),
    ("заплати 300 за ремонт", "o1", "confirmation_required"), ("заплати 300", "o1", "clarification"), ("заплати 300", "other", "clarification"),
    ("заплати Лапа-Фарм 100", "o1", "confirmation_required"), ("заплати Лапа-Фарм 100", "other", "clarification"),
    ("заплати лапа-фарм 100000 за лекарства", "reduce_amount", "confirmation_required"),
    ("заплати лапа-фарм 100000 за лекарства", "other_account", "answer"), ("заплати лапа-фарм 100000 за лекарства", "cancel", "answer"),
    ("заплати лапа-фарм 4000 за лекарства", "reduce_amount", "confirmation_required"), ("заплати лапа-фарм 4000 за лекарства", "cancel", "answer"),
    ("заплати лапа-фарм 0 рублей", "edit_requisites", "answer"),
    ("подними овердрафт", "o1", "confirmation_required"), ("подними овердрафт", "other", "clarification"),
    ("подними овердрафт до 20000", "o1", "confirmation_required"),
    ("отмени документ № 999999", "show_all", "clarification"), ("статус платежа 156", "show_all", "clarification"),
    ("Покажи реквизиты Ромашки", "show_all", "clarification"), ("заплати иванову 200 за ремонт", "show_all", "clarification"),
    ("заплати иванову 200 за ремонт", "rephrase", "answer"),
    ("отмени платёж № 26110011", "new_payment", "answer"), ("отмени платёж № 26110011", "operator", "answer"),
    ("закинь налог в имнс", "o1", "confirmation_required"), ("отправь 100 руб в фсзн", "o2", "confirmation_required"),
    ("Сколько я потратил в последнем месяце?", "o2", "answer"), ("перейди на пакет подешевле", "o1", "confirmation_required"),
    ("повтори платёж", "o1", "confirmation_required"), ("удали черновик", "o1", "answer"),
]  # fmt: skip


@pytest.mark.parametrize(("case", "stream"), [(x, False) for x in KINDS] + [(x, True) for x in KINDS[::4]], ids=lambda x: str(x))
def test_every_kind_of_button_in_bank_b(site, case, stream):
    said, what, kind = case
    talk = site.talk(stream)
    talk.send(said)
    assert any(o["id"] == what for o in talk.buttons()), (said, talk.last["kind"], [o["id"] for o in talk.buttons()])
    done = talk.press(what)
    assert done["kind"] == kind, (done["summary"], done["error"])
    assert bool(done["pending_actions"]) is (kind == "confirmation_required")
    if what == "operator":
        in_the_queue(talk, done)


@STREAM
def test_guest_of_bank_b_moves_money_to_own_card_in_three_turns(site, stream):
    """Снимок 7 проверяющих, банк Б: «скинь мне денег» → «100» — перевод себе на личную карту, а не «ничего не нашёл»."""
    talk = site.talk(stream)
    assert talk.send("скинь мне денег")["kind"] == "clarification"
    done = talk.send("100")
    assert done["kind"] == "confirmation_required" and "личную карту" in done["summary"], (done["summary"], done["error"])
    doc = site.document(done)
    assert str(doc.amount) == "100.00" and doc.payee_name.startswith("Гость ") and "Жданович" not in str(done)


# --- код назначения ---------------------------------------------------------------------------------------------------
@STREAM
@pytest.mark.parametrize(("option", "code"), [("o1", "2101"), ("o2", "2203"), ("o3", "2305"), ("o4", "2407"), ("o5", "2609")])
def test_code_of_the_button_is_the_code_of_the_document(site, option, code, stream):
    talk = site.talk(stream)
    asked = talk.send(CODE)
    assert asked["kind"] == "clarification" and asked["options"][int(option[1]) - 1]["label"].startswith(code)
    doc = site.document(talk.press(option))
    assert doc.purpose_code == code and str(doc.amount) == "120.00" and "членский билет" in doc.purpose


@pytest.mark.parametrize("words", ["2203", "вторая", "второй", "2", "2)", "номер 2", "вариант два", "давай второй вариант", "Услуги и работы", "2203 — Услуги и работы"])
def test_code_by_words_or_number_of_the_option(site, words):
    talk = site.talk()
    talk.send(CODE)
    assert site.document(talk.send(words)).purpose_code == "2203"


def test_two_questions_in_a_row_are_one_deal(site):
    """«Не нашёл» → список → выбрал получателя → банк требует код → выбрал код: платёж тот же, что просили вначале."""
    talk = site.talk()
    assert talk.send("заплати иванову 120 за членский билет")["error"]["code"] == "NOT_FOUND"
    talk.press("show_all")
    while not any("ЗооНовация" in o["label"] for o in talk.last["options"]):
        assert talk.press("more")["kind"] == "clarification"  # весь список — страницами, каждый получатель достижим
    asked = talk.press("", like="ЗооНовация")
    assert asked["kind"] == "clarification" and "код" in asked["summary"].lower()
    doc = site.document(talk.press("o2"))
    assert str(doc.amount) == "120.00" and doc.purpose_code == "2203" and "ЗооНовация" in doc.payee_name and "членский билет" in doc.purpose


def test_rephrase_then_the_code(site):
    talk = site.talk()
    talk.send("заплати иванову 120 за членский билет")
    asked = talk.send("зооновации", "rephrase")
    assert asked["kind"] == "clarification" and "код" in asked["summary"].lower()
    assert "ЗооНовация" in site.document(talk.press("o5")).payee_name


def test_code_is_chosen_once(site):
    talk = site.talk()
    talk.send(CODE)
    old = talk.buttons()
    first = number(talk.press("o2"))
    again = talk.send(old[1]["label"], "o2")
    assert again["pending_actions"] == [] and first in again["summary"]


def test_other_question_between_the_code_and_the_answer(site):
    talk = site.talk()
    talk.send(CODE)
    old = talk.buttons()
    talk.send("сколько денег на счёте")
    done = talk.send(old[1]["label"], "o2")
    assert done["kind"] in ("confirmation_required", "clarification")
    doc = site.document(done if done["pending_actions"] else talk.press("o2"))
    assert doc.purpose_code == "2203" and str(doc.amount) == "120.00"


# --- пределы банка ------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("said", ["заплати лапа-фарм 100000 за лекарства", "заплати лапа-фарм 4000 за лекарства"])
def test_offered_sum_passes_every_limit(site, said):
    """Предлагать 9 397,30 при пределе одного платежа 3 000 — вести человека от ошибки к ошибке."""
    talk = site.talk()
    talk.send(said)
    label = next(o["label"] for o in talk.buttons() if o["id"] == "reduce_amount").replace("\xa0", " ")
    assert label == "Подготовить платёж на 3 000,00 BYN"
    doc = site.document(talk.press("reduce_amount"))
    assert str(doc.amount) == "3000.00" and doc.payee_name == "ООО «Лапа-Фарм»" and "лекарства" in doc.purpose


def test_offered_sum_counts_what_is_already_spent_today(site):
    """Дневной предел 6 000: после двух подписанных по 2 500 предложить можно только 1 000."""
    talk = site.talk()
    for amount in (2500, 2400):
        doc = site.document(talk.send(f"заплати лапа-фарм {amount} за лекарства"))
        doc.status, doc.signed_at, doc.executed_at = "EXECUTED", site.core.now(), site.core.now()
    failed = talk.send("заплати лапа-фарм 2000 за лекарства")
    label = next((o["label"] for o in talk.buttons() if o["id"] == "reduce_amount"), "").replace("\xa0", " ")
    assert failed["kind"] == "error" and label == "Подготовить платёж на 1 100,00 BYN", (failed["summary"], failed["error"])
    assert "выйдет 6 900,00 BYN" in failed["error"]["why"].replace("\xa0", " ")  # вместе с тем, что уже списано сегодня
    assert str(site.document(talk.press("reduce_amount")).amount) == "1100.00"


@pytest.mark.parametrize("who", ["лапа-фарм", "гурко павлу", "нить-связи", "теплодому", "пчёлке"])
@pytest.mark.parametrize("amount", [3000.01, 5000, 9412.30, 50000])
def test_bank_takes_every_offered_sum(site, who, amount):
    """Что бы ни мешало — деньги, предел платежа или дня, — предложенную сумму банк принимает с первого нажатия."""
    talk = site.talk()
    failed = talk.send(f"заплати {who} {amount} за услуги".replace(".", ","))
    assert failed["kind"] == "error", failed["summary"]
    option = next(o for o in talk.buttons() if o["id"] == "reduce_amount")
    doc = site.document(talk.press("reduce_amount"))
    assert f"{doc.amount:.2f}" == option["payload"]["amount"] and doc.status == "DRAFT"


# --- овердрафт -----------------------------------------------------------------------------------------------------------
@STREAM
def test_overdraft_by_button_and_by_own_words(site, stream):
    talk = site.talk(stream)
    talk.send("подними овердрафт")
    assert site.document(talk.press("o1")).details["new_limit"] == "8000.00"
    talk = site.talk(stream)
    talk.send("подними овердрафт")
    assert site.document(talk.send("4500")).details["new_limit"] == "4500.00"  # «Другая сумма» на экране — курсор
    talk = site.talk(stream)
    talk.send("подними овердрафт до 20000")
    assert site.document(talk.press("o1")).details["new_limit"] == "8000.00"


# --- этого в банке нет -----------------------------------------------------------------------------------------------------
ABSENT = ["положи 1000 на депозит", "какой курс доллара", "купи 100 долларов", "погаси кредит полностью", "оформи кредит на 5000"]


@STREAM
@pytest.mark.parametrize("said", ABSENT)
def test_what_the_bank_has_not_is_said_and_its_buttons_work(site, said, stream):
    """«Депозитов нет, есть вот это»: документа нет, кнопки «что есть вместо» отвечают по делу."""
    talk = site.talk(stream)
    a = talk.send(said)
    assert a["kind"] == "answer" and a["pending_actions"] == [] and " нет" in a["summary"]
    phrases = [i["action_text"] for i in (a["view"] or {}).get("items") or [] if i.get("action_text")]
    assert phrases, a["summary"]
    for phrase in phrases:
        other = site.talk(stream)
        other.send(said)
        done = other.send(phrase)
        assert done["kind"] in ("answer", "clarification", "confirmation_required"), (phrase, done["error"])
        assert "Я помогаю с делами в банке" not in done["summary"], phrase


# --- отказ по инструкции ----------------------------------------------------------------------------------------------------
def test_finished_instruction_new_payment_and_operator(site):
    talk = site.talk()
    failed = talk.send("отмени платёж № 26110011")
    assert failed["error"]["what"].startswith("Инструкция № 26110011") and "Платёж №" not in str(failed["error"])
    done = talk.send("лапа-фарм 100 за вакцины", "new_payment")
    assert str(site.document(done).amount) == "100.00"


def test_rejected_instruction_can_be_prepared_again(site):
    talk = site.talk()
    a = talk.send("почему отклонили платёж")
    phrases = [i["action_text"] for i in a["view"]["items"] if i.get("action_text")]
    assert len(phrases) == 1 and site.document(talk.send(phrases[0])).status == "DRAFT"


# --- кнопки самого ответа -----------------------------------------------------------------------------------------------------
@STREAM
@pytest.mark.parametrize("said", ["Как мне сэкономить?", "какая карта с кэшбэком мне выгоднее"])
def test_buttons_inside_the_answer(site, said, stream):
    talk = site.talk(stream)
    items = [i for i in talk.send(said)["view"]["items"] if i.get("action_text")]
    assert items
    for item in items:
        other = site.talk(stream)
        other.send(said)
        done = other.send(item["action_text"])
        assert done["kind"] in ("answer", "confirmation_required"), (item["action_label"], done["summary"], done["error"])
        assert "Кому платим" not in done["summary"] and "Я помогаю с делами" not in done["summary"], item["action_label"]


def test_findings_open_with_their_rows(site):
    """«Показать списания» и «Проверить оплаты» — строки находки, а не вопрос «кому платим»."""
    talk = site.talk()
    talk.send("Как мне сэкономить?")
    regular = talk.send("Покажи регулярные списания за последние три месяца")["summary"].replace("\xa0", " ")
    assert "Регулярные списания: их 2" in regular and regular.count(" BYN в месяц") == 2
    twice = talk.send("Покажи похожие двойные оплаты")["summary"].replace("\xa0", " ")
    assert "Кафе «Прыпынак» — 38,40 BYN: 13.11.2026 и 14.11.2026" in twice
