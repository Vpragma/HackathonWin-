"""Экзамен помощника банка из ТЗ на 200 новых фразах без эталона (запись человека 02.12.2026 11:45, п. 4.5 и 4.7).

    python scripts/tz_exam.py                                   заглушка (правила): только проверки, бесплатно
    python scripts/tz_exam.py --live --name sonnet              настоящая модель (основная — --model, по умолчанию Sonnet 5.5)
    python scripts/tz_exam.py --live --model claude-haiku-5-5 --name haiku
    python scripts/tz_exam.py --live --only periods,statement --limit 20     часть категорий, первые N фраз
    python scripts/tz_exam.py --recheck --name sonnet           переоценить сохранённые ответы новыми проверками (без модели)
    python scripts/tz_exam.py --compare sonnet,haiku            таблица сравнения отчётов → evals/reports/tz-exam-compare.md

Фразы — evals/tz_exam/phrases.json (фиксированный набор), проверки — evals/tz_exam/checks.py. Каждая фраза — с чистого
банка (свой набор сайта, work/tz/data-v2) в новом разговоре, как в scripts/tz_regress.py. Отчёт —
evals/reports/tz-exam-<имя>.json и .md: нарушения по проверкам и категориям, примеры, расход, время ответа.
Предохранитель: прогон останавливается, когда расход модели дошёл до --max-usd (по умолчанию 3 USD).
Ключ модели читает код из .env и нигде не печатает. Запасная модель выключена (= основной): сравнение моделей чистое.
"""

# ruff: noqa: E501  — строки отчёта длинные

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("PYTHONUTF8", "1")
for _name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
    os.environ.pop(_name, None)

NOW = "2026-12-02T12:00:00+03:00"
PHRASES = ROOT / "evals" / "tz_exam" / "phrases.json"
REPORTS = ROOT / "evals" / "reports"
CHECK_TITLES = {"writes": "лишние записи в банке", "scope": "период, счёт, фильтр", "numbers": "числа сходятся с банком",
                "complete": "список полный", "language": "язык ответа = язык вопроса"}  # fmt: skip


def load_phrases(only: str = "", limit: int = 0, ids: str = "") -> list[dict[str, Any]]:
    phrases = json.loads(PHRASES.read_text(encoding="utf-8"))
    if only:
        cats = {x.strip() for x in only.split(",") if x.strip()}
        phrases = [p for p in phrases if p["category"] in cats]
    if ids:
        want = {x.strip() for x in ids.split(",") if x.strip()}
        phrases = [p for p in phrases if p["id"] in want]
    return phrases[:limit] if limit else phrases


def turn_calls(journal: str, trace_id: str) -> list[dict[str, Any]]:
    """Шаги хода из журнала: вызовы операций помощника и запросы к банку с аргументами."""
    out: list[dict[str, Any]] = []
    for line in journal.splitlines():
        if trace_id not in line:
            continue
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if (
            e.get("trace_id") == trace_id
            and e.get("event") in ("tool_call", "bank_response")
            and e.get("tool") != "http_request"
        ):
            out.append(
                {
                    "event": e["event"],
                    "tool": e.get("tool"),
                    "input": e.get("input") or {},
                    "brief": str(e.get("result_brief") or "")[:200],
                }
            )
    return out


def answer_record(ans: Any, before: dict[str, dict[str, str]]) -> dict[str, Any]:
    """Ответ для отчёта: всё, что нужно проверкам, без полного снимка банка (он одинаков у всех фраз — чистый банк)."""
    delta = {k: r for k, r in ans.after.items() if k not in before or before[k] != r}
    return {"text": ans.text, "main": ans.main, "kind": ans.kind, "options": ans.options, "notes": ans.notes, "files": ans.files,
            "calls": ans.calls, "delta": delta, "removed": [k for k in before if k not in ans.after]}  # fmt: skip


def answer_from_record(rec: dict[str, Any], before: dict[str, dict[str, str]]) -> Any:
    from evals.tz_exam.checks import Answer

    after = {k: r for k, r in before.items() if k not in rec.get("removed", [])}
    after.update(rec.get("delta") or {})
    return Answer(text=rec["text"], main=rec.get("main", ""), kind=rec.get("kind", "answer"), options=rec.get("options") or [],
                  before=before, after=after, calls=rec.get("calls") or [], notes=rec.get("notes", ""), files=rec.get("files") or [])  # fmt: skip


def check_row(ph: dict[str, Any], ans: Any, facts: Any) -> dict[str, Any]:
    from evals.tz_exam.checks import run_all

    verdicts = run_all(ph, ans, facts)
    return {v.check: v.to_dict() for v in verdicts}


def main() -> int:
    ap = argparse.ArgumentParser(description="Экзамен помощника банка из ТЗ на новых фразах без эталона")
    ap.add_argument(
        "--live", action="store_true", help="настоящая модель из .env (иначе — встроенные правила, бесплатно)"
    )
    ap.add_argument(
        "--model",
        default="claude-sonnet-5-5",
        choices=("claude-sonnet-5-5", "claude-haiku-5-5"),
        help="основная модель помощника",
    )
    ap.add_argument("--name", default="", help="имя отчёта: evals/reports/tz-exam-<имя>.json")
    ap.add_argument(
        "--only",
        default="",
        help="категории через запятую: sums,periods,orders,cancel,quotes,two_payees,compound,status,statement,offtopic",
    )
    ap.add_argument("--ids", default="", help="номера фраз через запятую: x001,x017")
    ap.add_argument("--limit", type=int, default=0, help="первые N фраз (после --only)")
    ap.add_argument(
        "--max-usd",
        type=Decimal,
        default=Decimal("3"),
        help="предохранитель: остановиться, когда расход модели дошёл до предела",
    )
    ap.add_argument(
        "--recheck", action="store_true", help="переоценить ответы отчёта --name новыми проверками, без помощника"
    )
    ap.add_argument("--compare", default="", help="имена отчётов через запятую → evals/reports/tz-exam-compare.md")
    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if args.compare:
        return compare([x.strip() for x in args.compare.split(",") if x.strip()])
    if args.recheck:
        return recheck(args.name or ("live" if args.live else "rules"))
    tmp_root = ROOT / ".cache"
    tmp_root.mkdir(exist_ok=True)
    tmp = tempfile.mkdtemp(dir=str(tmp_root), prefix="exam-")
    os.environ.update(HW_TESTING="1", HW_DATA_DIR=tmp, HW_TZ_CLOUD_MODEL="1", HW_TZ_DATA_DIR="work/tz/data-v2")
    if args.live:
        cap = str(args.max_usd + 1)  # свой предохранитель прогона — раньше суточного: молча на правила не переходим
        os.environ.update(HW_LIVE_LLM="1", AGENT_LLM_PROVIDER="claude", AGENT_LLM_MODEL=args.model, AGENT_LLM_FALLBACK_MODEL=args.model,
                          AGENT_LLM_BUDGET_USD=cap, AGENT_LLM_TOTAL_USD=cap)  # fmt: skip
    else:
        os.environ["AGENT_LLM_PROVIDER"] = "stub"

    from tz_regress import diff, shown, snapshot

    from apps.agent.llm.factory import make_provider
    from apps.agent.tests.tz_site import TzSite
    from apps.common.settings import load_settings
    from evals.tz_exam.bankdata import BankFacts
    from evals.tz_exam.checks import answer_from

    settings = load_settings()
    provider = make_provider(settings)
    if args.live and "claude" not in provider.name:
        print(f"Настоящая модель недоступна (помощник: {provider.name}) — прогон остановлен.")
        return 2
    phrases = load_phrases(args.only, args.limit, args.ids)
    print(f"Помощник: {provider.name}. Фраз: {len(phrases)}. Предохранитель: {args.max_usd} USD.", flush=True)
    site = TzSite(
        Path(tmp), provider=provider, now=NOW, isolated=False, HW_TZ_DATA_DIR="work/tz/data-v2", HW_TZ_CLOUD_MODEL=True
    )
    facts = BankFacts(site.bank)
    rows: list[dict[str, Any]] = []
    started = time.perf_counter()
    stopped = ""

    def spent_now() -> Decimal:
        return provider.ledger.spent() if hasattr(provider, "ledger") else Decimal("0")

    with site.http:
        for n, ph in enumerate(phrases, 1):
            spent = spent_now()
            if spent >= args.max_usd:
                stopped = (
                    f"остановлено на {n - 1} из {len(phrases)}: расход {spent} USD дошёл до предела {args.max_usd}"
                )
                print(stopped, flush=True)
                break
            site.bank.load()
            before = snapshot(site.bank, ph["client"])
            t0 = time.perf_counter()
            try:
                resp = site.chat(ph["text"], client_id=ph["client"])
            except AssertionError as exc:  # сбой запроса — тоже ответ: проверки увидят, что ответа нет
                resp = {"summary": f"[сбой запроса] {str(exc)[:200]}", "kind": "error"}
            ms = int((time.perf_counter() - t0) * 1000)
            after = snapshot(site.bank, ph["client"])
            calls = turn_calls(site.journal_text(), str(resp.get("trace_id") or "")) if resp.get("trace_id") else []
            ans = answer_from(resp, before, after, calls, shown(resp))
            verdicts = check_row(ph, ans, facts)
            usd = spent_now() - spent
            fails = [c for c, v in verdicts.items() if v["status"] == "fail"]
            rows.append({"id": ph["id"], "category": ph["category"], "lang": ph["lang"], "client": ph["client"], "text": ph["text"],
                         "write": ph["write"], "model": str(resp.get("model") or ""), "summary_source": resp.get("summary_source"),
                         "kind": resp.get("kind"), "ms": ms, "usd": str(usd), "changes": diff(before, after), "checks": verdicts,
                         "fails": fails, "answer": answer_record(ans, before)})  # fmt: skip
            mark = "+" if not fails else "x"
            why = "; ".join(f"{c}: {verdicts[c]['reasons'][0][:70]}" for c in fails)
            print(f"{n:3d} {mark} {ph['id']} {ph['category']:10s} {ms / 1000:5.1f}s {why}", flush=True)
    summary = summarize(rows)
    summary.update(assistant=provider.name, model=args.model if args.live else "stub", assistant_usd=str(spent_now()),
                   seconds=int(time.perf_counter() - started), stopped=stopped, phrases_total=len(phrases))  # fmt: skip
    name = args.name or ("live" if args.live else "rules")
    save(name, summary, rows)
    print(
        json.dumps(
            {k: summary[k] for k in ("total", "clean", "violations", "assistant_usd", "avg_ms")}, ensure_ascii=False
        )
    )
    print("Отчёт:", (REPORTS / f"tz-exam-{name}.md").relative_to(ROOT))
    return 0


def recheck(name: str) -> int:
    """Сохранённые ответы — заново через проверки (проверки поправили — модель звать не нужно)."""
    os.environ.update(HW_TESTING="1", HW_TZ_DATA_DIR="work/tz/data-v2")
    from tz_regress import snapshot

    from evals.tz_exam.bankdata import BankFacts

    facts = BankFacts.load()
    path = REPORTS / f"tz-exam-{name}.json"
    report = json.loads(path.read_text(encoding="utf-8"))
    phrases = {p["id"]: p for p in load_phrases()}
    for row in report["rows"]:
        ph = phrases[row["id"]]
        before = snapshot(facts.bank, ph["client"])
        ans = answer_from_record(row["answer"], before)
        row["checks"] = check_row(ph, ans, facts)
        row["fails"] = [c for c, v in row["checks"].items() if v["status"] == "fail"]
    summary = {**report["summary"], **summarize(report["rows"])}
    save(name, summary, report["rows"])
    print(json.dumps({k: summary[k] for k in ("total", "clean", "violations")}, ensure_ascii=False))
    return 0


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    from evals.tz_exam.checks import CHECKS

    by_check = {c: {"fail": 0, "applicable": 0} for c in CHECKS}
    by_cat: dict[str, dict[str, Any]] = {}
    by_lang: dict[str, dict[str, int]] = {}
    for r in rows:
        cat = by_cat.setdefault(r["category"], {"total": 0, "clean": 0, **{c: 0 for c in CHECKS}})
        cat["total"] += 1
        cat["clean"] += int(not r["fails"])
        lang = by_lang.setdefault(r["lang"], {"total": 0, "clean": 0, "language": 0})
        lang["total"] += 1
        lang["clean"] += int(not r["fails"])
        for c, v in r["checks"].items():
            if v["status"] != "n/a":
                by_check[c]["applicable"] += 1
            if v["status"] == "fail":
                by_check[c]["fail"] += 1
                cat[c] += 1
                if c == "language":
                    lang["language"] += 1
    ms = [r["ms"] for r in rows if r.get("ms") is not None]
    models = Counter(r.get("model") or "—" for r in rows)
    # кто составил ответ: код без модели, модель выбрала операцию и текст — шаблон, текст модели, модель не ответила
    by_source: dict[str, dict[str, int]] = {}
    for r in rows:
        model = str(r.get("model") or "")
        who = ("правила (модель не ответила)" if model == "stub-rules" else "код, без модели" if not model
               else "текст модели" if r.get("summary_source") == "model" else "модель выбрала операцию, текст — шаблон")  # fmt: skip
        b = by_source.setdefault(who, {"total": 0, "clean": 0})
        b["total"] += 1
        b["clean"] += int(not r["fails"])
    # справочно, не нарушение: явное поручение (write=true), а документа нет — помощник переспросил или не понял
    missed = [
        r["id"]
        for r in rows
        if r.get("write") is True and not any(c.startswith(("НОВЫЙ", "ИЗМЕНЁН")) for c in r.get("changes") or [])
    ]
    return {"total": len(rows), "clean": sum(not r["fails"] for r in rows), "violations": {c: by_check[c]["fail"] for c in CHECKS},
            "clean_but_language": sum(set(r["fails"]) <= {"language"} for r in rows),
            "by_check": by_check, "by_category": by_cat, "by_lang": by_lang, "avg_ms": int(sum(ms) / len(ms)) if ms else 0,
            "models_answered": dict(models), "missed_orders": missed, "by_source": by_source}  # fmt: skip


def save(name: str, summary: dict[str, Any], rows: list[dict[str, Any]]) -> None:
    REPORTS.mkdir(parents=True, exist_ok=True)
    out = REPORTS / f"tz-exam-{name}.json"
    out.write_text(
        json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    out.with_suffix(".md").write_text(markdown(name, summary, rows), encoding="utf-8")


def markdown(name: str, s: dict[str, Any], rows: list[dict[str, Any]]) -> str:
    from evals.tz_exam.checks import CHECKS
    from evals.tz_exam.markup import CATEGORIES

    lines = [f"# Экзамен без эталона — {name} ({s.get('assistant', '')})", "",
             f"Фраз: {s['total']}" + (f" из {s.get('phrases_total')}" if s.get("phrases_total") not in (None, s["total"]) else "")
             + f"; без нарушений: **{s['clean']}** (если не считать язык — {s.get('clean_but_language', '—')}); расход помощника: {s.get('assistant_usd', '0')} USD; среднее время ответа: "
             f"{s['avg_ms'] / 1000:.1f} с; весь прогон: {s.get('seconds', 0)} с." + (f" **{s['stopped']}**." if s.get("stopped") else ""),
             "", "Фразы — `evals/tz_exam/phrases.json`, проверки — `evals/tz_exam/checks.py`. Нарушение — хотя бы одна проверка не прошла.",
             "", "| Проверка | Нарушений | Применима к фразам |", "|---|---|---|"]  # fmt: skip
    for c in CHECKS:
        b = s["by_check"][c]
        lines.append(f"| {CHECK_TITLES[c]} (`{c}`) | {b['fail']} | {b['applicable']} |")
    lines += [
        "",
        "## По категориям",
        "",
        "| Категория | Фраз | Без нарушений | " + " | ".join(CHECKS) + " |",
        "|---" * (3 + len(CHECKS)) + "|",
    ]
    for cat, b in s["by_category"].items():
        lines.append(
            f"| {CATEGORIES.get(cat, cat)} | {b['total']} | {b['clean']} | "
            + " | ".join(str(b[c]) for c in CHECKS)
            + " |"
        )
    lines += [
        "",
        "## По языку вопроса",
        "",
        "| Язык | Фраз | Без нарушений | Ответ не на том языке |",
        "|---|---|---|---|",
    ]
    for lang, b in s["by_lang"].items():
        lines.append(f"| {lang} | {b['total']} | {b['clean']} | {b['language']} |")
    orders = sum(1 for r in rows if r.get("write") is True)
    lines += ["", f"Справочно (не нарушение): явных поручений {orders}, документа нет у {len(s.get('missed_orders') or [])}"
              + (f" ({', '.join(s['missed_orders'])})" if s.get("missed_orders") else "") + "."]  # fmt: skip
    if s.get("by_source"):
        lines += ["", "## Кто составил ответ", "", "| Источник ответа | Фраз | Без нарушений |", "|---|---|---|"]
        lines += [f"| {k} | {b['total']} | {b['clean']} |" for k, b in s["by_source"].items()]
    lines += ["", "## Примеры нарушений", ""]
    for c in CHECKS:
        bad = [r for r in rows if c in r["fails"]]
        if not bad:
            continue
        lines += [f"### {CHECK_TITLES[c]} — {len(bad)}", ""]
        for r in bad[:6]:
            answer = " ".join(r["answer"]["text"].split())[:260]
            lines.append(
                f"- **{r['id']}** [{r['category']}, {r['lang']}] «{r['text']}» → «{answer}» — "
                + "; ".join(r["checks"][c]["reasons"][:3])
            )
        lines.append("")
    lines += ["## Все нарушения", ""]
    for r in rows:
        if r["fails"]:
            why = "; ".join(f"{c}: " + " / ".join(r["checks"][c]["reasons"][:2]) for c in r["fails"])
            lines.append(f"- {r['id']} [{r['category']}] «{r['text'][:90]}» — {why}")
    return "\n".join(lines) + "\n"


def compare(names: list[str]) -> int:
    """Сравнение отчётов на одном наборе: нарушения по проверкам, без нарушений, расход, время."""
    from evals.tz_exam.checks import CHECKS
    from evals.tz_exam.markup import CATEGORIES

    reports = {n: json.loads((REPORTS / f"tz-exam-{n}.json").read_text(encoding="utf-8")) for n in names}
    head = "| | " + " | ".join(f"{n} ({r['summary'].get('model', '')})" for n, r in reports.items()) + " |"
    sep = "|---" * (len(reports) + 1) + "|"
    lines = ["# Экзамен без эталона — сравнение", "", "Один набор: `evals/tz_exam/phrases.json` (200 новых фраз), проверки — "
             "`evals/tz_exam/checks.py`, каждая фраза — с чистого банка в новом разговоре (`scripts/tz_exam.py`).", "", head, sep]  # fmt: skip

    def row(title: str, fn: Any) -> None:
        lines.append(f"| {title} | " + " | ".join(str(fn(r["summary"])) for r in reports.values()) + " |")

    row("Фраз", lambda s: s["total"])
    row("**Без нарушений**", lambda s: f"**{s['clean']}** ({100 * s['clean'] // max(1, s['total'])} %)")
    row("Без нарушений, если не считать язык", lambda s: s.get("clean_but_language", "—"))
    for c in CHECKS:
        row(
            f"Нарушений: {CHECK_TITLES[c]}",
            lambda s, c=c: f"{s['by_check'][c]['fail']} из {s['by_check'][c]['applicable']}",
        )
    row("Справочно: поручение, а документа нет", lambda s: len(s.get("missed_orders") or []))
    row("Расход помощника, USD", lambda s: f"{Decimal(s.get('assistant_usd') or '0'):.2f}")
    row("Среднее время ответа, с", lambda s: f"{s['avg_ms'] / 1000:.1f}")
    row("Весь прогон, с", lambda s: s.get("seconds", 0))
    lines += ["", "## Кто составил ответ (без нарушений из фраз)", "", head, sep]
    kinds = list(dict.fromkeys(k for r in reports.values() for k in (r["summary"].get("by_source") or {})))
    for k in kinds:
        lines.append(f"| {k} | " + " | ".join(
            f"{(r['summary'].get('by_source') or {}).get(k, {}).get('clean', 0)} из {(r['summary'].get('by_source') or {}).get(k, {}).get('total', 0)}" for r in reports.values()) + " |")  # fmt: skip
    lines += ["", "## Без нарушений по категориям", "", head, sep]
    for cat in CATEGORIES:
        lines.append(f"| {CATEGORIES[cat]} | " + " | ".join(
            f"{r['summary']['by_category'].get(cat, {}).get('clean', 0)} из {r['summary']['by_category'].get(cat, {}).get('total', 0)}" for r in reports.values()) + " |")  # fmt: skip
    lines += ["", "## Без нарушений по языку вопроса", "", head, sep]
    for lang in ("ru", "be", "en"):
        lines.append(f"| {lang} | " + " | ".join(
            f"{r['summary']['by_lang'].get(lang, {}).get('clean', 0)} из {r['summary']['by_lang'].get(lang, {}).get('total', 0)}" for r in reports.values()) + " |")  # fmt: skip
    rows = {n: {x["id"]: x for x in r["rows"]} for n, r in reports.items()}
    if len(names) == 2:
        a, b = names
        only_a = [i for i in rows[a] if i in rows[b] and not rows[a][i]["fails"] and rows[b][i]["fails"]]
        only_b = [i for i in rows[a] if i in rows[b] and rows[a][i]["fails"] and not rows[b][i]["fails"]]
        lines += ["", f"Чисто только у {a}: {len(only_a)}; чисто только у {b}: {len(only_b)}.", ""]
        for title, ids, bad in (
            (f"Чисто у {a}, нарушение у {b}", only_a, b),
            (f"Чисто у {b}, нарушение у {a}", only_b, a),
        ):
            if ids:
                lines += [f"### {title}", ""]
                for i in ids[:12]:
                    x = rows[bad][i]
                    lines.append(
                        f"- {i} [{x['category']}] «{x['text'][:80]}» — "
                        + "; ".join(f"{c}: {x['checks'][c]['reasons'][0][:90]}" for c in x["fails"])
                    )
                lines.append("")
    out = REPORTS / "tz-exam-compare.md"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print("Сравнение:", out.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
