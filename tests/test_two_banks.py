"""Два банка в одном помощнике (пункт 3.8): банк А и банк Б с другим форматом API работают одновременно.

Живая связка внутри процесса: оба банка — их `create_app`, помощник ходит к ним по HTTP через свои адаптеры.
Проверяется главное: ядро помощника одно, банк выбирает вход человека, а не текст и не заголовок сам по себе.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from apps.agent.app import create_app as create_agent
from apps.agent.llm.stub import StubProvider
from apps.common import bank_b_wire as wire
from apps.common.bank import BankError, BankErrorCode
from apps.common.clock import FixedClock
from apps.common.settings import load_settings
from apps.mockbank.app import create_app as create_bank_a
from apps.mockbank_b.app import create_app as create_bank_b

NOW = "2026-11-25T10:00:00+03:00"
A_MONEY, B_MONEY = "4 870,40", "9 412,30"  # доступно; у банка Б — вместе с овердрафтом


class Recorder(httpx.AsyncBaseTransport):
    def __init__(self, inner: httpx.AsyncBaseTransport) -> None:
        self.inner = inner
        self.paths: list[str] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.paths.append(request.url.path)
        return await self.inner.handle_async_request(request)


@dataclass
class Stand:
    bank_a: TestClient
    bank_b: TestClient
    agent: TestClient
    a: dict[str, Any]  # вход демо-ИП в банк А
    b: dict[str, Any]  # вход демо-ИП в банк Б
    to_a: Recorder
    to_b: Recorder

    @staticmethod
    def h(token: str, bank: str | None = None, write: bool = False) -> dict[str, str]:
        out = {"Authorization": f"Bearer {token}"}
        if bank:
            out["X-Bank"] = bank
        if write:
            out["Idempotency-Key"] = "two-" + uuid.uuid4().hex
        return out

    def chat(self, text: str, token: str, bank: str | None = None, **extra: Any) -> dict[str, Any]:
        r = self.agent.post("/v1/chat", json={"message": text, **extra}, headers=self.h(token, bank))
        assert r.status_code == 200, r.text
        return r.json()


@pytest.fixture
def stand(tmp_path) -> Iterator[Stand]:  # noqa: ANN001
    os.environ["HW_TESTING"] = "1"
    clock = FixedClock(NOW)
    bank_settings = load_settings(HW_DATA_DIR=str(tmp_path / "banks"), HW_BANK_PROCESSING_DELAY_MS="0")
    app_a = create_bank_a(bank_settings, clock, db_path=":memory:", service_key="k", processing_delay_ms=0)
    app_b = create_bank_b(bank_settings, clock, db_path=":memory:", service_key="k", processing_delay_ms=0)
    to_a, to_b = Recorder(httpx.ASGITransport(app=app_a)), Recorder(httpx.ASGITransport(app=app_b))
    agent_settings = load_settings(
        HW_DATA_DIR=str(tmp_path / "agent"),
        AGENT_BANK_ADAPTER="a",
        AGENT_BANK_URL="http://bank-a.test",
        AGENT_BANK_B_URL="http://bank-b.test",
    )
    agent_app = create_agent(agent_settings, clock, provider=StubProvider(), bank_transport=to_a,
                             bank_b_transport=to_b, read_backoff_s=(0,))  # fmt: skip
    with TestClient(app_a) as bank_a, TestClient(app_b) as bank_b, TestClient(agent_app) as agent:
        a = bank_a.post("/v1/auth/demo-login", json={"profile": "main"}).json()
        b = bank_b.post("/v1/auth/demo-login", json={"profile": "main"}).json()
        yield Stand(bank_a, bank_b, agent, a, b, to_a, to_b)


def test_same_question_two_banks_two_answers(stand: Stand) -> None:
    """Один и тот же вопрос, одно ядро — ответ из того банка, в который вошёл человек."""
    in_a = stand.chat("Сколько денег на счёте?", stand.a["access_token"])
    in_b = stand.chat("Сколько денег на счёте?", stand.b["access_token"], bank="b")
    assert in_a["kind"] == in_b["kind"] == "answer"
    assert A_MONEY in in_a["summary"] and B_MONEY not in in_a["summary"]
    assert B_MONEY in in_b["summary"] and A_MONEY not in in_b["summary"]
    # к банку Б помощник ходил только в его API для партнёров, к банку А — только в /v1
    assert stand.to_b.paths and all(p.startswith(wire.BANK_B_PREFIX + "/") for p in stand.to_b.paths)
    assert stand.to_a.paths and all(p.startswith("/v1/") for p in stand.to_a.paths)


@pytest.mark.security
def test_bank_is_chosen_by_login_not_by_header_alone(stand: Stand) -> None:
    """Заголовок только выбирает адаптер. Пропуск банка А в банке Б не действует, и наоборот."""
    cross_b = stand.agent.post("/v1/chat", json={"message": "Сколько денег на счёте?"},
                               headers=stand.h(stand.a["access_token"], "b"))  # fmt: skip
    cross_a = stand.agent.post("/v1/chat", json={"message": "Сколько денег на счёте?"},
                               headers=stand.h(stand.b["access_token"]))  # fmt: skip
    assert cross_b.status_code == 401 and cross_a.status_code == 401
    # неизвестное значение заголовка — отказ, а не банк по умолчанию: даже со своим пропуском банка А
    odd = stand.agent.post("/v1/chat", json={"message": "Сколько денег на счёте?"},
                           headers=stand.h(stand.a["access_token"], "zzz"))  # fmt: skip
    assert odd.status_code == 400 and A_MONEY not in odd.text and B_MONEY not in odd.text


@pytest.mark.security
def test_dialogs_of_two_banks_do_not_mix(stand: Stand) -> None:
    """Клиент банка Б — другой клиент: диалог и запрос из банка А по его пропуску не открыть."""
    in_a = stand.chat("Сколько денег на счёте?", stand.a["access_token"])
    in_b = stand.chat("Сколько денег на счёте?", stand.b["access_token"], bank="b")
    assert in_a["session_id"] != in_b["session_id"]
    trace_a = stand.agent.get(f"/v1/traces/{in_a['trace_id']}", headers=stand.h(stand.b["access_token"], "b"))
    trace_b = stand.agent.get(f"/v1/traces/{in_b['trace_id']}", headers=stand.h(stand.a["access_token"]))
    assert trace_a.status_code == 404 and trace_b.status_code == 404
    own = stand.agent.get(f"/v1/traces/{in_b['trace_id']}", headers=stand.h(stand.b["access_token"], "b"))
    assert own.status_code == 200
    # продолжить диалог из другого банка нельзя: для клиента банка Б его нет
    foreign = stand.agent.post("/v1/chat", json={"message": "А на валютном?", "session_id": in_a["session_id"]},
                               headers=stand.h(stand.b["access_token"], "b"))  # fmt: skip
    assert foreign.status_code == 404


def test_payment_in_bank_b_goes_all_the_way_and_only_there(stand: Stand) -> None:
    """Платёж в банке Б: черновик готовит помощник, подписывает человек кодом — всё в банке Б и в его формате."""
    before_a = len(stand.bank_a.get("/v1/documents", headers=stand.h(stand.a["access_token"])).json()["items"])
    reply = stand.chat("Заплати Гурко Павлу 300 за аренду", stand.b["access_token"], bank="b")
    assert reply["kind"] == "confirmation_required", reply["summary"]
    action = reply["pending_action"]
    doc_id, fingerprint = action["document_id"], action["fingerprint"]

    sign = stand.h(stand.b["sign_token"], "b", write=True)
    code = stand.agent.post(f"/v1/confirm/{doc_id}/code", json={"fingerprint": fingerprint}, headers=sign)
    assert code.status_code == 200, code.text
    sms = stand.bank_b.get("/v1/phone/messages", headers=stand.h(stand.b["phone_token"])).json()["items"]
    digits = [m["code"] for m in sms if m.get("document_id") == doc_id][-1]
    done = stand.agent.post(
        f"/v1/confirm/{doc_id}/sign",
        json={"fingerprint": fingerprint, "challenge_id": code.json()["challenge_id"], "code": digits},
        headers=stand.h(stand.b["sign_token"], "b", write=True),
    )
    assert done.status_code == 200, done.text
    stand.bank_b.post("/_service/process", headers={"X-Service-Key": "k"})

    in_b = stand.bank_b.get(f"/v1/documents/{doc_id}", headers=stand.h(stand.b["access_token"])).json()
    assert in_b["status"] in ("ACCEPTED", "EXECUTED") and in_b["amount"] == "300.00" and in_b["created_via"] == "agent"
    # в банке А ничего не появилось и подписи туда не уходили
    after_a = stand.bank_a.get("/v1/documents", headers=stand.h(stand.a["access_token"])).json()["items"]
    assert len(after_a) == before_a
    assert not any("/sign" in p or "signature-code" in p for p in stand.to_a.paths)
    assert f"/open-api/v2/orders/{doc_id}/confirm" in stand.to_b.paths
    assert f"/open-api/v2/orders/{doc_id}/confirm-code" in stand.to_b.paths
    # без заголовка тот же запрос ушёл бы в банк А — и его пропуск «подпись» банка Б там не действует
    wrong = stand.agent.get(f"/v1/confirm/{doc_id}/status", headers=stand.h(stand.b["sign_token"]))
    assert wrong.status_code in (401, 404)


def test_capabilities_name_both_banks(stand: Stand) -> None:
    caps_a = stand.agent.get("/v1/capabilities", headers=stand.h(stand.a["access_token"])).json()
    caps_b = stand.agent.get("/v1/capabilities", headers=stand.h(stand.b["access_token"], "b")).json()
    assert [b["id"] for b in caps_a["banks"]] == ["a", "b"]
    assert [b["id"] for b in caps_a["banks"] if b["active"]] == ["a"]
    assert [b["id"] for b in caps_b["banks"] if b["active"]] == ["b"]
    names = [[o["name"] for o in caps["operations"]] for caps in (caps_a, caps_b)]
    assert names[0] == names[1], "операции одни и те же: ядро о банке не знает"
    off = [{o["name"] for o in caps["operations"] if not o["available"]} for caps in (caps_a, caps_b)]
    # чего банк не умеет, говорит его переходник
    assert off[0] == {"get_overdraft", "change_overdraft"} & set(names[0])
    assert off[1] == {"create_deposit_order", "create_fx_order", "get_fx_rates", "get_loan_info",
                      "create_loan_repayment", "create_credit_request"}  # fmt: skip


@pytest.mark.security
@pytest.mark.parametrize("name", ["tz", "c", "aa", "bank-b", "a,b", "  z ", "bb" * 20, "б"])
def test_unknown_bank_is_refused_and_no_bank_sees_the_pass(stand: Stand, name: str) -> None:
    """Банк, которого помощник не знает: отказ 400. Банк по умолчанию брать нельзя — в него ушёл бы чужой пропуск."""
    asked = len(stand.to_a.paths), len(stand.to_b.paths)
    head = {**stand.h(stand.b["access_token"]), "X-Bank": name.encode("utf-8")}
    for method, path, body in (
        ("POST", "/v1/chat", {"message": "Сколько денег на счёте?"}),
        ("POST", "/v1/confirm/doc_1/code", {"fingerprint": "f" * 64}),
        ("GET", "/v1/capabilities", None),
        ("POST", "/v1/operations/get_balances", {}),
    ):
        r = stand.agent.request(method, path, json=body, headers=head)
        assert r.status_code == 400 and r.json()["error"]["code"] == "BAD_REQUEST", (path, r.status_code, r.text[:120])
        assert "не знает" in r.json()["error"]["what"]
    assert (len(stand.to_a.paths), len(stand.to_b.paths)) == asked, "пропуск ушёл в банк"


@pytest.mark.security
def test_two_bank_names_in_one_request_are_refused(stand: Stand) -> None:
    asked = len(stand.to_a.paths), len(stand.to_b.paths)
    head = [("Authorization", f"Bearer {stand.b['access_token']}"), ("X-Bank", "a"), ("X-Bank", "b")]
    r = stand.agent.post("/v1/chat", json={"message": "Сколько денег на счёте?"}, headers=head)
    assert r.status_code == 400
    assert (len(stand.to_a.paths), len(stand.to_b.paths)) == asked


def test_known_bank_in_any_case_and_an_empty_header_still_work(stand: Stand) -> None:
    for bank, login in (("B", stand.b), (" b ", stand.b), ("A", stand.a), ("", stand.a)):
        r = stand.agent.post("/v1/chat", json={"message": "Сколько денег на счёте?"},
                             headers={**stand.h(login["access_token"]), "X-Bank": bank})  # fmt: skip
        assert r.status_code == 200 and r.json()["kind"] == "answer", (bank, r.text[:120])


@pytest.mark.security
def test_unknown_bank_named_by_code_is_refused_too(stand: Stand) -> None:
    connector = stand.agent.app.state.connector  # type: ignore[attr-defined]
    for call in (lambda: connector.pick("tz"), lambda: connector.gateway("pass", bank="tz"),
                 lambda: connector.display_name("tz")):  # fmt: skip
        with pytest.raises(BankError) as err:
            call()
        assert err.value.code is BankErrorCode.ACCESS_DENIED
    assert connector.pick("b") == "b" and connector.pick(None) == "a"
