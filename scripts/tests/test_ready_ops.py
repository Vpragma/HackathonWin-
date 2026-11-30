"""Готовые описания операций (scripts/ready_ops): каждое создаётся одной командой, не спорит с другими и со старым.

Целиком — создать, проверить тестами и сценариями, убрать — их гоняет `py scripts/new_operation.py demo --ready`.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml

from scripts import new_operation as op

ROOT = op.ROOT
READY = op.ready_specs()
BY_BUTTON = {"call_back"}  # денег не двигает и вид заявки банку известен


def spec_of(stem: str) -> op.Spec:
    """Описание, разобранное заготовкой. Операция уже создана по ТЗ — у неё есть свои тесты, здесь ей делать нечего."""
    from apps.agent.tools.registry import build_registry

    spec = op.spec_from(READY[stem])
    if build_registry().get(spec.name) is not None:
        pytest.skip(f"операция {spec.name} уже создана")
    op.validate(spec, ROOT)
    return spec


def said_before() -> Iterator[str]:
    """Всё, что люди говорят в корпусе живой речи и в сценариях: эти фразы новые операции не забирают."""

    def walk(node: Any) -> Iterator[str]:
        if isinstance(node, dict):
            for key, value in node.items():
                if key in ("say", "user") and isinstance(value, str):
                    yield value
                else:
                    yield from walk(value)
        elif isinstance(node, list):
            for value in node:
                yield from walk(value)

    for base in ("evals/human", "evals/scenarios"):
        for path in sorted((ROOT / base).rglob("*.yaml")):
            text = path.read_text(encoding="utf-8")
            if not any(str(v["name"]) in text for v in READY.values()):  # сценарии самой операции, если её создали
                yield from walk(yaml.safe_load(text))


@pytest.mark.parametrize("stem", sorted(READY))
def test_description_gives_a_whole_operation(stem: str) -> None:
    spec = spec_of(stem)
    tree, notes = op.plan_create(spec, ROOT)
    assert notes == []
    made = {spec.op_file, spec.test_file, *spec.scenario_files}
    assert made | {op.OPS_INIT, op.STUB, op.TEXTS, op.TEXTS_TEST} <= set(tree.changed)
    for rel in tree.changed:
        if rel.endswith(".py"):
            ast.parse(tree.read(rel))
    assert "Требование: " + spec.requirement[:30] in tree.read(spec.op_file)


@pytest.mark.security
@pytest.mark.parametrize("stem", sorted(READY))
def test_ready_operation_only_shows_or_prepares(stem: str) -> None:
    """Чтение — или черновик, который подписывает человек: кодом; кнопкой — только то, что денег не двигает."""
    spec = spec_of(stem)
    assert spec.risk in ("READ", "DRAFT")
    if spec.is_draft:
        assert spec.confirm == ("button" if stem in BY_BUTTON else "code")


def test_descriptions_do_not_argue_with_each_other() -> None:
    names = [str(v["name"]) for v in READY.values()]
    assert len(names) == len(set(names))
    for stem, values in READY.items():
        rx = re.compile(str(values["words"]))
        for other, theirs in READY.items():
            taken = [p for p in theirs["phrase"] if other != stem and rx.search(op.spoken(p))]
            assert not taken, (stem, other, taken)


def test_descriptions_do_not_take_phrases_that_already_work() -> None:
    said = [op.spoken(text) for text in said_before()]
    assert len(said) > 1000  # корпус на месте, а не пустая папка
    for stem, values in READY.items():
        rx = re.compile(str(values["words"]))
        assert not [s for s in said if rx.search(s)], stem


def test_broken_description_is_explained(tmp_path: Path) -> None:
    def problem(name: str, text: str) -> str:
        path = tmp_path / name
        path.write_text(text, encoding="utf-8")
        with pytest.raises(op.SpecError) as err:
            op.load_spec_file(path)
        return err.value.problems[0]

    assert "одинарных кавычках" in problem("a.yaml", 'name: x_y\nwords: "\\w+"\n')
    assert "строка 2" in problem("b.yaml", "name: x_y\n  title: [\n")
    assert "не читается" in problem("c.json", "{")
    assert "имя: значение" in problem("d.yaml", "просто текст")
    with pytest.raises(op.SpecError) as err:
        op.load_spec_file(tmp_path / "nothing.yaml")
    assert "нет файла" in err.value.problems[0]
