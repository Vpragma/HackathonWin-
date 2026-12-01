"""Аудит 02.12: после выхода история не читается (S1), посетители одного клиента разделены и у помощника (S2)."""

from __future__ import annotations

import pytest

from apps.agent.tests.tz_site import TzSite

pytestmark = pytest.mark.security
VISITORS = ("visitor-0000-0000-0001", "visitor-0000-0000-0002")


def enter(site: TzSite, visitor: str) -> dict:
    r = site.bank_http.post("/internal/v1/login", json={"clientId": 2000000020, "visitor": visitor})
    assert r.status_code == 200, r.text
    return r.json()


def head(me: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {me['accessToken']}", "X-Bank": "tz"}


def ask(site: TzSite, me: dict, text: str) -> dict:
    r = site.http.post("/v1/chat", json={"message": text}, headers=head(me))
    assert r.status_code == 200, r.text
    return r.json()


def test_history_is_not_read_after_logout(tmp_path):
    site = TzSite(tmp_path)
    with site.http:
        me = enter(site, VISITORS[0])
        said = ask(site, me, "Сколько у меня денег?")
        paths = [f"/v1/sessions/{said['session_id']}", f"/v1/chat/turns/{said['trace_id']}"]
        for path in paths:
            assert site.http.get(path, headers=head(me)).status_code == 200, path
        # пропуск отозвал банк (выход в приложении банка): помощник его ещё помнит, но историю не отдаёт
        request_id = {"X-Request-ID": "7d7a5a53-3c9e-4a5e-9f0e-0d6b2a1f9c11"}
        out = site.bank_http.post("/internal/v1/logout", json={}, headers={**head(me), **request_id})
        assert out.status_code == 200
        for path in [*paths, "/v1/sessions", "/v1/handoffs"]:
            assert site.http.get(path, headers=head(me)).status_code in (401, 404), path
        assert site.http.get(paths[0], headers=head(me)).status_code == 401


def test_logout_of_the_assistant_forgets_the_pass(tmp_path):
    site = TzSite(tmp_path)
    with site.http:
        me = enter(site, VISITORS[0])
        ask(site, me, "Сколько у меня денег?")
        identities = site.app.state.agent.identities
        assert any(k.endswith(me["accessToken"]) for k in identities)
        site.app.state.agent.connector.tz_memory.from_files["2000000020|чужой вход"] = {}
        assert site.http.post("/v1/logout", headers=head(me)).status_code == 200
        assert not any(k.endswith(me["accessToken"]) for k in identities)
        assert "2000000020|чужой вход" in site.app.state.agent.connector.tz_memory.from_files
        assert site.http.post("/v1/logout").status_code == 200  # без пропуска — тот же ответ


def test_visitors_of_one_client_do_not_share_talks_and_documents(tmp_path):
    site = TzSite(tmp_path, isolated=True)
    with site.http:
        one, two = (enter(site, v) for v in VISITORS)
        draft = ask(site, one, "Повтори последний платёж Бете")
        assert draft["kind"] == "confirmation_required", draft["summary"]
        doc = draft["pending_action"]["document_id"]
        assert site.http.get(f"/v1/sessions/{draft['session_id']}", headers=head(one)).status_code == 200
        assert site.http.get(f"/v1/sessions/{draft['session_id']}", headers=head(two)).status_code == 404
        assert site.http.get(f"/v1/chat/turns/{draft['trace_id']}", headers=head(two)).status_code == 404
        other = ask(site, two, "Повтори последний платёж Бете")
        assert other["kind"] == "confirmation_required" and other["pending_action"]["document_id"] != doc
        assert other["session_id"] != draft["session_id"]
