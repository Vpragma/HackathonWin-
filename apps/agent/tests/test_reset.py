from apps.agent.obs.journal import Journal, TraceLog
from apps.agent.reset import reset


def test_reset_clears_journal_and_keeps_spend(tmp_path):
    journal = Journal(tmp_path)
    TraceLog(journal, trace_id="t", session_id="s", user="u", turn=1).emit("state", "system")
    journal.close()
    (tmp_path / "llm_spend.json").write_text('{"day": "2026-11-28", "usd": "0.10"}', encoding="utf-8")
    text = reset(tmp_path)
    assert not (tmp_path / "journal.jsonl").exists()
    assert not (tmp_path / "journal.db").exists()
    assert (tmp_path / "llm_spend.json").exists()
    assert "журнал очищен" in text and "расход" in text
    assert "уже пуст" in reset(tmp_path)
    # после сброса журнал открывается заново и пуст
    fresh = Journal(tmp_path)
    assert fresh.count() == 0
    fresh.close()
