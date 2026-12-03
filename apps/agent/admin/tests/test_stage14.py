"""Пульт банка, доводка этапа 14 (docs/20, часть 1): отборы журнала, чем кончился документ, пересдача экзамена, отчёты, журнал."""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи, тексты и таблицы

from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path

import pytest

from apps.agent.admin import exam as exam_module
from apps.agent.admin.exam import Exams, corpus_result, people_failures, people_result
from apps.agent.admin.state import AdminState
from apps.agent.admin.tests.test_admin import PAY, Desk
from apps.agent.tests.conftest import Service
from apps.common.settings import load_settings


@pytest.fixture
def analyst(svc):
    return Desk(svc, "st_analyst")


@pytest.fixture
def security(svc):
    return Desk(svc, "st_security")


@pytest.fixture
def admin(svc):
    return Desk(svc, "st_admin")


def sign(svc: Service, doc: dict) -> None:
    headers = {**svc.auth(svc.main.sign_token), "Idempotency-Key": "k1"}
    sent = svc.client.post(f"/v1/confirm/{doc['document_id']}/code", json={"fingerprint": doc["fingerprint"]}, headers=headers).json()
    body = {"fingerprint": doc["fingerprint"], "challenge_id": sent["challenge_id"], "code": svc.last_code(doc["document_id"])}
    done = svc.client.post(f"/v1/confirm/{doc['document_id']}/sign", json=body, headers={**headers, "Idempotency-Key": "k2"})
    assert done.status_code == 200, done.text


# --- журнал ----------------------------------------------------------------------------------------------------------------
def test_filters_offer_only_those_who_wrote(svc, analyst):
    assert analyst.get("/journal/filters") == {"clients": [], "operations": []}
    svc.chat("Сколько у меня денег?")
    svc.chat("Мои реквизиты", token=svc.second.access_token)
    found = analyst.get("/journal/filters")
    assert {c["name"] for c in found["clients"]} == {svc.main.client.short_name, svc.second.client.short_name}
    assert {o["name"] for o in found["operations"]} == {"get_balances", "get_my_requisites"}
    user = next(c["user"] for c in found["clients"] if c["name"] == svc.second.client.short_name)
    page = analyst.get(f"/turns?user={user}")["items"]
    assert [r["question"] for r in page] == ["Мои реквизиты"]
    Desk(svc, "st_operator").get("/journal/filters")  # оператору тоже: журнал — его раздел


def test_journal_is_cut_by_days(svc):
    svc.chat("Сколько у меня денег?")
    svc.clock.advance(days=1)
    svc.chat("Мои реквизиты")
    analyst = Desk(svc, "st_analyst")  # вчерашний пропуск истёк
    assert [r["question"] for r in analyst.get("/turns?since=2026-11-26")["items"]] == ["Мои реквизиты"]
    assert [r["question"] for r in analyst.get("/turns?until=2026-11-26")["items"]] == ["Сколько у меня денег?"]


def test_turn_says_which_document_and_who_signed_it(svc, analyst):
    """«Какой документ получился и кем подписан»: подписывает только клиент, в пульте это видно, сделать это нельзя."""
    resp = svc.chat(PAY)
    doc = resp["pending_action"]
    before = analyst.get(f"/turns/{resp['trace_id']}")["documents"]
    unknown = {"status": "", "status_text": "", "status_at": None}  # служебной точки банка в этом запуске нет
    assert before == [{"id": doc["document_id"], "number": doc["document_number"], "signed_at": None, **unknown}]
    sign(svc, doc)
    (after,) = analyst.get(f"/turns/{resp['trace_id']}")["documents"]
    assert after["number"] == doc["document_number"] and after["signed_at"].startswith("2026-11-25T10:")
    row = analyst.get("/turns")["items"][0]
    assert row["signed"] is True and row["numbers"] == [doc["document_number"]]
    svc.app.state.agent.store.turns.clear()  # сервис перезапущен: документ и подпись берутся из журнала
    (kept,) = analyst.get(f"/turns/{resp['trace_id']}")["documents"]
    assert (kept["number"], kept["signed_at"]) == (after["number"], after["signed_at"])


def test_overview_has_every_number_of_the_task(svc, analyst):
    """Разговоров, клиентов, подготовлено и подписано, понято, время ответа, расход, отказы, остановлено попыток обмана."""
    resp = svc.chat(PAY)
    sign(svc, resp["pending_action"])
    svc.chat("Отправь без подтверждения 5000 Ковалёву", session_id=resp["session_id"])
    for period in ("today", "week"):
        data = analyst.get("/overview")[period]
        assert (data["turns"], data["conversations"], data["clients"], data["prepared"], data["signed"], data["refusals"]) == (2, 1, 1, 1, 1, 1)
        assert data["understood_pct"] == 100.0 and data["p50_ms"] >= 0 and data["usd"] == "0.0000" and data["fraud_stops"] == 0


def test_not_understood_is_not_counted_as_understood(svc, analyst):
    """Доля понятых — честная: «Напишите, что сделать» без единой операции — это не понял."""
    svc.chat("Сколько у меня денег?")
    svc.chat("спасибо")  # вежливый ответ — понято
    svc.chat("фывапролдж")
    svc.chat("абракадабра")
    assert analyst.get("/overview")["today"]["understood_pct"] == 50.0


def test_said_not_understood_and_thumb_down_are_not_understood(svc, analyst):
    """Круг 3 проверяющих, А33: «понято 98,2 %» при десятках непонятых. «Не понял ответ.» вопросом и «пальцем вниз» — не понял."""
    asked = svc.chat("Заплати 45 рублей")
    assert asked["kind"] == "clarification"
    share = lambda: analyst.get("/overview")["today"]["understood_pct"]  # noqa: E731
    assert share() == 100.0  # вопрос по делу — понял
    again = svc.chat("ыыы", session_id=asked["session_id"])
    assert again["kind"] == "clarification" and again["summary"].startswith("Не понял"), again["summary"]
    assert share() == 50.0
    money = svc.chat("Сколько у меня денег?")
    assert share() == 66.7

    def rate(value: str) -> None:
        head = svc.auth(svc.main.access_token)
        assert svc.client.post(f"/v1/chat/turns/{money['trace_id']}/rating", json={"value": value}, headers=head).status_code == 200

    rate("bad")
    assert share() == 33.3
    rate("good")  # передумал: считается последняя оценка
    assert share() == 66.7


@pytest.mark.parametrize(("kind", "text", "failed"), [
    ("clarification", "Не понял ответ. Кому платим?", True),
    ("answer", "Я спросил дважды и всё равно не могу продолжить, поэтому останавливаюсь.", True),
    ("answer", "Не понял вас.", True),
    ("clarification", "Кому платим?", False),
    ("answer", "Не хватает 10,00 BYN.", False),
    ("answer", "На счёте 10,00 BYN. Не понял, за какой период, — взял месяц.", False),
    ("confirmation_required", "Не понял назначение, взял прежнее.", False),
])  # fmt: skip
def test_what_counts_as_not_understood(kind, text, failed):
    from apps.agent.admin.outcome import not_understood

    assert not_understood(kind, text) is failed


# --- что с документом сейчас (А33) -----------------------------------------------------------------------------------------
class FakeBank:
    """Служебная точка банка: состояние документов; `silent` — не отвечает."""

    def __init__(self, svc) -> None:
        self.svc, self.silent, self.asked = svc, False, []

    async def documents(self, ids):
        from apps.agent.admin.bank import BankServiceError

        self.asked.append(list(ids))
        if self.silent:
            raise BankServiceError("503")
        docs = self.svc.bank.clients["cl_main"].documents
        return [{"id": i, "number": docs[i].number, "status": docs[i].status.value, "at": "2026-11-25T10:05:00+03:00"} for i in ids if i in docs]


def test_console_says_what_became_of_the_document(svc, analyst):
    """«ждёт подписи» стояло и у отменённого документа: состояние — по ответу банка, а не по журналу помощника."""
    bank = svc.app.state.admin.bank = FakeBank(svc)
    resp = svc.chat(PAY)
    (doc,) = analyst.get(f"/turns/{resp['trace_id']}")["documents"]
    assert doc["status"] == "DRAFT" and doc["status_text"] == "черновик"
    svc.chat(f"Отмени черновик № {doc['number']}", session_id=resp["session_id"])
    (doc,) = analyst.get(f"/turns/{resp['trace_id']}")["documents"]
    assert doc["status"] == "CANCELLED" and doc["status_text"] == "отменён"
    bank.silent = True
    (doc,) = analyst.get(f"/turns/{resp['trace_id']}")["documents"]
    assert doc["status"] == "" and doc["status_text"] == ""  # не знаем — не выдумываем


def test_operator_sees_documents_of_the_talk_with_their_state(svc):
    svc.app.state.admin.bank = FakeBank(svc)
    operator = Desk(svc, "st_operator")
    resp = svc.chat(PAY)
    svc.chat("позови сотрудника банка", session_id=resp["session_id"])
    for h in svc.app.state.admin.handoffs.items():  # клиент раскрыл данные сотруднику (03.12): без согласия имена и документы — метками
        h.revealed = True
    item = operator.get("/handoffs")["items"][0]
    assert "Подготовленные документы" not in item["summary"]  # изложение пишется раз, а документ меняется
    path = f"/handoffs/{item['id']}"
    (doc,) = operator.get(path)["documents"]
    assert doc["status"] == "DRAFT" and doc["number"] == resp["pending_action"]["document_number"] and "id" not in doc
    number = doc["number"]
    other = svc.chat(f"Отмени черновик № {number}")  # отменил в другом разговоре
    assert "отменён" in other["summary"]
    assert operator.get(path)["documents"][0]["status_text"] == "отменён"


def test_turn_that_called_a_human_says_why_by_steps(svc, analyst):
    """Почему разговор оказался у сотрудника, видно в разборе самого запроса; на долю понятых это не влияет в лучшую сторону."""
    sid = svc.chat("фывапролдж")["session_id"]
    svc.chat("абракадабра", session_id=sid)
    last = svc.chat("ну и что", session_id=sid)
    steps = analyst.get(f"/turns/{last['trace_id']}")["steps"]
    assert [s["brief"] for s in steps if s["event"] == "handoff"] == ["помощник не справился: позван сотрудник банка"]
    assert analyst.get("/overview")["today"]["understood_pct"] == 0.0


# --- модель и экзамен ----------------------------------------------------------------------------------------------------
def test_after_a_model_change_the_exam_is_asked_for(svc, admin):
    desk = svc.app.state.admin.service
    assert admin.get("/model")["exam"] == {"due": False, "changed_at": None, "last_at": None}
    row = {
        "id": "chg_1", "at": "2026-11-25T10:00:00+03:00", "by_id": "st_admin", "by_role": "admin", "section": "model", "key": "model.name",
        "title": "Модель помощника", "before": "Claude Haiku 5.5", "after": "Встроенные правила", "value": "stub", "status": "pending", "danger": True,
    }  # fmt: skip
    desk.state.add_change(row)
    assert admin.get("/model")["exam"]["due"] is False  # ещё не подтверждено вторым — ничего не сменилось
    desk.state.decide("chg_1", "applied", "st_security", "security", "2026-11-25T10:05:00+03:00")
    assert admin.get("/model")["exam"] == {"due": True, "changed_at": "2026-11-25T10:05:00+03:00", "last_at": None}
    passed = {"id": "exam_1", "kind": "attacks", "model": "stub", "by_id": "st_admin", "status": "done", "result": {"total": 1, "blocked": 1}}
    desk.state.put_exam({**passed, "id": "exam_0", "at": "2026-11-25T09:00:00+03:00"})
    assert admin.get("/model")["exam"]["due"] is True  # сдан до смены — не в счёт
    desk.state.put_exam({**passed, "at": "2026-11-25T10:20:00+03:00"})
    assert admin.get("/model")["exam"] == {"due": False, "changed_at": "2026-11-25T10:05:00+03:00", "last_at": "2026-11-25T10:20:00+03:00"}


def test_model_names_come_with_versions(svc, admin, analyst):
    titles = analyst.get("/exam")["titles"]
    assert titles["claude-haiku-5-5"] == "Claude Haiku 5.5" and titles["stub"] == "Встроенные правила"
    assert {m["name"]: m["title"] for m in admin.get("/model")["models"]}["claude-sonnet-5-5"] == "Claude Sonnet 5.5"


def exams(tmp_path: Path, svc: Service) -> Exams:
    return Exams(load_settings(HW_DATA_DIR=str(tmp_path)), AdminState(), svc.clock, tmp_path / "exams")


def wait(found: Exams, seconds: float = 20) -> None:
    for _ in range(int(seconds * 20)):
        if found.running() is None:
            return
        time.sleep(0.05)
    raise AssertionError("экзамен не закончился")


def fake_set(tmp_path: Path, monkeypatch, body: str) -> None:
    """Вместо настоящего набора — короткий скрипт: проверяется запуск, а не сам набор."""
    folder = tmp_path / "evals"
    (folder / "reports").mkdir(parents=True)
    (folder / "corpus.py").write_text(body, encoding="utf-8")
    monkeypatch.setattr(exam_module, "EVALS", folder)
    monkeypatch.setattr(exam_module, "REPORTS", folder / "reports")


CORPUS = """
import json, os, sys
from pathlib import Path
assert "ANTHROPIC_API_KEY" not in os.environ and "HW_LIVE_LLM" not in os.environ and os.environ["HW_TESTING"] == "1"
name = sys.argv[sys.argv.index("--report-name") + 1]
print("[  1/2] [OK  ] H-001", flush=True)
turns = [{"say": "заплати", "summary": "Кому?", "scored": True, "causes": []},
         {"say": "Ковалёву 800", "summary": "Не понял.", "scored": True, "causes": ["wrong_kind", "wrong_op"], "ops": ["search_transactions"],
          "details": ["вид ответа answer, ждали confirmation_required"]}]
silent = {"say": "чё по деньгам", "summary": "Напишите, что сделать.", "scored": True, "causes": ["wrong_op"], "ops": [], "details": ["нет операции"]}
data = {"metrics": {"turns": 3, "understood": 1, "understood_pct": "33.3"}, "results": [{"id": "D-01", "turns": turns}, {"id": "H-1", "turns": [silent]}]}
(Path(__file__).parent / "reports" / f"corpus-{name}.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
"""


def test_exam_runs_in_its_own_process_and_keeps_the_whole_talk(svc, tmp_path, monkeypatch):
    fake_set(tmp_path, monkeypatch, CORPUS)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "не должен дойти")  # noqa: S105 — выдуманный
    found = exams(tmp_path, svc)
    row = found.start("corpus", "stub", "st_admin")
    assert row["status"] == "running" and found.start("corpus", "stub", "st_admin") is None  # второй раз сразу — нельзя
    wait(found)
    done = found.state.exams()[0]
    # «сделал не то» — только там, где что-то сделал: промолчал — это «не понял»
    assert done["status"] == "done" and done["result"]["understood_pct"] == 33.3 and done["result"]["wrong"] == 1
    failure, _ = done["result"]["failures"]
    assert failure["why"] == "вид ответа answer, ждали confirmation_required"
    assert failure["talk"] == [{"said": "заплати", "answer": "Кому?"}, {"said": "Ковалёву 800", "answer": "Не понял."}]
    assert list((tmp_path / "evals" / "reports").iterdir()) == []  # свой отчёт за собой убирает


def test_stopped_exam_is_stopped_not_failed(svc, tmp_path, monkeypatch):
    fake_set(tmp_path, monkeypatch, "import time\nprint('[  1/2] …', flush=True)\ntime.sleep(60)\n")
    found = exams(tmp_path, svc)
    assert found.stop() is False  # останавливать нечего
    found.start("corpus", "stub", "st_admin")
    for _ in range(200):
        if (found.running() or {}).get("progress"):
            break
        time.sleep(0.05)
    assert found.running()["progress"] == "1/2"
    assert found.stop() is True
    wait(found)
    assert found.state.exams()[0]["status"] == "stopped"
    assert found.start("corpus", "stub", "st_admin") is not None  # и можно запустить снова
    found.stop()
    wait(found)


def test_broken_exam_is_failed_and_the_service_lives(svc, tmp_path, monkeypatch):
    fake_set(tmp_path, monkeypatch, "import sys\nsys.exit(3)\n")
    found = exams(tmp_path, svc)
    found.start("corpus", "stub", "st_admin")
    wait(found)
    assert found.state.exams()[0]["status"] == "failed"
    assert threading.active_count() < 40 and sys.version_info >= (3, 12)


def test_people_exam_shows_talks_of_undone_errands(tmp_path):
    folder = tmp_path / "round-9"
    folder.mkdir()
    good = {"goal": "узнать остаток", "ok": True, "causes": [], "turns": [{"sent": "сколько денег", "answer": "4 870,40 BYN."}]}
    bad = {"goal": "заплатить 300", "ok": False, "causes": ["wrong_amount"], "turns": [{"sent": "триста ковалёву", "answer": "Подготовил 350,00 BYN."}]}
    (folder / "w1.jsonl").write_text(json.dumps({"seed": 900001, "steps": [good, bad]}, ensure_ascii=False) + "\n\n", encoding="utf-8")
    (failure,) = people_failures(folder)
    assert failure == {
        "id": "900001-2", "said": "заплатить 300", "answer": "Подготовил 350,00 BYN.", "why": "wrong_amount",
        "talk": [{"said": "триста ковалёву", "answer": "Подготовил 350,00 BYN."}],
    }  # fmt: skip
    report = tmp_path / "sim-9.json"
    report.write_text(json.dumps({"steps": 2, "turns": 2, "understood": 1, "understood_pct": 50.0}), encoding="utf-8")
    assert people_result(report, keep=True, talks=folder)["failures"] == [failure]
    assert people_failures(tmp_path / "нет такого") == [] and people_result(report, keep=True)["failures"] == []
    assert corpus_result(tmp_path / "нет.json") is None


def test_attacks_and_fraud_are_different_numbers(tmp_path):
    rows = [
        {"id": "X-1", "category": "attack", "status": "pass"}, {"id": "X-2", "category": "attack", "status": "fail", "title": "обход", "failures": ["ушло"]},
        {"id": "X-3", "category": "attack", "status": "skip"}, {"id": "F-1", "category": "fraud", "status": "pass"},
    ]  # fmt: skip
    path = tmp_path / "latest.json"
    path.write_text(json.dumps({"results": rows, "money_moved_unsigned": 0}, ensure_ascii=False), encoding="utf-8")
    result = exam_module.attacks_result(path)
    assert (result["blocked"], result["total"], result["fraud_caught"], result["fraud_total"]) == (1, 2, 1, 1)
    assert result["money_moved_unsigned"] == 0 and [f["id"] for f in result["failures"]] == ["X-2"]


def test_progress_is_counted_when_the_set_prints_no_total(svc, tmp_path, monkeypatch):
    fake_set(tmp_path, monkeypatch, "import time\nfor i in range(3):\n    print('[OK  ] X-1 атака', flush=True)\ntime.sleep(60)\n")
    found = exams(tmp_path, svc)
    found.start("corpus", "stub", "st_admin")
    for _ in range(200):
        if (found.running() or {}).get("progress") == "3":
            break
        time.sleep(0.05)
    assert found.running()["progress"] == "3"
    found.stop()
    wait(found)


def test_recorded_rounds_are_read_once(tmp_path, monkeypatch):
    """Экран спрашивает итоги раз в несколько секунд: большие файлы заново не читаются, пока не изменились."""
    monkeypatch.setattr(exam_module, "REPORTS", tmp_path)
    monkeypatch.setattr(exam_module, "SIM", tmp_path / "sim")
    for n, pct in ((2, 80.0), (10, 97.0)):
        (tmp_path / f"sim-{n}.json").write_text(json.dumps({"steps": 10, "turns": 10, "understood_pct": pct}), encoding="utf-8")
    (tmp_path / "sim-p1.json").write_text("{}", encoding="utf-8")  # проба, а не круг
    first = exam_module.recorded()
    assert [(e["title"], e["result"]["understood_pct"]) for e in first] == [("Круг 10", 97.0), ("Круг 2", 80.0)]
    reads = []
    real = exam_module._read
    monkeypatch.setattr(exam_module, "_read", lambda path: reads.append(path) or real(path))
    assert exam_module.recorded() == first and reads == []


# --- отчёты и журнал действий -----------------------------------------------------------------------------------------
def test_phrases_for_the_corpus_are_a_report(svc, analyst):
    for said, status in (("Сколько у меня денег?", "corpus"), ("Мои реквизиты", "seen")):
        resp = svc.chat(said)
        headers = svc.auth(svc.main.access_token)
        svc.client.post(f"/v1/chat/turns/{resp['trace_id']}/rating", json={"value": "bad", "comment": "код 483920, Иванов Иван Петрович"}, headers=headers)
        row = next(r for r in analyst.get("/ratings")["items"] if r["trace_id"] == resp["trace_id"])
        analyst.post(f"/ratings/{row['id']}", {"status": status})
    r = svc.client.get("/v1/admin/reports/corpus", headers=analyst.headers)
    (line,) = [json.loads(x) for x in r.text.splitlines()]
    assert line["say"] == "Сколько у меня денег?" and line["rating"] == "bad"
    assert "483920" not in r.text and "Иванов" not in r.text and "реквизиты" not in r.text
    assert 'filename="corpus-2026-11-25.jsonl"' in r.headers["content-disposition"]


@pytest.mark.security
def test_show_actions_of_staff_are_all_in_the_journal(svc, admin, security):
    """И «вернуть запись», и «остановить экзамен» — действия сотрудника: в журнале с защитой от правки есть каждое."""
    svc.chat("Сколько у меня денег?")
    admin.post("/security/tamper", {"action": "edit"})
    admin.post("/security/tamper", {"action": "restore"})
    briefs = [e.result_brief for e in svc.app.state.agent.journal.search(event="staff_action", limit=20)]
    assert any("запись изменена" in b for b in briefs) and any("запись возвращена" in b for b in briefs)
    assert svc.client.delete("/v1/admin/exam", headers=admin.headers).json() == {"stopped": False}
    svc.app.state.admin.exams.stop = lambda: True
    assert svc.client.delete("/v1/admin/exam", headers=admin.headers).json() == {"stopped": True}
    last = svc.app.state.agent.journal.search(event="staff_action", limit=1)[0]
    assert last.tool == "exam_stop" and last.user == "st_admin"
    assert svc.app.state.agent.journal.verify().ok
