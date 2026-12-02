"""Сайт по ссылке в сервисе помощника (docs/21, часть 1): пределы гостей, потолок расхода, пульт по паролю, закрытое."""

# ruff: noqa: E501

from __future__ import annotations

from decimal import Decimal

import httpx
import pytest
from fastapi.testclient import TestClient

from apps.agent.app import create_app
from apps.agent.guests import Guests
from apps.agent.llm.base import LLMRequest, LLMResponse, LLMUsage
from apps.agent.llm.budget import STAND_SPEND, BudgetGuard, SpendLedger
from apps.agent.llm.stub import StubProvider
from apps.common.clock import FixedClock
from apps.common.guests import is_guest
from apps.common.settings import TEST_SERVICE_KEY, load_settings
from apps.mockbank.app import create_app as bank_app

PASSWORD = "only-for-this-test-2"  # noqa: S105 — пароль придуман для теста
OTHER = "only-for-this-test-3"  # noqa: S105


class Site:
    def __init__(self, tmp_path, **over):
        self.clock = FixedClock("2026-12-01T10:00:00+03:00")
        self.settings = load_settings(**{
            "HW_PUBLIC": True, "HW_GUESTS_OPEN": True, "HW_PASSWORD_CLIENT": PASSWORD, "HW_PASSWORD_ADMIN": PASSWORD, "HW_PASSWORD_ANALYST": OTHER,
            "HW_DATA_DIR": str(tmp_path), "HW_GUEST_GAP_S": 0, **over,
        })  # fmt: skip
        self.bank = bank_app(self.settings, self.clock, db_path=":memory:", today=self.clock.today(),
                             service_key=TEST_SERVICE_KEY)  # fmt: skip
        self.app = create_app(self.settings, self.clock, transport=httpx.ASGITransport(app=self.bank))
        self.bank_client = TestClient(self.bank)
        self.client = TestClient(self.app)

    def guest(self):
        return self.bank_client.post("/v1/auth/guest-login", json={}).json()

    def ready(self):
        return self.bank_client.post("/v1/auth/password-login", json={"login": "main", "password": PASSWORD}).json()

    def say(self, token, text, **more):
        return self.client.post("/v1/chat", json={"message": text, **more}, headers={"Authorization": f"Bearer {token}"})

    def staff(self, who="st_admin", password=PASSWORD):
        return self.client.post("/v1/admin/login", json={"staff_id": who, "password": password})


@pytest.fixture
def site(tmp_path):
    return Site(tmp_path)


def test_is_guest_by_client_id():
    assert is_guest("cl_guest12") and is_guest("cl_guest12-b")
    for other in ("cl_main", "cl_second", "cl_stand3", "cl_guest", "cl_guestx", "guest12", ""):
        assert not is_guest(other), other


def test_guest_talks_and_pays(site):
    got = site.guest()
    r = site.say(got["access_token"], "сколько денег на счёте")
    assert r.status_code == 200 and "4 870,40" in r.json()["summary"].replace(" ", " ")
    r = site.say(got["access_token"], "заплати Ковалёву 800 за аренду")
    assert r.json()["kind"] == "confirmation_required"


@pytest.mark.security
def test_guest_limits_length_rate_and_day(tmp_path):
    site = Site(tmp_path, HW_GUEST_MESSAGES=3, HW_GUEST_MAX_LEN=40, HW_GUEST_GAP_S=2)
    mono = [100.0]
    site.app.state.agent.guests._mono = lambda: mono[0]
    token = site.guest()["access_token"]
    r = site.say(token, "я" * 41)
    assert r.status_code == 429 and r.json()["error"]["code"] == "GUEST_LENGTH" and "40" in r.json()["error"]["what"]
    assert site.say(token, "остаток").status_code == 200
    r = site.say(token, "остаток")
    assert r.status_code == 429 and r.json()["error"]["code"] == "GUEST_RATE"
    for _ in range(2):
        mono[0] += 3
        assert site.say(token, "остаток").status_code == 200
    mono[0] += 3
    r = site.say(token, "остаток")
    assert r.status_code == 429 and r.json()["error"]["code"] == "GUEST_DAY" and "3" in r.json()["error"]["what"]
    stream = site.client.post("/v1/chat/stream", json={"message": "остаток"}, headers={"Authorization": f"Bearer {token}"})
    assert stream.status_code == 429  # и потоком не обойти
    assert site.say(site.guest()["access_token"], "остаток").status_code == 200  # у другого гостя свой счёт
    site.clock.advance(hours=24)
    fresh = site.guest()["access_token"]
    assert site.say(fresh, "остаток").status_code == 200


def test_ready_client_has_no_guest_limits(tmp_path):
    site = Site(tmp_path, HW_GUEST_MESSAGES=0, HW_GUEST_MAX_LEN=3, HW_GUEST_GAP_S=100)
    token = site.ready()["access_token"]
    for _ in range(3):
        assert site.say(token, "сколько денег на счёте").status_code == 200


@pytest.mark.security
def test_guest_files_limit_and_size(tmp_path):
    site = Site(tmp_path, HW_GUEST_FILES=2, HW_GUEST_FILE_MB=1)
    token = site.guest()["access_token"]
    head = {"Authorization": f"Bearer {token}"}

    def put(data, name="счёт.pdf", mime="application/pdf"):
        return site.client.post("/v1/attachments", files={"file": (name, data, mime)}, headers=head)

    r = put(b"%PDF-1.4 " + b"0" * (1024 * 1024 + 1))
    assert r.status_code == 429 and r.json()["error"]["code"] == "GUEST_FILE_SIZE"
    assert put(b"MZ\x90\x00 not a picture", "virus.exe", "application/x-msdownload").status_code == 415
    pdf = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"
    assert put(pdf).status_code == 200
    r = put(pdf)
    assert r.status_code == 429 and r.json()["error"]["code"] == "GUEST_FILES"


class Paid:
    """Подставная платная модель: отвечает как правила, а в счёте — деньги."""

    name = "claude"
    model = "claude-haiku-5-5"

    def __init__(self, usd: str) -> None:
        self.usd = Decimal(usd)
        self.calls = 0
        self.rules = StubProvider()

    async def complete(self, req: LLMRequest) -> LLMResponse:
        self.calls += 1
        resp = await self.rules.complete(req)
        return resp.model_copy(update={"usage": LLMUsage(input_tokens=10, output_tokens=1, cost_usd=self.usd)})

    async def health(self):
        return "рабочий"


@pytest.mark.security
def test_guests_have_own_daily_cap_and_honest_line(tmp_path):
    site = Site(tmp_path, HW_GUEST_BUDGET_USD="0.05")
    paid = Paid("0.06")
    guard = BudgetGuard(paid, StubProvider(), SpendLedger(tmp_path / "spend.json", site.clock.today), Decimal("10"))
    site.app.state.agent.orchestrator.provider = guard
    token, head = site.guest()["access_token"], {}
    head = {"Authorization": f"Bearer {token}"}
    assert site.client.get("/v1/assistant/mode", headers=head).json() == {"rules_only": False, "note": None, "max_message": 1000}
    assert site.say(token, "что ты умеешь делать с налогами и взносами?").status_code == 200
    spent = paid.calls
    assert spent >= 1
    r = site.say(token, "что ты умеешь делать с налогами и взносами?")
    assert r.status_code == 200 and paid.calls == spent  # потолок гостей выбран: модель больше не зовут
    mode = site.client.get("/v1/assistant/mode", headers=head).json()
    assert mode["rules_only"] is True and mode["note"] == "Сейчас помощник отвечает по правилам, без модели."
    ready = site.ready()["access_token"]
    assert site.say(ready, "что ты умеешь делать с налогами и взносами?").status_code == 200
    assert paid.calls > spent  # готового клиента потолок гостей не касается
    assert STAND_SPEND.get() is None


def test_guest_cap_survives_restart(tmp_path):
    clock = FixedClock("2026-12-01T10:00:00+03:00")
    settings = load_settings(HW_DATA_DIR=str(tmp_path), HW_GUEST_BUDGET_USD="1", HW_PUBLIC=True)
    Guests(settings, clock).spend.add(Decimal("1.5"))
    assert Guests(settings, clock).spend.exhausted
    clock.advance(hours=24)
    assert not Guests(settings, clock).spend.exhausted


@pytest.mark.security
def test_other_programs_entry_is_closed_on_site(site):
    for token in (site.guest()["access_token"], site.ready()["access_token"]):
        r = site.client.post("/v1/operations/get_balances", json={"arguments": {}}, headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 404


@pytest.mark.security
def test_desk_needs_password_on_site(site):
    people = site.client.get("/v1/admin/staff").json()
    assert people["password"] is True and {p["id"] for p in people["items"]} == {"st_admin", "st_analyst"}
    assert site.client.post("/v1/admin/login", json={"staff_id": "st_admin"}).status_code == 401
    assert site.staff(password="не тот").status_code == 401  # noqa: S106
    assert site.staff("st_admin", OTHER).status_code == 401  # пароль другой роли не подходит
    assert site.staff("st_security").json()["error"]["code"] == "LOGIN_CLOSED"  # роли без пароля на сайте нет
    got = site.staff()
    assert got.status_code == 200 and PASSWORD not in got.text
    head = {"Authorization": f"Bearer {got.json()['token']}"}
    assert site.client.get("/v1/admin/overview", headers=head).status_code == 200


@pytest.mark.security
def test_three_passes_do_not_fit_each_other(site):
    guest, ready, staff = site.guest(), site.ready(), site.staff().json()["token"]
    for pass_ in (guest["access_token"], guest["sign_token"], guest["phone_token"], ready["access_token"], ready["sign_token"]):
        r = site.client.get("/v1/admin/overview", headers={"Authorization": f"Bearer {pass_}"})
        assert r.status_code == 401
    assert site.say(staff, "сколько денег на счёте").status_code == 401
    assert site.bank_client.get("/v1/accounts", headers={"Authorization": f"Bearer {staff}"}).status_code == 403
    trace = site.say(ready["access_token"], "сколько денег на счёте").json()["trace_id"]
    for path in (f"/v1/traces/{trace}", f"/v1/chat/turns/{trace}"):
        r = site.client.get(path, headers={"Authorization": f"Bearer {guest['access_token']}"})
        assert r.status_code == 404


@pytest.mark.security
def test_desk_login_pause(site):
    for _ in range(5):
        assert site.staff(password="не тот").status_code == 401  # noqa: S106
    r = site.staff()
    assert r.status_code == 429 and r.json()["error"]["code"] == "LOGIN_PAUSE"
    journal = [e.model_dump(mode="json") for e in site.app.state.agent.journal.by_trace("staff")]
    assert sum(e["tool"] == "login_failed" for e in journal) == 5
    assert "не тот" not in str(journal) and PASSWORD not in str(journal)


@pytest.mark.security
def test_no_staff_passwords_no_desk(tmp_path):
    site = Site(tmp_path, HW_PASSWORD_ADMIN="", HW_PASSWORD_ANALYST="short")
    assert site.client.get("/v1/admin/staff").status_code == 404
    assert site.staff().status_code == 404


@pytest.mark.security
def test_staff_no_password_setting(tmp_path):
    """HW_STAFF_NO_PASSWORD=1 (слово человека 02.12): на сайте пульт — как дома, роль кнопкой, все четыре роли (вторая для
    «четырёх глаз» тоже); пароли сотрудников не нужны и не заданы. Вход клиента — по-прежнему по паролю, гость — как был."""
    site = Site(tmp_path, HW_STAFF_NO_PASSWORD=True, HW_PASSWORD_ADMIN="", HW_PASSWORD_ANALYST="")
    got = site.client.get("/v1/admin/staff").json()
    assert got["password"] is False
    ids = [p["id"] for p in got["items"]]
    assert len(ids) == 4
    for who in ids:
        r = site.staff(who, password="")
        assert r.status_code == 200 and r.json()["token"], who
    assert site.bank_client.post("/v1/auth/password-login", json={"login": "main", "password": "не тот"}).status_code == 401
    assert site.ready()["access_token"] and site.guest()["access_token"]
    assert load_settings(HW_PUBLIC=True).staff_password_needed is True  # без настройки — пароль, как раньше


@pytest.mark.security
def test_stand_board_is_for_staff_only_on_site(site):
    from apps.telegram import install

    install(site.app, token="123:test", transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"ok": True, "result": []})),
            autostart=False, stand=True, stand_transport=httpx.ASGITransport(app=site.bank))  # fmt: skip
    for token in (site.guest()["access_token"], site.ready()["access_token"], "", site.staff("st_analyst", OTHER).json()["token"]):
        r = site.client.get("/v1/stand/board", headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 404, token[:6]
    admin = site.staff().json()["token"]
    assert site.client.get("/v1/stand/board", headers={"Authorization": f"Bearer {admin}"}).status_code == 200


def test_idle_guest_talk_leaves_memory(tmp_path):
    site = Site(tmp_path)
    svc = site.app.state.agent
    mono = [1000.0]
    svc.guests._mono = lambda: mono[0]
    got = site.guest()
    body = site.say(got["access_token"], "сколько денег на счёте").json()
    assert body["session_id"] in svc.store.sessions
    site.clock.advance(hours=25)
    mono[0] += 25 * 3600
    other = site.guest()
    site.say(other["access_token"], "сколько денег на счёте")
    assert body["session_id"] not in svc.store.sessions and body["trace_id"] not in svc.store.turns
    assert not any(i.client_id == got["client"]["id"] for i in svc.identities.values())


def test_bot_polls_in_one_place_only():
    assert load_settings(HW_PUBLIC=True).telegram_bot_on is True  # на сайте опрашивает сервер
    assert load_settings().telegram_bot_on is False  # дома по умолчанию выключен
    assert load_settings(HW_TELEGRAM_BOT=True).telegram_bot_on is True  # человек включил
    assert load_settings(HW_PUBLIC=True, HW_TELEGRAM_BOT=False).telegram_bot_on is False


def test_files_of_all_talks_have_common_ceiling(monkeypatch):
    from apps.agent.invoices import store as module

    monkeypatch.setattr(module, "TOTAL_BYTES", 3000)
    files = module.AttachmentStore()
    pdf = b"%PDF-1.4\n" + b"0" * 991
    ids = [files.add(owner="cl_guest1", session_id=f"s{i}", name="a.pdf", mime="application/pdf", data=pdf).id for i in range(5)]
    kept = [i for i in ids if files.get(i, owner="cl_guest1")]
    assert kept == ids[-3:]  # старые ушли, новые на месте


@pytest.mark.security
async def test_reading_a_photo_is_on_guests_money(tmp_path, monkeypatch):
    """Снимок читает модель: его цена идёт в потолок гостей, а выбранный потолок закрывает и чтение снимков."""
    from types import SimpleNamespace

    from apps.agent.invoices import vision

    site = Site(tmp_path, HW_GUEST_BUDGET_USD="0.0001")
    orch = site.app.state.agent.orchestrator
    inner = SimpleNamespace(_client=object(), model="claude-sonnet-5-5", name="claude")
    orch.provider = SimpleNamespace(inner=inner, exhausted=lambda: False, ledger=None, name="claude")

    async def read_live(*_args, **_kw):
        return {"is_invoice": True, "fields": {}, "all_text": "", "_usage": {"input_tokens": 2000, "output_tokens": 100}}

    monkeypatch.setattr(vision, "read_live", read_live)
    run = SimpleNamespace(log=SimpleNamespace(emit=lambda *a, **k: None), llm_log=[])
    spend = site.app.state.agent.guests.spend
    mark = STAND_SPEND.set(spend)
    try:
        reader = orch._image_reader(run)
        await reader(b"x", "image/png")
        assert spend.exhausted and spend.spent_usd > 0
        assert orch._image_reader(run) is None  # дальше снимок читается только по записи или честная ошибка
    finally:
        STAND_SPEND.reset(mark)
    assert orch._image_reader(run) is not None  # остальным чтение снимков открыто


@pytest.mark.security
def test_bare_code_in_chat_never_reaches_journal_nor_model(site):
    """Шесть цифр и больше ничего — код из SMS: в журнал, модель и историю он не попадает, документ не подписывается."""
    token = site.guest()["access_token"]
    site.say(token, "заплати Ковалёву 800 за аренду")
    for text in ("643668", "643 668", " 643668. "):
        answer = site.say(token, text).json()
        svc = site.app.state.agent
        blob = "".join(str(e.model_dump(mode="json")) for e in svc.journal.by_trace(answer["trace_id"]))
        seen = str(svc.store.turns[answer["trace_id"]].llm) + str([t.user_message for s in svc.store.sessions.values() for t in s.turns])
        assert "643668" not in blob + seen and "643 668" not in blob + seen, text
        assert "643" not in answer["summary"]


@pytest.mark.security
def test_desk_switch_closes_guest_entry_and_lets_everyone_out(site):
    """«Клиенты» → «Гости сайта»: закрыли — вошедший гость выходит сразу и из банка, и из разговора; клиент остаётся."""
    guest, ready = site.guest(), site.ready()
    answer = site.say(guest["access_token"], "сколько денег на счёте").json()
    assert site.say(ready["access_token"], "сколько денег на счёте").status_code == 200
    for who, secret, status in (("st_analyst", OTHER, 403), ("st_admin", PASSWORD, 200)):
        head = {"Authorization": f"Bearer {site.staff(who, secret).json()['token']}"}
        r = site.client.post("/v1/admin/guests/entry", json={"open": False}, headers=head)
        assert r.status_code == status, who
    assert r.json()["open"] is False and r.json()["out"] == 1
    assert site.client.get("/v1/admin/guests/entry", headers=head).json()["open"] is False
    assert site.say(guest["access_token"], "сколько денег на счёте").status_code == 401
    path = f"/v1/traces/{answer['trace_id']}"
    assert site.client.get(path, headers={"Authorization": f"Bearer {guest['access_token']}"}).status_code == 401
    assert site.say(ready["access_token"], "сколько денег на счёте").status_code == 200
    assert site.bank_client.post("/v1/auth/guest-login", json={}).json()["error"]["code"] == "GUESTS_CLOSED"
    for token in (guest["access_token"], ready["access_token"], "x"):
        r = site.client.post("/v1/admin/guests/entry", json={"open": True}, headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 401
    r = site.client.post("/v1/admin/guests/entry", json={"open": True}, headers=head)
    assert r.status_code == 200 and site.say(site.guest()["access_token"], "сколько денег на счёте").status_code == 200
    log = [e.model_dump(mode="json") for e in site.app.state.agent.journal.by_trace("staff")]
    assert {"guests_open", "guests_closed"} <= {e["tool"] for e in log}


@pytest.mark.security
def test_guest_pass_is_rechecked_with_bank_soon(site):
    """Вход закрыли мимо пульта (перезапуск, служебная точка): сервис помощника узнаёт об этом за секунды."""
    mono = [100.0]
    site.app.state.agent.guests._mono = lambda: mono[0]
    guest = site.guest()
    assert site.say(guest["access_token"], "сколько денег на счёте").status_code == 200
    site.bank_client.post("/_service/guests", json={"open": False}, headers={"X-Service-Key": TEST_SERVICE_KEY})
    mono[0] += 6
    assert site.say(guest["access_token"], "сколько денег на счёте").status_code == 401


def test_home_has_no_guest_entry_switch(tmp_path):
    settings = load_settings(HW_DATA_DIR=str(tmp_path))
    bank = bank_app(settings, FixedClock(), db_path=":memory:", service_key=TEST_SERVICE_KEY)
    with TestClient(create_app(settings, FixedClock(), transport=httpx.ASGITransport(app=bank))) as client:
        token = client.post("/v1/admin/login", json={"staff_id": "st_admin"}).json()["token"]
        head = {"Authorization": f"Bearer {token}"}
        assert client.get("/v1/admin/guests/entry", headers=head).status_code == 404
        assert client.post("/v1/admin/guests/entry", json={"open": False}, headers=head).status_code == 404


def test_open_door_bank_on_site_lives_under_guest_limits(tmp_path):
    """Банк из ТЗ на сайте: вход без пароля, выбором клиента. Это посетитель с улицы — у него пределы гостя и общий
    потолок расхода гостей; дома (не сайт) пределов нет. Счётчик — на вход, а не на клиента: клиент там общий."""
    from apps.agent.core.sessions import Identity

    clock = FixedClock("2026-12-01T10:00:00+03:00")
    site_settings = load_settings(HW_PUBLIC=True, HW_DATA_DIR=str(tmp_path), HW_GUEST_MESSAGES=2, HW_GUEST_GAP_S=0, HW_GUEST_MAX_LEN=50)
    guests = Guests(site_settings, clock)
    one = Identity(client_id="2000000020-tz", user_label="u1", client_name="ИП", access_token="token-one", bank="tz")  # noqa: S106
    two = Identity(client_id="2000000020-tz", user_label="u1", client_name="ИП", access_token="token-two", bank="tz")  # noqa: S106
    ready = Identity(client_id="cl_main", user_label="u2", client_name="ИП", access_token="token-main", bank="a")  # noqa: S106
    assert guests.limited(one) and not guests.limited(ready)
    assert guests.message(one, "раз") is None and guests.message(one, "два") is None
    assert guests.message(one, "три") == ("GUEST_DAY", {"limit": "2"})
    assert guests.message(two, "раз") is None  # другой вход того же клиента — свой счётчик
    # «Сбросить лимит» в пульте (запись 02.12 11:45): счётчики сообщений — с нуля, у одного клиента или у всех
    assert guests.used() == {"2000000020-tz": 3}
    assert guests.reset("2000000020-tz") == 2
    assert guests.message(one, "снова") is None and guests.used() == {"2000000020-tz": 1}
    guests.reset()
    assert guests.message(two, "я" * 51) == ("GUEST_LENGTH", {"limit": "50"})
    assert guests.max_message(one) == 50 and guests.sheet(one, "pay.csv", "text/csv")
    # расход — на счёт гостей; потолок выбран — отвечают правила
    mark = STAND_SPEND.set(None)
    try:
        guests.bind(one)
        assert STAND_SPEND.get() is guests.spend
    finally:
        STAND_SPEND.reset(mark)
    assert not guests.rules_only(one)
    guests.spend.add(site_settings.guest_budget_usd)
    assert guests.rules_only(one) and not guests.rules_only(ready)
    # дома тот же клиент — без пределов
    home = Guests(load_settings(HW_DATA_DIR=str(tmp_path / "home"), HW_GUEST_MESSAGES=1, HW_GUEST_GAP_S=0), clock)
    assert not home.limited(one)
    assert home.message(one, "раз") is None and home.message(one, "два") is None
