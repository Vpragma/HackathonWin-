"""scripts/opmap.py и сводка check.py --summary: подсчёт операций, тестов, сценариев, формулировок."""

from __future__ import annotations

import pytest

from scripts import check, opmap

SCENARIO = {
    "id": "N-99",
    "requires": ["get_balances"],
    "model": {"script": [{"call": "find_counterparty"}, {"say": "готово"}]},
    "turns": [
        {"user": "Сколько у меня  денег?", "expect": {"calls": {"list": [{"tool": "get_balances"}]}}},
        {"user": "А на валютном?", "expect": {"calls": {"list": [{"tool": "get_balances"}], "forbidden": ["x"]}}},
        {"action": "sign"},
    ],
}


def test_catalog_has_all_35():
    catalog = opmap.load_catalog()
    assert sorted(catalog) == list(range(1, 36))
    assert catalog[1] == "Остатки по счетам"
    assert catalog[10] == "Подпись платежа"


def test_scenario_ops_and_phrasings():
    ops, phrasings = opmap.scenario_ops(SCENARIO)
    assert ops == {"get_balances", "find_counterparty"}
    assert phrasings["get_balances"] == {"сколько у меня денег?", "а на валютном?"}
    assert "find_counterparty" not in phrasings  # без реплики — не формулировка
    assert "x" not in ops  # запрещённые вызовы операцией сценария не считаются


def test_count_tests_by_whole_name():
    bodies = [
        "def test_a():\n    call('get_balances')",
        "def test_b():\n    get_balances_extra()",
        "def test_c(): pass",
    ]
    assert opmap.count_tests(["get_balances"], bodies) == {"get_balances": 1}


def test_render_marks_weak_and_missing():
    rows = [opmap.Row(1, "get_balances", "Остатки по счетам", "Ч", 1, True, True, tests=2)]
    rows[0].phrasings = {"а", "б"}
    lines, missing, total = opmap.render(rows, {1: "Остатки по счетам", 2: "Выписка", 10: "Подпись платежа"})
    assert "| 2 ! |" in lines[2]  # меньше трёх формулировок
    assert missing[0] == "2. Выписка"
    assert "по замыслу" in missing[1]
    assert total == "OPMAP OPS=1 CATALOG=3 MISSING=1 WEAK=1"  # подпись пробелом не считается


def test_real_registry_table(capsys):
    code = opmap.main(["--no-write"])
    out = capsys.readouterr().out
    if code == 1 and "Реестр операций не загружается" in out:
        pytest.skip("реестр помощника сейчас не импортируется — это зона dev-agent, а не скрипта")
    assert code == 0
    assert "get_balances" in out
    last = out.strip().splitlines()[-1]
    assert last.startswith("OPMAP OPS=") and "CATALOG=35" in last


def test_summary_counts_pytest_and_vitest():
    results = [
        check.StepResult("OK", "pytest · apps/agent", "", "....\n61 passed, 2 skipped in 6.4s\n"),
        check.StepResult("FAIL", "pytest · apps/mockbank", "", "1 failed, 20 passed, 1 error in 0.2s\n"),
        check.StepResult(
            "OK", "npm run test · apps/web", "", " Test Files  5 passed (5)\n      Tests  43 passed (43)\n"
        ),
    ]
    totals = check.count_tests(results)
    assert (totals.passed, totals.failed, totals.skipped) == (124, 2, 2)
