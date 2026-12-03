"""Пульт и чат на синтетическом наборе ИП Васина."""
from apps.agent.tests.tz_site import SERVICE_KEY, TzSite


def test_tz_operator_sees_draft_and_steps_and_replies_in_same_session(tmp_path):
    site = TzSite(tmp_path, HW_TZ_DATA_DIR="work/tz/data-v2", HW_BANK_SERVICE_KEY=SERVICE_KEY)
    with site.http as http:
        reply = site.chat("Повтори последний платёж Бете")
        sid = reply["session_id"]
        assert reply["pending_action"]
        url = f"/v1/sessions/{sid}/handoff"
        ticket = http.post(url, headers=site.head()).json()["id"]
        # клиент раскрыл данные сотруднику (03.12): без согласия имена и документы — метками
        http.post(url + "/reveal", headers=site.head(), json={"show": True}).raise_for_status()
        op = http.post("/v1/admin/login", json={"staff_id": "st_operator"}).json()
        staff = {"Authorization": "Bearer " + op["token"]}
        view = f"/v1/admin/handoffs/{ticket}"
        detail = http.get(view, headers=staff).json()
        assert detail["reason"] == "asked" and detail["talk"][0]["steps"]
        assert detail["documents"][0]["status"] == "AWAITING_SIGNATURE"
        http.post(view + "/take", headers=staff).raise_for_status()
        http.post(url + "/messages", headers=site.head(), json={"text":"Моя карта 4111 1111 1111 1111"}).raise_for_status()
        assert "4111" not in http.get(view, headers=staff).text
        http.post(view + "/messages", headers=staff, json={"text":"Вижу документ, готовый к подписи."}).raise_for_status()
        assert http.get(url, headers=site.head()).json()["messages"][-1]["text"] == "Вижу документ, готовый к подписи."
        assert http.get("/v1/admin/model", headers=staff).status_code == 403
        assert site.bank_http.get("/_service/signatures").status_code != 200
        assert site.bank_http.get("/_service/signatures", headers={"X-Service-Key": SERVICE_KEY}).json() == {
            "executed": 0, "unsigned_out": 0,
        }


def test_operator_view_preserves_server_ids_while_hiding_codes():
    from apps.agent.admin.routes import _safe_talk

    value = {"session_id": "ses_ab012345", "talk": [{"trace_id": "tr_cd123456", "answer": "Код 123456"}]}
    shown = _safe_talk(value)
    assert shown["session_id"] == value["session_id"]
    assert shown["talk"][0]["trace_id"] == value["talk"][0]["trace_id"]
    assert "123456" not in shown["talk"][0]["answer"]
