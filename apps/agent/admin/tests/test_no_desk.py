"""Сайт без паролей сотрудников: пульта нет (404), а оценить ответ и позвать сотрудника клиент может (docs/21)."""

# ruff: noqa: E501  — длинные строки: пояснения к проверкам

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from apps.agent.admin.routes import router
from apps.agent.app import create_app
from apps.agent.gateway.demo_data import MAIN, build_demo_bank
from apps.agent.llm.stub import StubProvider
from apps.agent.obs.journal import Journal
from apps.common.clock import FixedClock
from apps.common.settings import load_settings


def site(tmp_path, **over) -> SimpleNamespace:
    clock = FixedClock("2026-11-25T10:00:00+03:00")
    bank = build_demo_bank(clock)
    settings = load_settings(AGENT_BANK_ADAPTER="memory", HW_PROFILE="public", HW_DATA_DIR=str(tmp_path), **over)
    app = create_app(settings, clock, provider=StubProvider(), journal=Journal(tmp_path / "journal", clock=clock), memory_bank=bank, read_backoff_s=(0,))
    return SimpleNamespace(app=app, client=TestClient(app), head={"Authorization": f"Bearer {bank.login(MAIN).access_token}"})


def say(s, text: str, session_id: str | None = None) -> dict:
    r = s.client.post("/v1/chat", json={"message": text, **({"session_id": session_id} if session_id else {})}, headers=s.head)
    assert r.status_code == 200, r.text
    return r.json()


def test_rating_and_call_for_a_human_work_without_the_desk(tmp_path):
    s = site(tmp_path)
    with s.client:
        first = say(s, "Сколько у меня денег?")
        sid = first["session_id"]
        rated = s.client.post(f"/v1/chat/turns/{first['trace_id']}/rating", json={"value": "bad", "comment": "хотел в долларах"}, headers=s.head)
        assert rated.status_code == 200 and rated.json()["value"] == "bad"
        assert s.client.get(f"/v1/sessions/{sid}/handoff", headers=s.head).json()["status"] == "none"
        assert "Позвал сотрудника банка" in say(s, "Позовите человека", sid)["summary"]
        state = s.client.get(f"/v1/sessions/{sid}/handoff", headers=s.head).json()
        assert state["status"] == "waiting"
        # кнопка — та же просьба: второй раз разговор в очередь не встаёт
        assert s.client.post(f"/v1/sessions/{sid}/handoff", headers=s.head).json()["id"] == state["id"]
        events = [e.event for e in s.app.state.agent.journal.search(limit=200)]
        assert "rating" in events and "handoff" in events


@pytest.mark.security
def test_no_desk_route_answers(tmp_path):
    """Состояние пульта есть, а маршрутов нет ни одного: войти сотрудником и посмотреть чужое негде."""
    s = site(tmp_path)
    with s.client:
        assert s.app.state.admin is not None
        paths = {(m, r.path) for r in router.routes for m in (r.methods or set()) if m != "HEAD"}
        assert len(paths) > 30
        for method, path in sorted(paths):
            url = path.replace("{", "").replace("}", "")
            for head in ({}, s.head):
                assert s.client.request(method, url, json={} if method != "GET" else None, headers=head).status_code == 404, (method, path)
        assert s.client.post("/v1/admin/login", json={"staff_id": "st_admin", "password": ""}).status_code == 404


def test_desk_switched_off_means_off(tmp_path):
    """`HW_ADMIN=0` — пульта нет целиком, вместе с оценками и очередью: так было и остаётся."""
    s = site(tmp_path, HW_ADMIN=False)
    with s.client:
        first = say(s, "Сколько у меня денег?")
        assert getattr(s.app.state, "admin", None) is None
        assert s.client.post(f"/v1/chat/turns/{first['trace_id']}/rating", json={"value": "good"}, headers=s.head).status_code == 404
        assert "Позвал сотрудника банка" not in say(s, "Позовите человека", first["session_id"])["summary"]
