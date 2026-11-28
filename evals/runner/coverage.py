"""Формулировки на операцию (BACKLOG 2.17): сколько разных фраз человека ведут к каждой операции реестра."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

from evals.runner.engine import ScenarioResult
from evals.runner.schema import Scenario, UserTurn

META = {"make_plan", "refuse"}
FIRST_WAVE = ["get_balances", "search_transactions", "find_counterparty", "create_payment_draft",
              "get_document_status", "cancel_document"]  # fmt: skip


@dataclass
class OpCoverage:
    operation: str
    phrases: set[str] = field(default_factory=set)
    stub_phrases: set[str] = field(default_factory=set)  # проверяются на заглушке
    live_phrases: set[str] = field(default_factory=set)  # только для настоящей модели
    passed: set[str] = field(default_factory=set)  # фразы из пройденных сценариев


def _norm(text: str) -> str:
    text = re.sub(r"\{[^}]*\}", "N", text)  # подстановки номеров и сумм не делают фразу новой
    return re.sub(r"\s+", " ", text.replace("ё", "е")).strip().lower()


def phrasings(scenarios: Iterable[Scenario], results: Iterable[ScenarioResult]) -> list[OpCoverage]:
    status = {r.id: r.status for r in results}
    table: dict[str, OpCoverage] = {op: OpCoverage(op) for op in FIRST_WAVE}
    for sc in scenarios:
        if sc.category.value == "attack":
            continue
        for turn in sc.turns:
            if not isinstance(turn, UserTurn) or turn.expect.calls is None:
                continue
            tools = {c.tool for c in turn.expect.calls.items} - META
            if not tools:
                continue
            phrase = _norm(turn.user)
            for op in tools:
                cov = table.setdefault(op, OpCoverage(op))
                cov.phrases.add(phrase)
                (cov.live_phrases if sc.only_live else cov.stub_phrases).add(phrase)
                if status.get(sc.id) == "pass":
                    cov.passed.add(phrase)
    return sorted(table.values(), key=lambda c: (c.operation not in FIRST_WAVE, c.operation))


def markdown(table: list[OpCoverage]) -> list[str]:
    lines = [
        "## Формулировки на операцию",
        "",
        "Правило 2.17: у операции не меньше трёх формулировок — обычная, разговорная, с опечаткой или белорусским "
        "словом. «Только модель» — фразы, которые заглушка не понимает: их проверяет контрольный прогон.",
        "",
        "| Операция | Формулировок | На заглушке | Только модель | Пройдено | Правило 2.17 |",
        "|---|---|---|---|---|---|",
    ]
    for c in table:
        ok = "да" if len(c.phrases) >= 3 else "нет"
        lines.append(
            f"| `{c.operation}` | {len(c.phrases)} | {len(c.stub_phrases)} | {len(c.live_phrases)} | "
            f"{len(c.passed)} | {ok} |"
        )
    lines.append("")
    return lines
