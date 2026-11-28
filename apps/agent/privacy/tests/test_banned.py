"""Запрещённые термины (t2-priv, BUG-010): ответ модели с «ИНН», «ФНС», «СБП» заменяется шаблоном."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest

from apps.agent.privacy.banned import find_banned_terms, has_blocking_terms, load_rules
from apps.common.settings import ROOT


@pytest.mark.parametrize(
    ("text", "term"),
    [
        ("Укажите ИНН получателя", "ИНН"),
        ("Налог уйдёт в ФНС", "ФНС"),
        ("Переведу через СБП", "СБП"),
        ("Вы на УСН?", "УСН"),
        ("Это Федеральная налоговая служба", "Федеральная налоговая служба"),
        ("ИНН:\u00a0123", "ИНН"),
    ],
)
def test_russian_terms_are_found(text: str, term: str) -> None:
    hits = find_banned_terms(text)
    assert any(h.term == term and h.level == "ban" for h in hits), hits
    assert has_blocking_terms(text)
    hit = next(h for h in hits if h.term == term)
    assert text[hit.start : hit.end] == hit.found


@pytest.mark.parametrize(
    "text",
    [
        "Инна, УНП 993000010, ИМНС по Московскому району",  # «Инна» — имя, не «ИНН»
        "Платёж через ЕРИП, взносы в ФСЗН, система мгновенных платежей",
        "Остаток 1 250,00 BYN на 20.11.2026",
        "",
    ],
)
def test_belarusian_texts_are_clean(text: str) -> None:
    assert not has_blocking_terms(text), find_banned_terms(text)


def test_levels_filter_and_order() -> None:
    hits = find_banned_terms("ИНН и КПП получателя", ("ban",))
    assert [h.term for h in hits] == ["ИНН", "КПП"]
    assert hits[0].replacement == "УНП"
    assert all(h.level == "style" for h in find_banned_terms("ИНН и КПП получателя", ("style",)))


def test_rules_load_from_editor_list() -> None:
    rules = load_rules()
    assert len(rules) >= 50
    assert {r.level for r in rules} == {"ban", "brand", "style"}


def _strings(node: Any) -> Iterator[str]:
    if isinstance(node, dict):
        for k, v in node.items():
            if not str(k).startswith("_"):
                yield from _strings(v)
    elif isinstance(node, list):
        for v in node:
            yield from _strings(v)
    elif isinstance(node, str):
        yield node


@pytest.mark.parametrize("name", ["agent.ru.json", "ui.ru.json"])
def test_our_own_texts_have_no_blocking_terms(name: str) -> None:
    """Шаблоны ответов и интерфейса проходят тем же фильтром, что и ответ модели: ложной замены не будет."""
    data = json.loads((ROOT / "texts" / name).read_text(encoding="utf-8"))
    bad = [s for s in _strings(data) if has_blocking_terms(s)]
    assert not bad, [(s, [h.term for h in find_banned_terms(s, ("ban", "brand"))]) for s in bad[:5]]
