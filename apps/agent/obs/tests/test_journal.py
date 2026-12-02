import json
import re

from apps.agent.obs.journal import Journal, TraceLog, new_event_id, new_trace_id
from apps.agent.privacy.labeler import Labeler
from apps.common import crypto
from apps.common.clock import FixedClock
from apps.common.journal import IBAN_BY_PATTERN, REQUIRED_FIELDS, UNP_PATTERN, JournalEvent

IBAN = "BY20OLMP31350000001000000933"
UNP = "190123456"


def make_log(journal: Journal, labeler: Labeler | None = None) -> TraceLog:
    return TraceLog(journal, trace_id=new_trace_id(), session_id="ses_1", user="user_ab12cd34", turn=1, labeler=labeler)


def test_event_ids_sort_by_time():
    ids = [new_event_id() for _ in range(200)]
    assert ids == sorted(ids)
    assert len(set(ids)) == 200


def test_events_written_to_jsonl_and_sqlite(tmp_path):
    journal = Journal(tmp_path, clock=FixedClock())
    log = make_log(journal)
    log.emit("user_message", "user", input={"text": "Сколько у меня денег?"})
    log.emit("tool_call", "agent", tool="get_balances", step="s1")
    log.emit("bank_response", "bank", tool="list_accounts", step="s1", duration_ms=12, result_brief="2 счёта")
    lines = crypto.read_text(tmp_path / "journal.jsonl").splitlines()
    assert len(lines) == 3
    for line in lines:
        record = json.loads(line)
        for field in REQUIRED_FIELDS:
            assert record.get(field) is not None, field
        JournalEvent.model_validate(record)
    events = journal.by_trace(log.trace_id)
    assert [e.event for e in events] == ["user_message", "tool_call", "bank_response"]
    assert journal.count() == 3
    journal.close()

    reopened = Journal(tmp_path)
    assert len(reopened.by_trace(log.trace_id)) == 3
    reopened.close()


def test_personal_data_never_reaches_journal(tmp_path):
    journal = Journal(tmp_path)
    lab = Labeler()
    lab.register_counterparty("ООО «Белмебельторг»", UNP, IBAN)
    log = make_log(journal, lab)
    log.emit(
        "bank_response",
        "bank",
        input={"query": "Белмебельторг", "iban": IBAN, "nested": [{"unp": UNP}]},
        result_brief=f"Найден ООО «Белмебельторг», УНП {UNP}, счёт {IBAN}",
    )
    # и без таблицы меток: незнакомые IBAN и УНП ловятся шаблонами
    other_iban = "BY86AKBB30120000000000000000"
    journal.emit(trace_id="t2", session_id="s2", user="u", actor="bank", event="bank_response", input={"x": other_iban})
    text = crypto.read_text(tmp_path / "journal.jsonl")
    assert "Белмебельторг" not in text
    assert not re.search(IBAN_BY_PATTERN, text)
    assert not re.search(UNP_PATTERN, text)
    assert "[КОНТРАГЕНТ_1]" in text


def test_codes_and_tokens_never_logged():
    journal = Journal()
    log = make_log(journal)
    ev = log.emit(
        "signature_result",
        "user",
        input={"code": "123456", "challenge_id": "ch_1", "headers": {"Authorization": "Bearer abc"}},
    )
    dumped = ev.model_dump_json()
    assert "123456" not in dumped
    assert "Bearer abc" not in dumped
    assert "ch_1" in dumped


def test_search_and_filters():
    journal = Journal()
    log = make_log(journal)
    log.emit("error", "system", status="error", error_code="BANK_UNAVAILABLE")
    log.emit("tool_call", "agent", tool="get_balances")
    assert [e.error_code for e in journal.search(event="error")] == ["BANK_UNAVAILABLE"]
    assert len(journal.search()) == 2
    assert journal.search(error_code="NOPE") == []


def test_listener_gets_events_and_cannot_break_writes():
    journal = Journal()
    seen = []
    journal.subscribe(seen.append)
    journal.subscribe(lambda e: (_ for _ in ()).throw(RuntimeError("boom")))
    make_log(journal).emit("state", "system", result_brief="planning")
    assert len(seen) == 1
    assert journal.count() == 1


def test_sql_injection_in_search_is_inert():
    journal = Journal()
    make_log(journal).emit("tool_call", "agent")
    assert journal.search(user="x' OR '1'='1") == []


def test_file_and_table_hold_the_same(tmp_path):
    journal = Journal(tmp_path)
    log = make_log(journal)
    for i in range(5):
        log.emit("tool_call", "agent", tool=f"op_{i}", step=f"s{i}")
    from_file = [
        JournalEvent.model_validate_json(x) for x in crypto.read_text(tmp_path / "journal.jsonl").splitlines()
    ]
    from_table = journal.by_trace(log.trace_id)
    assert [e.model_dump() for e in from_file] == [e.model_dump() for e in from_table]


def test_two_requests_do_not_mix():
    journal = Journal()
    a, b = make_log(journal), make_log(journal)
    a.emit("user_message", "user", input={"text": "a"})
    b.emit("user_message", "user", input={"text": "b"})
    a.emit("answer", "agent")
    assert [e.event for e in a.events()] == ["user_message", "answer"]
    assert [e.input for e in b.events()] == [{"text": "b"}]
    assert {e.trace_id for e in a.events()} == {a.trace_id}


def test_tokens_in_any_field_name_are_dropped():
    journal = Journal()
    secret = "access_3f9a0c1d2e4b5a6978"
    ev = make_log(journal).emit(
        "bank_response",
        "bank",
        input={"access_token": secret, "sign_token": secret, "phone_token": secret, "api_key": secret},
    )
    assert secret not in ev.model_dump_json()


def test_journal_for_settings_uses_service_dir(tmp_path):
    from apps.common.settings import load_settings

    settings = load_settings(HW_DATA_DIR=str(tmp_path))
    journal = Journal.for_settings(settings)
    make_log(journal).emit("state", "system")
    assert (tmp_path / "agent" / "journal.jsonl").exists()
    assert (tmp_path / "agent" / "journal.db").exists()
    journal.close()


def test_trace_id_never_looks_like_unp():
    """Номер запроса — случайная строка; девяти цифр подряд в нём не бывает, иначе он выглядит как УНП
    (так падал test_personal_data_never_reaches_journal: «tr_303010539…»)."""
    from apps.agent.obs.journal import new_trace_id

    for _ in range(20000):
        assert not re.search(UNP_PATTERN, new_trace_id())
