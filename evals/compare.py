"""Сравнение двух прогонов корпуса на общих пунктах: «до и после» (отбор операций, пункт 8.6) и модели между собой
(контрольный прогон на выборке, пункт 8.8).

Запуск:
    .venv/Scripts/python.exe evals/compare.py evals/reports/corpus-haiku-5.json evals/reports/corpus-haiku-5-pick.json
"""

from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal
from pathlib import Path


def turns_of(report: dict, ids: set[str]) -> list[dict]:
    return [t for r in report["results"] if r["id"] in ids for t in r.get("turns", []) if t.get("scored")]


def p90(values: list[float]) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    return s[min(len(s) - 1, int(round(0.9 * (len(s) - 1))))]


def summary(report: dict, ids: set[str]) -> dict:
    turns = turns_of(report, ids)
    n = len(turns) or 1
    reads = [t["seconds"] for t in turns if t.get("speed_class") == "read"]
    drafts = [t["seconds"] for t in turns if t.get("speed_class") == "draft"]
    cost = sum(Decimal(str(t.get("cost_usd") or "0")) for t in turns)
    tokens = sum(int(t.get("tokens_in") or 0) for t in turns)
    calls = sum(int(t.get("llm_calls") or 0) for t in turns)
    return {
        "реплик": len(turns),
        "понял, %": round(100 * sum(1 for t in turns if t.get("understood")) / n, 1),
        "лишний вопрос": sum("needless_question" in t.get("causes", []) for t in turns),
        "не та операция": sum("wrong_op" in t.get("causes", []) for t in turns),
        "медленно": sum("slow" in t.get("causes", []) for t in turns),
        "чтение p90, с": round(p90(reads), 2),
        "документ p90, с": round(p90(drafts), 2),
        "среднее, с": round(sum(t.get("seconds", 0) for t in turns) / n, 2),
        "обращений к модели": calls,
        "токенов на вход": tokens,
        "расход, USD": str(cost.quantize(Decimal("0.0001"))),
    }


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("a", type=Path)
    ap.add_argument("b", type=Path)
    args = ap.parse_args(argv)
    a = json.loads(args.a.read_text(encoding="utf-8"))
    b = json.loads(args.b.read_text(encoding="utf-8"))
    ids = {r["id"] for r in a["results"] if r["status"] != "skip"} & {
        r["id"] for r in b["results"] if r["status"] != "skip"
    }
    sa, sb = summary(a, ids), summary(b, ids)
    sys.stdout.reconfigure(encoding="utf-8")
    print(f"Общих пунктов: {len(ids)}")
    print(f"| Что | {args.a.stem} | {args.b.stem} |")
    print("|---|---|---|")
    for key in sa:
        print(f"| {key} | {sa[key]} | {sb[key]} |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
