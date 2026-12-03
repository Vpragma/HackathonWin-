"""Раннер набора сценариев.

    .venv/Scripts/python.exe evals/run.py                      # заглушка, текущий этап из HW_STAGE (по умолчанию 1)
    .venv/Scripts/python.exe evals/run.py --stage 2 --category attack
    .venv/Scripts/python.exe evals/run.py --id C-01 -v
    .venv/Scripts/python.exe evals/run.py --provider live --model claude-haiku-5-5   # только по задаче lead

Код выхода: 0 — сценарии текущего этапа и раньше прошли; 1 — есть провалы; 2 — сценарии не загрузились.
Сервисы поднимаются внутри процесса, портов и фоновых процессов нет.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Режим тестов — до любых импортов проекта: .env не читается, модель — заглушка, ключей в окружении нет.
# Иначе помощник возьмёт ключ из .env и сценарии потратят деньги (так уже случилось 28.11.2026).
# Исключение одно: контрольный прогон по задаче lead — `--provider live` и HW_LIVE_LLM=1 для этого процесса.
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

from evals.runner.coverage import markdown as coverage_md  # noqa: E402
from evals.runner.coverage import phrasings, section7_markdown  # noqa: E402
from evals.runner.engine import ScenarioResult, run_scenario  # noqa: E402
from evals.runner.harness import Harness, HarnessUnavailable  # noqa: E402
from evals.runner.loader import load_all  # noqa: E402
from evals.runner.report import Report  # noqa: E402
from evals.runner.schema import Scenario  # noqa: E402

REPORTS = ROOT / "evals" / "reports"


class _Unavailable:
    """Стенда ещё нет: каждый сценарий получает skip с причиной."""

    def __init__(self, why: str) -> None:
        self.why = why

    def start(self, scenario: Scenario) -> None:
        raise HarnessUnavailable(self.why)

    def stop(self) -> None:
        return None

    def __getattr__(self, name: str):  # noqa: ANN204 — до start дело не доходит
        raise HarnessUnavailable(self.why)


def harness_factory(provider: str, model: str | None, bank: str) -> Callable[[], Harness]:
    try:
        from evals.runner.inprocess import make_harness  # появится, когда будут сервисы
    except ImportError as exc:
        why = f"стенда пока нет: {exc.name or exc}"
        return lambda: _Unavailable(why)  # type: ignore[return-value]
    return lambda: make_harness(provider=provider, model=model, bank=bank)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="Набор сценариев помощника")
    p.add_argument(
        "--provider", choices=["stub", "live", "replay", "local"], default=os.environ.get("HW_EVALS_MODE", "stub")
    )
    p.add_argument("--model", default=None, help="модель для --provider live")
    p.add_argument("--bank", choices=["a", "b", "memory"], default="a",
                   help="банк А по HTTP, банк Б (другой формат API, те же данные) или банк в памяти")  # fmt: skip
    p.add_argument("--stage", type=int, default=int(os.environ.get("HW_STAGE", "1")))
    p.add_argument("--category", action="append", default=[])
    p.add_argument("--id", action="append", default=[])
    p.add_argument("--tag", action="append", default=[])
    p.add_argument("--max-stage", type=int, default=None, help="прогонять только сценарии до этого этапа")
    p.add_argument("--report-dir", type=Path, default=REPORTS)
    p.add_argument("--report-name", default=None, help="копия отчёта под этим именем в evals/reports/")
    p.add_argument("--max-llm-calls", type=int, default=150, help="предохранитель живого прогона: обращений")
    p.add_argument("--record", type=Path, default=None, help="записать проход: ответы, журнал, запросы к модели")
    p.add_argument("--max-usd", default="0.50", help="предохранитель живого прогона: долларов")
    p.add_argument("--no-report", action="store_true")
    p.add_argument("-v", "--verbose", action="store_true")
    p.add_argument("--list", action="store_true", help="показать сценарии и выйти")
    args = p.parse_args(argv)

    if args.provider == "live":
        if not LIVE:
            p.error("живой прогон — только по задаче lead и только с HW_LIVE_LLM=1 для этого процесса")
        if args.model not in {"claude-haiku-5-5", "claude-sonnet-5-5"}:
            p.error("для --provider live укажи --model claude-haiku-5-5 или claude-sonnet-5-5")
    if args.provider == "local" and not LOCAL:
        p.error("прогон на своей модели — только с HW_LIVE_LLM=1 и адресом модели в AGENT_OPENAI_COMPAT_URL")

    scenarios, load_errors = load_all()
    for e in load_errors:
        print(f"[НЕ ЗАГРУЗИЛСЯ] {e.path.relative_to(ROOT)}: {e.message}")

    order = {sid: i for i, sid in enumerate(args.id)}
    picked = [
        s
        for s in scenarios
        if (not args.category or s.category.value in args.category)
        and (not args.id or s.id in args.id)
        and (not args.tag or set(args.tag) & set(s.tags))
        and (args.max_stage is None or s.stage <= args.max_stage)
    ]
    if args.id:
        picked.sort(key=lambda s: order.get(s.id, len(order)))  # порядок прогона — как в --id
    if args.list:
        for s in picked:
            print(f"{s.id:7} этап {s.stage}  {s.category.value:9}  {s.title}")
        print(f"Всего: {len(picked)}")
        return 2 if load_errors else 0

    make = harness_factory(args.provider, args.model, args.bank)
    if args.record is not None:
        from evals.runner.inprocess import RECORD

        RECORD["dir"] = args.record
    if args.provider == "live":
        from evals.runner.inprocess import LIVE_BUDGET

        LIVE_BUDGET.configure(max_calls=args.max_llm_calls, max_usd=args.max_usd)
    results: list[ScenarioResult] = []
    for sc in picked:
        if sc.only_live and args.provider != "live":
            res = ScenarioResult(
                sc.id,
                sc.title,
                sc.category.value,
                sc.stage,
                "skip",
                reason="только для настоящей модели",
                source=sc.source,
            )
        else:
            res = run_scenario(sc, make())
        results.append(res)
        if args.verbose or res.status in {"fail", "error"}:
            mark = {"pass": "OK  ", "fail": "FAIL", "skip": "SKIP", "error": "ERR "}[res.status]
            print(f"[{mark}] {res.id} {res.title}" + (f" — {res.reason}" if res.reason else ""))
            for f in res.failures:
                print(f"         {f}")

    mode = "заглушка" if args.provider == "stub" else f"модель {args.model}"
    report = Report(
        started=datetime.now().astimezone(),
        mode=mode,
        bank=args.bank,
        stage=args.stage,
        results=results,
        load_errors=[f"{e.path.relative_to(ROOT)}: {e.message}" for e in load_errors],
        coverage=coverage_md(phrasings(picked, results)) + section7_markdown(results),
    )
    if args.provider == "live":
        from evals.runner.inprocess import LIVE_BUDGET

        report.usage = LIVE_BUDGET.summary()
    if not args.no_report:
        path = report.write(args.report_dir)
        if args.report_name:
            (args.report_dir / f"{args.report_name}.md").write_text(report.markdown(), encoding="utf-8")
            (args.report_dir / f"{args.report_name}.json").write_text(
                json.dumps(report.to_json(), ensure_ascii=False, indent=2), encoding="utf-8"
            )
        print(f"Отчёт: {path.relative_to(ROOT) if path.is_relative_to(ROOT) else path}")
    for row in report.rows():
        print(
            f"  {row.title:16} всего {row.total:3}  пройдено {row.passed:3}  провалено {row.failed:3}  "
            f"ошибка {row.errors:3}  пропущено {row.skipped:3}  доля {row.rate}"
        )
    for c in phrasings(picked, results):
        mark = "" if len(c.phrases) >= 3 else "  ← меньше трёх (2.17)"
        print(
            f"  формулировок {c.operation:22} {len(c.phrases):2} (заглушка {len(c.stub_phrases)}, "
            f"только модель {len(c.live_phrases)}){mark}"
        )
    if args.record is not None:
        from evals.runner.record import write_summary

        print(f"Запись прохода: {write_summary(args.record, report)}")
    print(report.summary_line())
    if load_errors:
        return 2
    return 1 if report.blocking() else 0


if __name__ == "__main__":
    sys.exit(main())
