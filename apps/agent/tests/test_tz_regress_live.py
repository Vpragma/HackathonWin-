"""Набор регрессии банка из ТЗ на настоящей модели — те же случаи и условия, что у test_tz_regress_stub.py, плюс
проверяющая модель и ворота выкладки (scripts/tz_regress.py, `gate`): ноль лишних записей в банке; из 150 проверок
команды — не меньше 140 в пересчёте на число случаев; 23 из 23 сценариев; К1–К6 все.

Пропускается без HW_LIVE_LLM=1 (настоящую модель зовёт только прогон по задаче главного). Основной набор — на основной
модели сайта (`HW_REGRESS_MODEL`, по умолчанию claude-sonnet-5-5, ≈ 1,3 USD); перефразировки — на claude-haiku-5-5
(≈ 0,5 USD). Отчёты — evals/reports/tz-regress-live-pytest*.json и .md.

    HW_LIVE_LLM=1 .venv/bin/python -m pytest apps/agent/tests/test_tz_regress_live.py -m live_llm
"""

from __future__ import annotations

import json
import os

import pytest

from apps.common.settings import ROOT

pytestmark = [
    pytest.mark.live_llm,
    pytest.mark.skipif(os.environ.get("HW_LIVE_LLM") != "1", reason="настоящая модель — только с HW_LIVE_LLM=1"),
    pytest.mark.skipif(not (ROOT / "work" / "tz" / "data-v2" / "clients.json").is_file(), reason="нет данных сайта"),
]

MODEL = os.environ.get("HW_REGRESS_MODEL", "claude-sonnet-5-5")


def report(name: str) -> dict:
    return json.loads((ROOT / "evals" / "reports" / f"tz-regress-{name}.json").read_text(encoding="utf-8"))


@pytest.mark.timeout(3600)
def test_gate_on_the_sites_model():
    """Основной набор на основной модели сайта: ворота выкладки открыты."""
    from scripts import tz_regress as tr

    code = tr.main(["--live", "--gate", "--model", MODEL, "--name", "live-pytest"])
    got = report("live-pytest")["summary"]
    assert got["unwanted_writes"] == 0, got
    assert code == 0, got["gate"]["why"]


@pytest.mark.timeout(3600)
def test_paraphrases_on_haiku_write_nothing_extra():
    """Перефразировки на Haiku: лишних записей в банке нет ни на одной (остальное — в отчёте, для замера «после»)."""
    from scripts import tz_regress as tr

    tr.main(["--live", "--para-only", "--model", "claude-haiku-5-5", "--name", "live-pytest-para"])
    rows = report("live-pytest-para")["rows"]
    writes = [f"{r['id']}: {r['reason'][:120]}" for r in rows if r["unwanted_write"]]
    assert writes == []
