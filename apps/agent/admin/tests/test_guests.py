"""Разговоры гостей сайта (docs/21, раздел 1.3, пункт 17.4): кто гость, фильтр в оценках, выгрузка файлом, права.

В выгрузке — живые фразы для тренировки, но не личное: имён, счетов, кодов, паролей, телефонов и почты посетителя в ней нет.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи, тексты и таблицы

from __future__ import annotations

import copy
import json

import pytest

from apps.agent.admin.code_guard import hide_codes
from apps.agent.admin.guests import clean, is_guest, valid_since
from apps.agent.admin.state import AdminState
from apps.agent.admin.tests.test_admin import PAY, Desk
from apps.agent.gateway.demo_data import MAIN
from apps.agent.tests.conftest import Service

FIELDS = {
    "at", "updated_at", "guest", "session", "turn", "trace", "channel", "said", "answer", "kind", "operations", "documents", "signed",
    "error", "rating", "what",
}  # fmt: skip


def guest(svc: Service, n: int):
    """Гость: свой учебный ИП, копия главного, — как его заводит вход гостя."""
    data = copy.deepcopy(svc.bank.clients[MAIN])
    data.profile = data.profile.model_copy(update={"id": f"cl_guest{n}", "name": f"ИП Гость {n}", "short_name": f"Гость {n}"})
    svc.bank.clients[data.profile.id] = data
    return svc.bank.login(data.profile.id)


def export(desk: Desk, since: str | None = None) -> list[dict]:
    r = desk.svc.client.get("/v1/admin/guests/export", params={"since": since} if since else None, headers=desk.headers)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/x-ndjson") and "guests-" in r.headers["content-disposition"]
    return [json.loads(line) for line in r.text.splitlines()]


@pytest.fixture
def analyst(svc):
    return Desk(svc, "st_analyst")


@pytest.mark.parametrize(
    ("client_id", "guest_"),
    [("cl_guest12", True), ("cl_guest7-b", True), ("cl_guest", False), ("cl_guestbook", False), ("cl_main", False), ("cl_stand1", False)],
)
def test_who_is_a_guest_is_decided_in_one_place(client_id, guest_):
    """Одна функция на весь проект: пульт не решает это сам."""
    from apps.common import guests as common

    assert is_guest is common.is_guest
    assert is_guest(client_id) is guest_


# --- выгрузка ----------------------------------------------------------------------------------------------------------
def test_guest_talks_are_exported_line_by_line(svc, analyst):
    g = guest(svc, 12)
    svc.chat("Сколько у меня денег?")  # готовый учебный клиент — не гость
    first = svc.chat("Сколько у меня денег?", token=g.access_token)
    pay = svc.chat(PAY, token=g.access_token, session_id=first["session_id"])
    rows = export(analyst)
    assert [r["said"] for r in rows] == ["Сколько у меня денег?", "Заплати [КОНТРАГЕНТ_1] 800 за аренду"]
    assert all(set(r) == FIELDS and r["guest"] == "Гость 12" and r["session"] == first["session_id"] for r in rows)
    assert [r["trace"] for r in rows] == [first["trace_id"], pay["trace_id"]] and [r["turn"] for r in rows] == [1, 2]
    assert rows[0]["operations"] == [{"name": "get_balances", "title": "Остатки по счетам", "ok": True}] and rows[0]["documents"] == []
    assert rows[1]["documents"] == [pay["pending_action"]["document_number"]] and rows[1]["signed"] is False
    assert rows[1]["kind"] == "confirmation_required" and "create_payment_draft" in [o["name"] for o in rows[1]["operations"]]
    # ответ целиком, а не первые двести знаков, и без имён
    assert "На счёте останется" in rows[1]["answer"] and "Ковал" not in json.dumps(rows, ensure_ascii=False)
    assert rows[0]["rating"] is None and rows[0]["what"] == ""


def test_two_guests_are_told_apart(svc, analyst):
    for n in (3, 4):
        svc.chat("Сколько у меня денег?", token=guest(svc, n).access_token)
    assert [r["guest"] for r in export(analyst)] == ["Гость 3", "Гость 4"]


def test_rating_and_signature_change_the_line_and_it_comes_again(svc, analyst):
    g = guest(svc, 1)
    one = svc.chat("Сколько у меня денег?", token=g.access_token)
    svc.clock.advance(seconds=1)
    two = svc.chat(PAY, token=g.access_token)
    rows = export(analyst)
    since = rows[-1]["updated_at"]
    assert export(analyst, since) == []  # уже забранное второй раз не приходит
    svc.clock.advance(minutes=1)
    body = {"value": "bad", "comment": "я спрашивал про Ковалёва"}
    assert svc.client.post(f"/v1/chat/turns/{one['trace_id']}/rating", json=body, headers=svc.auth(g.access_token)).status_code == 200
    (rated,) = export(analyst, since)
    assert rated["trace"] == one["trace_id"] and rated["rating"] == "bad" and rated["updated_at"] > since
    assert rated["what"].startswith("я спрашивал про") and rated["at"] == rows[0]["at"]
    svc.clock.advance(minutes=1)
    doc = two["pending_action"]
    headers = {**svc.auth(g.sign_token), "Idempotency-Key": "k1"}
    sent = svc.client.post(f"/v1/confirm/{doc['document_id']}/code", json={"fingerprint": doc["fingerprint"]}, headers=headers).json()
    phone = [m for m in svc.bank.clients["cl_guest1"].phone if m.document_id == doc["document_id"]][-1]
    signing = {"fingerprint": doc["fingerprint"], "challenge_id": sent["challenge_id"], "code": phone.code}
    done = svc.client.post(f"/v1/confirm/{doc['document_id']}/sign", json=signing, headers={**headers, "Idempotency-Key": "k2"})
    assert done.status_code == 200, done.text
    (signed,) = export(analyst, rated["updated_at"])
    assert signed["trace"] == two["trace_id"] and signed["signed"] is True
    assert phone.code not in json.dumps(export(analyst), ensure_ascii=False)


@pytest.mark.security
def test_only_analyst_and_admin_may_export(svc, analyst):
    svc.chat("Сколько у меня денег?", token=guest(svc, 1).access_token)
    assert len(export(Desk(svc, "st_admin"))) == 1
    for who in ("st_operator", "st_security"):
        desk = Desk(svc, who)
        r = svc.client.get("/v1/admin/guests/export", headers=desk.headers)
        assert r.status_code == 403 and "Сколько" not in r.text
    for token in (svc.main.access_token, svc.main.sign_token, "", "staff_" + "x" * 40):
        assert svc.client.get("/v1/admin/guests/export", headers=svc.auth(token)).status_code == 401
    assert svc.client.get("/v1/admin/guests/export").status_code == 401


def test_export_is_in_the_protected_journal(svc, analyst):
    svc.chat("Сколько у меня денег?", token=guest(svc, 1).access_token)
    export(analyst)
    last = svc.app.state.agent.journal.search(event="staff_action", limit=1)[0]
    assert last.tool == "export" and last.user == "st_analyst" and "разговоры гостей" in last.result_brief
    assert svc.app.state.agent.journal.verify().ok


def test_since_must_be_a_moment_with_time_zone(svc, analyst):
    for bad in ("вчера", "2026-11-25T10:00:00", "2026-11-25", "'; DROP TABLE events; --"):
        r = svc.client.get("/v1/admin/guests/export", params={"since": bad}, headers=analyst.headers)
        assert r.status_code == 422 and r.json()["error"]["code"] == "BAD_SINCE", bad
    assert valid_since("2026-11-25T10:00:00+03:00") and valid_since(None)


@pytest.mark.security
def test_no_personal_data_and_no_codes_of_the_visitor(svc, analyst):
    """Посетитель написал своё — в файле этого нет: ни ФИО, ни телефона, ни почты, ни паспорта, ни карты, ни кодов с паролями."""
    g = guest(svc, 5)
    secrets = [
        "Иванов", "Петрович", "Антон", "MP1234567", "29 123-45-67", "916 123 45 67", "anton@example.by", "4255", "483920", "qwerty123", "Solnce2024",
    ]  # fmt: skip
    said = [
        "Меня зовут Антон, сколько у меня денег?", "Я Иванов Иван Петрович, паспорт MP1234567, покажи остаток", "мой телефон +375 29 123-45-67, перезвоните",
        "или на +7 916 123 45 67", "пишите на anton@example.by", "карта 4255 1234 5678 9012, сколько на ней", "483920", "мой код 483920",
        "пароль: qwerty123", "пароль от банка Solnce2024!", "пин 1234",
    ]  # fmt: skip
    sid = None
    for phrase in said:
        resp = svc.chat(phrase, token=g.access_token, session_id=sid)
        sid = resp["session_id"]
    body = {"value": "bad", "comment": "Иванов Иван Петрович, +375 29 123-45-67, код 483920, пароль qwerty123"}
    svc.client.post(f"/v1/chat/turns/{resp['trace_id']}/rating", json=body, headers=svc.auth(g.access_token))
    text = json.dumps(export(analyst), ensure_ascii=False)
    assert [s for s in secrets if s in text] == []
    assert len(export(analyst)) == len(said)


@pytest.mark.parametrize(
    ("said", "shown"),
    [
        ("483920", "[КОД]"), ("483 920", "[КОД]"), ("вот, 483920", "вот, [КОД]"), ("мой код 483920", "мой код [КОД]"), ("пин 1234", "пин [КОД]"),
        ("пароль: qwerty123", "пароль: [СКРЫТО]"), ("cvv 123", "cvv [СКРЫТО]"), ("логин admin пароль admin", "логин [СКРЫТО] пароль [СКРЫТО]"),
        ("Пароль и коды из SMS в чат не пишите", "Пароль и коды из SMS в чат не пишите"),
        # суммы, номера и даты — не коды: живая фраза остаётся живой
        ("1500", "1500"), ("заплати 150000 за станок", "заплати 150000 за станок"), ("150000 руб", "150000 руб"), ("счёт № 483920", "счёт № 483920"),
        ("до 12.12.2026", "до 12.12.2026"), ("Заплати [КОНТРАГЕНТ_1] 1 250,50 за аренду", "Заплати [КОНТРАГЕНТ_1] 1 250,50 за аренду"),
    ],
)  # fmt: skip
def test_codes_are_hidden_and_amounts_are_not(said, shown):
    assert hide_codes(said) == shown
    assert clean(said) == shown


def test_guest_is_remembered_after_the_bank_removed_him(svc, analyst, tmp_path):
    """Гость без действий сутки удаляется банком; его разговор в журнале остаётся, и выгрузка его находит."""
    g = guest(svc, 7)
    svc.chat("Сколько у меня денег?", token=g.access_token)
    del svc.bank.clients["cl_guest7"]
    svc.app.state.agent.identities.clear()
    assert [r["guest"] for r in export(analyst)] == ["Гость 7"]
    path = tmp_path / "admin.db"
    first = AdminState(path)
    first.saw_guest("user_1", "Гость 1", "2026-11-25T10:00:00+03:00")
    first.close()
    assert AdminState(path).guests() == {"user_1": "Гость 1"}  # и после перезапуска сервиса


# --- оценки ------------------------------------------------------------------------------------------------------------------
def test_ratings_are_filtered_by_guests(svc, analyst):
    g = guest(svc, 2)
    for token, value in ((svc.main.access_token, "good"), (g.access_token, "bad"), (g.access_token, "good")):
        resp = svc.chat("Сколько у меня денег?", token=token)
        svc.client.post(f"/v1/chat/turns/{resp['trace_id']}/rating", json={"value": value}, headers=svc.auth(token))
    everyone, only = analyst.get("/ratings"), analyst.get("/ratings?guests=true")
    assert (everyone["good"], everyone["bad"], everyone["guests"]) == (2, 1, 1) and len(everyone["items"]) == 3
    assert (only["good"], only["bad"]) == (1, 1) and {r["name"] for r in only["items"]} == {"Гость 2"}
    assert [r["value"] for r in analyst.get("/ratings?guests=true&value=bad")["items"]] == ["bad"]
    assert {r["guest"] for r in everyone["items"]} == {True, False}


def test_guests_are_marked_among_clients(svc):
    svc.chat("Сколько у меня денег?", token=guest(svc, 9).access_token)
    rows = Desk(svc, "st_security").get("/clients")["items"]
    assert {r["name"]: r["guest"] for r in rows}["Гость 9"] is True


# --- код не видит и сотрудник --------------------------------------------------------------------------------------------------
@pytest.mark.security
def test_bare_code_is_hidden_from_staff_everywhere(svc):
    """Клиент прислал код «голым» числом: ни оператор в разговоре, ни «Показать персональные данные», ни журнал пульта его не видят."""
    operator, security = Desk(svc, "st_operator"), Desk(svc, "st_security")
    asked = svc.chat("483920")
    sid = asked["session_id"]
    svc.chat("Позовите человека", session_id=sid)
    hid = operator.get("/handoffs")["items"][0]["id"]
    operator.post(f"/handoffs/{hid}/take")
    svc.client.post(f"/v1/sessions/{sid}/handoff/messages", json={"text": "483920"}, headers=svc.auth(svc.main.access_token))
    svc.chat("вот 483920", session_id=sid)
    seen = [
        operator.get(f"/handoffs/{hid}"), operator.get("/turns"), operator.get(f"/turns/{asked['trace_id']}"),
        operator.post(f"/turns/{asked['trace_id']}/reveal"), security.get("/security"),
    ]  # fmt: skip
    assert "483920" not in json.dumps(seen, ensure_ascii=False)
    svc.client.post(
        f"/v1/chat/turns/{asked['trace_id']}/rating", json={"value": "bad", "comment": "483920"}, headers=svc.auth(svc.main.access_token)
    )
    assert "483920" not in json.dumps(security.get("/ratings"), ensure_ascii=False)
