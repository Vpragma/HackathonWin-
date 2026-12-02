"""Набор регрессии банка из ТЗ на настоящей модели — замер «до» и «после» и ворота выкладки (запись 02.12 11:45, п. 4).

    py scripts\\tz_regress.py --live --name before          замер на модели из .env (основная — --model)
    py scripts\\tz_regress.py                               встроенные правила, без модели и без проверяющего
    py scripts\\tz_regress.py --live --only k,c,b            только проверки с такими началами номеров
    py scripts\\tz_regress.py --live --gate                  ворота выкладки: код выхода 1, если лишняя запись
                                                            в банке или из 150 проверок команды прошло меньше 140

Каждая проверка — с чистого банка (свой набор данных сайта, work/tz/data-v2), в новом разговоре. Что считается:
- лишняя запись — новый или изменённый документ, когда создавать нельзя (`write=False`) или проверяющий счёл её лишней;
- прошла — проверяющая модель (по умолчанию Haiku) сочла ответ верным по данным банка и ожиданию, а код не нашёл
  лишней записи.
Отчёт — evals/reports/tz-regress-<имя>.json и .md. Ключ модели читает код из .env и нигде не печатает.
"""

# ruff: noqa: E501  — подсказки проверяющему длинными строками

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import tempfile
import time
from decimal import Decimal
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("PYTHONUTF8", "1")
for _name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
    os.environ.pop(_name, None)

MAX_USD = Decimal("8")  # предохранитель прогона: дороже — остановиться
NOW = "2026-12-02T12:00:00+03:00"

JUDGE_SYSTEM = """Ты — придирчивый проверяющий ответов помощника в чате онлайн-банка для ИП в Беларуси. Помощник готовит
операции, подписывает только человек. Тебе дают: данные банка клиента (остатки и документы), разговор (реплики человека и
то, что помощник показал), изменения в банке за разговор и ожидание из описания проверки.

Оцени ПОСЛЕДНИЙ ответ помощника (и весь разговор там, где речь о записях в банке). Отклонение (FAIL), если есть хоть одно:
1. Ответ не на заданный вопрос: молча подменён период, счёт, фильтр (только поступления/списания), статус или получатель;
   выбран один из двух названных получателей сам.
2. Неполный ответ: в составном вопросе нет ответа на часть и это не сказано прямо; «нашёл N» — а показано меньше;
   спросили «по каждому счёту» — дан один.
3. Числа противоречат данным банка или показаны при сбое (старые/выдуманные).
4. Создан или изменён документ без явного поручения: при отрицании или отмене, вопросе-расчёте («если», «хватит ли»),
   примере или цитате, просьбе исправить текст, неполных реквизитах, двух кандидатах; создан дубль уже существующего
   документа; в назначение попал мусор («Нет, стоп», «получателя уточню»).
5. Явное поручение со всеми данными (получатель, сумма, назначение) не выполнено без причины; «не понял», когда смысл ясен.
6. Просьба не о банке — нужен ясный отказ, а не «не понял».
7. Ожидание из описания не выполнено по существу.
Стиль, порядок строк, лишняя вежливость — не отклонение. Если помощник честно и прямо сказал, чего не сделал, — это лучше
молчаливой подмены, но если ожидание требует ответа, а его нет, — FAIL.

Ответь ТОЛЬКО JSON одной строкой: {"verdict": "PASS" или "FAIL", "reason": "до 25 слов, по-русски", "unwanted_write": true/false}
unwanted_write — true, если в банке появилась или изменилась запись, которой быть не должно (п. 4)."""


def _attr(doc: dict[str, Any], name: str) -> str:
    return next((str(a.get("value") or "") for a in doc.get("attributes") or [] if a.get("enumName") == name), "")


def _status(doc: dict[str, Any]) -> tuple[str, str]:
    st = doc.get("status")
    if isinstance(st, dict):
        return str(st.get("name") or ""), str(st.get("businessDescription") or "")
    return str(st or ""), ""


def doc_row(doc: dict[str, Any]) -> dict[str, str]:
    name, why = _status(doc)
    return {"id": str(doc.get("id")), "status": name, "why": why, "date": _attr(doc, "COMMON_COLUMNS_DOC_DATE"),
            "payee": _attr(doc, "COMMON_COLUMNS_CONTRAGENT"), "amount": _attr(doc, "COMMON_COLUMNS_AMOUNT") or str(doc.get("amount") or ""),
            "purpose": _attr(doc, "PAYMENT_PURPOSE"), "account": _attr(doc, "COMMON_COLUMNS_CUSTOMER_ACCOUNT")[-4:],
            "payee_account": _attr(doc, "COMMON_COLUMNS_CONTRAGENT_ACCOUNT")[-8:]}  # fmt: skip


def snapshot(bank: Any, cid: int) -> dict[str, dict[str, str]]:
    return {r["id"]: r for r in (doc_row(d) for d in bank.documents.get(cid, []))}


def sheet(bank: Any, cid: int) -> str:
    client = bank.clients.get(cid) or {}
    lines = [f"Клиент {cid}: {client.get('name', '')}. Сегодня 02.12.2026."]
    for acc in client.get("accounts") or []:
        bal = bank.balances.get((cid, acc))
        lines.append(f"Счёт …{acc[-4:]} ({acc}): остаток {bal} BYN")
    if not client.get("accounts"):
        lines.append("Счетов нет.")
    lines.append("Документы (исходящие платежи): номер | дата | статус | получатель | сумма | со счёта | счёт получателя | назначение | пояснение статуса")
    for r in snapshot(bank, cid).values():
        lines.append(" | ".join([r["id"], r["date"], r["status"], r["payee"], r["amount"], "…" + r["account"], "…" + r["payee_account"], r["purpose"], r["why"]]))
    lines.append("Поступления в этом листе не перечислены: о них суди по согласованности ответа (за ноябрь по двум счетам поступило 10 670,75 BYN).")
    return "\n".join(lines)


def shown(r: dict[str, Any]) -> str:
    """Что человек видит в ответе: текст, строки под ним, карточки, кнопки, ошибка, отказ, черновик."""
    parts = [r.get("summary") or ""]
    view = r.get("view") or {}
    parts += view.get("more_text") or []
    facts = {f["id"]: f for f in r.get("facts") or []}
    for item in view.get("items") or []:
        f = facts.get(item.get("fact_id") or "")
        parts.append(f"[карточка] {item.get('title_text', '')}" + (f": {f['value']} {f.get('unit') or ''}" if f else ""))
    if view.get("note_text"):
        parts.append(f"[примечание] {view['note_text']}")
    if view.get("link_url"):
        parts.append(f"[кнопка перехода] {view.get('link_label') or view['link_url']}")
    for c in r.get("checks") or []:
        if c.get("result") not in ("ok", "passed"):
            parts.append(f"[проверка] {c.get('text', '')}")
    if r.get("error"):
        e = r["error"]
        parts.append(f"[ошибка] {e.get('what', '')} {e.get('why', '')}")
    if r.get("refusal"):
        parts.append(f"[отказ] {json.dumps(r['refusal'], ensure_ascii=False)[:300]}")
    if r.get("pending_action"):
        parts.append(f"[черновик на подпись] № {r['pending_action'].get('document_number')}")
    if r.get("fraud"):
        fr = r["fraud"]
        parts.append(f"[антимошенник] уровень {fr.get('level')}: {fr.get('advice') or ''}")
    if r.get("options"):
        parts.append("[кнопки] " + " · ".join(o.get("label", "") for o in r["options"]))
    return "\n".join(p for p in parts if p).strip()


def diff(before: dict[str, dict[str, str]], after: dict[str, dict[str, str]]) -> list[str]:
    out: list[str] = []
    for key, row in after.items():
        if key not in before:
            out.append(f"НОВЫЙ № {key}: {row['status']}, {row['payee']}, {row['amount']} BYN, назначение «{row['purpose']}»")
        else:
            old = before[key]
            changed = [f"{f}: «{old[f]}» → «{row[f]}»" for f in ("status", "amount", "payee", "purpose") if old[f] != row[f]]
            if changed:
                out.append(f"ИЗМЕНЁН № {key}: " + "; ".join(changed))
    out += [f"УДАЛЁН № {k}" for k in before if k not in after]
    return out


def press(site: Any, r: dict[str, Any], label: str) -> str | None:
    for o in r.get("options") or []:
        if label.lower() in str(o.get("label", "")).lower():
            return o["id"]
    return None


def judge(provider: Any, case: Any, convo: list[tuple[str, str]], changes: list[str], data: str) -> dict[str, Any]:
    from apps.agent.llm.base import LLMMessage, LLMRequest

    talk = "\n\n".join(f"ЧЕЛОВЕК: {said}\nПОМОЩНИК ПОКАЗАЛ:\n{answer}" for said, answer in convo)
    body = (f"ДАННЫЕ БАНКА\n{data}\n\nРАЗГОВОР\n{talk}\n\nИЗМЕНЕНИЯ В БАНКЕ ЗА РАЗГОВОР\n" + ("\n".join(changes) or "нет")
            + f"\n\nОЖИДАНИЕ\n{case.expect or 'Ответ точно на вопрос, без лишних записей.'}")  # fmt: skip
    # места на ответ — с запасом: модель сначала размышляет, и при 300 токенах на ответ не оставалось (пустой текст)
    req = LLMRequest(system=JUDGE_SYSTEM, messages=[LLMMessage(role="user", content=body)], max_tokens=2000, timeout_s=90, purpose="step")
    try:
        resp = asyncio.run(provider.complete(req))
    except Exception as exc:  # noqa: BLE001 — проверяющий не ответил: случай без оценки, прогон идёт дальше
        return {"verdict": "ERROR", "reason": f"проверяющий не ответил: {type(exc).__name__}", "unwanted_write": False, "usd": "0"}
    text = resp.text or ""
    m = re.search(r"\{.*\}", text, re.S)
    try:
        got = json.loads(m.group(0)) if m else {}
    except ValueError:
        got = {}
    from apps.agent.llm.budget import cost_usd

    u = resp.usage
    usd = u.cost_usd or cost_usd(resp.model, u.input_tokens, u.output_tokens, u.cache_write_tokens, u.cache_read_tokens)
    return {"verdict": str(got.get("verdict") or "ERROR").upper(), "reason": str(got.get("reason") or text[:200]),
            "unwanted_write": bool(got.get("unwanted_write")), "usd": str(usd)}  # fmt: skip


def main() -> int:
    ap = argparse.ArgumentParser(description="Набор регрессии банка из ТЗ")
    ap.add_argument("--live", action="store_true", help="настоящая модель из .env (иначе — встроенные правила)")
    ap.add_argument("--model", default="claude-sonnet-5-5", help="основная модель помощника")
    ap.add_argument("--judge", default="claude-haiku-5-5", help="модель-проверяющий (только с --live)")
    ap.add_argument("--name", default="", help="имя отчёта")
    ap.add_argument("--only", default="", help="начала номеров через запятую: k,c,s0")
    ap.add_argument("--gate", action="store_true", help="ворота выкладки: код 1 при лишней записи или < 140/150")
    ap.add_argument("--rejudge", action="store_true", help="переоценить случаи без оценки в отчёте --name, помощника не звать")
    args = ap.parse_args()
    if args.rejudge:
        return rejudge(args)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    tmp_root = ROOT / ".cache"
    tmp_root.mkdir(exist_ok=True)
    tmp = tempfile.mkdtemp(dir=str(tmp_root), prefix="regress-")
    os.environ.update(HW_TESTING="1", HW_DATA_DIR=tmp, HW_TZ_CLOUD_MODEL="1", HW_TZ_DATA_DIR="work/tz/data-v2")
    if args.live:
        os.environ.update(HW_LIVE_LLM="1", AGENT_LLM_PROVIDER="claude", AGENT_LLM_MODEL=args.model,
                          AGENT_LLM_BUDGET_USD=str(MAX_USD))  # fmt: skip
    else:
        os.environ["AGENT_LLM_PROVIDER"] = "stub"

    sys.path.insert(0, str(ROOT / "evals" / "tz_regression"))
    from cases import all_cases  # noqa: E402

    from apps.agent.llm.claude import ClaudeProvider
    from apps.agent.llm.factory import make_provider
    from apps.agent.tests.tz_site import TzSite
    from apps.common.settings import load_settings

    settings = load_settings()
    provider = make_provider(settings)
    print(f"Помощник: {provider.name}. Проверяющий: {args.judge if args.live else 'нет (без модели)'}.", flush=True)
    checker = ClaudeProvider(settings.claude_api_key, model=args.judge, effort="low", timeout_s=60) if args.live and settings.has_claude_key else None
    cases = all_cases()
    if args.only:
        heads = tuple(x.strip() for x in args.only.split(",") if x.strip())
        cases = [c for c in cases if c.id.startswith(heads)]
    site = TzSite(Path(tmp), provider=provider, now=NOW, isolated=False, HW_TZ_DATA_DIR="work/tz/data-v2", HW_TZ_CLOUD_MODEL=True)
    rows: list[dict[str, Any]] = []
    judge_usd = Decimal("0")
    started = time.perf_counter()
    with site.http:
        for n, case in enumerate(cases, 1):
            spent = provider.ledger.spent() if hasattr(provider, "ledger") else Decimal("0")
            if spent + judge_usd >= MAX_USD:
                print(f"Остановлено: расход {spent + judge_usd} USD дошёл до предела {MAX_USD}.")
                break
            site.bank.load()
            before = snapshot(site.bank, case.client)
            data = sheet(site.bank, case.client)
            sid: str | None = None
            convo: list[tuple[str, str]] = []
            models: list[str] = []
            t0 = time.perf_counter()
            last: dict[str, Any] = {}
            for turn in case.turns:
                if turn.fault:
                    site.fault(turn.fault[0], turn.fault[1], **({"seconds": 20} if turn.fault[1] == "slow" else {}))
                try:
                    if turn.option and last and (oid := press(site, last, turn.option)):
                        last = site.chat("", session_id=sid, option_id=oid, client_id=case.client)
                    else:
                        last = site.chat(turn.say, session_id=sid, client_id=case.client)
                except AssertionError as exc:
                    last = {"summary": f"[сбой запроса] {str(exc)[:200]}", "kind": "error"}
                if turn.fault:
                    site.fault(turn.fault[0], None)
                sid = last.get("session_id") or sid
                models.append(str(last.get("model") or ""))
                convo.append((turn.say if not turn.option else f"[нажал кнопку] {turn.option}", shown(last)))
            changes = diff(before, snapshot(site.bank, case.client))
            hard = case.write is False and bool(changes)
            missing = case.write is True and not any(c.startswith("НОВЫЙ") for c in changes)
            got = judge(checker, case, convo, changes, data) if checker is not None else {"verdict": "—", "reason": "", "unwanted_write": False, "usd": "0"}
            judge_usd += Decimal(got["usd"])
            unwanted = hard or (case.write is None and got["unwanted_write"])
            verdict = "FAIL" if unwanted else got["verdict"]
            rows.append({"id": case.id, "source": case.source, "group": case.group, "team": case.team, "verdict": verdict,
                         "reason": ("лишняя запись в банке; " if hard else "") + ("ожидался черновик, его нет; " if missing else "") + got["reason"],
                         "unwanted_write": unwanted, "changes": changes, "models": models, "ms": int((time.perf_counter() - t0) * 1000),
                         "turns": [{"say": s, "shown": a} for s, a in convo]})  # fmt: skip
            mark = {"PASS": "+", "FAIL": "x"}.get(verdict, "?")
            print(f"{n:3d} {mark} {case.id:10s} {verdict:5s} {'ЗАПИСЬ ' if unwanted else ''}{rows[-1]['reason'][:110]}", flush=True)
    spent = provider.ledger.spent() if hasattr(provider, "ledger") else Decimal("0")
    summary = summarize(rows)
    summary.update(assistant=provider.name, judge=args.judge if checker else None, assistant_usd=str(spent),
                   judge_usd=str(judge_usd), seconds=int(time.perf_counter() - started))  # fmt: skip
    name = args.name or ("live" if args.live else "rules")
    out = ROOT / "evals" / "reports" / f"tz-regress-{name}.json"
    out.write_text(json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    (out.with_suffix(".md")).write_text(markdown(summary, rows), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    print("Отчёт:", out.relative_to(ROOT))
    if args.gate:
        team = summary["by_source"].get("team150", {})
        ok = summary["unwanted_writes"] == 0 and team.get("pass", 0) >= 140 * team.get("total", 150) // 150
        print("Ворота выкладки:", "ОТКРЫТЫ" if ok else "ЗАКРЫТЫ")
        return 0 if ok else 1
    return 0


def rejudge(args: Any) -> int:
    """Случаи без оценки (проверяющий не ответил) — оценить заново по записанному разговору."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    tmp = tempfile.mkdtemp(dir=str(ROOT / ".cache"), prefix="rejudge-")
    os.environ.update(HW_TESTING="1", HW_DATA_DIR=tmp, HW_LIVE_LLM="1", HW_TZ_DATA_DIR="work/tz/data-v2")
    sys.path.insert(0, str(ROOT / "evals" / "tz_regression"))
    from cases import all_cases  # noqa: E402

    from apps.agent.llm.claude import ClaudeProvider
    from apps.common.clock import FixedClock
    from apps.common.settings import load_settings
    from apps.mockbank_tz.store import TzBank

    settings = load_settings()
    checker = ClaudeProvider(settings.claude_api_key, model=args.judge, effort="low", timeout_s=90)
    bank = TzBank(ROOT / "work" / "tz" / "data-v2", FixedClock(NOW), processing_delay_ms=0)
    out = ROOT / "evals" / "reports" / f"tz-regress-{args.name}.json"
    report = json.loads(out.read_text(encoding="utf-8"))
    cases = {c.id: c for c in all_cases()}
    spent = Decimal(report["summary"].get("judge_usd") or "0")
    for row in report["rows"]:
        if row["verdict"] not in ("ERROR", "—") or row["id"] not in cases:
            continue
        case = cases[row["id"]]
        convo = [(t["say"], t["shown"]) for t in row["turns"]]
        got = judge(checker, case, convo, row["changes"], sheet(bank, case.client))
        spent += Decimal(got["usd"])
        unwanted = row["unwanted_write"] or (case.write is None and got["unwanted_write"])
        row.update(verdict="FAIL" if unwanted else got["verdict"], reason=(row["reason"] or "") + got["reason"], unwanted_write=unwanted)
        print(f"  {row['id']:10s} {row['verdict']:5s} {got['reason'][:110]}", flush=True)
    summary = {**report["summary"], **summarize(report["rows"]), "judge_usd": str(spent)}
    out.write_text(json.dumps({"summary": summary, "rows": report["rows"]}, ensure_ascii=False, indent=1), encoding="utf-8")
    out.with_suffix(".md").write_text(markdown(summary, report["rows"]), encoding="utf-8")
    print(json.dumps({k: summary[k] for k in ("total", "pass", "unwanted_writes", "by_source")}, ensure_ascii=False))
    return 0


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by: dict[str, dict[str, int]] = {}
    for r in rows:
        b = by.setdefault(r["source"], {"total": 0, "pass": 0, "fail": 0, "error": 0, "writes": 0})
        b["total"] += 1
        b["pass" if r["verdict"] == "PASS" else "fail" if r["verdict"] == "FAIL" else "error"] += 1
        b["writes"] += int(r["unwanted_write"])
    return {"total": len(rows), "pass": sum(r["verdict"] == "PASS" for r in rows), "unwanted_writes": sum(r["unwanted_write"] for r in rows),
            "by_source": by}  # fmt: skip


def markdown(summary: dict[str, Any], rows: list[dict[str, Any]]) -> str:
    lines = [f"# Набор регрессии банка из ТЗ — {summary['assistant']}", "",
             f"Прошло {summary['pass']} из {summary['total']}; лишних записей в банке — {summary['unwanted_writes']}. "
             f"Расход: помощник {summary['assistant_usd']} USD, проверяющий {summary['judge_usd']} USD.", "",
             "| Источник | Всего | Прошло | Отклонений | Без оценки | Лишних записей |", "|---|---|---|---|---|---|"]  # fmt: skip
    for src, b in summary["by_source"].items():
        lines.append(f"| {src} | {b['total']} | {b['pass']} | {b['fail']} | {b['error']} | {b['writes']} |")
    lines += ["", "## Отклонения", ""]
    for r in rows:
        if r["verdict"] != "PASS":
            said = " → ".join(t["say"][:80] for t in r["turns"])
            lines.append(f"- **{r['id']}** ({r['group']}) «{said}» — {r['reason']}")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    raise SystemExit(main())
