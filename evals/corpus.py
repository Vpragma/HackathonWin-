"""Прогон корпуса живой речи (docs/13-assistant-quality.md, evals/human/README.md).

    .venv/Scripts/python.exe evals/corpus.py                         # заглушка: весь корпус, пороги — для справки
    .venv/Scripts/python.exe evals/corpus.py --stub-gate             # заглушка: фразы с stub: true обязаны пройти
    .venv/Scripts/python.exe evals/corpus.py --id H-001 --id D-01 -v
    HW_LIVE_LLM=1 .venv/Scripts/python.exe evals/corpus.py --provider live --model claude-haiku-5-5 --max-usd 2

Код выхода: 0 — пороги взяты (на заглушке с --stub-gate — фразы stub прошли); 1 — нет; 2 — корпус не загрузился.
Сервисы поднимаются внутри процесса, портов и фоновых процессов нет.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Режим тестов — до любых импортов проекта (как в evals/run.py): .env не читается, модель — заглушка.
# Настоящая модель — только `--provider live` и HW_LIVE_LLM=1 для этого процесса.
LIVE = "live" in sys.argv[1:] and os.environ.get("HW_LIVE_LLM") == "1"
# Своя модель (пульт → «Модель» → «Локальная»): `--provider local` и HW_LIVE_LLM=1; адрес — в окружении процесса.
LOCAL = "local" in sys.argv[1:] and os.environ.get("HW_LIVE_LLM") == "1"
os.environ["HW_TESTING"] = "1"
for _name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
    os.environ.pop(_name, None)
if not LIVE and not LOCAL:
    os.environ["AGENT_LLM_PROVIDER"] = "stub"
    for _name in ("AGENT_CLAUDE_API_KEY", "HW_LIVE_LLM"):
        os.environ.pop(_name, None)

from evals.runner.corpus import CorpusReport, ItemResult, load_corpus, run_corpus  # noqa: E402

REPORTS = ROOT / "evals" / "reports"


def draft_operations() -> set[str]:
    from apps.agent.tools.registry import build_registry
    from apps.common.operations import RiskClass

    reg = build_registry()
    return {name for name, op in reg.operations.items() if op.risk is RiskClass.DRAFT}


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="Корпус живой речи")
    p.add_argument("--provider", choices=["stub", "live", "replay", "local"], default="stub")
    p.add_argument("--model", default=None)
    p.add_argument("--bank", choices=["a", "b", "memory"], default="a")
    p.add_argument("--id", action="append", default=[])
    p.add_argument("--tag", action="append", default=[])
    p.add_argument("--file", action="append", default=[], help="только файлы корпуса, в имени которых есть это")
    p.add_argument("--phrases", action="store_true", help="только одиночные фразы")
    p.add_argument("--dialogs", action="store_true", help="только диалоги")
    p.add_argument("--sample", type=int, default=None, help="случайная выборка такого размера (зерно --seed)")
    p.add_argument("--seed", type=int, default=13)
    p.add_argument("--stub-gate", action="store_true", help="только фразы stub: true; все обязаны пройти")
    p.add_argument("--max-llm-calls", type=int, default=3000)
    p.add_argument("--max-usd", default="2.00")
    p.add_argument("--record", type=Path, default=None, help="записать ответы модели и проход (кассеты для повтора)")
    p.add_argument("--report-name", default=None)
    p.add_argument("--note", default="")
    p.add_argument("--no-report", action="store_true")
    p.add_argument("--list", action="store_true")
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args(argv)

    if args.provider == "live":
        if not LIVE:
            p.error("живой прогон — только с HW_LIVE_LLM=1 для этого процесса")
        if args.model not in {"claude-haiku-5-5", "claude-sonnet-5-5"}:
            p.error("для --provider live укажи --model claude-haiku-5-5 или claude-sonnet-5-5")
    if args.provider == "local" and not LOCAL:
        p.error("прогон на своей модели — только с HW_LIVE_LLM=1 и адресом модели в AGENT_OPENAI_COMPAT_URL")

    items, errors = load_corpus()
    for e in errors:
        print(f"[НЕ ЗАГРУЗИЛОСЬ] {e.path.relative_to(ROOT)}: {e.message}")
    picked = [
        it
        for it in items
        if (not args.id or it.id in args.id)
        and (not args.tag or set(args.tag) & set(it.tags))
        and (not args.file or any(f in it.source for f in args.file))
        and (not args.phrases or not it.is_dialog)
        and (not args.dialogs or it.is_dialog)
        and (not args.stub_gate or it.stub)
    ]
    if args.sample is not None and args.sample < len(picked):
        picked = sorted(random.Random(args.seed).sample(picked, args.sample), key=lambda it: it.id)
    if args.list:
        for it in picked:
            print(
                f"{it.id:6} {len(it.turns):2} реплик  {it.source.rsplit('/', 1)[-1]:24} "
                f"{(it.title or it.turns[0].say)[:70]}"
            )
        print(
            f"Всего: {len(picked)} (фраз {sum(not i.is_dialog for i in picked)}, "
            f"диалогов {sum(i.is_dialog for i in picked)})"
        )
        return 2 if errors else 0

    from evals.run import harness_factory

    make = harness_factory(args.provider, args.model, args.bank)
    if args.record is not None:
        from evals.runner.inprocess import RECORD

        RECORD["dir"] = args.record
    if args.provider == "live":
        from evals.runner.inprocess import LIVE_BUDGET

        LIVE_BUDGET.configure(max_calls=args.max_llm_calls, max_usd=args.max_usd)

    total = len(picked)
    done = {"n": 0}

    def progress(res: ItemResult) -> None:
        done["n"] += 1
        bad = [t for t in res.turns if t.scored and t.causes]
        if args.verbose or bad or res.status in {"error", "skip"} or res.failures:
            mark = {"pass": "OK  ", "fail": "FAIL", "skip": "SKIP", "error": "ERR "}[res.status]
            print(
                f"[{done['n']:3}/{total}] [{mark}] {res.id} {res.title[:70]}"
                + (f" — {res.reason}" if res.reason else "")
            )
            for t in bad:
                print(f"           {t.n}: {', '.join(t.causes)} · {'; '.join(t.details)[:220]}")
            for f in res.failures:
                print(f"           банк: {f[:220]}")
        elif done["n"] % 25 == 0:
            print(f"[{done['n']:3}/{total}] …")
        sys.stdout.flush()

    results = run_corpus(picked, make, draft_ops=draft_operations(), on_result=progress)
    mode = {"stub": "заглушка", "local": f"своя модель {os.environ.get('AGENT_OPENAI_COMPAT_MODEL', '')}".strip()}.get(
        args.provider, f"модель {args.model}"
    )
    report = CorpusReport(
        started=datetime.now().astimezone(),
        mode=mode,
        bank=args.bank,
        results=results,
        load_errors=[f"{e.path.relative_to(ROOT)}: {e.message}" for e in errors],
        note=args.note,
    )
    if args.provider == "live":
        from evals.runner.inprocess import LIVE_BUDGET

        report.usage = LIVE_BUDGET.summary()
    if not args.no_report:
        REPORTS.mkdir(parents=True, exist_ok=True)
        names = ["corpus-latest"] + ([f"corpus-{args.report_name}"] if args.report_name else [])
        for name in names:
            (REPORTS / f"{name}.md").write_text(report.markdown(), encoding="utf-8")
            (REPORTS / f"{name}.json").write_text(
                json.dumps(report.to_json(), ensure_ascii=False, indent=1, default=str), encoding="utf-8"
            )
        print(f"Отчёт: evals/reports/{names[-1]}.md")
    for title, value, gate, ok in report.gates():
        print(f"  {'+' if ok else '-'} {title}: {value} (порог {gate})")
    if args.stub_gate:
        bad = [r for r in results if r.status != "pass"]
        line = f"CORPUS_STUB={'OK' if not bad else 'FAIL'} фраз на заглушке {len(results) - len(bad)} из {len(results)}"
        print(line)
        return 2 if errors else (1 if bad else 0)
    print(report.summary_line())
    if errors:
        return 2
    return 0 if all(g[3] for g in report.gates()) else 1


if __name__ == "__main__":
    sys.exit(main())
