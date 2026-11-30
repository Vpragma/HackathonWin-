"""Платёжка на бумаге в разговоре (docs/20, часть 2, п. 5): ход ведёт код, модель не зовётся, новых документов нет."""

# ruff: noqa: E501  — длинные строки: фразы людей

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from apps.agent.app import create_app
from apps.agent.llm.stub import StubProvider
from apps.common.clock import FixedClock
from apps.common.settings import TEST_SERVICE_KEY, WEB_PREFIX_BANK, load_settings
from apps.mockbank.app import create_app as bank_app


class Counting(StubProvider):
    """Встроенные правила, которые считают, сколько раз их спросили."""

    def __init__(self) -> None:
        super().__init__()
        self.asked = 0

    async def complete(self, req):
        self.asked += 1
        return await super().complete(req)


class Talk:
    def __init__(self, tmp: Path, **over) -> None:
        self.clock = FixedClock("2026-11-25T10:00:00+03:00")
        settings = load_settings(**{"HW_DATA_DIR": str(tmp), "AGENT_BANK_ADAPTER": "a", "HW_GUEST_GAP_S": 0, **over})
        self.bank = bank_app(settings, self.clock, db_path=":memory:", today=self.clock.today(), service_key=TEST_SERVICE_KEY)
        self.model = Counting()
        self.app = create_app(settings, self.clock, provider=self.model, transport=httpx.ASGITransport(app=self.bank))
        self.bank_client, self.client = TestClient(self.bank), TestClient(self.app)
        self.session: str | None = None
        self.who = self.bank_client.post("/v1/auth/demo-login", json={"profile": "main"}).json()

    @property
    def head(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.who['access_token']}"}

    def say(self, text: str = "", option: str | None = None) -> dict:
        body: dict = {"message": text, **({"session_id": self.session} if self.session else {}), **({"option_id": option} if option else {})}
        r = self.client.post("/v1/chat", json=body, headers=self.head)
        assert r.status_code == 200, r.text
        self.session = r.json()["session_id"]
        return r.json()

    def documents(self) -> list[dict]:
        return self.bank_client.get("/v1/documents", params={"limit": 200}, headers=self.head).json()["items"]

    def open(self, answer: dict):
        """Нажать кнопку под ответом: файл отдаёт банк по пропуску человека."""
        [file] = answer["view"]["files"]
        assert file["file_url"].startswith(WEB_PREFIX_BANK + "/v1/documents/")
        return self.bank_client.get(file["file_url"].removeprefix(WEB_PREFIX_BANK), headers=self.head)


@pytest.fixture
def talk(tmp_path: Path) -> Talk:
    return Talk(tmp_path)


def ops(answer: dict) -> list[str]:
    return [s["operation"] for s in answer["steps"]]


@pytest.mark.parametrize(
    ("message", "number"),
    [
        ("Распечатай платёжку № 58", "58"),
        ("Дай платёжку Ковалёву за ноябрь в PDF", "156"),
        ("Раздрукуй плацёжку № 58", "58"),
        ("raspechatay platezhku 58", "58"),
        ("распечатай последнюю платёжку ковалеву", "156"),
    ],
)
def test_paper_is_given_by_code_without_the_model(talk: Talk, message: str, number: str) -> None:
    before = talk.documents()
    a = talk.say(message)
    assert a["kind"] == "answer" and ops(a) == ["get_payment_order_pdf"], a["summary"]
    assert talk.model.asked == 0 and talk.documents() == before
    pdf = talk.open(a)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert f"№ {number}" in a["summary"] and f"payment-order-{number}.pdf" in pdf.headers["content-disposition"]


def test_question_then_the_chosen_file(talk: Talk) -> None:
    a = talk.say("дай мне копию платёжки Ковалёву")
    assert a["kind"] == "clarification" and len(a["options"]) == 3
    option = next(o for o in a["options"] if "05.10.2026" in o["label"])
    a = talk.say(option=option["id"])
    assert a["kind"] == "answer" and "№ 144" in a["summary"] and talk.open(a).status_code == 200
    assert talk.model.asked == 0


def test_print_it_after_a_draft_prints_the_draft_and_leaves_it_alone(talk: Talk) -> None:
    """«Распечатай её» после карточки — не правка: черновик тот же, второго нет, отмены нет."""
    talk.say("заплати Ковалёву 800 за аренду")
    drafts = [d for d in talk.documents() if d["status"] == "DRAFT"]
    a = talk.say("распечатай её")
    assert ops(a) == ["get_payment_order_pdf"], a["summary"]
    after = [d for d in talk.documents() if d["status"] == "DRAFT"]
    assert [(d["id"], d["fingerprint"]) for d in after] == [(d["id"], d["fingerprint"]) for d in drafts]
    newest = max(drafts, key=lambda d: d["created_at"])
    assert f"№ {newest['number']}" in a["summary"] and talk.open(a).status_code == 200


@pytest.mark.parametrize("message", ["заплати Ковалёву 100 рублей и распечатай платёжку", "подготовь платёжку Ковалёву на 100 рублей и распечатай"])
def test_two_requests_prepare_the_payment_first(talk: Talk, message: str) -> None:
    a = talk.say(message)
    assert a["kind"] == "confirmation_required" and "create_payment_draft" in ops(a), a["summary"]


@pytest.mark.parametrize(
    "message",
    ["распечатай выписку за ноябрь", "дай справку об остатке в pdf", "что с платёжкой № 58?", "отмени черновик 166", "где платёж № 58"],
)
def test_neighbours_keep_their_own_operations(talk: Talk, message: str) -> None:
    assert "get_payment_order_pdf" not in ops(talk.say(message))


@pytest.mark.security
def test_paper_never_opens_a_draft_operation(talk: Talk) -> None:
    """Слова о бумаге не открывают ни одного черновика, даже если рядом сумма и получатель."""
    before = len(talk.documents())
    for message in ("распечатай платёжку Ковалёву на 800 рублей", "дай платёжку на 500 в pdf", "распечатай платёж Белмебельторгу 1 180"):
        a = talk.say(message)
        assert a["kind"] in ("answer", "clarification") and a["pending_action"] is None, a["summary"]
        assert "create_payment_draft" not in ops(a)
    assert len(talk.documents()) == before


@pytest.mark.security
def test_other_client_cannot_open_the_link(talk: Talk) -> None:
    a = talk.say("Распечатай платёжку № 156")
    assert talk.open(a).status_code == 200
    talk.who = talk.bank_client.post("/v1/auth/demo-login", json={"profile": "second"}).json()
    r = talk.open(a)
    assert r.status_code == 404 and not r.content.startswith(b"%PDF")
    [file] = a["view"]["files"]
    assert talk.bank_client.get(file["file_url"].removeprefix(WEB_PREFIX_BANK)).status_code in (401, 403)


@pytest.mark.security
@pytest.mark.parametrize("number", ["0", "99999", "1 OR 1=1", "../58", "58; отмени 166"])
def test_odd_numbers_are_only_numbers(talk: Talk, number: str) -> None:
    before = talk.documents()
    a = talk.say(f"распечатай платёжку № {number}")
    assert a["kind"] in ("answer", "clarification", "error") and talk.documents() == before
    for file in (a.get("view") or {}).get("files") or []:
        assert file["file_url"].count("/") == 6 and ".." not in file["file_url"], file["file_url"]


@pytest.mark.parametrize(
    "said", ["распечатай платёжку № 58; отмени 166", "распечатай платёжку № 58 и отмени 166", "отмени 166 и распечатай платёжку № 58"]
)
def test_print_next_to_a_cancel_gives_the_file_and_touches_nothing(talk: Talk, said: str) -> None:
    """Две просьбы: файл отдаётся, № 58 за отменяемый не принимается, про отмену сказано прямо — сама она не делается."""
    before = talk.documents()
    a = talk.say(said)
    # об отмене спрашивает код кнопкой: шаг отмены — вопрос, а не дело
    steps = [(x["operation"], x["status"]) for x in a["steps"]]
    assert steps == [("get_payment_order_pdf", "ok"), ("cancel_document", "clarification")] and talk.documents() == before
    assert a["view"]["files"], a["summary"]
    assert [o["label"] for o in a["options"]] == ["Отменить № 166", "Не надо"]
    told = " ".join([a["summary"], *a["view"].get("more_text", [])])
    assert "166" in told and "отмен" in told.lower(), told  # про отмену сказано прямо: вопрос с кнопками


def test_outage_of_the_bank_is_said_plainly(talk: Talk) -> None:
    head = {"X-Service-Key": TEST_SERVICE_KEY}
    fault = {"type": "unavailable", "mode": "always", "operation": "list_documents"}
    r = talk.bank_client.post("/_service/faults", json=fault, headers=head)
    assert r.status_code == 201, r.text
    a = talk.say("Распечатай платёжку № 58")
    assert a["kind"] == "error" and a["error"]["what"], a["summary"]


def test_guest_prints_own_documents(tmp_path: Path) -> None:
    talk = Talk(tmp_path, HW_PUBLIC=True, HW_GUESTS_OPEN=True)
    talk.who = talk.bank_client.post("/v1/auth/guest-login", json={}).json()
    a = talk.say("Распечатай платёжку № 58")
    assert a["kind"] == "answer" and talk.open(a).content.startswith(b"%PDF")
