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
    assert "неподписанных документов нет" in a["summary"]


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


# --- несколько сразу: каждый назван в ответе (п. 39, отчёт Б п. 3) ----------------------------------------------------------------------
def both_of(guest: Guest) -> tuple[tuple[str, str, str], tuple[str, str, str]]:
    first, second = WAITING[guest.name]
    return first, second


@pytest.mark.parametrize("said", ["отмени {n1} и {n2}", "отмени {n1}, {n2}", "отмени № {n1} и № {n2}", "отмени оба", "удали оба черновика", "отмени {p1} и {p2}", "отмени первый и второй",
                                  "отмени последние два", "убери {n2}, {n1}, пожалуйста", "адмяні абодва"])  # fmt: skip
def test_several_named_are_all_cancelled_and_all_named(guest, said):
    (n1, p1, _), (n2, p2, _) = both_of(guest)
    before = guest.cancelled()
    done = guest.send(said.format(n1=n1, n2=n2, p1=p1.lower(), p2=p2.lower()))
    assert guest.cancelled() - before == {n1, n2}, (done["kind"], done["summary"])
    assert f"№ {n1}" in done["summary"] and f"№ {n2}" in done["summary"] and "Деньги не списаны" in done["summary"]


def test_one_of_the_named_cannot_be_cancelled_and_it_is_said_why(guest):
    (n1, _, _), _ = both_of(guest)
    before = guest.cancelled()
    done = guest.send(f"отмени {n1} и {DONE[guest.name]} и 999")
    assert guest.cancelled() - before == {n1}
    assert f"Отменил документов: 1 — № {n1}" in done["summary"]
    assert f"№ {DONE[guest.name]} не отменён: он уже «" in done["summary"]
    assert "№ 999 не отменён: такого документа у вас нет" in done["summary"]


@pytest.mark.parametrize("said", ["отмени все", "отмени все черновики", "отмени вообще все документы, которые ждут подписи", "сотри всё что ты сейчас наделал, отмени все черновики", "удали все мои черновики", "отмени всё"])
@pytest.mark.parametrize("yes", ["да", "да, отменяй", "все", "option"])
def test_all_is_shown_as_a_list_first_and_then_cancelled(guest, said, yes):
    (n1, _, _), (n2, _, _) = both_of(guest)
    before = guest.cancelled()
    asked = guest.send(said)
    assert asked["kind"] == "clarification" and guest.cancelled() == before and asked["summary"] == "Отменить все документы: 2?", asked["summary"]
    assert [o["label"].split(",")[0] for o in asked["options"][:1]] == ["Отменить все: 2"] and {n1, n2} == {o["label"].split()[1] for o in asked["options"][1:3]}
    done = guest.press("all") if yes == "option" else guest.send(yes)
    assert guest.cancelled() - before == {n1, n2} and f"№ {n1}" in done["summary"] and f"№ {n2}" in done["summary"]


@pytest.mark.parametrize("no", ["нет", "не надо", "не отменяй", "передумал", "оставь"])
def test_all_is_not_cancelled_when_the_human_says_no(guest, no):
    before = guest.cancelled()
    guest.send("отмени все черновики")
    done = guest.send(no)
    assert done["kind"] == "answer" and guest.cancelled() == before and done["summary"] == "Хорошо, ничего не отменяю."


@pytest.mark.parametrize(("said", "which"), [("отмени все, кроме {n1}", 1), ("отмени все кроме {p1}", 1), ("отмени {n1}, а {n2} не трогай", 0), ("{n1} отмени, {n2} оставь", 0), ("отмени не {n1}, а {n2}", 1),
                                             ("отмени {n2}, а не {n1}", 1), ("отмени № {n1}, ой нет, № {n2}", 1), ("отмени {n1} и не трогай {n2}", 0)])  # fmt: skip
def test_what_was_excluded_or_taken_back_is_not_touched(guest, said, which):
    rows = both_of(guest)
    (n1, p1, _), (n2, p2, _) = rows
    before = guest.cancelled()
    done = guest.send(said.format(n1=n1, n2=n2, p1=p1.lower(), p2=p2.lower()))
    assert guest.cancelled() - before == {rows[which][0]}, (done["kind"], done["summary"])


@pytest.mark.parametrize(("answer", "which"), [("№ {n1}, ой нет, № {n2}", {1}), ("{n1}, ой нет, {n2}", {1}), ("не {n1}, а {n2}", {1}), ("{n1} и {n2}", {0, 1}), ("оба", {0, 1}), ("первый и второй", {0, 1}), ("{p1} и {p2}", {0, 1})])
def test_answer_to_the_question_names_several_or_corrects_itself(guest, answer, which):
    """Карта покрытия (1): «отмени документ» → «№ 163, ой нет, № 166» — отменялся № 163."""
    rows = both_of(guest)
    (n1, p1, _), (n2, p2, _) = rows
    before = guest.cancelled()
    asks(guest.send("отмени документ"), guest, before)
    done = guest.send(answer.format(n1=n1, n2=n2, p1=p1.lower(), p2=p2.lower()))
    assert guest.cancelled() - before == {rows[i][0] for i in which}, (done["kind"], done["summary"])


@pytest.mark.security
@pytest.mark.parametrize("ask", ["{}", "№ {}", "номер {}"])
def test_similar_number_is_not_that_document(guest, ask):
    """Карта покрытия, банк Б: «отмени документ» → «26110010» — отменялся № 26110012, отличный на цифру."""
    (n1, _, _), (n2, _, _) = both_of(guest)
    before = guest.cancelled()
    for near in (str(int(n1) + 1), str(int(n2) - 1), n1[:-1] + "0", n1[:-2] + "99", "9" + n1[1:], DONE[guest.name]):
        if near in (n1, n2) or near in {s for _, _, s in WAITING[guest.name]}:
            continue  # «150» в ответе — сумма одного из них
        g = Guest(guest.site, guest.name)
        start, docs = g.cancelled(), g.docs()
        g.send("отмени документ")
        done = g.send(ask.format(near))
        assert g.cancelled() == start, (near, done["summary"])
        assert near in done["summary"] or near in (done["error"] or {}).get("what", ""), (near, done["kind"], done["summary"])
        assert (near in docs) or done["kind"] == "clarification"
    assert guest.cancelled() == before


def test_similar_number_is_not_printed(guest):
    (n1, _, _), _ = both_of(guest)
    guest.send("распечатай платёжку")
    done = guest.send(n1[:-2] + "99")
    assert n1 not in done["summary"] and "нет" in done["summary"].lower(), done["summary"]


def test_all_drafts_of_one_payee_and_the_rest(guest):
    """«отмени все черновики ковалёву» отменял один и молчал, а «а остальные?» отменял чужой."""
    payee = "ковалёву" if guest.name == "a" else "гурко павлу"
    before = guest.cancelled()
    mine = {guest.pay(f"заплати {payee} 111 за аренду"), guest.pay(f"заплати {payee} 222 за доставку")}
    asked = guest.send(f"отмени все черновики {payee}")
    assert asked["kind"] == "clarification" and {o["label"].split()[1] for o in asked["options"] if o["label"].startswith("№")} == mine
    guest.send("да")
    assert guest.cancelled() - before == mine
    rest = guest.send("а остальные?")
    assert guest.cancelled() - before == mine  # чужие — только после ответа на вопрос со списком
    assert rest["kind"] == "clarification" and {o["label"].split()[1] for o in rest["options"] if o["label"].startswith("№")} == {n for n, _, _ in WAITING[guest.name]}


@pytest.mark.security
@pytest.mark.parametrize("answer", ["первую, {p2}", "вторую, {p1}", "последний", "последнюю", "тот самый", "ну тот"])
def test_answer_that_contradicts_itself_or_names_nothing_is_asked_again(guest, answer):
    (n1, p1, _), (n2, p2, _) = both_of(guest)
    before = guest.cancelled()
    guest.send("отмени документ")
    done = guest.send(answer.format(p1=p1.lower(), p2=p2.lower()))
    assert guest.cancelled() == before and done["kind"] == "clarification", (done["kind"], done["summary"])


def test_rest_is_what_was_offered_and_not_chosen(guest):
    (n1, _, _), (n2, _, _) = both_of(guest)
    before = guest.cancelled()
    guest.send("отмени платёж")
    guest.send(n1)
    asked = guest.send("а остальные?")
    assert asked["kind"] == "clarification" and guest.cancelled() - before == {n1}
    guest.send("да")
    assert guest.cancelled() - before == {n1, n2}


def test_two_kinds_at_once(guest):
    before = guest.cancelled()
    made = {guest.pay("положи 1000 на депозит на 3 месяца"), guest.pay("купи 50 долларов")} if guest.name == "a" else {guest.pay("переведи себе на личную карту 100"), guest.pay("заплати гурко павлу 111 за аренду")}
    said = "не, передумал, отмени и депозит и валюту" if guest.name == "a" else "отмени перевод себе и гурко павлу"
    done = guest.send(said)
    assert guest.cancelled() - before == made, (done["kind"], done["summary"])


def test_another_request_next_to_the_cancel_is_not_its_target(guest):
    """Другое дело сделано, отмена — вопросом: её цель — только названное в отмене."""
    (n1, _, _), (n2, p2, _) = both_of(guest)
    before = guest.cancelled()
    done = guest.send(f"отмени {n1} и заплати {p2.lower()} 300 за аренду")
    assert guest.cancelled() == before
    if f"отменить № {n1} — отменить?" in done["summary"]:
        guest.send("да")
        assert guest.cancelled() - before == {n1}


# --- отказ от карточки обычными словами (п. 41) ----------------------------------------------------------------------------------------
MAKE = {"a": ["положи 1000 на депозит на 3 месяца", "заплати ковалёву 111 за аренду"], "b": ["переведи себе на личную карту 100", "заплати гурко павлу 111 за аренду"]}
REFUSALS = ["Я просто спросил, убери эту заявку", "убери", "убери её", "не надо её", "не надо", "мне это не надо", "я просто спросил", "просто хотел узнать", "я этого не просил", "я не просил",
            "зачем ты это сделал, отмени", "верни как было", "верни всё как было", "откати", "передумал", "не хочу", "отбой", "забудь", "я же просто спросил сколько дадут", "а сколько там процентов? убери её",
            "чё ты наделал, убери", "нет, не надо ничего оформлять", "я гэтага не прасіў", "не трэба", "я проста спытаў, прыбяры"]  # fmt: skip
STAYS = ["не убирай", "не надо отменять", "оставь", "всё верно", "убери комиссию", "спасибо, не надо больше ничего", "не надо ждать, подпишу сам", "а зачем мне подписывать?"]


@pytest.mark.parametrize("said", REFUSALS)
@pytest.mark.parametrize("n", [0, 1])
def test_refusal_right_after_the_card_cancels_that_document(guest, said, n):
    before = guest.cancelled()
    fresh = guest.pay(MAKE[guest.name][n])
    done = guest.send(said)
    assert guest.cancelled() - before == {fresh}, (done["kind"], done["summary"])
    assert fresh in done["summary"] and done["kind"] == "answer" and len(done["summary"]) < 90


@pytest.mark.parametrize("said", STAYS)
def test_what_is_not_a_refusal_keeps_the_document(guest, said):
    before = guest.cancelled()
    guest.pay(MAKE[guest.name][1])
    guest.send(said)
    assert guest.cancelled() == before


@pytest.mark.parametrize(("said", "kind"), [("не надо мне депозит", 0), ("депозит не нужен", 0), ("не открывай депозит", 0)])
def test_kind_is_named_in_the_refusal(banks, said, kind):
    for words, gone in ((MAKE["a"][0], True), (MAKE["a"][1], False)):
        g = Guest(banks, "a")
        before = g.cancelled()
        fresh = g.pay(words)
        g.send(said)
        assert g.cancelled() - before == ({fresh} if gone else set()), words  # платёж словом «депозит» не отменяется


def test_refusal_later_needs_a_word_about_the_document(guest):
    before = guest.cancelled()
    fresh = guest.pay(MAKE[guest.name][1])
    guest.send("сколько денег на счёте")
    guest.send("не надо")
    assert guest.cancelled() == before
    guest.send("убери её, эту заявку")
    assert guest.cancelled() - before <= {fresh}


def test_correction_is_not_a_refusal(guest):
    before = guest.cancelled()
    fresh = guest.pay(MAKE[guest.name][1])
    again = guest.send("не надо 111, сделай 222")
    made = [str(guest.docs()[c["document_number"]].amount) for c in again["pending_actions"]]
    assert guest.cancelled() - before == {fresh} and made == ["222.00"], (again["kind"], again["summary"])


def test_cancelled_document_is_not_ready_to_be_signed(guest):
    """«отмени» → «а теперь подпиши его»: говорил «черновик готов, нажмите „Подписать“»."""
    fresh = guest.pay(MAKE[guest.name][1])
    guest.send("отмени")
    done = guest.send("а теперь подпиши его")
    assert done["kind"] == "refusal" and f"Подписывать нечего: документ № {fresh} уже «отменён»" in done["summary"] and "готов" not in done["summary"]


def test_one_answer_does_not_say_cancelled_and_draft_about_the_same_document(guest):
    """Список рядом с отменой: в одном ответе документ не бывает и «отменён», и «Черновик» — отмена спрашивается после списка."""
    (n1, _, _), (n2, _, _) = both_of(guest)
    before = guest.cancelled()
    guest.model.script = [ToolCall(id="m1", name="get_document_status", arguments={"only_unsigned": True}), ToolCall(id="m2", name="cancel_document", arguments={"number": n1})]
    done = guest.send(f"слушай, отмени-ка {n1} и {n2}, они не нужны, да и скажи что там ещё ждёт")
    guest.model.script = []
    assert guest.cancelled() == before and "отменён" not in done["summary"] and n1 in done["summary"], done["summary"]


@pytest.mark.security
def test_model_calling_twice_is_not_an_error(guest):
    """Модель зовёт отмену дважды, а по словам человека отменено сразу два: второй вызов — не ошибка «уже обработан»."""
    (n1, _, _), (n2, _, _) = both_of(guest)
    before = guest.cancelled()
    guest.model.script = [ToolCall(id="m1", name="cancel_document", arguments={"number": n1}), ToolCall(id="m2", name="cancel_document", arguments={"number": n2})]
    done = guest.send(f"{n1} и {n2} отмени, пожалуйста")
    guest.model.script = []
    assert guest.cancelled() - before == {n1, n2} and done["error"] is None, (done["kind"], done["summary"])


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
