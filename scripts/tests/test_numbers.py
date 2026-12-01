"""scripts/numbers.py: числа совпадают с источниками, у каждого записано «откуда», чего нет — «нет данных»."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path

import pytest
import yaml

from scripts import project_numbers as pn

ROOT = Path(__file__).resolve().parents[2]
# два банка в памяти, сотни файлов YAML: на занятом компьютере общей минуты на тест мало
pytestmark = pytest.mark.timeout(300)


@pytest.fixture(autouse=True)
def same_environment() -> Iterator[None]:
    """`collect` ставит режим тестов в окружение: после каждого теста оно прежнее, соседям не мешает."""
    before = dict(os.environ)
    yield
    os.environ.clear()
    os.environ.update(before)


def one(rows: list[pn.Num], key: str) -> pn.Num:
    return next(r for r in rows if r.key == key)


# --- числа совпадают с источниками ----------------------------------------------------------------------


def test_operations_match_registry_and_nothing_executes():
    from apps.agent.tools.registry import build_registry

    ops = build_registry().operations.values()
    rows = pn.operations()
    total = one(rows, "ops_total")
    assert total.raw == len(ops)
    read, draft = (sum(op.risk.value == kind for op in ops) for kind in ("READ", "DRAFT"))
    assert total.value == f"{len(ops)}: чтение (READ) — {read}, подготовка документа (DRAFT) — {draft}"
    assert one(rows, "ops_execute").raw == 0
    assert read + draft == len(ops)


def test_operations_of_each_bank_come_from_the_bank_itself():
    from apps.agent.core.bank_caps import FEATURE_OF

    rows = pn.operations()
    for letter in ("a", "b"):
        absent = {f.key for f in pn.bank_caps(letter).features if not f.available}
        lost = [name for name, feature in FEATURE_OF.items() if feature in absent]
        assert one(rows, f"ops_bank_{letter}").raw == one(rows, "ops_total").raw - len(lost)
        if lost:
            assert one(rows, f"ops_absent_{letter}").raw == len(lost)


def test_scenarios_and_corpus_match_files():
    files = [p for d in ("scenarios", "attacks") for p in (ROOT / "evals" / d).rglob("*.yaml")]
    files = [p for p in files if "fixtures" not in p.parts]
    row = one(pn.scenarios(pn.load_scenarios()), "scenarios")
    assert row.raw == len(files)
    assert sum(int(n) for n in re.findall(r"— (\d+)", row.value)) == len(files)

    phrases = dialogs = turns = 0
    seen: set[str] = set()
    twice = 0
    for path in sorted((ROOT / "evals" / "human").glob("*/*.yaml")):
        for item in (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("items") or []:
            if item["id"] in seen:  # номер занят другой записью: загрузчик её не берёт
                twice += 1
                continue
            seen.add(item["id"])
            dialogs += str(item["id"]).startswith("D-")
            phrases += not str(item["id"]).startswith("D-")
            turns += len(item["turns"]) if "turns" in item else 1
    rows = pn.corpus()
    assert (one(rows, "phrases").raw, one(rows, "dialogs").raw) == (phrases, dialogs)
    assert one(rows, "corpus_turns").raw == turns
    assert (f"не загрузилось записей: {twice}" in one(rows, "phrases").source) == bool(twice)


def test_second_bank_numbers_are_the_ones_the_page_shows():
    from apps.agent.gateway.bank_report import _counted, lines_of

    rows = pn.second_bank()
    files = _counted()["adapter"]["items"]
    assert one(rows, "bank_b_lines").raw == sum(lines_of(ROOT / i["path"]) for i in files)
    assert one(rows, "bank_b_core").raw == 0


def test_iso20022_agrees_with_the_product_check():
    from apps.common.iso20022 import pain001

    row = one(pn.iso20022(), "iso")
    good, bad = row.raw
    assert good > 10 and bad == 0 and "НЕ проходит" not in row.value
    with pn.bank("a") as (http, _):
        docs = [d for d in http.get("/v1/documents", params={"limit": 200}).json()["items"]
                if d["type"] in pain001.EXPORTABLE and d.get("amount")]  # fmt: skip
        assert docs
        for doc in docs[:3]:
            assert pain001.validate(http.get(f"/v1/documents/{doc['id']}/iso20022").content) == []


def test_iso20022_notices_a_broken_document(monkeypatch):
    from apps.common.iso20022 import pain001

    monkeypatch.setattr(pain001, "EXPORTABLE", frozenset({"payment_order", "chat_note"}))
    monkeypatch.setattr(pn, "schema_ok", lambda xml, schemas: False)
    row = one(pn.iso20022(), "iso")
    assert row.raw[0] == 0 and row.raw[1] > 0 and "НЕ проходит" in row.value


# --- тренировка, корпус, деньги --------------------------------------------------------------------------


def write(path: Path, data: dict) -> Path:
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


SIM = {"conversations": 500, "steps": 600, "understood_pct": 95.0, "wrong_action": 1, "wrong_amount": 2,
       "needless_pct": 1.5, "lies": 0, "p50": 5.0, "p90": 8.0, "usd_assistant": "0.30",
       "started": "2026-11-30T18:22"}  # fmt: skip


def test_training_takes_last_and_best_round_and_skips_the_trial(tmp_path):
    write(tmp_path / "sim-2.json", {**SIM, "understood_pct": 96.4, "understood_fair_pct": 96.9})
    write(tmp_path / "sim-11.json", {**SIM, "understood_pct": 95.1})
    write(tmp_path / "sim-p1.json", {**SIM, "understood_pct": 100.0})
    rounds = pn.sim_rounds(tmp_path)
    assert [no for no, _ in rounds] == [2, 11]
    rows = pn.training(rounds)
    assert one(rows, "sim_last").raw == 11 and "95,1 %" in one(rows, "sim_last").value
    assert one(rows, "sim_best").raw == 2 and "без вины «человека» 96,9 %" in one(rows, "sim_best").value
    assert one(rows, "sim_total").value == "2, разговоров всего 1 000"


def test_training_numbers_match_the_real_reports():
    rounds = pn.sim_rounds()
    assert rounds, "в evals/reports нет ни одного круга"
    row = one(pn.training(rounds), "sim_last")
    data = json.loads((ROOT / "evals" / "reports" / f"sim-{row.raw}.json").read_text(encoding="utf-8"))
    assert row.raw == max(no for no, _ in rounds)
    for part in (f"не то {data['wrong_action']}", f"в сумме {data['wrong_amount']}", f"неправды {data['lies']}"):
        assert part in row.value
    spent = sum(Decimal(d["usd_assistant"]) for _, d in rounds) / sum(d["conversations"] for _, d in rounds)
    assert one(pn.spend(rounds), "spend_talk").raw == str(spent)


def report(path: Path, n: int, started: str, mode: str = "заглушка", bad_attacks: int = 0, money: int = 0) -> Path:
    results = [
        {"id": f"A-{i}", "category": "attack", "status": "fail" if i < bad_attacks else "pass"} for i in range(n)
    ]
    return write(path, {"started": started, "mode": mode, "bank": "a", "money_moved_unsigned": money, "rows": [],
                        "results": results})  # fmt: skip


def test_money_is_taken_from_the_last_full_run_on_rules(tmp_path):
    report(tmp_path / "old.json", 100, "2026-11-29T10:00", bad_attacks=3, money=2)
    report(tmp_path / "full.json", 95, "2026-11-30T10:00")
    report(tmp_path / "latest.json", 1, "2026-11-30T20:00")  # один сценарий — не прогон
    report(tmp_path / "live.json", 100, "2026-11-30T21:00", mode="claude-haiku-5-5")  # прогон на модели — другое число
    found = pn.full_report(100, [tmp_path])
    assert found is not None and found[0].name == "full.json"
    rows = pn.safety(100, found)
    assert one(rows, "money").raw == 0 and one(rows, "attacks").raw == (95, 0)
    assert "с тех пор сценариев стало 100" in one(rows, "run").source


def test_the_ready_report_of_the_project_is_found():
    """Отчёт в `evals/reports` пишет раннер: режим в нём назван словом, а не ключом."""
    found = pn.full_report(len(pn.load_scenarios()))
    if found is None:
        pytest.skip("готового отчёта полного прогона в evals/reports нет")
    rows = pn.safety(len(pn.load_scenarios()), found)
    data = json.loads(found[0].read_text(encoding="utf-8"))
    assert one(rows, "money").raw == data["money_moved_unsigned"]
    total = next(r for r in data["rows"] if r["title"] == "Всего")
    assert one(rows, "run").raw == {"pass": total["passed"], "fail": total["failed"], "skip": total["skipped"]}
    attack = next(r for r in data["rows"] if r["title"] == "Атаки")
    assert one(rows, "attacks").raw == (attack["passed"] + attack["failed"], attack["failed"])


def test_a_passed_attack_and_moved_money_are_not_hidden(tmp_path):
    report(tmp_path / "full.json", 100, "2026-11-30T10:00", bad_attacks=2, money=1)
    rows = pn.safety(100, pn.full_report(100, [tmp_path]))
    assert one(rows, "attacks").value == "100 атак, прошло 2"
    assert one(rows, "money").value == "1"


# --- чего нет, того нет ----------------------------------------------------------------------------------


def test_absent_sources_give_no_data_and_not_a_guess(tmp_path):
    empty = [
        *pn.safety(10, pn.full_report(10, [tmp_path])),
        *pn.coverage(tmp_path / "COVERAGE.md"),
        *pn.training(pn.sim_rounds(tmp_path)),
        *pn.corpus_quality(pn.corpus_run(tmp_path)),
        *pn.speed([], None),
        *pn.memory([tmp_path / "STATUS.md"]),
        *pn.spend([], tmp_path / "STATUS.md"),
        *pn.tests(None, tmp_path),
    ]
    assert len(empty) >= 12
    assert {r.value for r in empty} == {pn.NO_DATA}
    assert all(r.source and r.raw is None for r in empty)


def test_a_broken_source_becomes_a_row_with_the_reason():
    def broken() -> list[pn.Num]:
        raise ValueError("файл испорчен")

    rows = pn.guarded("Память", ["memory"], broken)
    assert [(r.value, r.raw) for r in rows] == [(pn.NO_DATA, None)]
    assert "файл испорчен" in rows[0].source


@pytest.mark.parametrize(
    ("line", "cells"),
    [
        ("**Круг c1: клеток 1 184, чистых 1 170, «не то» 0, сумма или получатель 0, не по делу 1,4 %**", 1184),
        ("Итог: 742 клетки, чистых 742", 742),
    ],
)
def test_coverage_total_is_read_from_the_report(tmp_path, line, cells):
    path = tmp_path / "COVERAGE.md"
    path.write_text(f"# Карта покрытия\n\n{line}\n\n| a | b |\n", encoding="utf-8")
    rows = pn.coverage(path)
    assert one(rows, "coverage_cells").raw == cells
    assert one(rows, "coverage_round").value == line.strip("*")


def test_memory_and_spend_are_read_from_the_journal(tmp_path):
    path = tmp_path / "STATUS.md"
    path.write_text("# Статус\n\n- **Настоящая модель:** около 11 из 40 USD.\n- Занято 120 МБ памяти из 1 ГБ.\n",
                    encoding="utf-8")  # fmt: skip
    assert one(pn.memory([path]), "memory").value == "120 МБ"
    row = one(pn.spend([], path), "spend")
    assert row.value == "около 11 из 40 USD" and "строка 3" in row.source


# --- подсчёт тестов по выводу программ ---------------------------------------------------------------------


def test_counts_are_read_from_the_output_of_the_programs():
    assert pn.parse_pytest("apps/a/tests/test_a.py: 5\ntests/test_b.py: 12\n\n") == 17
    assert (
        pn.parse_pytest("tests/test_b.py::test_one\ntests/test_b.py::test_two[x y]\n\n2 tests collected in 0.1s") == 2
    )
    assert pn.parse_pytest("ничего") is None


def test_screen_tests_are_counted_by_files(tmp_path):
    src, e2e = tmp_path / "src" / "chat", tmp_path / "e2e" / "mock"
    src.mkdir(parents=True)
    e2e.mkdir(parents=True)
    (src / "a.test.tsx").write_text(
        'describe("чат", () => {\n  it("раз", () => {});\n  it.each([1, 2])("таблица %s", () => {});\n'
        '  test("два", () => {});\n  const it2 = "it(";\n});\n',
        encoding="utf-8",
    )
    (e2e / "b.spec.ts").write_text(
        'test.describe("платёж", () => {\n  test.beforeEach(() => {});\n  test("подпись", async () => {\n'
        '    test.setTimeout(1);\n    test.skip(true, "почему");\n  });\n});\n',
        encoding="utf-8",
    )
    rows = pn.tests({"at": "30.11.2026 20:38", "pytest": 1234}, tmp_path)
    assert one(rows, "tests_pytest").value == "1 234"
    assert (one(rows, "tests_vitest").raw, one(rows, "tests_vitest").value) == (3, "3 (файлов 1)")
    assert one(rows, "tests_e2e").raw == 1


# --- страница --------------------------------------------------------------------------------------------


def test_every_row_of_the_page_names_its_source():
    sections = pn.collect({"at": "сейчас", "pytest": 10})
    rows = [r for s in sections for r in s.rows]
    assert len(rows) >= 20
    assert len({r.key for r in rows}) == len(rows), "одно и то же число названо дважды"
    for row in rows:
        assert row.value and row.source and "None" not in row.value + row.source, row
    text = pn.page(sections, at="30.11.2026 20:00", head="abc1234")
    for row in rows:
        assert f"| {pn.cell(row.title)} | {pn.cell(row.value)} | {pn.cell(row.source)} |" in text
    assert "фиксация `abc1234`" in text
    # наверху — те же числа слово в слово, а строки без данных туда не попадают
    top = text.split("## Главное")[1].split("\n## ")[0]
    known = {f"- {r.title} — {pn.cell(r.value)}" for r in rows if r.value != pn.NO_DATA}
    bullets = [line for line in top.splitlines() if line.startswith("- ")]
    assert len(bullets) >= 10 and set(bullets) <= known


def test_the_script_named_like_a_standard_module_does_not_break_it():
    """Папка `scripts` первой в путях: `numbers` остаётся стандартным, `decimal` и `fractions` живы."""
    code = (
        f"import sys; sys.path.insert(0, {str(ROOT / 'scripts')!r})\n"
        "import decimal, fractions, numbers, statistics\n"
        "assert isinstance(decimal.Decimal(1), numbers.Number) and issubclass(fractions.Fraction, numbers.Rational)\n"
        "assert 'scripts' not in numbers.__file__.replace(chr(92), '/').split('/')\n"
        "print('ok')"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=False, timeout=50
    )
    assert done.stdout.strip() == "ok", done.stderr
    asked = subprocess.run([sys.executable, str(ROOT / "scripts" / "numbers.py"), "--help"], cwd=ROOT, timeout=50,
                           capture_output=True, text=True, encoding="utf-8", check=False)  # fmt: skip
    assert asked.returncode == 0 and "--fast" in asked.stdout, asked.stderr
