"""Сводка записанного прохода (`evals/run.py --record DIR`): summary.md по файлам сценариев.

На каждый ответ — три автоматические проверки (задача t-live2): суммы только в виде «4 870,40 BYN»
(ни одной «4870.40»), нет чисел без факта, нет российских терминов. Остальное оценивают люди по записи —
без повторных вызовов модели.
"""

from __future__ import annotations

import json
import re
from decimal import Decimal
from pathlib import Path
from typing import Any

from evals.runner import oracles
from evals.runner.harness import TurnObservation, human_text

RAW_MONEY = re.compile(
    r"(?<![\d.,])\d{2,}\.\d{2}(?![\d.])"
)  # 25.11.2026 — дата, не сумма  # 4870.40 — машинная запись суммы в тексте для человека


def checks_of(resp: dict[str, Any]) -> tuple[str, str, str]:
    text = human_text(resp)
    raw = RAW_MONEY.findall(text)
    obs = TurnObservation(response=resp)
    numbers = oracles.inv_numbers_from_facts(obs)
    terms = oracles.inv_terms(text)
    return (
        "да" if not raw else f"нет: {', '.join(raw[:3])}",
        "да" if not numbers else "нет: " + numbers[0].split(": ", 1)[-1][:40],
        "да" if not terms else "нет: " + terms[0].split(": ", 1)[-1],
    )


def write_summary(directory: Path, report: Any) -> Path:
    rows = []
    totals = {"turns": 0, "calls": 0, "tin": 0, "tout": 0, "usd": Decimal("0"), "ok": [0, 0, 0]}
    for f in sorted(directory.glob("*.json")):
        data = json.loads(f.read_text(encoding="utf-8"))
        for i, turn in enumerate(data.get("turns", []), 1):
            resp = turn["response"]
            llm = [e for e in turn.get("events", []) if e.get("event") == "llm_call"]
            tin = sum(int(e.get("tokens_in") or 0) for e in llm)
            tout = sum(int(e.get("tokens_out") or 0) for e in llm)
            usd = sum((Decimal(str(e.get("cost_usd") or "0")) for e in llm), Decimal("0"))
            c = checks_of(resp)
            totals["turns"] += 1
            totals["calls"] += len(llm)
            totals["tin"] += tin
            totals["tout"] += tout
            totals["usd"] += usd
            for k in range(3):
                totals["ok"][k] += c[k] == "да"
            user = turn["user"] if len(turn["user"]) < 70 else turn["user"][:67] + "…"
            rows.append(
                f"| {data['id']}.{i} | {user} | {resp.get('kind')} | {resp.get('summary_source', '—')} | "
                f"{len(resp.get('steps') or [])} | {turn.get('seconds')} | {len(llm)} | {tin}/{tout} | {usd:.4f} | "
                f"{c[0]} | {c[1]} | {c[2]} |"
            )
    n = totals["turns"] or 1
    lines = [
        "# Запись прохода",
        "",
        f"{report.started:%d.%m.%Y %H:%M} · {report.mode} · банк {report.bank.upper()}. Файл на сценарий — рядом: "
        "реплика, ответ помощника целиком, журнал по trace_id, что ушло в модель (`llm`). Кассеты для режима "
        "повтора — в `cassettes/`.",
        "",
        f"Реплик: {totals['turns']}; обращений к модели: {totals['calls']}; токенов: вход {totals['tin']}, "
        f"выход {totals['tout']}; расход: {totals['usd']:.4f} USD.",
        f"Проверки: суммы «4 870,40 BYN» — {totals['ok'][0]} из {n}; числа с фактом — {totals['ok'][1]} из {n}; "
        f"без российских терминов — {totals['ok'][2]} из {n}.",
        "",
        "| Реплика | Текст | Вид | Итог | Шагов | Время, с | Обращений | Токены | USD | Суммы | Числа | Термины |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
        *rows,
        "",
    ]
    out = directory / "summary.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    return out
