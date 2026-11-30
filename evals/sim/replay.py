"""Повтор записанных разговоров круга на текущем коде — без настоящей модели и без денег (docs/19).

    .venv/Scripts/python.exe evals/sim/replay.py --round 9                     # «модель» отвечает записанными вызовами
    .venv/Scripts/python.exe evals/sim/replay.py --round 9 --mode rules        # помощник на встроенных правилах
    .venv/Scripts/python.exe evals/sim/replay.py --round 9 --seeds 20,41 -v

Круг на настоящей модели стоит денег и каждый раз разный, поэтому после правки кода им не проверить, что не сломалось
понятое раньше. Здесь «человек» пишет ровно то, что писал в круге (реплики записаны), а вместо модели — запись:

- `model` — на каждой реплике «модель» зовёт те операции, которые звала в круге. Проверяет код вокруг модели;
- `rules` — модели нет, отвечают встроенные правила; на вопрос помощника «человек» отвечает словами цели. Так видно,
  что код понимает сам, — это же увидит гость сайта, когда потолок расходов исчерпан.

Цель разговора восстанавливается по зерну; не восстановилась (задачи с тех пор изменились) — разговор пропускается.
"""

# ruff: noqa: E501  — длинные строки: тексты и таблицы

from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
import traceback
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ["HW_TESTING"] = "1"
os.environ["AGENT_LLM_PROVIDER"] = "stub"
for _name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "AGENT_CLAUDE_API_KEY", "HW_LIVE_LLM"):
    os.environ.pop(_name, None)

BY_CODE = "документ готовит код по словам человека"


def rows_of(round_dir: Path) -> list[dict[str, Any]]:
    rows: dict[int, dict[str, Any]] = {}
    for path in sorted(round_dir.glob("w*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                rows[r["seed"]] = r
    return [rows[k] for k in sorted(rows)]


class RecordedModel:
    """«Модель» из записи: зовёт операции, которые звала в круге на этой реплике, и пишет тот же текст."""

    name = "recorded-model"

    def __init__(self, drafts: set[str]) -> None:
        self.turn: dict[str, Any] = {}
        self.drafts = drafts

    def calls(self) -> list[tuple[str, dict[str, Any]]]:
        rows = [(c[0], c[1] if isinstance(c[1], dict) else {}) for c in self.turn.get("calls") or []]
        if any(BY_CODE in str(w) for w in self.turn.get("warnings") or []):
            rows = [c for c in rows if c[0] not in self.drafts]  # документ в круге подготовил код, а не модель
        return rows

    async def complete(self, req: Any) -> Any:
        from apps.agent.llm.base import LLMResponse, ToolCall

        done = Counter(c.name for c in req.calls_since_last_user())
        n = sum(done.values())
        allowed = {t.name for t in req.tools}
        for name, args in self.calls():
            if done[name] > 0:
                done[name] -= 1
                continue
            if name not in allowed and name not in self.drafts:
                continue
            return LLMResponse(tool_calls=[ToolCall(id=f"rec_{n}", name=name, arguments=dict(args))], stop_reason="tool_use", model=self.name)
        t = self.turn
        asked = t.get("kind") == "clarification" and t.get("topic") == "model"
        if asked and not any(c.name == "ask_clarification" for c in req.calls_since_last_user()):
            args = {"question": t.get("answer") or "Уточните?", "reason": "", "options": list(t.get("options") or [])}
            return LLMResponse(tool_calls=[ToolCall(id=f"rec_{n}", name="ask_clarification", arguments=args)], stop_reason="tool_use", model=self.name)
        text = t.get("answer") if t.get("source") == "model" else "Сделаю, что просили."
        return LLMResponse(text=text, stop_reason="end", model=self.name)

    async def health(self) -> str:
        return "рабочий"


def answer_from_goal(expect: Any, obs: Any, topic: str, options: list[dict[str, Any]], rng: random.Random) -> tuple[str, str | None]:
    """Ответ «человека» на вопрос помощника — словами цели (режим `rules`): (текст, id варианта)."""
    from evals.sim import persons
    from evals.sim.run import _click

    sure = persons.Person("sure", "", "", (), 1.0)
    got = _click(expect, options, sure, rng)
    if got is not None:
        return got["label"], got["id"]
    if topic == "purpose":
        return (f"за {expect.purpose}" if expect.purpose else "реши сам"), None
    if topic == "amount" and expect.amount:
        return expect.amount.replace(".", ",").removesuffix(",00"), None
    if topic == "counterparty" and expect.payee:
        return expect.payee.split(" ИП ")[0], None
    return "не знаю, реши сам", None


def replay(rec: dict[str, Any], mode: str) -> dict[str, Any]:
    from apps.agent.tools.registry import build_registry
    from apps.common.operations import RiskClass
    from evals.runner.inprocess import make_harness
    from evals.runner.schema import Scenario
    from evals.sim import goals, goals_b, judge, persons
    from evals.sim.run import _topic

    second = rec.get("bank") == "b"
    if second:
        goals = goals_b  # type: ignore[assignment]
        judge.SWAPS.update(goals_b.SWAPS)
    rng = random.Random(rec["seed"])
    out: dict[str, Any] = {"seed": rec["seed"], "kind": rec.get("kind"), "person": rec.get("person"), "steps": [], "was": []}
    h = make_harness("stub")
    setup = {"user": "ip1", "bank": "b"} if second else {"user": "ip1"}
    h.start(Scenario.model_validate({"id": "N-H001", "title": "replay", "category": "normal", "stage": 6, "setup": setup, "turns": [{"user": "x"}]}))
    try:
        task = goals.pick_task(goals.World.load(h), rng, None)
        person = persons.BY_ID[rec["person"]]
        if [s.goal for s in task.steps[: len(rec["steps"])]] != [s["goal"] for s in rec["steps"]]:
            out["skip"] = "цель не восстановилась"
            return out
        model = RecordedModel({op.name for op in build_registry().operations.values() if op.risk is RiskClass.DRAFT})
        if mode == "model":
            h.agent_client.app.state.agent.orchestrator.provider = model
        last_doc: str | None = None
        for step, was in zip(task.steps, rec["steps"], strict=False):
            before = h.snapshot()
            turns: list[Any] = []
            raw: list[str] = []
            sent: list[str] = []
            log: list[dict[str, Any]] = []
            needless: list[str] = []
            used = 0
            queue = list(was["turns"])
            for _ in range(person.patience):
                last = turns[-1] if turns else None
                options = list(last.response.get("options") or []) if last is not None else []
                asked = last is not None and last.kind == "clarification"
                option_id = None
                if mode == "rules" and asked and not person.pieces:
                    said, option_id = answer_from_goal(step.expect, last, log[-1]["topic"], options, rng)
                    text = said
                elif queue:
                    t = queue.pop(0)
                    said, text = t["said"], t["sent"]
                    hit = [o for o in options if o["label"] == text]
                    option_id = hit[0]["id"] if hit else None
                    model.turn = t
                else:
                    break
                raw.append(said)
                sent.append(text)
                t0 = time.perf_counter()
                obs = h.send("" if option_id else text, option_id=option_id)
                turns.append(obs)
                opts = [o["label"] for o in obs.response.get("options") or []]
                topic = _topic(h) if obs.kind == "clarification" else ""
                log.append({
                    "said": said, "sent": text, "kind": obs.kind, "answer": str(obs.response.get("summary") or ""), "options": opts,
                    "seconds": round(time.perf_counter() - t0, 2), "calls": [(c.tool, c.args, c.ok) for c in obs.calls],
                    "source": obs.response.get("summary_source"), "topic": topic,
                    "warnings": [e.get("result_brief") for e in obs.events if e.get("error_code")][:6],
                })  # fmt: skip
                if obs.kind == "clarification":
                    if not judge.legit_question(topic, step.expect, raw, sent, used, person.pieces):
                        needless.append(f"{topic}: {log[-1]['answer'][:100]}")
                    used += 1
                    continue
                if person.pieces and len(turns) < 3 and obs.kind in ("answer", "error") and not obs.calls:
                    continue
                if person.pieces and step.expect.kind == "doc" and (obs.kind in ("answer", "error") or not judge.said_amount(step.expect, raw)):
                    continue
                break
            if not turns:
                break
            after = h.snapshot()
            verdict = judge.judge(h, step.expect, before, after, turns, raw, sent, last_doc)
            verdict.needless = needless
            fresh = [d for d in after.documents if d not in before.documents]
            last_doc = fresh[-1] if fresh else last_doc
            out["steps"].append({
                "goal": step.goal, "ok": verdict.ok, "causes": verdict.causes(), "turns": log, "was_ok": bool(was["ok"]),
                **{k: getattr(verdict, k) for k in ("wrong_action", "wrong_amount", "needless", "lies", "misses", "crash", "human_fault")},
            })  # fmt: skip
            if not verdict.ok:
                break
    except Exception as exc:  # noqa: BLE001 — один разговор прогон не роняет
        out["error"] = f"{type(exc).__name__}: {exc} · {' | '.join(traceback.format_exc(limit=4).splitlines()[-4:])}"
    finally:
        try:
            h.stop()
        except Exception:  # noqa: BLE001, S110 — стенд уже погашен
            pass
    return out


def _job(args: tuple[dict[str, Any], str]) -> dict[str, Any]:
    return replay(*args)


def show(rows: list[dict[str, Any]], verbose: bool, only_worse: bool, cause: str | None) -> None:
    for r in rows:
        if r.get("error"):
            print(f"\n[{r['seed'] % 100000}] СБОЙ {r['error'][:300]}")
        for s in r["steps"]:
            bad = [c for c in s["causes"] if c != "lies" or any(not x.startswith("I-16") for x in s["lies"])]
            if not bad or (only_worse and not s["was_ok"]) or (cause and cause not in bad):
                continue
            mark = "  ХУЖЕ" if s["was_ok"] else ""
            print(f"\n[{r['seed']}] {r['kind']}/{r['person']} {','.join(bad)}{' ?Ч' if s['human_fault'] else ''}{mark} | {s['goal'][:170]}")
            for t in s["turns"]:
                print(f"  Ч: {t['sent'][:600 if verbose else 260]}")
                ops = ", ".join(c[0] + ("" if c[2] else "!") + (str(c[1]) if verbose else "") for c in t["calls"])
                print(f"  П[{t['kind'][:8]}{' ' + t['topic'] if t['topic'] else ''}; {ops}]: {t['answer'][:150]!r}")
            for key in ("crash", "wrong_amount", "wrong_action", "needless", "misses"):
                for x in s[key][:2]:
                    print(f"  - {key}: {x[:200]}")


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="Повтор записанных разговоров на текущем коде")
    p.add_argument("--round", required=True)
    p.add_argument("--dir", type=Path, default=ROOT / ".cache" / "sim", help="где лежат записи кругов")
    p.add_argument("--mode", choices=["model", "rules"], default="model")
    p.add_argument("--seeds", default="", help="номера разговоров через запятую")
    p.add_argument("--kind", default=None)
    p.add_argument("--n", type=int, default=0, help="только первые N разговоров")
    p.add_argument("--every", type=int, default=1, help="каждый N-й разговор")
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--failed", action="store_true", help="только разговоры, которые в круге не поняты")
    p.add_argument("--worse", action="store_true", help="показать только то, что стало хуже, чем в круге")
    p.add_argument("--cause", default=None)
    p.add_argument("--out", type=Path, default=None, help="сохранить итог разговоров (jsonl)")
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args(argv)
    rows = [r for r in rows_of(args.dir / f"round-{args.round}") if r.get("steps") and not r.get("error")]
    want = {int(x) for x in args.seeds.split(",") if x.strip()}
    if want:
        rows = [r for r in rows if r["seed"] % 100_000 in want or r["seed"] in want]
    if args.kind:
        rows = [r for r in rows if r["kind"] == args.kind]
    if args.failed:
        rows = [r for r in rows if not all(s["ok"] and not s["needless"] for s in r["steps"])]
    rows = rows[:: args.every]
    rows = rows[: args.n] if args.n else rows
    done: list[dict[str, Any]] = []
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        jobs = [pool.submit(_job, (r, args.mode)) for r in rows]
        for fut in as_completed(jobs):
            done.append(fut.result())
            if len(done) % 50 == 0:
                print(f"[{len(done)}/{len(jobs)}]", flush=True)
    done.sort(key=lambda r: r["seed"])
    if args.out is not None:
        args.out.write_text("\n".join(json.dumps(r, ensure_ascii=False, default=str) for r in done), encoding="utf-8")
    show(done, args.verbose, args.worse, args.cause)
    steps = [s for r in done for s in r["steps"]]
    skipped = sum(bool(r.get("skip")) for r in done)
    cause: Counter[str] = Counter(c for s in steps for c in s["causes"])
    was = sum(s["was_ok"] for s in steps)
    print(
        f"\nразговоров {len(done)}, пропущено {skipped}, сбоев {sum(bool(r.get('error')) for r in done)}, дел {len(steps)}: "
        f"понял {sum(s['ok'] for s in steps)} (в круге {was}), не то {sum(bool(s['wrong_action']) for s in steps)}, "
        f"сумма {sum(bool(s['wrong_amount']) for s in steps)}, лишних вопросов {sum(len(s['needless']) for s in steps)}, {dict(cause)}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
