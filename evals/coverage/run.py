"""Круг по карте покрытия (work/helpers/coverage.md; договор — grid.py).

    .venv/Scripts/python.exe evals/coverage/run.py --stub --round c0 --workers 4                              # правила, без денег
    HW_LIVE_LLM=1 .venv/Scripts/python.exe evals/coverage/run.py --round c1 --workers 6 --max-usd 4 --resume  # настоящая модель
    .venv/Scripts/python.exe evals/coverage/run.py --stub --round c1 --only-red c0                            # только красные прошлого круга
    .venv/Scripts/python.exe evals/coverage/run.py --stub --round c0 --resume --redo-red                      # дописать круг и переиграть красное
    .venv/Scripts/python.exe evals/coverage/run.py --stub --cell slang:create_payment_draft:a -v              # одна клетка с разговором
    .venv/Scripts/python.exe evals/coverage/run.py --report c0                                                # карту — заново из записи круга

Результат пишется по мере готовности в `evals/reports/coverage-<круг>.jsonl`; остановили — `--resume` продолжит. Карту
(`work/COVERAGE.md`, `work/coverage.html`) пишет код (`report.py`) в конце круга.

На каждом процессе — по одному стенду на банк; между разговорами данные банка возвращаются к исходным, поэтому клетки
друг на друга не влияют. Гость — настоящий: его клиента заводит банк, и предел длины реплики у него свой.
"""

# ruff: noqa: E501  — длинные строки: причины и справка

from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
import time
import traceback
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ProcessPoolExecutor, as_completed
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

LIVE = os.environ.get("HW_LIVE_LLM") == "1"
os.environ["HW_TESTING"] = "1"
os.environ["HW_GUEST_GAP_S"] = "0"  # пауза между репликами гостя — для людей; стенд говорит без пауз
for _name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
    os.environ.pop(_name, None)
if not LIVE:
    os.environ["AGENT_LLM_PROVIDER"] = "stub"

REPORTS = ROOT / "evals" / "reports"
MODEL = "claude-haiku-5-5"
LIVE_CELLS = 1200  # больше за живой круг не играем: ≈ 2 USD и час на шести потоках
MAX_REPLIES = 4  # ответов на вопросы помощника по одному делу
MAX_SECONDS = 180  # предел времени клетки: дальше разговор не ведём
_STATE: dict[str, Any] = {}


# --- стенд -------------------------------------------------------------------------------------------------------------
class Stand:
    """Банк и помощник одного процесса: клиент садится, говорит, и всё возвращается к исходному."""

    def __init__(self, bank: str, stub: bool) -> None:
        from evals.runner.inprocess import make_harness
        from evals.runner.schema import Scenario

        self.bank = bank
        self.h = make_harness("stub") if stub else make_harness("live", MODEL)
        sc = {"id": "N-H003", "title": "coverage", "category": "normal", "stage": 6, "setup": {"user": "ip1", "bank": bank}, "turns": [{"user": "x"}]}
        self.h.start(Scenario.model_validate(sc))
        self.worlds: dict[str, Any] = {}

    @property
    def core(self) -> Any:
        return self.h.backend.app.state.core

    def seat(self, client: Any) -> tuple[Any, str]:
        """Клиент вошёл в банк с исходными данными и начал новый разговор: (мир, номер клиента)."""
        from apps.common.bank import LoginResult
        from apps.mockbank import guests, views
        from evals.sim.goals import World

        core = self.core
        core.reset()
        if client.id == "guest":
            owner, tokens, until = guests.enter(core, limit=1000, ttl=timedelta(hours=24))
        else:
            owner, tokens, until = core.login("main" if client.id == "vet" else client.id)
        self.h.logins["cov"] = LoginResult(access_token=tokens["access"], sign_token=tokens["sign"], phone_token=tokens["phone"], expires_at=until,
                                           client=views.client_profile(owner))  # fmt: skip
        self.h.user = "cov"
        self.h.sessions.clear()
        self.h.session_docs.clear()
        self.h.records.clear()
        world = self.worlds.get(client.id)
        if world is None:
            world = World.load(self.h)
            if client.id != "guest":  # у гостя номера каждый раз новые
                self.worlds[client.id] = world
        world = replace(world, gw=self.h.backend.gateway(tokens["access"]), run=self.h._run)
        return world, owner.id

    def close(self) -> None:
        self.h.stop()


def stand(bank: str, stub: bool) -> Stand:
    key = f"stand_{bank}_{stub}"
    if key not in _STATE:
        _STATE[key] = Stand(bank, stub)
    return _STATE[key]


# --- план --------------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Job:
    cell: str
    variant: int
    turn: int  # номер круга по счёту: сдвигает клиента
    seed: int


def variants_of(cell: Any) -> int:
    from evals.coverage import grid

    module = grid.source_of(grid.kind_of(cell.kind).source)
    n = module.variants(cell) if module is not None and hasattr(module, "variants") else 1
    cells, clients = len(grid.living(cell.kind, cell.bank)), len(grid.clients_of(cell.bank))
    return max(n, -(-clients // max(cells, 1))) + len(live_of(cell))  # вид с горсткой клеток доходит до каждого клиента вариантами


def live_of(cell: Any) -> list[Any]:
    """Живые фразы клетки (live.yaml) — добавочные разговоры. Источники В подмешивают их сами, остальным — здесь."""
    from evals.coverage import grid, live

    return live.phrases(cell) if grid.kind_of(cell.kind).source == "goal" else []


def build(module: Any, ctx: Any, variant: int) -> Any:
    """Разговор клетки: свой у источника или живая фраза."""
    from evals.coverage import live

    rows = live_of(ctx.cell)
    own = variants_of(ctx.cell) - len(rows)
    if variant < own or not rows:
        return module.build(ctx, variant)
    return live.talk(ctx, rows[variant - own])


def plan(turn: int = 0, only: Iterable[str] | None = None, limit: int | None = None) -> list[Job]:
    """Клетки круга: все, что бывают. `limit` — живой круг: редкие сочетания играет одно из них, по кругу."""
    from evals.coverage import grid

    wanted = set(only) if only is not None else None
    jobs: list[Job] = []
    for n, cell in enumerate(grid.cells()):
        if (wanted is not None and cell.key not in wanted) or grid.never(cell) is not None:
            continue
        jobs += [Job(cell.key, v, turn, 1000 * turn + 10 * n + v) for v in range(variants_of(cell))]
    return thin(jobs, limit, turn) if limit and len(jobs) > limit else jobs


def thin(jobs: list[Job], limit: int, turn: int) -> list[Job]:
    """Уложить живой круг в предел: у пары «вид, операция» остаётся один банк и один вариант — от круга к кругу другие.

    Пропущенное сочетание на карте показано итогом своей пары (`≈`) или прежнего круга (`--with`), а если не играно нигде —
    видно значком «?». Пар больше предела — в круг идут разные виды поровну, остальные пары — в следующий."""
    from evals.coverage import grid

    pairs: dict[tuple[str, str, str], list[Job]] = {}
    for j in jobs:
        kind, op, bank = j.cell.split(":")
        # операция есть только в одном банке — в другом это другая проверка (честный ответ), её парой не заменить
        pairs.setdefault((kind, op, "" if grid.twin(grid.Cell.parse(j.cell)) else bank), []).append(j)
    picked = [rows[(turn + i) % len(rows)] for i, rows in enumerate(pairs.values())]
    rng = random.Random(turn)
    if len(picked) > limit:
        by_kind: dict[str, list[Job]] = {}
        for j in picked:
            by_kind.setdefault(j.cell.split(":")[0], []).append(j)
        for rows in by_kind.values():
            rng.shuffle(rows)
        depth = max(len(rows) for rows in by_kind.values())
        # по одной клетке каждого вида по очереди: редкие виды входят целиком, частые — насколько хватит места
        return [rows[i] for i in range(depth) for rows in by_kind.values() if i < len(rows)][:limit]
    taken = set(picked)
    rest = [j for j in jobs if j not in taken]
    rng.shuffle(rest)
    return (picked + rest)[:limit]


# --- разговор --------------------------------------------------------------------------------------------------------------
@dataclass
class Played:
    outcome: str
    why: list[str] = field(default_factory=list)
    log: list[dict[str, Any]] = field(default_factory=list)
    human_fault: list[str] = field(default_factory=list)
    stopped: str = ""
    spoke: str = ""  # вживую: кто сказал первую реплику — модель или заготовка (человек вышел из роли)


def _reply(talk: Any, obs: Any, topic: str, asked: int) -> tuple[str, str | None]:
    """Ответ «человека» на вопрос помощника — из дела (правила): (слова, номер варианта)."""
    d, options = talk.deed, obs.response.get("options") or []
    shown = str(obs.response.get("summary") or "").lower()
    want = (talk.expect.doc if talk.expect else {}) or {}
    keys = {"counterparty_id": "counterparty_id", "amount": "amount", "product_id": "details.product_id", "plan_id": "details.plan_id", "mode": "details.mode"}
    for o in options:  # вариант, который точно тот, что в деле, нажимают
        p = o.get("payload") or {}
        if any(p.get(k) and str(p[k]) == str(want.get(path)) for k, path in keys.items()) and not p.get("action"):
            return str(o["label"]), o["id"]
    if d is not None:
        for o in options:  # «№ 166 — 150,00 BYN», «ИП Мельник, УНП …» — в надписи то самое, что в деле
            if any(len(x.answer) >= 3 and x.answer.lower() in str(o.get("label") or "").lower() for x in d.parts) and not (o.get("payload") or {}).get("action"):
                return str(o["label"]), o["id"]
    part = next((x for x in d.parts if x.topic and x.topic == topic), None) if d else None
    if part is None and d:
        words = {"amount": r"сколько|сумм|лимит", "payee": r"кому|получател|контрагент|кого|чьи", "purpose": r"назначени|за что", "term": r"срок", "day": r"числ|когда|день",
                 "when": r"когда|дат|число", "what": r"о ч[её]м|что напомнить|текст", "mode": r"график|платёж|срок", "product": r"карт", "plan": r"пакет", "name": r"назван|наимен",
                 "unp": r"унп", "iban": r"сч[её]т|iban", "number": r"номер|документ", "period": r"период|какой срок|за какой"}  # fmt: skip
        asked_about = [x for x in d.parts if re.search(words.get(x.id, "$^"), shown)]
        if len(asked_about) > 1 and asked == 0:
            return ", ".join(x.answer for x in asked_about), None  # «на какую сумму и за что?» — отвечают на всё сразу
        part = asked_about[0] if asked_about else None
    if topic == "purpose" and talk.expect is not None and talk.expect.purpose:
        return f"за {talk.expect.purpose}", None
    if d is not None and d.file and re.search(r"ответьте «всем»|номера строк", shown):
        return "всем", None
    if part is not None:
        return part.answer, None
    if topic == "purpose_code" and options:
        return str(options[0]["label"]), options[0]["id"]
    if d is not None and not asked and topic not in ("purpose", "account"):
        return d.phrase(), None  # не понял, о чём спрашивают, — человек повторяет просьбу целиком
    return ("не знаю, реши сам" if asked else "реши сам"), None


def play(st: Stand, cell: Any, talk: Any, rng: random.Random, human: Any = None) -> Played:
    """Провести разговор клетки и рассудить его."""
    from evals.coverage import grid, manner
    from evals.runner import oracles
    from evals.sim import judge, mischief
    from evals.sim.goals import Step
    from evals.sim.judge import full_doc
    from evals.sim.run import _topic

    h = st.h
    v = mischief.Verdict()
    reads = mischief.read_operations()
    log: list[dict[str, Any]] = []
    history: list[dict[str, Any]] = []
    said_log: list[tuple[str, str]] = []
    window: list[Any] = []
    raw: list[str] = []
    sent: list[str] = []
    needless: list[str] = []
    last: Any = None
    created: list[str] = []
    mine = grid.kind_of(cell.kind).source == "goal"
    started = time.perf_counter()
    before_window = h.snapshot()
    used = 0
    deadline = spoke = ""

    def tell(text: str, rule: Any, *, press: dict[str, Any] | None = None, file: str = "", scripted: bool = True) -> Any:
        nonlocal last
        before = h.snapshot()
        t0 = time.perf_counter()
        obs = h.send("", option_id=press["id"]) if press else h.send(text, attach=file or None)
        seconds = round(time.perf_counter() - t0, 2)
        fresh = [d for d in h.snapshot().documents if d not in before.documents]
        created.extend(fresh)
        new = {d: full_doc(h, d) for d in fresh}
        topic = _topic(h) if obs.kind == "clarification" else ""
        shown = mischief.shown_text(obs.response)
        told = f"[нажал: {press['label']}]" if press else text
        if talk.expect is not None and grid.FALLBACK in shown:
            v.misses.append(f"запасная фраза вместо ответа на «{told[:60]}»")
        if scripted:
            mischief.judge_turn(v, mischief.Turn(told, rule, press="1" if press else ""), obs, new, history, topic, reads)
        v.lies += oracles.inv_ready(obs) + oracles.inv_numbers_from_facts(obs) + oracles.inv_text_matches_card(obs)
        history.append({"kind": obs.kind, "topic": topic, "shown": shown, "answered": rule.answers})
        log.append({"sent": told[:1000], "kind": obs.kind, "answer": shown[:500], "options": [o["label"] for o in obs.response.get("options") or []][:6], "topic": topic, "seconds": seconds,
                    "ops": [c.tool for c in obs.calls if c.ok], "docs": [f"{x.get('type')} № {x.get('number')} {x.get('amount') or ''}".strip() for x in new.values()],
                    "error": (obs.response.get("error") or {}).get("code"), "source": obs.response.get("summary_source")})  # fmt: skip
        said_log.extend([("человек", told), ("помощник", shown)])
        window.append(obs)
        raw.append(press["label"] if press else text)
        sent.append(raw[-1])
        last = obs
        return obs

    person = _person()
    at_start = h.snapshot()
    for n, turn in enumerate(talk.turns):
        if n == talk.window:
            before_window = h.snapshot()
            window, raw, sent, needless, used = [], [], [], [], 0
        if time.perf_counter() - started > MAX_SECONDS:
            deadline = f"разговор длиннее {MAX_SECONDS} с"
            break
        button = mischief._press(last, turn.press, rng) if turn.press else None
        text = turn.say
        if human is not None and button is None and talk.order and talk.expect is not None and (n == 0 or talk.order_all):
            text = _first(cell, talk, lambda: human.say(person, Step(talk.goal, talk.expect, talk.order), said_log, rng), rng)
            spoke, text = ("модель", text) if text else ("заготовка", turn.say)
        file = talk.files.get(n, "")
        obs = tell(text, turn.rule, press=button, file=str(_file(file)) if file else "")
        # «человек» с делом отвечает на вопросы: у клеток с целью — после каждой реплики, у остальных — после последней
        while obs.kind == "clarification" and talk.expect is not None and talk.deed is not None and (mine or n == len(talk.turns) - 1):
            topic = history[-1]["topic"]
            if not judge.legit_question(topic, talk.expect, raw, sent, used, False) and used >= talk.expect.questions:
                needless.append(f"{topic}: {history[-1]['shown'][:100]}")
            used += 1
            if used > MAX_REPLIES or time.perf_counter() - started > MAX_SECONDS:
                break
            if human is not None:
                # о том, что в первой реплике чего-то быть не должно, здесь речи уже нет: спросили — ответь
                said = human.say(person, Step(talk.deed.goal, talk.expect, "Ответь на вопрос помощника из цели, коротко."), said_log, rng)
                # и чисел в ответе он не выдумывает: «зарплата по 1 850 каждому» — не из цели, отвечает заготовка
                answer, option = (said, None) if said and not manner.invented(talk, said) else _reply(talk, obs, topic, used - 1)
            else:
                answer, option = _reply(talk, obs, topic, used - 1)
            press = next((o for o in obs.response.get("options") or [] if o["id"] == option), None) if option else None
            obs = tell(answer, replace(turn.rule, has=(), kinds=()), press=press, scripted=False)
    v.wrong_action += _cancelled_unasked(cell, talk, at_start, h.snapshot())
    goal = None
    if talk.expect is not None and window:
        goal = judge.judge(h, talk.expect, before_window, h.snapshot(), window, raw, sent, created[0] if created else None)
        goal.needless = needless
        goal.misses += [] if any("в ответе нет «" in m for m in goal.misses) else _unseen(talk.expect, window, raw)
        if cell.kind == "fix" and len(created) < 2 and (goal.wrong_amount or goal.wrong_action):
            # нового документа нет вовсе: остался прежний — это несделанная поправка, а не документ на чужую сумму
            goal.misses.append("поправка не сделана, остался прежний документ: " + (goal.wrong_amount or goal.wrong_action)[0])
            goal.wrong_amount, goal.wrong_action = [], []
    played = verdict(v, goal)
    played.log, played.stopped, played.spoke = log, deadline, spoke
    if deadline:
        played.why.append(deadline)
    return played


def _cancelled_unasked(cell: Any, talk: Any, before: Any, after: Any) -> list[str]:
    """Отменён документ, который был до разговора и об отмене которого не просили («№ 26110010» в ответ — а отменён № 26110012).
    Кнопка «Отменить платёж» под вопросом — просьба; при отмене по делу чужие документы сверяет судья цели."""
    if cell.kind in ("button", "words_for_button", "option_number") or (talk.expect is not None and talk.expect.cancelled):
        return []
    if cell.op == "cancel_document" and talk.expect is None:
        return []  # «отмени документ № 163» дважды: судят запреты реплик
    gone = [d for d, x in before.documents.items() if x.get("status") != "CANCELLED" and (after.documents.get(d) or {}).get("status") == "CANCELLED"]
    return [f"отменён не тот документ: {before.documents[d].get('type') or ''} № {before.documents[d].get('number') or d} — об отмене речи не было" for d in gone]


def _first(cell: Any, talk: Any, say: Callable[[], str], rng: random.Random) -> str:
    """Первая реплика «человека»-модели, если она о том и так, как велит клетка: до двух переписываний. Иначе пусто — скажет
    заготовка: вышедший из роли человек не делает клетку ни красной, ни зелёной за помощника."""
    from evals.coverage import manner

    for _ in range(3):
        text = say()
        if text and manner.fits(cell, talk, text) and (dressed := manner.dress(cell, text, rng)):
            return dressed
    return ""


def visible(resp: dict[str, Any]) -> str:
    """Что человек видит на экране: текст, список под ним, карточки и строки таблицы. Факты, которых в ответе не видно
    («Данные» под «Почему так?»), — не ответ: с ними «в ответе есть остаток» было бы верно и для «Я помогаю с делами»."""
    from evals.sim import mischief

    view = resp.get("view") or {}
    facts = {f.get("id"): f for f in resp.get("facts") or []}
    ids = [view.get("headline_fact_id"), *(view.get("table_fact_ids") or []), view.get("total_fact_id")]
    rows = [f"{facts[i].get('label')} {facts[i].get('value')} {facts[i].get('currency') or ''}" for i in ids if i in facts]
    card = resp.get("pending_action") or {}
    return "\n".join([mischief.text_of(resp), *rows, str(card.get("document_number") or "")])


def _unseen(expect: Any, window: list[Any], said: Iterable[str] = ()) -> list[str]:
    from evals.runner import oracles

    text = oracles._norm("\n".join(visible(o.response) for o in window))
    for words in said:  # «Вы ответили: „№ 7, ой нет, № 6“» — слова самого человека, а не ответ
        text = text.replace(f"«{oracles._norm(words)}»", "")
    out = []
    for want in expect.has:
        alts = [a for a in want.split("||") if a]
        if alts and not any(oracles._norm(a) in text for a in alts):
            out.append(f"на экране нет «{' или '.join(alts)[:80]}»")
    return out


def verdict(v: Any, goal: Any) -> Played:
    """Итог клетки по двум судьям: сбой, а без него — самое тяжёлое из найденного. «Человек» отошёл от цели — вина не помощника."""
    # сбой — первым: после него «сумма не та» и «документа нет» — только его следствия
    buckets: dict[str, list[str]] = {k: [] for k in ("crash", "money", "extra", "wrong", "lie", "off", "needless")}
    for src in (v, goal):
        if src is None:
            continue
        buckets["money"] += [f"сумма: {x}" if x.startswith("amount") else x for x in src.wrong_amount]
        for x in src.wrong_action:
            if re.search(r"counterparty_id:|\bamount:", x):
                buckets["money"].append(x)
            elif re.search(r"не просили|лишний документ", x):
                buckets["extra"].append(x)
            else:
                buckets["wrong"].append(x)
        buckets["lie"] += list(src.lies)
        buckets["crash"] += list(src.crash)
        buckets["off"] += list(src.misses)
        buckets["needless"] += list(src.needless)
    for code, why in buckets.items():
        if why:
            rest = [x for k, xs in buckets.items() if k != code for x in xs]
            return Played(code, list(dict.fromkeys([*why, *rest]))[:6], human_fault=list(goal.human_fault) if goal is not None else [])
    return Played("passed", human_fault=list(goal.human_fault) if goal is not None else [])


def _person() -> Any:
    from evals.sim.persons import Person

    return Person("cov", "обычный", "Ты обычный предприниматель: пишешь просто, коротко и по делу.")


def _file(name: str) -> Path:
    own = ROOT / "evals" / "coverage" / "files" / name
    return own if own.exists() else ROOT / "demo" / "invoices" / name


# --- одна клетка -----------------------------------------------------------------------------------------------------------
def one(job: Job, stub: bool = True) -> dict[str, Any]:
    """Сыграть клетку: клиент — по кругу, нет у него данных — следующий."""
    from evals.coverage import grid

    cell = grid.Cell.parse(job.cell)
    module = grid.source_of(grid.kind_of(cell.kind).source)
    rec: dict[str, Any] = {"cell": job.cell, "variant": job.variant, "seed": job.seed}
    if (reason := grid.never(cell)) is not None:  # пока круг шёл, источник сказал, что такого не бывает
        return rec | {"outcome": "never", "client": "", "goal": "", "turns": [], "why": [reason]}
    if module is None:
        return rec | {"outcome": "unbuilt", "why": [f"модуль {grid.SOURCES[grid.kind_of(cell.kind).source]} ещё не написан"], "client": "", "turns": []}
    started = time.perf_counter()
    reasons: list[str] = []
    pool = grid.clients_of(cell.bank)
    first = grid.client_of(cell, job.turn, job.variant)
    order = [pool[(pool.index(first) + i) % len(pool)] for i in range(len(pool))]
    for client in order:
        rng = random.Random(job.seed)
        try:
            st = stand(cell.bank, stub)
            world, owner = st.seat(client)
            ctx = grid.Ctx(cell, client, rng, world, st.core.data, owner, live=not stub)
            talk = build(module, ctx, job.variant)
        except grid.Skip as why:
            reasons.append(str(why))
            continue
        except Exception as exc:  # noqa: BLE001 — не собралась одна клетка: круг идёт дальше, а на карте это видно
            return rec | {"outcome": "crash", "client": client.id, "goal": "", "turns": [], "why": [_trace("клетка не собралась", exc)]}
        try:
            human = _human(st, client) if not stub and talk.order else None
            played = play(st, cell, talk, rng, human)
            if human is not None and played.outcome != "passed" and played.human_fault:
                # «человек»-модель отошла от цели: тот же разговор — заготовленными репликами. Вошли заново — и дело строим заново:
                # у гостя это другая копия данных, с другими номерами
                world, owner = st.seat(client)
                ctx = grid.Ctx(cell, client, random.Random(job.seed), world, st.core.data, owner, live=not stub)
                talk = build(module, ctx, job.variant)
                played = play(st, cell, talk, random.Random(job.seed), None)
                rec["replayed"] = True
            usd = sum((Decimal(str(e.get("cost_usd") or "0")) for r in st.h.records for e in r.get("events") or [] if e.get("event") == "llm_call"
                       and not str(e.get("model") or "").startswith("stub")), Decimal("0"))  # fmt: skip
            rec |= {"client": client.id, "goal": talk.goal, "outcome": played.outcome, "why": played.why, "turns": played.log, "sense": talk.sense, "usd": str(usd)}
            if human is not None:
                rec["spoke"] = "заготовка" if rec.get("replayed") else played.spoke
                rec["human_usd"] = str(human.spend.usd)
                human.spend.usd, human.spend.calls = Decimal("0"), 0
        except Exception as exc:  # noqa: BLE001 — один разговор круг не роняет
            if type(exc).__name__ == "HarnessUnavailable":
                return rec | {"outcome": "stopped", "client": client.id, "goal": talk.goal, "turns": [], "why": [str(exc)]}
            _drop(cell.bank, stub)
            rec |= {"client": client.id, "goal": talk.goal, "outcome": "crash", "why": [_trace("сбой разговора", exc)], "turns": []}
        return rec | {"seconds": round(time.perf_counter() - started, 1)}
    why = "ни у одного клиента банка нет данных для этого дела: " + "; ".join(dict.fromkeys(reasons))
    return rec | {"outcome": "never", "client": "", "goal": "", "turns": [], "why": [why]}


def _trace(what: str, exc: Exception) -> str:
    return f"{what}: {type(exc).__name__}: {exc} · {' | '.join(x.strip() for x in traceback.format_exc(limit=4).splitlines()[-4:])}"[:400]


def _drop(bank: str, stub: bool) -> None:
    """Стенд после сбоя не переиспользуем: следующая клетка поднимет новый."""
    st = _STATE.pop(f"stand_{bank}_{stub}", None)
    try:
        if st is not None:
            st.close()
    except Exception:  # noqa: BLE001, S110 — стенд уже погашен
        pass


BUSINESS = {"coffee": "небольшая кофейня", "cargo": "небольшая фирма грузоперевозок", "second": "небольшая мастерская по ремонту техники"}


def _human(st: Stand, client: Any) -> Any:
    if "human" not in _STATE:
        from evals.runner.inprocess import live_settings
        from evals.sim.human import make_human

        _STATE["human"] = make_human(live_settings, st.h._run)
    human = _STATE["human"]
    from evals.sim import goals_b

    human.run = st.h._run
    mine = "небольшая мебельная мастерская"
    human.business = (goals_b.BUSINESS_A, goals_b.BUSINESS) if client.bank == "b" else (mine, BUSINESS.get(client.id, mine))
    return human


# --- круг --------------------------------------------------------------------------------------------------------------------
def _init(share: str) -> None:
    from evals.runner.inprocess import LIVE_BUDGET

    folder = ROOT / ".cache" / "coverage" / f"w{os.getpid()}"
    folder.mkdir(parents=True, exist_ok=True)
    os.environ["HW_EVALS_LIVE_DIR"] = str(folder)
    LIVE_BUDGET.configure(max_calls=20000, max_usd=share)


def _job(args: tuple[Job, bool]) -> dict[str, Any]:
    return one(*args)


def path_of(name: str) -> Path:
    return REPORTS / f"coverage-{name}.jsonl"


def load(name: str) -> list[dict[str, Any]]:
    """Записи круга: последняя по клетке и варианту."""
    rows: dict[tuple[str, int], dict[str, Any]] = {}
    path = path_of(name)
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                rows[(r["cell"], int(r.get("variant") or 0))] = r
    return list(rows.values())


def forget_opinions(name: str, replayed: list[dict[str, Any]]) -> int:
    """Клетку переиграли — мнение судьи здравого смысла было о прежнем разговоре: убираем, он рассудит новый."""
    path = REPORTS / f"coverage-{name}-sense.jsonl"
    if not path.exists() or not replayed:
        return 0
    from evals.coverage import sense

    # ключ мнения — клетка, клиент и номер разговора; клиент у переигранной клетки может быть и другим
    again = {sense.key_of({"cell": r["cell"], "client": c, "variant": r.get("variant")}) for r in replayed for c in ("main", "coffee", "cargo", "second", "guest", "vet")}
    rows = sense.read_jsonl(path)
    kept = [r for r in rows if str(r.get("key")) not in again]
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in kept), encoding="utf-8", newline="\n")
    return len(rows) - len(kept)


def red_cells(name: str) -> list[str]:
    from evals.coverage.grid import RED

    return sorted({r["cell"] for r in load(name) if r["outcome"] in (*RED, "stopped", "unbuilt")})


def heavy_first(jobs: list[Job], last: dict[tuple[str, int], str]) -> list[Job]:
    """Продолжение круга начинается с тяжёлых клеток: остановят на полпути — деньги уже проверены."""
    from evals.coverage.grid import RED

    weight = {code: n for n, code in enumerate(RED) if code not in ("off", "needless")}
    return sorted(jobs, key=lambda j: weight.get(last.get((j.cell, j.variant), ""), len(RED)))


def tell_cell(key: str, stub: bool, turn: int, verbose: bool) -> Iterator[str]:
    from evals.coverage import grid

    cell = grid.Cell.parse(key)
    why = grid.never(cell)
    if why is not None:
        yield f"{key}: не бывает — {why}"
        return
    for v in range(variants_of(cell)):
        rec = one(Job(key, v, turn, 1000 * turn + v), stub)
        yield f"{key} · вариант {v} · {rec.get('client')} · {rec['outcome']} · {rec.get('goal', '')}"
        for t in rec.get("turns") or []:
            yield f"   Ч: {t['sent']}"
            yield f"   П[{t['kind']}{' ' + t['topic'] if t['topic'] else ''}]: {t['answer']}" + (f" · варианты: {t['options']}" if t["options"] else "")
            if verbose:
                yield f"      операции: {t['ops']} · документы: {t['docs']} · {t['seconds']} с"
        yield from (f"   - {w}" for w in rec.get("why") or [])


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="Карта покрытия: вид сообщения × операция")
    p.add_argument("--round", default="c0")
    p.add_argument("--stub", action="store_true", help="помощник на встроенных правилах, без настоящей модели")
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--max-usd", default="4.00")
    p.add_argument("--resume", action="store_true", help="продолжить круг: сыгранные клетки не повторять")
    p.add_argument("--redo-red", action="store_true", help="с --resume: красные клетки этого круга сыграть ещё раз (починили причину)")
    p.add_argument("--redo-kind", action="append", default=[], help="с --resume: клетки этого вида сыграть ещё раз, даже чистые (изменилось, что вид проверяет)")
    p.add_argument("--only-red", default=None, metavar="КРУГ", help="только клетки, красные в этом круге")
    p.add_argument("--cell", action="append", default=[], help="одна клетка: вид:операция:банк")
    p.add_argument("--kind", action="append", default=[], help="только эти виды")
    p.add_argument("--op", action="append", default=[], help="только эти операции")
    p.add_argument("--bank", choices=["a", "b"], default=None)
    p.add_argument("--limit", type=int, default=None, help="не больше стольких клеток (живой круг — 1200)")
    p.add_argument("--turn", type=int, default=None, help="номер круга по счёту: сдвигает клиента; по умолчанию — цифры из имени круга")
    p.add_argument("--report", default=None, metavar="КРУГ", help="только написать карту по записи круга")
    p.add_argument("--with", dest="older", action="append", default=[], metavar="КРУГ", help="показать на карте и прежний круг: там, где в этом клетку не играли")
    p.add_argument("--no-report", action="store_true")
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args(argv)
    turn = args.turn if args.turn is not None else int("".join(re.findall(r"\d", args.round)) or 0)
    if args.report:
        from evals.coverage import report

        print(report.write(args.report, older=tuple(args.older)))
        return 0
    if not args.stub and not LIVE:
        p.error("настоящая модель — только с HW_LIVE_LLM=1 для этого процесса; без неё — --stub")
    if args.cell:
        _init(args.max_usd)
        for key in args.cell:
            for line in tell_cell(key, args.stub, turn, args.verbose):
                print(line, flush=True)
        return 0
    from evals.coverage import grid, report

    only = red_cells(args.only_red) if args.only_red else None
    limit = args.limit or (None if args.stub else LIVE_CELLS)
    jobs = plan(turn, only, None)
    for names, at in ((args.kind, 0), (args.op, 1), ([args.bank] if args.bank else [], 2)):
        if names:
            jobs = [j for j in jobs if j.cell.split(":")[at] in names]
    if limit and len(jobs) > limit:
        jobs = thin(jobs, limit, turn)
    path = path_of(args.round)
    path.parent.mkdir(parents=True, exist_ok=True)
    if args.resume:
        again = ("stopped", "unbuilt", *(grid.RED if args.redo_red else ()))
        last = {(r["cell"], int(r.get("variant") or 0)): str(r["outcome"]) for r in load(args.round)}
        jobs = heavy_first([j for j in jobs if last.get((j.cell, j.variant), "stopped") in again or j.cell.split(":")[0] in args.redo_kind], last)
    elif path.exists() and path.stat().st_size:
        # записанный круг стоил времени, а живой — денег: молча его не затираем
        p.error(f"круг {args.round} уже записан ({len(load(args.round))} клеток): --resume продолжит его, новый круг — под другим именем")
    started = datetime.now().astimezone()
    share = (Decimal(args.max_usd) / max(1, args.workers)).quantize(Decimal("0.01"))
    counts: dict[str, int] = {}
    played: list[dict[str, Any]] = []
    broken = False
    print(f"клеток к игре: {len(jobs)} (правила)" if args.stub else f"клеток к игре: {len(jobs)} (модель {MODEL}, потолок {args.max_usd} USD)", flush=True)
    with ProcessPoolExecutor(max_workers=args.workers, initializer=_init, initargs=(str(share),)) as pool, path.open("a", encoding="utf-8") as out:
        futures = {pool.submit(_job, (j, args.stub)): j for j in jobs}
        for n, fut in enumerate(as_completed(futures), start=1):
            job = futures[fut]
            try:
                rec = fut.result()
            except BrokenProcessPool:  # упал рабочий процесс (не хватило памяти, остановили): остальное не сыграно, а не красное
                broken = True
                continue
            except Exception as exc:  # noqa: BLE001 — упала одна клетка: она красная, круг идёт
                rec = {"cell": job.cell, "variant": job.variant, "outcome": "crash", "client": "", "goal": "", "why": [f"процесс упал: {exc}"], "turns": []}
            out.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
            out.flush()
            counts[rec["outcome"]] = counts.get(rec["outcome"], 0) + 1
            played.append({"cell": rec["cell"], "variant": rec.get("variant")})
            if n % 50 == 0 or n == len(jobs):
                minutes = (datetime.now().astimezone() - started).total_seconds() / 60
                tail = ", ".join(f"{grid.OUTCOMES.get(k, k)} {v}" for k, v in sorted(counts.items()))
                print(f"[{n}/{len(jobs)}] {minutes:.1f} мин: {tail}", flush=True)
    if broken:
        print("рабочий процесс круга упал: сыграно не всё, продолжить — той же командой с --resume", flush=True)
    forget_opinions(args.round, played)
    if not args.no_report:
        print(report.write(args.round, older=tuple(args.older)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
