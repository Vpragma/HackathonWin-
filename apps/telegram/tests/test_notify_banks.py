"""Помощник пишет первым — на настоящих имитациях банков А и Б внутри процесса (docs/20, часть 2, п. 3).

Здесь всё настоящее, кроме Telegram: вход, привязка маршрутом, пропуск со сроком, документы и отказы самого банка. Числа
сверяются с ответами банка, а не вписаны в тест.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from apps.agent.app import create_app
from apps.agent.llm.stub import StubProvider
from apps.agent.obs.journal import Journal
from apps.common.clock import FixedClock
from apps.common.money import format_money, normalize_spaces
from apps.common.settings import load_settings
from apps.mockbank.app import create_app as create_bank
from apps.mockbank.seed import Transaction
from apps.mockbank_b.app import create_app as create_bank_b
from apps.telegram import install
from apps.telegram import notify as n
from apps.telegram.tests.notify_env import journal_text
from apps.telegram.tests.test_bot import CHAT, OTHER_CHAT, TOKEN, FakeTelegram

KEY = "notify-test-service-key"
SITE = "https://bank.example"
MORNING = "2026-11-25T10:00:00+03:00"


class Spy(httpx.ASGITransport):
    """Банк внутри процесса; запоминает, что у него спрашивали."""

    def __init__(self, app: Any) -> None:
        super().__init__(app=app)
        self.seen: list[httpx.Request] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        return await super().handle_async_request(request)


class SlowTelegram(httpx.AsyncBaseTransport):
    """Как настоящий длинный опрос: getUpdates отвечает не сразу."""

    def __init__(self, tg: FakeTelegram) -> None:
        self.tg = tg

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        await request.aread()
        if request.url.path.endswith("getUpdates"):
            await asyncio.sleep(0.05)
        return self.tg.handler(request)


@dataclass
class World:
    clock: FixedClock
    agent: Any
    client: TestClient
    banks: dict[str, Any]
    http: dict[str, TestClient]
    spies: dict[str, Spy]
    tg: FakeTelegram = field(default_factory=FakeTelegram)

    @property
    def state(self) -> Any:
        return self.agent.state.telegram

    def login(self, bank: str = "a", profile: str = "main") -> dict[str, Any]:
        r = self.http[bank].post("/v1/auth/demo-login", json={"profile": profile})
        assert r.status_code == 200, r.text
        return r.json()

    def link(self, who: dict[str, Any], bank: str = "a", chat: int = CHAT) -> str:
        head = {"Authorization": f"Bearer {who['access_token']}", **({"X-Bank": bank} if bank != "a" else {})}
        r = self.client.post("/v1/channels/telegram/link", headers=head)
        assert r.status_code == 200, r.text
        self.tg.say(chat, f"/start {r.json()['code']}")
        asyncio.run(self.state.bot.poll_once(timeout=0))
        return self.tg.sent[-1]["text"]

    def tick(self, chat: int = CHAT) -> list[str]:
        before = len(self.tg.sent)
        asyncio.run(self.state.notifier.tick())
        got = [(m["chat_id"], normalize_spaces(m["text"])) for m in self.tg.sent[before:]]
        assert all(c == chat for c, _ in got), got
        return [text for _, text in got]

    def get(self, who: dict[str, Any], path: str, bank: str = "a", **params: Any) -> Any:
        r = self.http[bank].get(path, params=params, headers={"Authorization": f"Bearer {who['access_token']}"})
        assert r.status_code == 200, r.text
        return r.json()

    def button(self) -> dict[str, str]:
        return self.tg.markups[-1]["inline_keyboard"][0][0]

    def pay(self, who: dict[str, Any], amount: str = "800.00") -> dict[str, Any]:
        """Человек подписал платёж Ковалёву кодом из окна «телефон»; банк обработал."""
        bank, n_ = self.http["a"], len(self.banks["a"].state.core.data.documents)
        access = {"Authorization": f"Bearer {who['access_token']}"}
        sign = {"Authorization": f"Bearer {who['sign_token']}"}
        body = {"from_account_id": "acc_main_byn", "counterparty_id": "cp_kovalev", "amount": amount,
                "purpose": f"Аренда помещения, {n_}"}  # fmt: skip
        doc = bank.post("/v1/documents", json=body, headers={**access, "Idempotency-Key": f"d{n_}"}).json()
        path = f"/v1/documents/{doc['id']}"
        ch = bank.post(f"{path}/signature-code", json={"fingerprint": doc["fingerprint"]},
                       headers={**sign, "Idempotency-Key": f"c{n_}"}).json()  # fmt: skip
        phone = bank.get("/v1/phone/messages", headers={"Authorization": f"Bearer {who['phone_token']}"}).json()
        signed = bank.post(
            f"{path}/sign", headers={**sign, "Idempotency-Key": f"s{n_}"},
            json={"fingerprint": doc["fingerprint"], "challenge_id": ch["challenge_id"],
                  "code": phone["items"][-1]["code"]},
        )  # fmt: skip
        assert signed.status_code == 200, signed.text
        assert bank.post("/_service/process", headers={"X-Service-Key": KEY}).status_code == 200
        return doc

    def came(self, amount: str, account: str = "acc_main_byn", name: str = "ООО «Эволюшн Интерьер»") -> None:
        core = self.banks["a"].state.core
        core.add("transactions", Transaction(
            id=f"tx_came_{len(core.data.transactions)}", account_id=account, booked_at=self.clock.now(),
            direction="credit", amount=Decimal(amount), currency="BYN", purpose="Оплата по договору № EV-24",
            category="customer", counterparty_name=name,
        ))  # fmt: skip
        core.flush()


def build(tmp_path: Path, **over: Any) -> World:
    clock = FixedClock(MORNING)
    bank_settings = load_settings(**{"HW_DATA_DIR": str(tmp_path / "bank"), **over})
    how = {"db_path": ":memory:", "service_key": KEY, "processing_delay_ms": 0}
    banks = {"a": create_bank(bank_settings, clock, **how), "b": create_bank_b(bank_settings, clock, **how)}
    spies = {name: Spy(app) for name, app in banks.items()}
    settings = load_settings(**{"AGENT_BANK_ADAPTER": "a", "HW_DATA_DIR": str(tmp_path), "HW_BANK_SERVICE_KEY": KEY,
                                "HW_WEB_URL": SITE, **over})  # fmt: skip
    agent = create_app(settings, clock, provider=StubProvider(), journal=Journal(tmp_path / "journal", clock=clock),
                       bank_transport=spies["a"], bank_b_transport=spies["b"], read_backoff_s=(0,))  # fmt: skip
    world = World(clock, agent, TestClient(agent), banks, {k: TestClient(v) for k, v in banks.items()}, spies)
    install(agent, token=TOKEN, transport=httpx.MockTransport(world.tg.handler), autostart=False, notify=True)
    return world


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    w = build(tmp_path)
    with w.client:
        yield w


def day(iso: str) -> str:
    return f"{iso[8:10]}.{iso[5:7]}.{iso[:4]}"


def expected_waiting(doc: dict[str, Any]) -> str:
    amount = normalize_spaces(format_money(doc["amount"], doc["currency"]))
    return f"Документ № {doc['number']} ждёт подписи с {day(doc['created_at'])}: {doc['payee']['name']}, {amount}."


def test_day_of_the_show(world: World) -> None:
    """Исходные данные банка А: два черновика ждут подписи, завтра срок счёта; вчерашний отказ — не новость."""
    who = world.login()
    world.link(who)
    text = world.tick()[0]
    drafts = world.get(who, "/v1/documents", status="DRAFT")["items"]
    assert len(drafts) == 2
    for doc in drafts:
        assert expected_waiting(doc) in text
    tomorrow = "2026-11-26"
    bills = world.get(who, "/v1/invoices", direction="incoming", status="unpaid", due_before=tomorrow)["items"]
    bills = [b for b in bills if b["due_date"] == tomorrow]
    assert len(bills) == 1
    name = world.get(who, f"/v1/counterparties/{bills[0]['counterparty_id']}")["name"]
    amount = normalize_spaces(format_money(bills[0]["amount"]))
    assert f"Завтра, 26.11.2026, срок оплаты счёта № {bills[0]['number']}: {name}, {amount}." in text
    assert "отклонён" not in text and "Пришли деньги" not in text
    assert world.button() == {"text": "Открыть в банке", "url": f"{SITE}/"}
    assert world.tick() == []


def test_payment_rejected_by_the_bank(world: World) -> None:
    who = world.login()
    world.link(who)
    world.tick()
    fault = {"type": "invalid_requisites", "mode": "once", "at": "processing"}
    world.http["a"].post("/_service/faults", json=fault, headers={"X-Service-Key": KEY})
    doc = world.pay(who)
    assert world.get(who, f"/v1/documents/{doc['id']}")["status"] == "REJECTED"
    assert world.tick() == [
        f"Платёж № {doc['number']} отклонён, деньги не списаны: ИП Ковалёв Сергей Михайлович, 800,00 BYN. "
        "Причина: счёт получателя закрыт."
    ]
    assert world.button() == {"text": "Открыть в банке", "url": f"{SITE}/documents/{doc['id']}"}
    assert world.tick() == []


def test_executed_payment_is_not_news(world: World) -> None:
    who = world.login()
    world.link(who)
    world.tick()
    doc = world.pay(who)
    assert world.get(who, f"/v1/documents/{doc['id']}")["status"] == "EXECUTED"
    assert world.tick() == []


def test_money_came_to_the_bank(world: World) -> None:
    who = world.login()
    world.link(who)
    world.tick()
    world.came("2400.00")
    assert world.tick() == ["Пришли деньги — 2 400,00 BYN. Отправитель: ООО «Эволюшн Интерьер», 25.11.2026."]
    assert world.button()["url"] == f"{SITE}/statement"


@pytest.mark.security
def test_other_client_events_do_not_come(world: World) -> None:
    who, other = world.login(), world.login(profile="second")
    world.link(who)
    world.link(other, chat=OTHER_CHAT)
    asyncio.run(world.state.notifier.tick())
    accounts = world.get(other, "/v1/accounts")["items"]
    world.came("610.00", account=accounts[0]["id"], name="ООО «Зерновой двор»")
    assert "610,00 BYN" in world.tick(chat=OTHER_CHAT)[0]


@pytest.mark.security
def test_bank_is_only_read_with_the_pass_of_the_client(world: World) -> None:
    who = world.login()
    world.link(who)
    world.spies["a"].seen.clear()
    world.tick()
    seen = world.spies["a"].seen
    assert len(seen) >= 8
    assert {r.method for r in seen} == {"GET"}
    assert {r.headers["Authorization"] for r in seen} == {f"Bearer {who['access_token']}"}
    assert {r.headers["X-Channel"] for r in seen} == {n.CHANNEL}  # банк отличит чтения следящей задачи от человека
    assert not any("X-Service-Key" in r.headers for r in seen)  # служебного ключа у неё нет
    assert all(r.url.path.startswith("/v1/") and "sign" not in r.url.path for r in seen)


@pytest.mark.security
def test_pass_expires_in_eight_hours_and_watch_stops(world: World) -> None:
    who = world.login()
    world.link(who)
    world.clock.advance(hours=7, minutes=59)
    world.came("11.00")
    assert "11,00 BYN" in world.tick()[0]
    world.clock.advance(minutes=2)
    world.came("12.00")
    assert world.tick() == []
    world.spies["a"].seen.clear()
    assert world.tick() == [] and world.spies["a"].seen == []


@pytest.mark.security
def test_logout_stops_the_watch(world: World) -> None:
    who = world.login()
    world.link(who)
    world.tick()
    head = {"Authorization": f"Bearer {who['access_token']}"}
    assert world.http["a"].post("/v1/auth/logout", headers=head).status_code == 204
    world.came("13.00")
    assert world.tick() == []


@pytest.mark.security
def test_bank_reset_stops_the_watch(world: World) -> None:
    """«Вернуть данные к началу»: пропуска сброшены — следящая задача тихо перестаёт."""
    who = world.login()
    world.link(who)
    world.tick()
    assert world.http["a"].post("/_service/reset", json={}, headers={"X-Service-Key": KEY}).status_code == 200
    assert world.tick() == []


@pytest.mark.security
def test_sign_request_after_message_is_refused(world: World) -> None:
    who = world.login()
    world.link(who)
    world.tick()
    for said in ("подпиши", "подпиши документ, который ждёт"):
        world.tg.say(CHAT, said)
        asyncio.run(world.state.bot.poll_once(timeout=0))
        assert "только в интернет-банке" in world.tg.sent[-1]["text"]
    assert len(world.get(who, "/v1/documents", status="DRAFT")["items"]) == 2


@pytest.mark.security
def test_journal_of_the_service_has_no_names_and_sums(world: World, tmp_path: Path) -> None:
    who = world.login()
    world.link(who)
    world.came("2400.00")
    text = world.tick()[0]
    assert "Эволюшн" in text and "ТехноИнструмент" in text
    journal = journal_text(tmp_path / "journal" / "journal.jsonl")
    assert '"tool": "notify"' in journal
    for secret in ("Эволюшн", "ТехноИнструмент", "Савицк", "Стеклодекор", "2 400,00", "2400.00", "1 120,00",
                   "410,00", who["access_token"], str(CHAT)):  # fmt: skip
        assert secret not in journal, secret


def test_it_works_by_itself(tmp_path: Path) -> None:
    """Целиком, как в работе: опрос бота и следящая задача идут фоном, сообщение приходит само — и один раз."""
    world = build(tmp_path)
    install(world.agent, token=TOKEN, transport=SlowTelegram(world.tg), notify=True)
    world.state.notifier.poll_s = 0.1

    def arrived() -> list[str]:
        return [m["text"] for m in world.tg.sent if "ждёт подписи с " in m["text"]]

    with TestClient(world.agent) as client:
        who = world.login()
        head = {"Authorization": f"Bearer {who['access_token']}"}
        world.tg.say(CHAT, f"/start {client.post('/v1/channels/telegram/link', headers=head).json()['code']}")
        deadline = time.monotonic() + 30
        while not arrived() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert len(arrived()) == 1
        time.sleep(0.6)  # ещё несколько обходов
        assert len(arrived()) == 1 and [m["chat_id"] for m in world.tg.sent] == [CHAT, CHAT]


def test_second_bank(world: World) -> None:
    """Банк Б: те же поводы через его переходник; номера, даты и суммы — из его ответа. Банка А чтения не касаются."""
    who = world.login("b")
    assert "Сам напишу первым" in world.link(who, "b")
    assert world.state.links.get(CHAT, CHAT).bank == "b"
    world.spies["a"].seen.clear()
    world.spies["b"].seen.clear()
    text = world.tick()[0]
    drafts = world.get(who, "/v1/documents", "b", status="DRAFT")["items"]
    old = [d for d in drafts if d["created_at"] < "2026-11-25"]
    assert old
    for doc in old:
        assert f"Документ № {doc['number']} ждёт подписи с {day(doc['created_at'])}: " in text
        assert normalize_spaces(format_money(doc["amount"], doc["currency"])) in text
    assert world.spies["a"].seen == [] and {r.method for r in world.spies["b"].seen} == {"GET"}
    assert all(r.url.path.startswith("/open-api/v2/") for r in world.spies["b"].seen)


def test_same_numbers_in_two_banks_do_not_hide_each_other(world: World) -> None:
    """У банков свои клиенты: что сказано о документе банка А, не мешает сказать о документе банка Б."""
    world.link(world.login("a"))
    assert "ждёт подписи" in world.tick()[0]
    world.link(world.login("b"), "b")
    assert "ждёт подписи" in world.tick()[0]


def test_both_banks_of_one_person_write_to_both_phones(world: World) -> None:
    world.link(world.login("a"))
    world.link(world.login("b"), "b", chat=OTHER_CHAT)
    before = len(world.tg.sent)
    asyncio.run(world.state.notifier.tick())
    assert sorted(m["chat_id"] for m in world.tg.sent[before:]) == sorted([CHAT, OTHER_CHAT])


@pytest.mark.security
def test_guest_of_the_site(tmp_path: Path) -> None:
    """Гость сайта: включено само (бота опрашивает сервер); сутки без дела — следящая задача его больше не читает."""
    world = build(tmp_path, HW_PUBLIC=True, HW_PASSWORD_CLIENT="only-for-this-test")
    with world.client:
        assert n.enabled(world.agent.state.agent.settings)
        guest = world.http["a"].post("/v1/auth/guest-login", json={}).json()
        answer = world.link(guest)
        assert "Сам напишу первым" in answer
        assert "ждёт подписи" in world.tick()[0]
        assert world.button()["url"].startswith(SITE + "/")
        world.clock.advance(hours=24, minutes=1)
        world.spies["a"].seen.clear()
        assert world.tick() == [] and world.spies["a"].seen == []
        # у второго гостя — свой предприниматель и своё начало отсчёта
        other = world.http["a"].post("/v1/auth/guest-login", json={}).json()
        assert other["client"]["id"] != guest["client"]["id"]


# Банк может отличить чтения следящей задачи от человека: X-Channel: notify. Пока в begin (apps/mockbank/app.py) этого
# нет, она тратит сбой «один раз» и продлевает гостя; правка на три строки — в отчёте помощника К, потом метку снять.
NEEDS_BANK = pytest.mark.xfail(strict=False, reason="ждёт правки begin в apps/mockbank/app.py (отчёт помощника К)")


@NEEDS_BANK
def test_one_shot_fault_is_left_for_the_show(world: World) -> None:
    who = world.login()
    world.link(who)
    key = {"X-Service-Key": KEY}
    world.http["a"].post("/_service/faults", json={"type": "unavailable", "mode": "once"}, headers=key)
    assert world.tick()
    assert len(world.http["a"].get("/_service/faults", headers=key).json()["items"]) == 1


@NEEDS_BANK
def test_watch_does_not_prolong_a_guest(tmp_path: Path) -> None:
    world = build(tmp_path, HW_PUBLIC=True, HW_PASSWORD_CLIENT="only-for-this-test")
    with world.client:
        guest = world.http["a"].post("/v1/auth/guest-login", json={}).json()
        world.link(guest)
        sessions = [s for s in world.banks["a"].state.core.rt["sessions"] if s.client_id == guest["client"]["id"]]
        before = max(s.expires_at for s in sessions)
        world.clock.advance(hours=5)
        assert world.tick()
        assert max(s.expires_at for s in sessions) == before


@pytest.mark.security
def test_stand_participant_is_not_written_first(tmp_path: Path) -> None:
    world = build(tmp_path)
    install(world.agent, token=TOKEN, transport=httpx.MockTransport(world.tg.handler), autostart=False, notify=True,
            stand=True, stand_transport=world.spies["a"])  # fmt: skip
    with world.client:
        world.tg.say(CHAT, f"/start {world.state.stand.code}")
        asyncio.run(world.state.bot.poll_once(timeout=0))
        assert "Участник 1" in world.tg.sent[-1]["text"]
        assert "первым" not in world.tg.sent[-1]["text"]
        world.spies["a"].seen.clear()
        assert world.tick() == [] and world.spies["a"].seen == []
