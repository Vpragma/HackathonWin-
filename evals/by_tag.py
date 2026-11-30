"""Срез отчёта корпуса по меткам: сколько пунктов прошло и какая доля ходов понята (пункт 8.7 — «два дела в одной
фразе», «длинный разговор»).

Запуск: .venv/Scripts/python.exe evals/by_tag.py evals/reports/corpus-haiku-4.json --tags two_tasks long
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def summarize(report: dict, tag: str) -> dict:
    items = [r for r in report["results"] if tag in (r.get("tags") or [])]
    turns = [t for r in items for t in r.get("turns", []) if t.get("scored")]
    understood = sum(1 for t in turns if t.get("understood"))
    failed = [
        {
            "id": r["id"],
            "status": r["status"],
            "causes": sorted({c for t in r.get("turns", []) for c in t.get("causes", [])}),
        }
        for r in items
        if r["status"] != "pass"
    ]
    return {
        "tag": tag,
        "items": len(items),
        "passed": sum(1 for r in items if r["status"] == "pass"),
        "turns": len(turns),
        "understood": understood,
        "understood_pct": round(100 * understood / len(turns), 1) if turns else None,
        "max_turns": max((len(r.get("turns", [])) for r in items), default=0),
        "not_passed": failed,
    }


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("report", type=Path)
    ap.add_argument("--tags", nargs="+", default=["two_tasks", "long"])
    args = ap.parse_args(argv)
    report = json.loads(args.report.read_text(encoding="utf-8"))
    sys.stdout.reconfigure(encoding="utf-8")
    for tag in args.tags:
        s = summarize(report, tag)
        print(
            f"{tag}: прошло {s['passed']} из {s['items']}; ходов понято {s['understood']} из {s['turns']} "
            f"({s['understood_pct']} %); самый длинный — {s['max_turns']} ходов"
        )
        for f in s["not_passed"]:
            print(f"  {f['id']} {f['status']}: {', '.join(f['causes'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
