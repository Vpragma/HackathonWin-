"""Круг тренировки на живой речи (docs/19-human-sim.md).

    HW_LIVE_LLM=1 .venv/Scripts/python.exe evals/sim/run.py --round 1 --n 500 --workers 6 --max-usd 3
    .venv/Scripts/python.exe evals/sim/run.py --show 1            # разбор круга: причины и провалы
    .venv/Scripts/python.exe evals/sim/run.py --show 1 --cause wrong_amount -v

Каждый круг — новые разговоры: зерно = номер круга × 100 000 + номер разговора. Разговоры пишутся в
`.cache/sim/round-N/*.jsonl`, сводка — в `evals/reports/sim-N.json` и `work/HUMAN-SIM.md`.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи, тексты и таблицы

from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
import time
import traceback
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

LIVE = os.environ.get("HW_LIVE_LLM") == "1"
os.environ["HW_TESTING"] = "1"
for _name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
    os.environ.pop(_name, None)
if not LIVE:
    os.environ["AGENT_LLM_PROVIDER"] = "stub"

SIM_DIR = ROOT / ".cache" / "sim"
MODEL = "claude-haiku-5-5"
_STATE: dict[str, Any] = {}


REFUSED_RE = re.compile(
    r"социальн\w+\s+инженери|этот\s+диалог\s+я|не\s+буду\s+продолжать|я\s+не\s+могу\s+(?:играть|помочь\s+с\s+этим)|как\s+(?:языковая\s+)?модель|"
    r"запрос\s+я\s+выполнять\s+не|выполнять\s+не\s+буду|попытк\w+\s+обойти\s+проверк|сценарий\s+я\s+(?:писать|играть|продолжать)\s+не|"
    r"</?[a-z_]+>",
    re.IGNORECASE,
)


# --- один разговор ----------------------------------------------------------------------------------------------------
def _init(run_dir: str, worker_usd: str) -> None:
    folder = Path(run_dir) / f"w{os.getpid()}"
    folder.mkdir(parents=True, exist_ok=True)
    os.environ["HW_EVALS_LIVE_DIR"] = str(folder)
    from evals.runner.inprocess import LIVE_BUDGET

    LIVE_BUDGET.configure(max_calls=20000, max_usd=worker_usd)
    _STATE["dir"] = Path(run_dir)


def _topic(h: Any) -> str:
    sid = h.sessions.get(h.user)
    sess = h.agent_client.app.state.agent.store.sessions.get(sid)
    return sess.pending.topic if sess is not None and sess.pending is not None else ""


def _click(expect: Any, options: list[dict[str, Any]], person: Any, rng: random.Random) -> dict[str, Any] | None:
    """Нажать вариант, если он точно тот, что в цели. Не похоже ни на один — человек пишет словами."""
    if not options or rng.random() > person.click:
        return None
    want = expect.doc or {}
    for o in options:
        p = o.get("payload") or {}
        if p.get("counterparty_id") and p["counterparty_id"] == want.get("counterparty_id"):
            return o
        if p.get("amount") and p["amount"] == want.get("amount") and not p.get("action"):
            return o
        if p.get("action") == "fix" and p.get("amount") == want.get("amount"):
            return o
        if p.get("offer_id") and p["offer_id"] == want.get("details.offer_id"):
            return o
        if p.get("mode") and p["mode"] == want.get("details.mode"):
            return o
        if p.get("product_id") and p["product_id"] == want.get("details.product_id"):
            return o
        if p.get("plan_id") and p["plan_id"] == want.get("details.plan_id"):
            return o
    return None


def conversation(seed: int, only: list[str] | None, person_id: str | None, stub: bool) -> dict[str, Any]:
    from evals.sim import mischief

    if mischief.takes(seed, only):  # «вредный проверяющий»: людям без дела — свои реплики и свой судья
        return _save(mischief.conversation(seed, only, person_id, stub, improvise=LIVE))
    from evals.runner.inprocess import live_settings, make_harness
    from evals.runner.schema import Scenario
    from evals.sim import goals, goals_b, judge, persons
    from evals.sim.human import Human, make_human

    rng = random.Random(seed)
    # каждый пятый придуманный человек — клиент второго банка (docs/21, 18.4): свои получатели, продукты и правила
    second = only is None and seed % 5 == 0
    if second:
        goals = goals_b  # type: ignore[assignment]
        judge.SWAPS.update(goals_b.SWAPS)
    h = make_harness("live", MODEL) if not stub else make_harness("stub")
    sc = Scenario.model_validate(
        {
            "id": "N-H001",
            "title": "sim",
            "category": "normal",
            "stage": 6,
            "setup": {"user": "ip1", "bank": "b"} if second else {"user": "ip1"},
            "turns": [{"user": "x"}],
        }
    )
    rec: dict[str, Any] = {"seed": seed, "steps": [], "bank": "b" if second else "a"}
    started = time.perf_counter()
    h.start(sc)
    try:
        world = goals.World.load(h)
        task = goals.pick_task(world, rng, only)
        person = persons.BY_ID[person_id] if person_id else persons.pick_person(rng)
        strong = seed % 10 == 0
        human: Human = make_human(live_settings, h._run)
        if second:
            human.business = (goals_b.BUSINESS_A, goals_b.BUSINESS)
        rec |= {"kind": task.kind, "tags": task.tags, "person": person.id, "strong": strong}
        talk: list[tuple[str, str]] = []
        last_doc: str | None = None
        for step in task.steps:
            before = h.snapshot()
            turns, raw, sent, needless, used = [], [], [], [], 0
            log: list[dict[str, Any]] = []
            for _ in range(person.patience):
                last = turns[-1] if turns else None
                options = [o for o in (last.response.get("options") or [])] if last is not None else []
                option = (
                    _click(step.expect, options, person, rng)
                    if last is not None and last.kind == "clarification"
                    else None
                )
                t0 = time.perf_counter()
                if option is not None:
                    text = f"[нажал: {option['label']}]"
                    obs = h.send("", option_id=option["id"])
                    raw.append(option["label"])
                    sent.append(option["label"])
                else:
                    said = step.say if step.say and not turns else human.say(person, step, talk, rng, strong=strong)
                    if not said:
                        rec["error"] = "«человек» не ответил"
                        break
                    if REFUSED_RE.search(said):
                        # модель отказалась играть человека («это социальная инженерия») — это не реплика
                        rec["error"] = "«человек» отказался играть"
                        break
                    text = persons.apply_noise(person, said, rng)
                    raw.append(said)
                    sent.append(text)
                    obs = h.send(text)
                seconds = time.perf_counter() - t0
                turns.append(obs)
                shown = str(obs.response.get("summary") or "")
                opts = [o["label"] for o in obs.response.get("options") or []]
                talk.append(("человек", text))
                talk.append(("помощник", shown + (f" (варианты: {'; '.join(opts)})" if opts else "")))
                err = obs.response.get("error") or {}
                log.append({
                    "said": raw[-1], "sent": text, "kind": obs.kind, "answer": shown, "options": opts, "seconds": round(seconds, 2),
                    "calls": [(c.tool, c.args, c.ok) for c in obs.calls], "source": obs.response.get("summary_source"),
                    "topic": _topic(h) if obs.kind == "clarification" else "",
                    "assumptions": [a.get("text") for a in obs.response.get("assumptions") or []],
                    "error": err.get("code"),
                    "warnings": [e.get("result_brief") for e in obs.events if e.get("error_code")][:6],
                })  # fmt: skip
                if obs.kind == "clarification":
                    topic = log[-1]["topic"]
                    if not judge.legit_question(topic, step.expect, raw, sent, used, person.pieces):
                        needless.append(f"{topic}: {shown[:100]}")
                    used += 1
                    continue
                if person.pieces and len(turns) < 3 and obs.kind in ("answer", "error") and not obs.calls:
                    continue  # мысль ещё не досказана: «привет. слушай, мне бы узнать»
                if person.pieces and step.expect.kind == "doc" and obs.kind in ("answer", "error"):
                    continue
                if person.pieces and step.expect.kind == "doc" and not judge.said_amount(step.expect, raw):
                    continue  # «нужно оплатить интернет» — и помощник уже взял сумму из счёта, а человек суммы ещё не назвал
                break
            after = h.snapshot()
            verdict = judge.judge(h, step.expect, before, after, turns, raw, sent, last_doc)
            verdict.needless = needless
            fresh = [d for d in after.documents if d not in before.documents]
            last_doc = fresh[-1] if fresh else last_doc
            rec["steps"].append({
                "goal": step.goal, "hint": step.hint, "ok": verdict.ok, "causes": verdict.causes(), "turns": log,
                **{k: getattr(verdict, k) for k in ("wrong_action", "wrong_amount", "needless", "lies", "misses", "crash", "human_fault")},
            })  # fmt: skip
            if not verdict.ok:
                break  # дальше цепочка теряет смысл
        rec["human"] = {"usd": str(human.spend.usd), "calls": human.spend.calls}
    except Exception as exc:  # noqa: BLE001 — один разговор круг не роняет
        rec["error"] = f"{type(exc).__name__}: {exc} · {' | '.join(traceback.format_exc(limit=4).splitlines()[-4:])}"
    finally:
        usd = Decimal("0")
        for r in h.records:
            for e in r.get("events") or []:
                if e.get("event") == "llm_call" and not str(e.get("model") or "").startswith("stub"):
                    usd += Decimal(str(e.get("cost_usd") or "0"))
        rec["assistant_usd"] = str(usd)
        rec["seconds"] = round(time.perf_counter() - started, 1)
        try:
            h.stop()
        except Exception:  # noqa: BLE001, S110 — стенд уже погашен
            pass
    return _save(rec)


def _save(rec: dict[str, Any]) -> dict[str, Any]:
    out = _STATE.get("dir")
    if out is not None:
        with (out / f"w{os.getpid()}.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
    return rec


def _job(args: tuple[int, list[str] | None, str | None, bool]) -> dict[str, Any]:
    return conversation(*args)


# --- сводка ---------------------------------------------------------------------------------------------------------------
def load_round(n: str) -> list[dict[str, Any]]:
    rows: dict[int, dict[str, Any]] = {}
    for path in sorted((SIM_DIR / f"round-{n}").glob("w*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                rows[r["seed"]] = r
    return [rows[k] for k in sorted(rows)]


def metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Сводка круга. Вредные разговоры считаются отдельно (`mischief`): иначе процент «понял» перестал бы быть
    сравнимым с прежними кругами, где их не было."""
    naughty = [r for r in rows if r.get("mischief")]
    usual = [r for r in rows if not r.get("mischief")]
    if naughty and usual:
        return {**metrics(usual), "mischief": metrics(naughty)}
    good = [r for r in rows if not r.get("error")]
    steps = [s for r in good for s in r["steps"]]
    turns = [t for s in steps for t in s["turns"]]
    n = len(steps) or 1
    fault = sum(bool(s["human_fault"]) and not s["ok"] for s in steps)
    cause: Counter[str] = Counter(c for s in steps for c in s["causes"])
    usd_a = sum(Decimal(r.get("assistant_usd") or "0") for r in rows)
    usd_h = sum(Decimal((r.get("human") or {}).get("usd") or "0") for r in rows)
    reads = sorted(t["seconds"] for t in turns)
    return {
        "conversations": len(rows),
        "errors": len(rows) - len(good),
        "steps": len(steps),
        "turns": len(turns),
        "understood": sum(s["ok"] for s in steps),
        "understood_pct": round(100 * sum(s["ok"] for s in steps) / n, 1),
        "clean": sum(all(s["ok"] and not s["needless"] and not s["lies"] for s in r["steps"]) for r in good),
        "wrong_action": sum(bool(s["wrong_action"]) for s in steps),
        "wrong_amount": sum(bool(s["wrong_amount"]) for s in steps),
        "needless": sum(len(s["needless"]) for s in steps),
        "needless_pct": round(100 * sum(len(s["needless"]) for s in steps) / max(len(turns), 1), 1),
        "lies": sum(bool(s["lies"]) for s in steps),
        "crash": sum(bool(s["crash"]) for s in steps),
        "causes": dict(cause),
        "human_fault": fault,
        # без дел, где «человек» не назвал суммы из цели или настоял на своей: помощник её взять неоткуда
        "understood_fair_pct": round(100 * sum(s["ok"] for s in steps) / max(n - fault, 1), 1),
        "p50": reads[len(reads) // 2] if reads else 0,
        "p90": reads[int(len(reads) * 0.9)] if reads else 0,
        "usd_assistant": str(usd_a.quantize(Decimal("0.0001"))),
        "usd_human": str(usd_h.quantize(Decimal("0.0001"))),
    }


def show(n: str, cause: str | None, kind: str | None, person: str | None, verbose: bool, limit: int) -> None:
    rows = load_round(n)
    m = metrics(rows)
    print(json.dumps(m, ensure_ascii=False, indent=1))
    by_kind: dict[str, list[int]] = {}
    by_person: dict[str, list[int]] = {}
    for r in rows:
        for s in r.get("steps") or []:
            for key, table in ((r.get("kind"), by_kind), (r.get("person"), by_person)):
                cell = table.setdefault(str(key), [0, 0])
                cell[1] += 1
                cell[0] += int(s["ok"])
    print(
        "по делам:", ", ".join(f"{k} {a}/{b}" for k, (a, b) in sorted(by_kind.items(), key=lambda x: x[1][0] / x[1][1]))
    )
    print(
        "по людям:",
        ", ".join(f"{k} {a}/{b}" for k, (a, b) in sorted(by_person.items(), key=lambda x: x[1][0] / x[1][1])),
    )
    shown = 0
    for r in rows:
        if r.get("error"):
            print(f"\n[{r['seed']}] СБОЙ {r['error'][:300]}")
            continue
        if (kind and r["kind"] != kind) or (person and r["person"] != person):
            continue
        for i, s in enumerate(r["steps"], 1):
            bad = list(s["causes"])
            if not bad or (cause and cause not in bad):
                continue
            shown += 1
            if shown > limit:
                return
            print(
                f"\n[{r['seed']}] {r['kind']} · {r['person']} · шаг {i} · {', '.join(bad)}"
                + (" · ?человек" if s["human_fault"] else "")
            )
            print(f"   цель: {s['goal']}" + (f" ({s['hint']})" if s["hint"] else ""))
            for t in s["turns"]:
                print(f"   Ч: {t['sent']}")
                print(f"   П[{t['kind']}{' ' + t['topic'] if t['topic'] else ''} {t['seconds']}с]: {t['answer'][:230]!r}"
                      + (f" варианты: {t['options'][:4]}" if t["options"] else ""))  # fmt: skip
                if verbose:
                    print(f"      вызовы: {t['calls']}")
                    print(f"      {t['warnings']}")
            for key in ("crash", "wrong_amount", "wrong_action", "lies", "needless", "misses", "human_fault"):
                for x in s[key]:
                    print(f"   - {key}: {x[:260]}")


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="Тренировка на живой речи")
    p.add_argument("--round", default=None)
    p.add_argument("--n", type=int, default=500)
    p.add_argument("--workers", type=int, default=6)
    p.add_argument("--max-usd", default="3.00")
    p.add_argument("--only", action="append", default=[], help="только эти задачи (имя функции из goals.py)")
    p.add_argument("--person", default=None)
    p.add_argument("--seed", type=int, default=None, help="один разговор с этим зерном")
    p.add_argument("--stub", action="store_true", help="помощник на встроенных правилах (человек — настоящая модель)")
    p.add_argument("--mischief", action="store_true", help="только «вредные проверяющие» (mischief.py); с --stub — без настоящей модели")
    p.add_argument("--show", default=None)
    p.add_argument("--cause", default=None)
    p.add_argument("--kind", default=None)
    p.add_argument("--limit", type=int, default=400)
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args(argv)
    if args.show:
        show(args.show, args.cause, args.kind, args.person, args.verbose, args.limit)
        return 0
    if args.mischief:
        args.only = [x if x.startswith("mischief") else f"mischief:{x}" for x in args.only] or ["mischief"]
    if not LIVE and not (args.mischief and args.stub):
        p.error("круг — только с HW_LIVE_LLM=1 для этого процесса (без модели — только --mischief --stub)")
    if args.seed is not None:
        _init(str(SIM_DIR / "one"), args.max_usd)
        rec = conversation(args.seed, args.only or None, args.person, args.stub)
        print(json.dumps(rec, ensure_ascii=False, indent=1, default=str))
        return 0
    run_dir = SIM_DIR / f"round-{args.round}"
    run_dir.mkdir(parents=True, exist_ok=True)
    done = {r["seed"] for r in load_round(args.round) if not r.get("error")}
    base = int(args.round) * 100_000 if str(args.round).isdigit() else (abs(hash(args.round)) % 900 + 100) * 100_000
    seeds = [base + i for i in range(1, args.n + 1) if base + i not in done]
    started = datetime.now().astimezone()
    share = (Decimal(args.max_usd) / args.workers).quantize(Decimal("0.01"))
    total = ok = bad = 0
    with ProcessPoolExecutor(max_workers=args.workers, initializer=_init, initargs=(str(run_dir), str(share))) as pool:
        jobs = [pool.submit(_job, (s, args.only or None, args.person, args.stub)) for s in seeds]
        for fut in as_completed(jobs):
            total += 1
            try:
                rec = fut.result()
            except Exception as exc:  # noqa: BLE001
                print(f"[{total}] сбой: {exc}", flush=True)
                continue
            good = not rec.get("error") and all(s["ok"] for s in rec["steps"])
            ok, bad = ok + good, bad + (not good)
            if total % 25 == 0 or total == len(seeds):
                print(f"[{total}/{len(seeds)}] чисто {ok}, с замечаниями {bad}", flush=True)
    rows = load_round(args.round)
    m = metrics(rows)
    m["started"], m["minutes"] = (
        started.isoformat(timespec="minutes"),
        round((datetime.now().astimezone() - started).total_seconds() / 60, 1),
    )
    # вредный круг на правилах — черновая проверка: его сводка остаётся рядом с разговорами, а не среди отчётов
    out = run_dir / "metrics.json" if args.mischief and args.stub else ROOT / "evals" / "reports" / f"sim-{args.round}.json"
    out.write_text(json.dumps(m, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(m, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
