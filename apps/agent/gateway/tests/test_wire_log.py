"""«Как помощник спросил банк»: настоящие запросы и ответы хода — владельцу хода, без пропусков, ключей и кодов."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from apps.agent.app import create_app as create_agent
from apps.agent.gateway import wire_log
from apps.agent.gateway.wire_log import WireLog
from apps.agent.llm.stub import StubProvider
from apps.common.clock import FixedClock
from apps.common.settings import load_settings
from apps.mockbank.app import create_app as create_bank_a
from apps.mockbank_b.app import create_app as create_bank_b

NOW = "2026-11-25T10:00:00+03:00"


@dataclass
class Stand:
    agent: TestClient
    banks: dict[str, TestClient]
    logins: dict[tuple[str, str], dict[str, str]]

    def headers(self, bank: str, who: str = "main", kind: str = "access") -> dict[str, str]:
        out = {"Authorization": f"Bearer {self.logins[bank, who][kind]}"}
        return {**out, "X-Bank": bank} if bank != "a" else out

    def chat(self, text: str, bank: str) -> dict[str, Any]:
        r = self.agent.post("/v1/chat", json={"message": text}, headers=self.headers(bank))
        assert r.status_code == 200, r.text
        return r.json()

    def wire(self, trace_id: str, bank: str, who: str = "main") -> httpx.Response:
        return self.agent.get(f"/v1/chat/turns/{trace_id}/wire", headers=self.headers(bank, who))


@pytest.fixture
def stand(tmp_path) -> Iterator[Stand]:  # noqa: ANN001
    os.environ["HW_TESTING"] = "1"
    clock = FixedClock(NOW)
    bs = load_settings(HW_DATA_DIR=str(tmp_path / "banks"))
    apps = {
        "a": create_bank_a(bs, clock, db_path=":memory:", service_key="k", processing_delay_ms=0),
        "b": create_bank_b(bs, clock, db_path=":memory:", service_key="k", processing_delay_ms=0),
    }
    st = load_settings(
        HW_DATA_DIR=str(tmp_path / "agent"),
        AGENT_BANK_ADAPTER="a",
        AGENT_BANK_URL="http://a.test",
        AGENT_BANK_B_URL="http://b.test",
    )
    agent = create_agent(
        st,
        clock,
        provider=StubProvider(),
        bank_transport=httpx.ASGITransport(app=apps["a"]),
        bank_b_transport=httpx.ASGITransport(app=apps["b"]),
        read_backoff_s=(0,),
    )
    logins: dict[tuple[str, str], dict[str, str]] = {}
    for key, app in apps.items():
        for who in ("main", "second"):
            logins[key, who] = app.state.core.login(who)[1]
    with TestClient(apps["a"]) as a, TestClient(apps["b"]) as b, TestClient(agent) as ag:
        yield Stand(ag, {"a": a, "b": b}, logins)


def test_turn_shows_real_exchange_in_the_format_of_its_bank(stand: Stand) -> None:
    seen: dict[str, dict[str, Any]] = {}
    for bank, api in (("a", "/v1"), ("b", "/open-api/v2")):
        trace = stand.chat("Сколько денег на счёте?", bank)["trace_id"]
        r = stand.wire(trace, bank)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["trace_id"] == trace and body["bank"] == bank and body["api"] == api and body["dropped"] == 0
        assert body["bank_name"] == {"a": "Банк Вежа", "b": "Банк Брама"}[bank]
        assert [x["n"] for x in body["exchanges"]] == list(range(1, len(body["exchanges"]) + 1))
        seen[bank] = next(x for x in body["exchanges"] if x["operation"] == "list_accounts")
    a, b = seen["a"], seen["b"]
    assert (a["method"], a["path"], a["status"]) == ("GET", "/v1/accounts", 200)
    assert (b["method"], b["path"], b["status"]) == ("GET", "/open-api/v2/ledgers", 200)
    assert a["response"]["items"][0]["balance"]["available"] == "4870.40"
    row = b["response"]["data"]["rows"][0]
    assert b["response"]["ok"] is True and row["rest"]["freeRest"] == {"units": 941230, "scale": 2}
    # это правда то, что отвечает банк: тот же запрос руками даёт то же тело
    real = stand.banks["b"].get("/open-api/v2/ledgers", headers={"X-Session-Key": stand.logins["b", "main"]["access"]})
    assert real.json()["data"]["rows"][0]["accountNo"] == row["accountNo"]


def test_same_payment_in_two_formats(stand: Stand) -> None:
    sent = {}
    for bank in ("a", "b"):
        reply = stand.chat("Заплати 800 за аренду", bank)
        assert reply["kind"] == "confirmation_required", reply["summary"]
        body = stand.wire(reply["trace_id"], bank).json()
        sent[bank] = next(x for x in body["exchanges"] if x["operation"] == "create_payment_draft")
    a, b = sent["a"], sent["b"]
    assert (a["method"], a["path"], a["status"]) == ("POST", "/v1/documents", 201)
    assert (b["method"], b["path"], b["status"]) == ("POST", "/open-api/v2/orders", 201)
    assert a["request"]["amount"] == "800.00" and a["request"]["counterparty_id"] == "cp_kovalev"
    assert b["request"]["sum"] == {"units": 80000, "scale": 2} and b["request"]["beneficiaryId"] == "cp_gurko_p"
    assert b["request"]["purposeCode"] == "2305" and a["response"]["status"] == "DRAFT"
    assert b["response"]["data"]["state"] == "DOC_NEW"


@pytest.mark.security
def test_only_the_owner_sees_the_wire(stand: Stand) -> None:
    trace = stand.chat("Сколько денег на счёте?", "b")["trace_id"]
    assert stand.wire(trace, "b").status_code == 200
    assert stand.wire(trace, "b", "second").status_code == 404, "другой клиент того же банка"
    assert stand.wire(trace, "a").status_code == 404, "клиент другого банка"
    assert stand.wire("tr_unknown", "b").status_code == 404
    assert stand.agent.get(f"/v1/chat/turns/{trace}/wire").status_code == 401
    for kind in ("sign", "phone"):
        r = stand.agent.get(f"/v1/chat/turns/{trace}/wire", headers=stand.headers("b", kind=kind))
        assert r.status_code == 401, kind


@pytest.mark.security
def test_no_tokens_keys_or_codes_in_the_wire(stand: Stand) -> None:
    for bank in ("a", "b"):
        reply = stand.chat("Заплати 800 за аренду", bank)
        doc = reply["pending_action"]
        code = stand.agent.post(
            f"/v1/confirm/{doc['document_id']}/code",
            json={"fingerprint": doc["fingerprint"]},
            headers={**stand.headers(bank, kind="sign"), "Idempotency-Key": f"w-{bank}"},
        )
        assert code.status_code == 200, code.text
        sms = (
            stand.banks[bank]
            .get("/v1/phone/messages", headers={"Authorization": f"Bearer {stand.logins[bank, 'main']['phone']}"})
            .json()["items"][-1]["code"]
        )
        stand.agent.post(
            f"/v1/confirm/{doc['document_id']}/sign",
            headers={**stand.headers(bank, kind="sign"), "Idempotency-Key": f"ws-{bank}"},
            json={"fingerprint": doc["fingerprint"], "challenge_id": code.json()["challenge_id"], "code": sms},
        )
        text = json.dumps(stand.wire(reply["trace_id"], bank).json(), ensure_ascii=False)
        for secret in (*stand.logins[bank, "main"].values(), sms):
            assert secret not in text
        low = text.lower()
        for word in (
            "bearer",
            "authorization",
            "x-session-key",
            "x-service-key",
            "idempotency-key",
            "x-unique-key",
            "signature-code",
            "confirm-code",
        ):
            assert word not in low, word


def test_failed_exchange_is_shown_as_it_was(stand: Stand) -> None:
    fault = {"type": "unavailable", "mode": "once", "operation": "list_accounts"}
    stand.banks["b"].post("/_service/faults", json=fault, headers={"X-Service-Key": "k"})
    reply = stand.chat("Сколько денег на счёте?", "b")
    rows = stand.wire(reply["trace_id"], "b").json()["exchanges"]
    assert 503 in [x["status"] for x in rows] and reply["kind"] == "answer"
    bad = next(x for x in rows if x["status"] == 503)
    assert bad["response"]["fault"]["kind"] == "E_DOWN"


def _add(
    log: WireLog, trace: str, *, response: Any = None, request: Any = None, url: str = "/v1/x?a=1", params: Any = None
) -> None:
    log.add(
        trace,
        api="/v1",
        at=datetime(2026, 11, 25, tzinfo=UTC),
        ms=1.9,
        method="GET",
        url=url,
        params=params,
        request=request,
        status=200,
        response=response,
    )


def test_ring_keeps_last_200_turns_and_40_exchanges() -> None:
    log = WireLog()
    for n in range(230):
        _add(log, f"tr_{n}")
    assert len(log) == 200 and log.turn("tr_29") is None and log.turn("tr_30") is not None
    for _ in range(50):
        _add(log, "tr_229")
    turn = log.turn("tr_229")
    assert turn is not None and len(turn["exchanges"]) == 40 and turn["dropped"] == 11
    _add(log, "")  # вне хода (проверка пропуска) ничего не пишется
    assert log.turn("") is None


def test_long_things_are_cut_and_secrets_hidden() -> None:
    log = WireLog()
    _add(
        log,
        "tr_1",
        response={"items": [{"n": i} for i in range(28)], "text": "я" * 900},
        request={"access_token": "ac_secret", "code": "123456", "purpose_code": "2305"},
        params=[("token", "zzz"), ("q", "Гурко")],
    )
    turn = log.turn("tr_1")
    assert turn is not None
    x = turn["exchanges"][0]
    assert len(x["response"]["items"]) == 6 and x["response"]["items"][-1] == {"…": "ещё 23"} and x["truncated"]
    assert len(x["response"]["text"]) == wire_log.MAX_TEXT + 1
    assert x["request"] == {"access_token": "скрыто", "code": "скрыто", "purpose_code": "2305"}
    assert x["query"] == {"a": "1", "token": "скрыто", "q": "Гурко"} and x["path"] == "/v1/x" and x["ms"] == 1
    _add(log, "tr_2", response={f"k{i}": "текст " * 40 for i in range(120)})
    big = log.turn("tr_2")["exchanges"][0]  # type: ignore[index]
    assert big["truncated"] and len(big["response"]) == wire_log.MAX_BODY + 1
