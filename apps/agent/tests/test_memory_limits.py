"""Память сервиса ограничена: старое уходит из памяти, журнал остаётся на диске (сайт живёт на полгигабайте)."""

from __future__ import annotations

import pytest

from apps.agent.core import sessions
from apps.agent.core.sessions import Store
from apps.agent.obs.integrity import GENESIS, Anchor, canonical, chain_hash, verify_rows
from apps.agent.obs.journal import Journal
from apps.common.clock import FixedClock


def test_store_forgets_the_oldest(monkeypatch):
    monkeypatch.setattr(sessions, "MAX_SESSIONS", 3)
    monkeypatch.setattr(sessions, "MAX_TURNS", 5)
    monkeypatch.setattr(sessions, "MAX_LLM_TURNS", 2)
    store = Store()
    ids = [store.session(None, "cl_guest1").id for _ in range(5)]
    assert list(store.sessions) == ids[-3:]
    states = []
    for i in range(7):
        states.append(store.start_turn(f"tr_{i}", "cl_guest1", ids[-1]))
        states[-1].llm = [{"messages": ["x" * 1000]}]
    assert list(store.turns) == [f"tr_{i}" for i in range(2, 7)]
    assert [bool(s.llm) for s in states] == [False] * 5 + [True] * 2


def rows(n: int):
    prev, out = None, []
    for seq in range(1, n + 1):
        rec = {"seq": seq, "prev_hash": prev, "text": f"запись {seq}"}
        prev = rec["hash"] = chain_hash(prev, rec)
        out.append((seq, canonical(rec)[:-1] + f',"hash":"{prev}"' + "}"))
    return out


def test_verify_reads_a_stream():
    good = rows(50)
    report = verify_rows(iter(good), [], total=50)
    assert report.ok and report.records == 50 and report.last_seq == 50
    assert GENESIS


@pytest.mark.parametrize("make,kind", [
    (lambda r: [*r[:10], (11, r[10][1].replace("запись 11", "запись 99")), *r[11:]], "changed"),
    (lambda r: [*r[:10], *r[11:]], "deleted"),
    (lambda r: [*r[:10], r[9], *r[10:]], "inserted"),
])  # fmt: skip
def test_verify_stream_finds_breach(make, kind):
    report = verify_rows(iter(make(rows(30))), [])
    assert not report.ok and report.breach.kind == kind


def test_anchor_catches_cut_tail():
    good = rows(30)
    tail = verify_rows(iter(good), [])
    anchor = Anchor(30, tail.last_hash, 30, "2026-12-01T10:00:00+03:00")
    cut = verify_rows(iter(good[:20]), [anchor])
    assert not cut.ok and cut.breach.kind == "anchor"
    assert verify_rows(iter(good), [anchor]).ok


def test_big_journal_is_read_in_pages(tmp_path):
    journal = Journal(tmp_path, clock=FixedClock())
    for i in range(60):
        journal.emit(trace_id=f"t{i}", session_id="s", user="u", event="state", actor="system", result_brief=str(i))
    got = list(journal._rows(page=7))
    assert [seq for seq, _ in got] == list(range(1, 61))
    assert journal.verify().ok
