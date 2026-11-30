"""work/TZ-MAP.md сверен с реестром операций, а не с памятью: имена, классы, подтверждение и готовые описания."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

import pytest

from apps.agent.tools.registry import build_registry
from scripts import new_operation

ROOT = new_operation.ROOT
TEXT = (ROOT / "work" / "TZ-MAP.md").read_text(encoding="utf-8")
REGISTRY = {op.catalog_no: op for op in build_registry().operations.values()}
CATALOG = json.loads((ROOT / "texts" / "agent.ru.json").read_text(encoding="utf-8"))["catalog"]["operations"]
CONFIRM = {"code": "кодом", "button": "кнопкой", "none": "не нужно", None: "—"}
SOON = "появится после слияния"  # операция соседней ветки: до слияния её в реестре может не быть


@dataclass
class Row:
    no: int
    title: str
    names: str
    tool: str
    risk: str
    confirm: str
    note: str


def section(title: str) -> str:
    found = re.search(rf"^## {re.escape(title)}.*?(?=^## |\Z)", TEXT, re.MULTILINE | re.DOTALL)
    assert found, title
    return found.group(0)


def rows() -> list[Row]:
    out = []
    for line in section("Таблица").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 8 and cells[0].isdigit():
            out.append(Row(int(cells[0]), *cells[1:7]))
    return out


ROWS = {r.no: r for r in rows()}


def test_the_map_is_read() -> None:
    assert len(ROWS) >= 48 and len(ROWS) == len(rows())  # номера не повторяются


@pytest.mark.parametrize("no", sorted(ROWS))
def test_row_matches_the_registry(no: int) -> None:
    row, op = ROWS[no], REGISTRY.get(no)
    if no == 10:
        assert op is None and row.risk == "П" and row.confirm == "кодом"  # подпись — не операция помощника
        return
    if op is None:
        assert SOON in row.note, f"операции № {no} в реестре нет"
        return
    entry = CATALOG[str(no)]
    assert row.tool == f"`{op.name}`" and row.title == entry["title"]
    assert row.risk == {"READ": "Ч", "DRAFT": "Ч+"}[op.risk.value]
    assert row.confirm == CONFIRM[entry.get("confirm")]
    assert len(row.names.split(",")) >= 2, "мало названий: заказчик назовёт иначе"


def test_every_operation_has_a_row() -> None:
    """Новую операцию по ТЗ, сделанную заготовкой, вписывают в столбец «Из ТЗ» в день ТЗ — тест её не ждёт."""
    made = {m.no for m in new_operation.made_operations(ROOT)}
    assert sorted(no for no in REGISTRY if no <= 48 and no not in made and no not in ROWS) == []


def test_ready_descriptions_are_all_in_the_map() -> None:
    body = section("Чего в каталоге нет")
    table = dict(re.findall(r"\| `(\w+)\.yaml` \| (\S+) \|", body))
    ready = new_operation.ready_specs()
    assert set(table) == set(ready)
    for stem, confirm in table.items():
        spec = new_operation.spec_from(ready[stem])
        expected = "—" if spec.risk == "READ" else "кнопкой" if spec.document == "request" else "кодом"
        assert confirm == expected, stem
    mentioned = set(re.findall(r"`(\w+)\.yaml`", TEXT))
    assert mentioned == set(ready)  # и в примечаниях таблицы — только существующие


def test_paths_and_fields_named_in_the_map_exist() -> None:
    for path in re.findall(r"`((?:apps|docs|scripts|evals|work|texts)/[\w./-]+)`", TEXT):
        assert (ROOT / path).exists(), path
    from apps.common.bank_wave2 import BankGatewayWave2, RequestDetails

    assert "kind" in RequestDetails.model_fields and hasattr(BankGatewayWave2, "list_schedules")
    ui = json.loads((ROOT / "texts" / "ui.ru.json").read_text(encoding="utf-8"))
    assert "request_kind" in ui["dictionaries"]


@pytest.mark.security
def test_the_map_promises_no_execution() -> None:
    assert "Подписать или отправить платёж из чата" in section("Чего не делаем никогда")
    moves_money = r"^\| [^|]+ \| `(?:erip|letter_of_credit|employee_card|cash_\w+|new_account|close_account)\.yaml` \|"
    table = [s for s in section("Чего в каталоге нет").splitlines() if re.search(moves_money, s)]
    assert len(table) == 7 and all("| кодом |" in s for s in table)
