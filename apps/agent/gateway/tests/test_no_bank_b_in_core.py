"""Ядро помощника о втором банке не знает ничего: ни слова о нём в разборе, операциях, политиках и подтверждении.

Тест читает файлы. Это же число показывает экран «Два банка — один помощник» (`/v1/banks/report`): появится упоминание —
число перестанет быть нулём, и этот тест упадёт (docs/21, часть 2, пункт 4).
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from apps.agent.gateway import bank_report
from apps.common.settings import ROOT, get_settings

pytestmark = pytest.mark.contract


def test_core_does_not_mention_the_second_bank() -> None:
    found = bank_report.mentions()
    assert found == [], "в ядре помощника упомянут второй банк:\n" + "\n".join(found)
    files = bank_report.core_files()
    assert len(files) > 90, "проверяется всё ядро, а не пустой список"
    for part in ("core", "tools", "policy", "confirm"):
        assert any(f"apps/agent/{part}/" in p.as_posix() for p in files), part
    # название второго банка — данные: в ядре его нет ни целиком, ни в кавычках
    name = get_settings().bank_b_name
    assert not [p for p in files if name in p.read_text(encoding="utf-8")]


@pytest.mark.parametrize(
    "line",
    [
        "# условие для банка Б",
        "if bank == 'bank_b':",
        "from apps.agent.gateway.bank_b import X",
        "путь /open-api/v2/x",
        "«Банк Брама»",
        "apps/mockbank_b/app.py",
    ],
)
def test_mention_would_be_noticed(line: str, tmp_path: Path) -> None:
    """Проверка сама умеет падать: строка об этом банке в ядре находится."""
    place = tmp_path / "apps" / "agent" / "core"
    place.mkdir(parents=True)
    (place / "x.py").write_text(f"a = 1\n{line}\n", encoding="utf-8")
    assert bank_report.mentions(tmp_path) == [f"apps/agent/core/x.py:2: {line}"]
    (place / "x.py").write_text("# банк берёт комиссию; программа\nbank_brief = 1\n", encoding="utf-8")
    assert bank_report.mentions(tmp_path) == []


def test_core_has_no_choice_by_bank_id() -> None:
    """Ни одного сравнения `bank == "b"` и подобного: банк выбирает только подключение (gateway/factory.py)."""
    bad: list[str] = []
    for path in bank_report.core_files():
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Compare):
                continue
            sides = [node.left, *node.comparators]
            names = {n.id for s in sides for n in ast.walk(s) if isinstance(n, ast.Name)}
            names |= {n.attr for s in sides for n in ast.walk(s) if isinstance(n, ast.Attribute)}
            consts = {n.value for s in sides for n in ast.walk(s) if isinstance(n, ast.Constant)}
            if consts & {"a", "b"} and any("bank" in n.lower() for n in names):
                bad.append(f"{path.relative_to(ROOT).as_posix()}:{node.lineno}")
    assert bad == []


def test_numbers_are_counted_from_files() -> None:
    bank_report._counted.cache_clear()
    r = bank_report.report([{"id": "a", "name": "А"}, {"id": "b", "name": "Б"}])
    items = r["adapter"]["items"]
    assert {i["path"] for i in items} == set(bank_report.ADAPTER_FILES)
    for i in items:
        text = (ROOT / i["path"]).read_text(encoding="utf-8")
        assert i["lines"] == len([x for x in text.splitlines() if x.strip()]) > 0
    assert r["adapter"]["lines"] == sum(i["lines"] for i in items) and r["adapter"]["files"] == len(items)
    assert r["core"]["changed_lines"] == r["core"]["mentions"] == 0
    assert [b["api"] for b in r["banks"]] == ["/v1", "/open-api/v2"]
    assert all(row["a"] != row["b"] for row in r["format"]) and len(r["format"]) >= 6
