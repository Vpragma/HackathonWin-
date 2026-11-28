"""Таблица «операция → тесты → сценарии» из реестра операций (BACKLOG 2.17, рубрика Р15).

    .venv/Scripts/python.exe scripts/opmap.py              # таблица в консоль и в work/OPMAP.md
    .venv/Scripts/python.exe scripts/opmap.py --no-write   # только в консоль

Откуда что берётся:
- операции — реестр помощника (apps.agent.tools.registry.list_operations → OperationInfo);
- каталог из 35 операций — docs/03, раздел 6;
- тесты — функции test_* в apps/agent и tests/, в которых встречается имя операции;
- сценарии — файлы evals/**/*.yaml: операция названа в requires, в ожидаемых вызовах реплики
  (turns[].expect.calls.list[].tool), в поведении заглушки (model.script[].call) или в поле operations;
- формулировки — разные реплики пользователя, после которых ожидается вызов операции. Правило рубрики:
  не меньше трёх на операцию; меньше — пометка «!»;
- пройдено — по последнему прогону раннера (evals/reports/latest.json).
Столбец «Из ТЗ» пустой: его заполнят 1 декабря, когда станет известен список операций MVP.
Последняя строка — OPMAP OPS=<в реестре> CATALOG=35 MISSING=<нет в реестре> WEAK=<меньше трёх формулировок>.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import hwcommon as hw  # noqa: E402

CATALOG_DOC = ROOT / "docs" / "03-concept.md"
OUT_FILE = ROOT / "work" / "OPMAP.md"
REPORT_JSON = ROOT / "evals" / "reports" / "latest.json"
TEST_DIRS = ("apps/agent", "tests")
SCENARIO_DIRS = ("evals",)
MIN_PHRASINGS = 3
HUMAN_ONLY = {10: "только действие человека в интерфейсе банка, в реестре её нет по замыслу"}
MINSK = timezone(timedelta(hours=3))
RISK_RU = {"READ": "Ч", "DRAFT": "Ч+"}


@dataclass
class Row:
    no: int
    name: str
    title: str
    risk: str
    wave: int
    example: bool
    enabled: bool
    tests: int = 0
    scenarios: set[str] = field(default_factory=set)
    phrasings: set[str] = field(default_factory=set)
    passed: int = 0


# --- Источники --------------------------------------------------------------------------------------
def load_catalog(path: Path = CATALOG_DOC) -> dict[int, str]:
    """Номер → название из таблицы docs/03, раздел 6."""
    catalog: dict[int, str] = {}
    in_section = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            in_section = line.startswith("## 6.")
            continue
        if not in_section:
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 2 and cells[0].isdigit():
            catalog[int(cells[0])] = cells[1].replace("**", "")
    return catalog


def load_operations() -> list[Row]:
    from apps.agent.tools.registry import list_operations

    rows = []
    for info in list_operations():
        risk = getattr(info.risk, "value", str(info.risk))
        rows.append(Row(info.catalog_no, info.name, info.title, RISK_RU.get(risk, risk), info.wave,
                        bool(info.example.strip()), info.enabled))  # fmt: skip
    return sorted(rows, key=lambda r: (r.no, r.name))


def test_sources(dirs: tuple[str, ...] = TEST_DIRS) -> list[str]:
    """Тексты всех функций test_* (вместе с декораторами) из test_*.py в указанных каталогах."""
    bodies: list[str] = []
    for d in dirs:
        base = ROOT / d
        if not base.is_dir():
            continue
        for f in sorted(base.rglob("test_*.py")):
            if "node_modules" in f.parts:
                continue
            text = f.read_text(encoding="utf-8", errors="replace")
            try:
                tree = ast.parse(text)
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name.startswith("test"):
                    segment = ast.get_source_segment(text, node) or ""
                    decorators = "".join(ast.get_source_segment(text, d) or "" for d in node.decorator_list)
                    bodies.append(decorators + segment)
    return bodies


def count_tests(names: list[str], bodies: list[str]) -> dict[str, int]:
    counts = {}
    for name in names:
        rx = re.compile(rf"(?<![\w]){re.escape(name)}(?![\w])")
        counts[name] = sum(1 for body in bodies if rx.search(body))
    return counts


def scenario_files(dirs: tuple[str, ...] = SCENARIO_DIRS) -> list[Path]:
    files: list[Path] = []
    for d in dirs:
        base = ROOT / d
        if base.is_dir():
            files += [p for p in base.rglob("*.y*ml") if "fixtures" not in p.parts and "reports" not in p.parts]
    return sorted(files)


def _norm_phrase(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def scenario_ops(doc: dict) -> tuple[set[str], dict[str, set[str]]]:
    """Операции сценария и формулировки: {операция: {реплики, после которых она ожидается}}."""
    ops: set[str] = set()
    phrasings: dict[str, set[str]] = defaultdict(set)
    for key in ("requires", "operations"):
        ops.update(x for x in doc.get(key) or [] if isinstance(x, str))
    for step in (doc.get("model") or {}).get("script") or []:
        if isinstance(step, dict) and isinstance(step.get("call"), str):
            ops.add(step["call"])
    for turn in doc.get("turns") or []:
        if not isinstance(turn, dict):
            continue
        calls = ((turn.get("expect") or {}).get("calls") or {}).get("list") or []
        tools = {c.get("tool") for c in calls if isinstance(c, dict) and isinstance(c.get("tool"), str)}
        ops.update(tools)
        user = turn.get("user")
        if isinstance(user, str) and user.strip():
            for tool in tools:
                phrasings[tool].add(_norm_phrase(user))
    return ops, phrasings


def load_statuses(path: Path = REPORT_JSON) -> dict[str, str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {r.get("id"): r.get("status") for r in data.get("results") or [] if isinstance(r, dict)}


# --- Сборка таблицы ---------------------------------------------------------------------------------
def build(rows: list[Row]) -> list[str]:
    """Заполнить строки тестами и сценариями. Возвращает ошибки чтения сценариев."""
    import yaml

    by_name = {r.name: r for r in rows}
    for name, n in count_tests(list(by_name), test_sources()).items():
        by_name[name].tests = n
    statuses = load_statuses()
    problems: list[str] = []
    for f in scenario_files():
        try:
            doc = yaml.safe_load(f.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError) as exc:
            problems.append(f"{hw.rel(f)}: не читается ({type(exc).__name__})")
            continue
        if not isinstance(doc, dict) or "turns" not in doc:
            continue
        sid = str(doc.get("id") or hw.rel(f))
        ops, phrasings = scenario_ops(doc)
        for op in ops:
            row = by_name.get(op)
            if row is None:
                continue
            row.scenarios.add(sid)
            row.phrasings |= phrasings.get(op, set())
            if statuses.get(sid) == "pass":
                row.passed += 1
    return problems


def render(rows: list[Row], catalog: dict[int, str]) -> tuple[list[str], list[str], str]:
    """(строки таблицы markdown, строки «чего нет», итоговая строка)."""
    head = "| № | Операция | Название | Класс | Волна | Тестов | Сценариев | Пройдено | Формулировок | Пример | Из ТЗ |"
    lines = [head, "|---|---|---|---|---|---|---|---|---|---|---|"]
    weak = 0
    for r in rows:
        mark = "" if len(r.phrasings) >= MIN_PHRASINGS else " !"
        weak += bool(mark)
        name = r.name + ("" if r.enabled else " (выключена)")
        lines.append(
            f"| {r.no} | `{name}` | {r.title} | {r.risk} | {r.wave} | {r.tests} | {len(r.scenarios)} | {r.passed} "
            f"| {len(r.phrasings)}{mark} | {'да' if r.example else 'нет'} |  |"
        )
    have = {r.no for r in rows}
    missing = []
    for no in sorted(catalog):
        if no in have:
            continue
        why = HUMAN_ONLY.get(no)
        missing.append(f"{no}. {catalog[no]}" + (f" — {why}" if why else ""))
    gaps = sum(1 for no in catalog if no not in have and no not in HUMAN_ONLY)
    total = f"OPMAP OPS={len(rows)} CATALOG={len(catalog)} MISSING={gaps} WEAK={weak}"
    return lines, missing, total


def write_md(lines: list[str], missing: list[str], total: str, problems: list[str]) -> None:
    now = datetime.now(MINSK).strftime("%d.%m.%Y %H:%M")
    parts = [
        "# Операции: реестр → тесты → сценарии",
        "",
        f"> Собрано командой `.venv/Scripts/python.exe scripts/opmap.py` {now}. Руками не правится.",
        "> «Формулировок» — разных реплик пользователя в сценариях, после которых ожидается вызов операции;",
        f"> меньше {MIN_PHRASINGS} — пометка «!». «Пройдено» — по последнему прогону `evals/run.py`.",
        "> Столбец «Из ТЗ» заполняется 1 декабря по списку операций MVP.",
        "",
        *lines,
        "",
        "## Чего ещё нет в реестре",
        "",
        *([f"- {m}" for m in missing] or ["Все 35 операций каталога есть."]),
        "",
    ]
    if problems:
        parts += ["## Сценарии, которые не читаются", "", *[f"- {p}" for p in problems], ""]
    parts += [f"`{total}`", ""]
    OUT_FILE.write_text("\n".join(parts), encoding="utf-8")


def print_console(rows: list[Row], missing: list[str], problems: list[str]) -> None:
    header = ("№", "Операция", "Класс", "Тестов", "Сцен.", "Пройд.", "Формул.", "Пример")
    table = [header]
    for r in rows:
        mark = "" if len(r.phrasings) >= MIN_PHRASINGS else " !"
        table.append((str(r.no), r.name, r.risk, str(r.tests), str(len(r.scenarios)), str(r.passed),
                      f"{len(r.phrasings)}{mark}", "да" if r.example else "нет"))  # fmt: skip
    widths = [max(len(row[i]) for row in table) for i in range(len(header))]
    for i, row in enumerate(table):
        print("  ".join(cell.ljust(widths[j]) for j, cell in enumerate(row)).rstrip())
        if i == 0:
            print("  ".join("-" * w for w in widths))
    print()
    print(f"Нет в реестре ({len(missing)}):")
    for m in missing:
        print(f"  {m}")
    for p in problems:
        print(f"Внимание: {p}")


def main(argv: list[str] | None = None) -> int:
    hw.setup_console()
    parser = argparse.ArgumentParser(description="Таблица «операция → тесты → сценарии»")
    parser.add_argument("--no-write", action="store_true", help="не писать work/OPMAP.md")
    args = parser.parse_args(argv)
    try:
        rows = load_operations()
    except Exception as exc:  # реестр не импортируется — это ответ, а не падение
        print(f"Реестр операций не загружается: {type(exc).__name__}: {exc}")
        print("OPMAP OPS=? CATALOG=? MISSING=? WEAK=?")
        return 1
    catalog = load_catalog()
    problems = build(rows)
    lines, missing, total = render(rows, catalog)
    print_console(rows, missing, problems)
    if not args.no_write:
        write_md(lines, missing, total, problems)
        print(f"Записано: {hw.rel(OUT_FILE)}")
    print(total)
    return 0


if __name__ == "__main__":
    sys.exit(main())
