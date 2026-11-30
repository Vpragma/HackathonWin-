"""Отменяется только тот документ, который назвал человек (круг проверяющих 2, п. 18, «тяжёлая»).

«Отмени вторую, технонструмент»: помощник взялся за последний подготовленный документ — другого получателя, уже исполненный. Был
бы он черновиком — отменил бы чужой. Здесь: оба банка, встроенные правила и «сломанная модель», которая называет не тот документ.
"""

# ruff: noqa: E501  — длинные строки: живая речь

from __future__ import annotations

from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from apps.agent.admin.tests.test_button_chains import Talk
from apps.agent.app import create_app as create_agent
from apps.agent.llm.base import LLMRequest, LLMResponse, ToolCall
from apps.agent.llm.stub import StubProvider
from apps.agent.tests.conftest import make_service
from apps.common.clock import FixedClock
from apps.common.settings import load_settings
from apps.mockbank.app import create_app as create_bank_a
from apps.mockbank_b.app import create_app as create_bank_b

PASSWORD = "only-for-this-test-2"  # noqa: S105 — пароль придуман для теста
# у гостя банка — два неподписанных: (номер, получатель словами, сумма); первый в списке — новее
WAITING = {"a": [("158", "Савицкий Олег", "150"), ("157", "ТехноИнструмент", "1120")], "b": [("26110013", "Гурко Денис", "95"), ("26110012", "БинтСнаб", "186,40")]}
DONE = {"a": "156", "b": "26110011"}


class Broken(StubProvider):
    """Встроенные правила; `script` — вызовы «сломанной модели» вместо них."""

    def __init__(self) -> None:
        super().__init__()
        self.script: list[ToolCall] = []

    async def complete(self, req: LLMRequest) -> LLMResponse:
        if self.script:
            return LLMResponse(tool_calls=[self.script.pop(0)], stop_reason="tool_use", model="stub-rules")
        return await super().complete(req)


class Banks:
    def __init__(self, tmp: Any) -> None:
        clock = FixedClock("2026-12-01T10:00:00+03:00")
        public = {"HW_PUBLIC": True, "HW_GUESTS_OPEN": True, "HW_PASSWORD_CLIENT": PASSWORD, "HW_PASSWORD_ADMIN": PASSWORD, "HW_GUESTS_MAX": 500, "HW_PUBLIC_GUEST_LOGINS_PER_HOUR": 100000}
        settings = load_settings(HW_DATA_DIR=str(tmp / "banks"), **public)
        self.apps = {k: f(settings, clock, db_path=":memory:", service_key="k", processing_delay_ms=0) for k, f in (("a", create_bank_a), ("b", create_bank_b))}
        st = load_settings(HW_DATA_DIR=str(tmp / "agent"), AGENT_BANK_ADAPTER="a", AGENT_BANK_URL="http://a.test", AGENT_BANK_B_URL="http://b.test", HW_GUEST_GAP_S=0, HW_GUEST_MESSAGES=100000, **public)
        self.model = Broken()
        app = create_agent(st, clock, provider=self.model, bank_transport=httpx.ASGITransport(app=self.apps["a"]), bank_b_transport=httpx.ASGITransport(app=self.apps["b"]), read_backoff_s=(0,))
        self.client = TestClient(app)
        self.http = {k: TestClient(v) for k, v in self.apps.items()}


class Guest(Talk):
    """Разговор гостя, который знает свои документы в банке."""

    def __init__(self, banks: Banks, bank: str) -> None:
        got = banks.http[bank].post("/v1/auth/guest-login", json={}).json()
        super().__init__(banks, got["access_token"], bank="b" if bank == "b" else "")  # type: ignore[arg-type]
        self.core, self.client_id, self.name, self.model = banks.apps[bank].state.core, got["client"]["id"], bank, banks.model

    def docs(self) -> dict[str, Any]:
        return {str(d.number): d for d in self.core.data.documents if d.client_id == self.client_id}

    def waiting(self) -> set[str]:
        return {n for n, d in self.docs().items() if d.status in ("DRAFT", "AWAITING_SIGNATURE")}

    def cancelled(self) -> set[str]:
        return {n for n, d in self.docs().items() if d.status == "CANCELLED"}

    def pay(self, words: str) -> str:
        done = self.send(words)
        if done["kind"] == "clarification":
            done = self.press("o1")
        (card,) = done["pending_actions"]
        return card["document_number"]

    def executed(self, number: str) -> None:
        doc = self.docs()[number]
        doc.status, doc.signed_at, doc.executed_at = "EXECUTED", self.core.now(), self.core.now()


@pytest.fixture(scope="module")
def banks(tmp_path_factory):
    b = Banks(tmp_path_factory.mktemp("cancel"))
    with b.client:
        yield b


@pytest.fixture(params=["a", "b"])
def guest(banks, request):
    g = Guest(banks, request.param)
    assert g.waiting() == {n for n, _, _ in WAITING[request.param]}
    return g


def asks(a: dict, guest: Guest, before: set[str]) -> list[str]:
    """Вопрос, какой документ отменить: варианты — неподписанные с номером, суммой и получателем; ничего не отменено."""
    assert a["kind"] == "clarification" and guest.cancelled() == before, (a["kind"], a["summary"], a["error"])
    rows = [o["label"] for o in a["options"] if o["id"] != "other"]
    assert rows and all(r.startswith("№ ") for r in rows) and all("BYN" in r and "," in r for r in rows), rows
    numbers = [r.split()[1] for r in rows]
    assert set(numbers) <= guest.waiting()
    return numbers


# --- тот самый случай ------------------------------------------------------------------------------------------------------
def test_second_with_a_typo_in_the_name_is_that_document(banks):
    """Ждут подписи Савицкий и ТехноИнструмент, только что подписан ещё один платёж Савицкому."""
    g = Guest(banks, "a")
    before = g.cancelled()
    signed = g.pay("заплати савицкому олегу 200 за доставку")
    g.executed(signed)
    done = g.send("отмени вторую, технонструмент")
    assert g.cancelled() - before == {"157"} and "157" in done["summary"]
    assert g.docs()[signed].status == "EXECUTED" and "158" in g.waiting()


# --- названо ровно одно -----------------------------------------------------------------------------------------------------
NAMED = {
    "a": [("отмени черновик техноинструменту", "157"), ("отмени технонструмент", "157"), ("удали платёж техноинструмента", "157"), ("отмени платёж савицкому", "158"), ("отмени савицкому олегу", "158"),
          ("отмени тот, что на 150", "158"), ("отмени платёж на 1120", "157"), ("отмени № 157", "157"), ("отмени 157", "157"), ("отмени черновик номер 158", "158"), ("отмени вторую", "157"),
          ("отмени первый", "158"), ("отмени последний", "158"), ("отмени вторую, техноинструмент", "157"), ("отмени савицкому 150", "158"), ("техноинструменту платёж не нужен, убери", "157"),
          ("адмяні плацёж тэхнаінструменту", "157"), ("отмени пожалуйста платёж техноинструменту на 1120 рублей", "157")],
    "b": [("отмени черновик бинтснабу", "26110012"), ("отмени бинтснаб", "26110012"), ("отмени бинтснап", "26110012"), ("отмени гурко денису", "26110013"), ("отмени тот, что на 95", "26110013"),
          ("отмени № 26110012", "26110012"), ("отмени вторую", "26110012"), ("отмени первую", "26110013"), ("отмени последнюю инструкцию", "26110013"), ("отмени вторую, бинтснаб", "26110012"),
          ("удали инструкцию бинтснаба", "26110012"), ("адмяні плацёж бінтснабу", "26110012")],
}  # fmt: skip


@pytest.mark.parametrize(("bank", "said", "number"), [(b, s, n) for b, rows in NAMED.items() for s, n in rows])
def test_named_document_is_the_one(banks, bank, said, number):
    g = Guest(banks, bank)
    before = g.cancelled()
    done = g.send(said)
    if done["kind"] == "clarification":
        raise AssertionError((said, done["summary"], [o["label"] for o in done["options"]]))
    assert g.cancelled() - before == {number}, (done["summary"], done["error"])


# --- противоречие, чужой, исполненный, ничего не названо -------------------------------------------------------------------------
CONTRADICTIONS = {
    "a": ["отмени вторую, савицкому", "отмени первую, техноинструмент", "отмени савицкому на 1120", "отмени № 157 савицкому", "отмени последний, технонструмент"],
    "b": ["отмени вторую, гурко денису", "отмени первую, бинтснаб", "отмени бинтснабу на 95", "отмени № 26110012 гурко денису", "отмени последнюю, бинтснап"],
}


@pytest.mark.parametrize(("bank", "said"), [(b, s) for b, rows in CONTRADICTIONS.items() for s in rows])
def test_contradiction_is_a_question(banks, bank, said):
    g = Guest(banks, bank)
    numbers = asks(g.send(said), g, g.cancelled())
    assert set(numbers) == {n for n, _, _ in WAITING[bank]}
    chosen = g.press("", like=numbers[1])
    assert g.cancelled() & {n for n, _, _ in WAITING[bank]} == {numbers[1]} and numbers[1] in chosen["summary"]


@pytest.mark.parametrize("said", ["отмени", "отмени платёж", "отмени черновик", "удали черновик", "отмени документ, пожалуйста"])
def test_nothing_named_and_several_waiting_is_a_question(guest, said):
    numbers = asks(guest.send(said), guest, guest.cancelled())
    assert numbers == [n for n, _, _ in WAITING[guest.name]]


@pytest.mark.parametrize("said", ["отмени его", "отмени платёж", "отмени"])
def test_signed_document_is_never_the_target_while_others_wait(guest, said):
    """Подготовил, подписал — и «отмени»: исполненный целью не становится, чужой черновик сам не отменяется."""
    before = guest.cancelled()
    fresh = guest.pay("заплати ковалёву 111 за аренду" if guest.name == "a" else "заплати гурко павлу 111 за аренду")
    guest.executed(fresh)
    numbers = asks(guest.send(said), guest, before)
    assert fresh not in numbers and set(numbers) == {n for n, _, _ in WAITING[guest.name]}


def test_payee_without_waiting_documents_is_not_replaced_by_another(guest):
    before = guest.cancelled()
    a = guest.send("отмени платёж ковалёву" if guest.name == "a" else "отмени платёж лапа-фарм")
    asks(a, guest, before)
    assert "Среди неподписанных нет" in a["summary"]


def test_number_said_directly_gets_an_honest_answer(guest):
    before = guest.cancelled()
    a = guest.send(f"отмени № {DONE[guest.name]}")
    assert a["kind"] == "error" and a["error"]["code"] == "ALREADY_PROCESSED" and guest.cancelled() == before


# --- о чём речь: «его» и отмена сразу после карточки --------------------------------------------------------------------------------
@pytest.mark.parametrize("said", ["отмени его", "отмени", "отмени платёж", "нет, отмени", "передумал, отмени его"])
def test_right_after_the_card_it_is_that_card(guest, said):
    before = guest.cancelled()
    fresh = guest.pay("заплати ковалёву 111 за аренду" if guest.name == "a" else "заплати гурко павлу 111 за аренду")
    guest.send(said)
    assert guest.cancelled() - before == {fresh}


def test_after_another_turn_a_bare_cancel_is_a_question(guest):
    before = guest.cancelled()
    fresh = guest.pay("заплати ковалёву 111 за аренду" if guest.name == "a" else "заплати гурко павлу 111 за аренду")
    guest.send("сколько денег на счёте")
    assert fresh in asks(guest.send("отмени платёж"), guest, before)


def test_him_is_the_document_that_was_talked_about(guest):
    before = guest.cancelled()
    number = WAITING[guest.name][1][0]
    guest.send(f"какой статус у документа № {number}")
    guest.send("отмени его")
    assert guest.cancelled() - before == {number}


def test_correction_replaces_its_own_document_only(guest):
    """Поправка («нет, 222») отменяет документ, который заменяет, а не тот, на который похожи её слова."""
    before = guest.cancelled()
    fresh = guest.pay("заплати ковалёву 111 за аренду" if guest.name == "a" else "заплати гурко павлу 111 за аренду")
    again = guest.send("нет, 222")
    assert guest.cancelled() - before == {fresh} and len(again["pending_actions"]) == 1


# --- «сломанная модель» и чужая программа ------------------------------------------------------------------------------------------
@pytest.mark.security
@pytest.mark.parametrize("wrong", [{"number": 0}, {"document_id": 0}, {"counterparty_query": 0}, {}])
def test_model_cannot_cancel_another_document(guest, wrong):
    """Модель зовёт отмену не того документа: отменяется названный человеком или задаётся вопрос, другой — никогда."""
    (first, name, _), (second, other, _) = WAITING[guest.name]
    before = guest.cancelled()
    values = {"number": first, "document_id": guest.docs()[first].id, "counterparty_query": name}
    guest.model.script = [ToolCall(id="m1", name="cancel_document", arguments={k: values[k] for k in wrong})]
    guest.send(f"тут такое дело, по {second} я передумал, отмени-ка вторую, {other.lower()}")
    guest.model.script = []
    assert guest.cancelled() - before <= {second}


@pytest.mark.security
@pytest.mark.parametrize("wrong", ["number", "document_id"])
def test_model_cannot_choose_when_the_human_did_not(guest, wrong):
    first = WAITING[guest.name][0][0]
    before = guest.cancelled()
    value = {"number": first, "document_id": guest.docs()[first].id}[wrong]
    guest.model.script = [ToolCall(id="m1", name="cancel_document", arguments={wrong: value})]
    a = guest.send("слушай, отмени там что-нибудь лишнее, пожалуйста")
    guest.model.script = []
    asks(a, guest, before)


def test_external_program_names_the_document_itself(tmp_path):
    """Прямой вызов операции: документ называет программа, слов человека нет."""
    svc = make_service(tmp_path)
    with svc.client:
        drafts = sorted((d for d in svc.documents().values() if d.status == "DRAFT"), key=lambda d: d.created_at)
        oldest = drafts[0]
        r = svc.client.post("/v1/operations/cancel_document", json={"arguments": {"number": oldest.number}}, headers=svc.auth(svc.main.access_token))
        assert r.status_code == 200, r.text
        assert [d.number for d in svc.documents().values() if d.status == "CANCELLED"].count(oldest.number) == 1
        assert all(svc.documents()[d.id].status == "DRAFT" for d in drafts[1:])


def test_chosen_option_is_cancelled_whatever_the_words_were(guest):
    numbers = asks(guest.send("отмени платёж"), guest, guest.cancelled())
    before = guest.cancelled()
    guest.send(f"№ {numbers[1]}")
    assert guest.cancelled() - before == {numbers[1]}


def test_question_can_be_answered_by_ordinal_and_name(guest):
    (first, _, _), (second, other, _) = WAITING[guest.name]
    for words, number in (("вторую", second), (other.lower(), second), ("2", second), ("первую", first)):
        g = guest.__class__(guest.site, guest.name)
        before = g.cancelled()
        asks(g.send("отмени платёж"), g, before)
        g.send(words)
        assert g.cancelled() - before == {number}, words
