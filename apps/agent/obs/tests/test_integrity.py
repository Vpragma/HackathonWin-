"""Журнал с защитой от правки (docs/15, раздел 3, пункт 8): изменение, удаление, вставка, перестановка; пересчёт
всей цепочки ловится по якорю; проверка со стороны — scripts/verify_journal.py без кода проекта."""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from apps.agent.obs.integrity import chain_hash
from apps.agent.obs.journal import Journal

pytestmark = pytest.mark.security
ROOT = Path(__file__).resolve().parents[4]


def fill(journal: Journal, n: int) -> None:
    for i in range(n):
        journal.emit(trace_id=f"tr_{i // 5}", session_id="ses_1", user="user_1", actor="agent", event="tool_call",
                     tool="get_balances", result_brief=f"шаг {i}")  # fmt: skip


def raw(journal: Journal, sql: str, args: tuple = ()) -> list:
    rows = journal._db.execute(sql, args).fetchall()
    journal._db.commit()
    return rows


def test_clean_journal_is_whole(tmp_path):
    j = Journal(tmp_path / "agent", anchor_dir=tmp_path / "anchors")
    fill(j, 30)
    report = j.verify()
    assert report.ok and report.records == 30 and report.last_seq == 30
    assert (tmp_path / "anchors" / "journal-anchors.jsonl").exists()


def test_edit_is_found_at_its_number(tmp_path):
    j = Journal(tmp_path / "agent", anchor_dir=tmp_path / "anchors")
    fill(j, 20)
    seq = j.tamper("edit")
    report = j.verify()
    assert not report.ok and report.breach.kind == "changed" and report.breach.seq == seq
    assert j.restore() and j.verify().ok


def test_delete_is_found(tmp_path):
    j = Journal(tmp_path / "agent", anchor_dir=tmp_path / "anchors")
    fill(j, 20)
    seq = j.tamper("delete")
    report = j.verify()
    assert not report.ok and report.breach.kind == "deleted" and report.breach.seq == seq
    assert j.restore() and j.verify().ok


def test_insert_in_the_middle_is_found(tmp_path):
    j = Journal(tmp_path / "agent")
    fill(j, 10)
    body = json.loads(j.box.open(raw(j, "SELECT body FROM events WHERE seq=5")[0][0]))  # у злоумышленника есть и ключ
    body["event_id"] = "ev_forged"
    body["result_brief"] = "подпись прошла"  # подложная запись с тем же номером
    raw(j, "INSERT INTO events (event_id, ts, trace_id, session_id, user, turn, actor, event, status, channel, body, "
           "seq, hash) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("ev_forged", body["ts"], "tr_x", "ses_1", "user_1", 0, "agent", "tool_call", "ok", "web",
         j.box.seal(json.dumps(body, ensure_ascii=False)), 5, body["hash"]))  # fmt: skip
    report = j.verify(set_anchor=False)
    assert not report.ok and report.breach.seq == 5


def test_swap_two_records_is_found(tmp_path):
    j = Journal(tmp_path / "agent")
    fill(j, 10)
    a, b = raw(j, "SELECT event_id FROM events WHERE seq IN (3, 4) ORDER BY seq")
    raw(j, "UPDATE events SET seq=-1 WHERE event_id=?", (a[0],))
    raw(j, "UPDATE events SET seq=3 WHERE event_id=?", (b[0],))
    raw(j, "UPDATE events SET seq=4 WHERE event_id=?", (a[0],))
    report = j.verify(set_anchor=False)
    assert not report.ok and report.breach.seq == 3


def test_recomputed_chain_is_caught_by_anchor(tmp_path):
    """Злоумышленник правит запись и пересчитывает всю цепочку дальше — каждая запись «верна», но якорь в файле и
    в банке помнит прежний отпечаток."""
    j = Journal(tmp_path / "agent", anchor_dir=tmp_path / "anchors")
    fill(j, 20)
    assert j.verify().ok  # якорь на записи № 20
    rows = raw(j, "SELECT event_id, body FROM events ORDER BY seq")
    prev = None
    for event_id, body in rows:
        record = json.loads(j.box.open(body))
        if record["seq"] == 7:
            record["result_brief"] = "подписано без кода"
        record["prev_hash"] = prev
        record["hash"] = chain_hash(prev, record)
        prev = record["hash"]
        raw(j, "UPDATE events SET body=?, hash=? WHERE event_id=?",
            (j.box.seal(json.dumps(record, ensure_ascii=False)), record["hash"], event_id))  # fmt: skip
    report = j.verify(set_anchor=False)
    assert not report.ok and report.breach.kind == "anchor" and report.breach.seq == 20


def test_old_records_get_chain_once(tmp_path):
    j = Journal(tmp_path / "agent")
    fill(j, 5)
    raw(j, "UPDATE events SET seq=NULL, hash=NULL")  # как база до цепочки
    j.close()
    again = Journal(tmp_path / "agent")
    assert again.verify().ok and again.verify().records == 5
    fill(again, 1)
    assert again.verify().records == 6


def test_ten_thousand_records_under_two_seconds(tmp_path):
    j = Journal(tmp_path / "agent")
    with j._lock:
        prev = None
        rows = []
        for i in range(1, 10_001):
            record = {"event_id": f"ev_{i:06d}", "ts": "2026-11-30T09:00:00+03:00", "trace_id": "tr_1",
                      "session_id": "ses_1", "user": "user_1", "actor": "agent", "event": "tool_call",
                      "status": "ok", "channel": "web", "turn": 0, "seq": i, "prev_hash": prev}  # fmt: skip
            record["hash"] = chain_hash(prev, record)
            prev = record["hash"]
            rows.append((record["event_id"], record["ts"], "tr_1", "ses_1", "user_1", 0, "agent", "tool_call", "ok",
                         "web", json.dumps(record, ensure_ascii=False), i, prev))  # fmt: skip
        j._db.executemany("INSERT INTO events (event_id, ts, trace_id, session_id, user, turn, actor, event, status, "
                          "channel, body, seq, hash) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)  # fmt: skip
        j._db.commit()
    started = time.perf_counter()
    report = j.verify(set_anchor=False)
    assert report.ok and report.records == 10_000
    assert time.perf_counter() - started < 2.0


def test_outside_script_checks_export(tmp_path):
    j = Journal(tmp_path / "agent", anchor_dir=tmp_path / "anchors")
    fill(j, 12)
    j.verify()
    export = tmp_path / "export.jsonl"
    export.write_text("".join(j.export_jsonl()), encoding="utf-8")
    anchors = tmp_path / "anchors" / "journal-anchors.jsonl"
    script = ROOT / "scripts" / "verify_journal.py"
    ok = subprocess.run([sys.executable, str(script), str(export), "--anchor", str(anchors)],  # noqa: S603
                        capture_output=True, text=True, encoding="utf-8", timeout=60)  # fmt: skip
    assert ok.returncode == 0, ok.stdout + ok.stderr
    assert "цепочка цела" in ok.stdout
    lines = export.read_text(encoding="utf-8").splitlines()
    record = json.loads(lines[5])
    record["result_brief"] = "исправлено"
    lines[5] = json.dumps(record, ensure_ascii=False)
    export.write_text("\n".join(lines) + "\n", encoding="utf-8")
    bad = subprocess.run([sys.executable, str(script), str(export)],  # noqa: S603
                         capture_output=True, text=True, encoding="utf-8", timeout=60)  # fmt: skip
    assert bad.returncode == 1 and "№ 6" in bad.stdout
