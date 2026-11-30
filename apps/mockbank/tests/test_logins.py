"""Вход в банк на сайте по ссылке (docs/21, раздел 1.1): гость, клиент по паролю, дома — как раньше."""

from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from apps.common.clock import FixedClock
from apps.common.gate import ATTEMPTS, PAUSE_S, Gate, same
from apps.common.guests import is_guest
from apps.common.settings import load_settings
from apps.mockbank import stand
from apps.mockbank.app import create_app

SECRET = "only-for-this-test-1"  # noqa: S105 — пароль придуман для теста


def site(**over):
    clock = FixedClock("2026-12-01T10:00:00+03:00")
    settings = load_settings(**{"HW_PUBLIC": True, "HW_GUESTS_OPEN": True, "HW_PASSWORD_CLIENT": SECRET, **over})
    app = create_app(settings, clock, db_path=":memory:", today=clock.today())
    return TestClient(app), app, clock


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def enter(client: TestClient) -> dict:
    r = client.post("/v1/auth/guest-login", json={})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.security
def test_home_has_no_guest_and_no_password_login():
    settings = load_settings(HW_PASSWORD_CLIENT=SECRET)
    client = TestClient(create_app(settings, FixedClock(), db_path=":memory:"))
    assert client.post("/v1/auth/guest-login", json={}).status_code == 404
    assert client.post("/v1/auth/password-login", json={"login": "main", "password": SECRET}).status_code == 404
    assert client.post("/v1/auth/demo-login", json={"profile": "main"}).status_code == 200  # дома — как раньше
    options = client.get("/v1/auth/options").json()
    assert options["public"] is False and options["password"] is False and options["guest"]["open"] is False


@pytest.mark.security
def test_site_closes_demo_login():
    client, _, _ = site()
    for body in ({}, {"profile": "main"}, {"profile": "second"}):
        assert client.post("/v1/auth/demo-login", json=body).status_code == 404


def test_guest_has_own_business_with_money_and_history():
    client, app, _ = site()
    got = enter(client)
    assert is_guest(got["client"]["id"]) and got["client"]["short_name"] == "Гость 1"
    mine = client.get("/v1/accounts", headers=auth(got["access_token"])).json()["items"]
    core = app.state.core
    main = core.client_by_profile("main")
    want = {a.kind: core.booked(a) for a in core.data.accounts if a.client_id == main.id and a.kind != "personal_card"}
    have = {a["kind"]: a["balance"]["balance"] for a in mine}
    assert {k: f"{v:.2f}" for k, v in want.items()} == {k: str(v) for k, v in have.items()}
    acc = next(a for a in mine if a["is_default"])
    items = client.get(f"/v1/accounts/{acc['id']}/transactions", headers=auth(got["access_token"])).json()["items"]
    assert len(items) > 50  # у гостя есть история операций, а не пустая выписка
    assert acc["iban"] not in {a.iban for a in core.data.accounts if a.client_id == main.id}


def test_stand_participant_has_history_too():
    _, app, _ = site()
    core = app.state.core
    part = stand.add_participant(core, 7)
    main = core.client_by_profile("main")

    def money(client):
        return sorted(str(core.booked(a)) for a in core.data.accounts if a.client_id == client.id)

    assert money(part) == money(main)


@pytest.mark.security
def test_two_guests_do_not_see_each_other_nor_ready_clients():
    client, app, _ = site()
    one, two = enter(client), enter(client)
    assert one["client"]["id"] != two["client"]["id"]
    core = app.state.core
    foreign = [*(a.id for a in core.data.accounts if a.client_id == one["client"]["id"]),
               *(a.id for a in core.data.accounts if a.client_id == core.client_by_profile("main").id)]  # fmt: skip
    for acc in foreign:
        r = client.get(f"/v1/accounts/{acc}/balance", headers=auth(two["access_token"]))
        assert r.status_code == 404, acc
    doc = next(d.id for d in core.data.documents if d.client_id == one["client"]["id"])
    assert client.get(f"/v1/documents/{doc}", headers=auth(two["access_token"])).status_code == 404
    assert client.get("/v1/client", headers=auth(two["access_token"])).json()["id"] == two["client"]["id"]


@pytest.mark.security
def test_pass_kinds_do_not_fit_each_other():
    """Пропуск гостя — только его; у пропуска чтения нет подписи и «телефона»; пропуска сотрудника банк не знает."""
    client, _, _ = site()
    got = enter(client)
    assert client.get("/v1/phone/messages", headers=auth(got["access_token"])).status_code == 403
    assert client.get("/v1/accounts", headers=auth(got["phone_token"])).status_code == 403
    for token in ("staff_" + "x" * 40, "", "gu_" + "y" * 40):
        assert client.get("/v1/accounts", headers=auth(token)).status_code == 403
    ready = client.post("/v1/auth/password-login", json={"login": "main", "password": SECRET}).json()
    assert not is_guest(ready["client"]["id"])
    assert client.get("/v1/client", headers=auth(ready["access_token"])).json()["id"] == ready["client"]["id"]
    assert client.get("/_service/state", headers=auth(ready["access_token"])).status_code in (403, 404)


@pytest.mark.security
def test_password_login_pause_after_five_failures():
    client, _, _ = site()
    wrong = {"login": "main", "password": "не тот пароль"}
    for _ in range(ATTEMPTS):
        assert client.post("/v1/auth/password-login", json=wrong).status_code == 401
    r = client.post("/v1/auth/password-login", json={"login": "main", "password": SECRET})
    assert r.status_code == 429 and r.json()["error"]["code"] == "LOGIN_PAUSE"  # верный пароль тоже ждёт
    assert 0 < int(r.headers["Retry-After"]) <= PAUSE_S
    other = client.post("/v1/auth/password-login", json={"login": "second", "password": SECRET})
    assert other.status_code == 200  # чужой логин не страдает


@pytest.mark.security
def test_unknown_login_looks_like_wrong_password():
    client, _, _ = site()
    a = client.post("/v1/auth/password-login", json={"login": "nobody", "password": SECRET})
    b = client.post("/v1/auth/password-login", json={"login": "main", "password": "не тот"})
    assert a.status_code == b.status_code == 401 and a.json() == b.json()
    for login in ("guest", "guest1", "stand1", "cl_main"):  # гости и участники стенда паролем не открываются
        r = client.post("/v1/auth/password-login", json={"login": login, "password": SECRET})
        assert r.status_code == 401, login


@pytest.mark.security
@pytest.mark.parametrize("value", ["", "   ", "short"])
def test_no_password_or_short_password_closes_login(value):
    client, _, _ = site(HW_PASSWORD_CLIENT=value)
    assert client.get("/v1/auth/options").json()["password"] is False
    for given in (value or "x", "", "short"):
        r = client.post("/v1/auth/password-login", json={"login": "main", "password": given or "x"})
        assert r.status_code == 403 and r.json()["error"]["code"] == "LOGIN_CLOSED"


@pytest.mark.security
def test_password_is_nowhere_in_answers_and_state():
    client, app, _ = site()
    r = client.post("/v1/auth/password-login", json={"login": "main", "password": SECRET})
    assert SECRET not in r.text and SECRET not in client.get("/v1/auth/options").text
    assert SECRET not in "".join(t for rows in app.state.store.load().values() for t in rows)
    assert SECRET not in repr(load_settings(HW_PUBLIC=True, HW_PASSWORD_CLIENT=SECRET))


def test_guests_limit_is_polite_and_place_is_freed_by_logout():
    client, _, _ = site(HW_GUESTS_MAX=2)
    one, _two = enter(client), enter(client)
    r = client.post("/v1/auth/guest-login", json={})
    assert r.status_code == 429 and r.json()["error"]["code"] == "GUESTS_FULL"
    assert client.post("/v1/auth/logout", headers=auth(one["access_token"])).status_code == 204
    assert enter(client)["client"]["short_name"] == "Гость 3"  # место освободилось, номер не повторяется


@pytest.mark.security
def test_guest_disappears_after_a_day_without_actions():
    client, app, clock = site()
    idle, active = enter(client), enter(client)
    clock.advance(hours=23)
    assert client.get("/v1/client", headers=auth(active["access_token"])).status_code == 200  # продлил себе сутки
    clock.advance(hours=2)
    assert client.get("/v1/client", headers=auth(idle["access_token"])).status_code == 403
    assert client.get("/v1/client", headers=auth(active["access_token"])).status_code == 200
    enter(client)  # уборка — при входе следующего гостя
    core = app.state.core
    ids = {c.id for c in core.data.clients}
    assert idle["client"]["id"] not in ids and active["client"]["id"] in ids
    gone = idle["client"]["id"]
    left = [o for kind in ("accounts", "documents", "counterparties", "invoices", "settlements") for o in
            getattr(core.data, kind) if o.client_id == gone]  # fmt: skip
    left += [t for t in core.data.transactions if t.account_id.endswith("_g1")]
    assert not left
    assert '"cl_guest1"' not in "".join(t for rows in app.state.store.load().values() for t in rows)


def test_reset_keeps_guest_numbers_moving():
    client, app, clock = site()
    enter(client)
    app.state.core.reset(clock.today())
    assert enter(client)["client"]["short_name"] == "Гость 2"  # номер не повторяется и после сброса данных


@pytest.mark.security
def test_options_hide_guests_and_participants():
    client, app, _ = site()
    enter(client)
    stand.add_participant(app.state.core, 3)
    logins = {c["login"] for c in client.get("/v1/auth/options").json()["clients"]}
    assert "main" in logins and not any(x.startswith(("guest", "stand")) for x in logins)


def test_gate_counts_by_address_and_in_total():
    now = [0.0]
    gate = Gate(clock=lambda: now[0])
    for _ in range(ATTEMPTS):
        gate.failed("main", "1.1.1.1")
    assert gate.wait_s("main", "1.1.1.1") > 0 and gate.wait_s("main", "2.2.2.2") == 0
    now[0] += PAUSE_S + 1
    assert gate.wait_s("main", "1.1.1.1") == 0
    for i in range(60):  # перебор с разных адресов тоже упирается в паузу
        gate.failed("main", f"10.0.0.{i}")
    assert gate.wait_s("main", "3.3.3.3") > 0


def test_same_never_accepts_empty_secret():
    assert not same("", "") and not same("", None) and not same("x", None)
    assert same("абв", "абв") and not same("абв", "абг")


def test_ttl_setting():
    settings = load_settings(HW_GUEST_TTL_H=1)
    assert timedelta(hours=settings.guest_ttl_h) == timedelta(hours=1)


KEY = {"X-Service-Key": "test-only-service-key"}


@pytest.mark.security
def test_guests_are_closed_until_opened():
    """Без слова человека вход гостей закрыт; клиент по паролю входит как обычно."""
    client, _, _ = site(HW_GUESTS_OPEN=False)
    r = client.post("/v1/auth/guest-login", json={})
    assert r.status_code == 403 and r.json()["error"]["code"] == "GUESTS_CLOSED"
    options = client.get("/v1/auth/options").json()
    assert options["guest"]["open"] is False and options["guest"]["closed"] is True and options["password"] is True
    assert client.post("/v1/auth/password-login", json={"login": "main", "password": SECRET}).status_code == 200


@pytest.mark.security
def test_switch_lets_guests_out_at_once_and_is_remembered():
    client, app, clock = site()
    one = enter(client)
    ready = client.post("/v1/auth/password-login", json={"login": "main", "password": SECRET}).json()
    assert client.post("/_service/guests", json={"open": False}).status_code == 403  # без служебного ключа — никак
    off = client.post("/_service/guests", json={"open": False}, headers=KEY).json()
    assert off["open"] is False and off["out"] == 1 and off["count"] == 0
    for token in (one["access_token"], one["sign_token"], one["phone_token"]):
        assert client.get("/v1/accounts", headers=auth(token)).status_code == 403
    assert client.post("/v1/auth/guest-login", json={}).json()["error"]["code"] == "GUESTS_CLOSED"
    assert client.get("/v1/client", headers=auth(ready["access_token"])).status_code == 200  # клиента не касается
    app.state.core.reset(clock.today())  # сброс данных выключатель не забывает
    assert client.post("/v1/auth/guest-login", json={}).status_code == 403
    assert client.post("/_service/guests", json={"open": True}, headers=KEY).json()["open"] is True
    assert enter(client)["client"]["short_name"] == "Гость 2"


@pytest.mark.security
def test_restart_with_closed_entry_lets_guests_out(tmp_path):
    clock = FixedClock("2026-12-01T10:00:00+03:00")
    base = {"HW_PUBLIC": True, "HW_PASSWORD_CLIENT": SECRET}
    db = tmp_path / "bank.sqlite"
    first = create_app(load_settings(**base, HW_GUESTS_OPEN=True), clock, db_path=db)
    got = enter(TestClient(first))
    first.state.store.close()
    again = TestClient(create_app(load_settings(**base, HW_GUESTS_OPEN=False), clock, db_path=db))
    assert again.get("/v1/accounts", headers=auth(got["access_token"])).status_code == 403
    assert again.post("/v1/auth/guest-login", json={}).status_code == 403
