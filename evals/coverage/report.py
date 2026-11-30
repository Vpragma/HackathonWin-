"""Карта покрытия: `work/COVERAGE.md` и `work/coverage.html` по записи круга. Пишет код, руками не правят.

Значки: ✓ прошло, ✗ ошибка (сумма, получатель, лишний документ, не то, неправда, сбой), ! ответ не по делу или лишний
вопрос, — не бывает (причина — внизу), ≈ в этом круге сыграно другим банком или вариантом той же пары, ? не сыграно.
Пустых клеток нет: что не сыграно и не «не бывает», то видно значком «?» и посчитано в первой строке.
"""

# ruff: noqa: E501  — длинные строки: таблицы и разметка

from __future__ import annotations

import html
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from evals.coverage import grid

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / "work"
HARD = ("money", "extra", "wrong", "lie", "crash")
SOFT = ("off", "needless")
BAD = "✗"
WARN = "!"
OK = "✓"
NEVER = "—"
NEAR = "≈"
EMPTY = "?"
FALLBACK = grid.FALLBACK  # «прошло» с ней — не то же, что понял


@dataclass
class Box:
    """Клетка карты: значок, записи, причина «не бывает»."""

    cell: grid.Cell
    mark: str = EMPTY
    rows: list[dict[str, Any]] = field(default_factory=list)
    why: str = ""

    @property
    def worst(self) -> dict[str, Any] | None:
        for code in grid.RED:
            for r in self.rows:
                if r["outcome"] == code:
                    return r
        return None


@dataclass
class Map:
    name: str
    boxes: dict[grid.Cell, Box]
    rows: list[dict[str, Any]]
    senses: Counter[str] = field(default_factory=Counter)  # мнения судьи здравого смысла

    def count(self, mark: str) -> int:
        return sum(b.mark == mark for b in self.boxes.values())


def build(name: str, rows: list[dict[str, Any]]) -> Map:
    from evals.coverage import run

    by_cell: dict[str, list[dict[str, Any]]] = defaultdict(list)
    # записи клеток и разговоров, которых больше не бывает (сетка уточнилась, пока круг шёл), не играют: ни в карте, ни в счёте
    alive = {c.key: run.variants_of(c) for c in grid.cells() if grid.never(c) is None}
    rows = [r for r in rows if int(r.get("variant") or 0) < alive.get(r["cell"], 0)]
    for r in rows:
        by_cell[r["cell"]].append(r)
    boxes: dict[grid.Cell, Box] = {}
    for cell in grid.cells():
        why = grid.never(cell)
        box = Box(cell, rows=by_cell.get(cell.key, []), why=why or "")
        played = [r for r in box.rows if r["outcome"] not in ("never", "stopped", "unbuilt")]
        if why is not None:
            box.mark = NEVER
        elif played:
            worst = {r["outcome"] for r in played}
            box.mark = BAD if worst & set(HARD) else WARN if worst & set(SOFT) else OK
        elif any(r["outcome"] == "never" for r in box.rows):
            box.mark, box.why = NEVER, next(r["why"][0] for r in box.rows if r["outcome"] == "never")
        boxes[cell] = box
    for cell, box in boxes.items():
        if box.mark == EMPTY:  # живой круг играет из пары «вид, операция» один банк: второй показан значком «≈»
            pair = grid.twin(cell)
            if not box.rows and pair is not None and boxes[pair].mark in (OK, WARN, BAD):
                box.mark = NEAR
    return Map(name, boxes, rows)


def pct(part: int, whole: int) -> str:
    return f"{100 * part / whole:.1f} %".replace(".", ",") if whole else "—"


def fell_back(r: dict[str, Any]) -> bool:
    return bool(r.get("turns")) and FALLBACK in str(r["turns"][-1].get("answer") or "")


def headline(m: Map) -> list[str]:
    real = [b for b in m.boxes.values() if b.mark in (OK, WARN, BAD)]
    played = [r for r in m.rows if r["outcome"] not in ("never", "stopped", "unbuilt")]
    by = Counter(r["outcome"] for r in played)
    never, empty, near = m.count(NEVER), m.count(EMPTY), m.count(NEAR)
    clean = sum(b.mark == OK for b in real)
    idle = sum(r["outcome"] == "passed" and fell_back(r) for r in played)
    unbuilt = sum(1 for b in m.boxes.values() if b.mark == EMPTY and any(r["outcome"] == "unbuilt" for r in b.rows))
    sense = ""
    if m.senses:
        sense = " Здравый смысл (отдельная модель): " + ", ".join(f"«{k}» — {v}" for k, v in m.senses.most_common()) + "; «нет» уже посчитано как «ответ не по делу»."
    spoke = Counter(r["spoke"] for r in played if r.get("spoke"))
    role = f" Первую реплику сказал «человек»-модель — {spoke['модель']}, вышел из роли и сказала заготовка — {spoke['заготовка']}." if spoke else ""
    older = Counter(r["round"] for r in played if r.get("round") and r["round"] != m.name)
    note = f" Из прежних кругов (в этом не играли): {', '.join(f'{k} — {v}' for k, v in sorted(older.items()))}." if older else ""
    return [
        f"**Клеток {len(real)}, чистых {clean} ({pct(clean, len(real))}).** Разговоров {len(played)}: сумма или получатель — {by['money']}, лишний документ — {by['extra']}, "
        f"сделал не то — {by['wrong']}, неправда — {by['lie']}, сбой — {by['crash']}, ответ не по делу — {by['off']} ({pct(by['off'], len(played))}), "
        f"лишний вопрос — {by['needless']} ({pct(by['needless'], len(played))}).",
        f"Всего сочетаний {len(m.boxes)}: сыграно {len(real)}, не бывает {never}, показано парой {near}, **не сыграно {empty}**"
        + (f" (из них модуль ещё не написан — {unbuilt})" if unbuilt else "") + "." + note + role + sense,
        f"Запасной фразой правил («{FALLBACK}…») кончились {idle} из {by['passed']} чистых разговоров: там помощник не ошибся, но и не понял.",
    ]  # fmt: skip


def _short(text: str, n: int) -> str:
    out = " ".join(str(text).split())
    return out if len(out) <= n else out[: n - 1] + "…"


def _md(text: str) -> str:
    return text.replace("|", "\\|")


def markdown(m: Map, mode: str) -> str:
    out = [
        "# Карта покрытия: все виды сообщений помощнику", "",
        f"Круг {m.name} · {mode} · {datetime.now().astimezone():%d.%m.%Y %H:%M}. Файл пишет `evals/coverage/report.py`, руками не правят. Цветная карта — `work/coverage.html`.", "",
        *[line + "\n" for line in headline(m)],
        "Значки: ✓ прошло · ✗ ошибка (сумма, получатель, лишний документ, не то, неправда, сбой) · ! ответ не по делу или лишний вопрос · — не бывает (причины внизу) · "
        "≈ в этом круге сыграно вторым банком · ? не сыграно. В клетке — банк А и банк Б; число — номер примера в списке провалов.", "",
    ]  # fmt: skip
    failures = [b for b in m.boxes.values() if b.mark in (BAD, WARN)]
    order = {code: i for i, code in enumerate(grid.RED)}
    failures.sort(key=lambda b: (order[b.worst["outcome"]], b.cell.op, b.cell.kind, b.cell.bank))  # type: ignore[index]
    number = {b.cell: n for n, b in enumerate(failures, start=1)}

    for group, title in grid.GROUPS.items():
        kinds = [k for k in grid.KINDS if k.group == group]
        rows = []
        for op in (grid.NO_OP, *grid.operations()):
            marks = []
            for k in kinds:
                pair = []
                for bank in grid.BANKS:
                    box = m.boxes[grid.Cell(k.id, op, bank)]
                    pair.append(f"{box.mark}{number[box.cell]}" if box.cell in number else box.mark)
                marks.append(" ".join(pair))
            if any(x != f"{NEVER} {NEVER}" for x in marks):
                name = "Без дела" if op == grid.NO_OP else f"`{op}` {grid.op_title(op)}"
                rows.append(f"| {_md(name)} | " + " | ".join(marks) + " |")
        out += [f"## {title}", "", "| Операция | " + " | ".join(k.title for k in kinds) + " |", "|---|" + "---|" * len(kinds), *rows, ""]

    out += ["## По клиентам", "", "| Клиент | Разговоров | Чистых | Тяжёлых | Не по делу и лишних вопросов | Видов проверено |", "|---|---|---|---|---|---|"]
    played = [r for r in m.rows if r["outcome"] not in ("never", "stopped", "unbuilt")]
    for c in grid.CLIENTS:
        mine = [r for r in played if r["client"] == c.id]
        kinds_here = {r["cell"].split(":")[0] for r in mine}
        out.append(f"| {c.title} | {len(mine)} | {sum(r['outcome'] == 'passed' for r in mine)} | {sum(r['outcome'] in HARD for r in mine)} | "
                   f"{sum(r['outcome'] in SOFT for r in mine)} | {len(kinds_here)} из {len({r['cell'].split(':')[0] for r in played})} |")  # fmt: skip
    missed = [f"{c.title}: {grid.kind_of(k).title}" for c in grid.CLIENTS for k in sorted({r["cell"].split(":")[0] for r in played if r["cell"].endswith(":" + c.bank)})
              if not any(r["client"] == c.id and r["cell"].startswith(k + ":") for r in played)]  # fmt: skip
    out += ["", "Вид не проверен у клиента: " + ("; ".join(missed) if missed else "таких нет") + ".", ""]

    out += ["## Где болит", "", "| Вид | Тяжёлых | Мягких | Всего |", "|---|---|---|---|"]
    by_kind: dict[str, Counter[str]] = defaultdict(Counter)
    by_op: dict[str, Counter[str]] = defaultdict(Counter)
    for r in played:
        kind, op, _ = r["cell"].split(":")
        weight = "hard" if r["outcome"] in HARD else "soft" if r["outcome"] in SOFT else "ok"
        by_kind[kind][weight] += 1
        by_op[op][weight] += 1
    for kind, c in sorted(by_kind.items(), key=lambda kv: (-kv[1]["hard"], -kv[1]["soft"])):
        out.append(f"| {grid.kind_of(kind).title} | {c['hard']} | {c['soft']} | {sum(c.values())} |")
    out += ["", "| Операция | Тяжёлых | Мягких | Всего |", "|---|---|---|---|"]
    for op, c in sorted(by_op.items(), key=lambda kv: (-kv[1]["hard"], -kv[1]["soft"])):
        out.append(f"| {_md(grid.op_title(op))} (`{op}`) | {c['hard']} | {c['soft']} | {sum(c.values())} |")

    out += ["", f"## Провалы ({len(failures)})", ""]
    for b in failures:
        r = b.worst
        assert r is not None
        client = next((c.title for c in grid.CLIENTS if c.id == r["client"]), r["client"])
        out.append(f"**{number[b.cell]}. `{b.cell.key}`** · {client} · {grid.OUTCOMES[r['outcome']]}" + (f" · таких вариантов {sum(x['outcome'] != 'passed' for x in b.rows)} из {len(b.rows)}" if len(b.rows) > 1 else ""))
        for t in r["turns"][-3:]:
            out.append(f"- Ч: {_md(_short(t['sent'], 160)) or '(пусто)'} → П[{t['kind']}]: {_md(_short(t['answer'], 190))}")
        out += [f"- что не так: {_md(_short(w, 260))}" for w in r["why"][:2]]
        out.append("")

    reasons = Counter(b.why for b in m.boxes.values() if b.mark == NEVER)
    out += ["## Не бывает: причины", "", *[f"- {why} — клеток {n}" for why, n in reasons.most_common()], ""]
    stopped = [r for r in m.rows if r["outcome"] == "stopped"]
    if stopped:
        out += [f"Остановлено предохранителем: {len(stopped)} — {_short(stopped[0]['why'][0], 160)}", ""]
    return "\n".join(out)


COLORS = {OK: "#1f7a4d", BAD: "#b3261e", WARN: "#b26a00", NEVER: "#d7dbe0", NEAR: "#7f9c8c", EMPTY: "#5b2a86"}


def page(m: Map, mode: str) -> str:
    head = "".join(f"<p>{html.escape(line.replace('**', ''))}</p>" for line in headline(m))
    parts = [
        "<!doctype html><html lang='ru'><meta charset='utf-8'><title>Карта покрытия</title><style>",
        "body{font:14px/1.4 system-ui,sans-serif;margin:24px;color:#1c1f24;background:#fff}table{border-collapse:collapse;margin:8px 0 28px}",
        "th{font-weight:500;text-align:left;vertical-align:bottom;padding:2px 6px;max-width:92px}td{padding:1px 3px}td.n{white-space:nowrap;padding-right:10px}",
        "i{display:inline-block;width:17px;height:17px;border-radius:3px;margin-right:2px;vertical-align:middle}summary{cursor:pointer}</style>",
        f"<h1>Карта покрытия · круг {html.escape(m.name)}</h1><p>{html.escape(mode)}</p>{head}",
        "<p>" + " ".join(f"<i style='background:{c}'></i>{t}" for c, t in ((COLORS[OK], "прошло"), (COLORS[BAD], "ошибка"), (COLORS[WARN], "не по делу, лишний вопрос"),
                                                                         (COLORS[NEVER], "не бывает"), (COLORS[NEAR], "показано парой"), (COLORS[EMPTY], "не сыграно"))) + " · слева банк А, справа банк Б</p>",
    ]  # fmt: skip
    for group, title in grid.GROUPS.items():
        kinds = [k for k in grid.KINDS if k.group == group]
        parts.append(f"<h2>{html.escape(title)}</h2><table><tr><th></th>" + "".join(f"<th>{html.escape(k.title)}</th>" for k in kinds) + "</tr>")
        for op in (grid.NO_OP, *grid.operations()):
            pairs = [[m.boxes[grid.Cell(k.id, op, bank)] for bank in grid.BANKS] for k in kinds]
            if all(b.mark == NEVER for pair in pairs for b in pair):
                continue
            row = "".join("<td>" + "".join(f"<i style='background:{COLORS[b.mark]}' title='{html.escape(_tip(b), quote=True)}'></i>" for b in pair) + "</td>" for pair in pairs)
            parts.append(f"<tr><td class='n'>{html.escape('Без дела' if op == grid.NO_OP else grid.op_title(op))}</td>{row}</tr>")
        parts.append("</table>")
    parts.append("</html>")
    return "".join(parts)


def _tip(b: Box) -> str:
    if b.mark == NEVER:
        return f"{b.cell.key}: не бывает — {b.why}"
    r = b.worst or (b.rows[0] if b.rows else None)
    if r is None:
        return f"{b.cell.key}: не сыграно"
    talk = "\n".join(f"Ч: {_short(t['sent'], 110)}\nП: {_short(t['answer'], 140)}" for t in (r.get("turns") or [])[-2:])
    return f"{b.cell.key} · {r.get('client')} · {grid.OUTCOMES.get(r['outcome'], r['outcome'])}\n{talk}\n" + "\n".join(_short(w, 160) for w in (r.get("why") or [])[:2])


def with_sense(name: str, rows: list[dict[str, Any]]) -> Counter[str]:
    """Мнение судьи здравого смысла — в записи: «нет» делает чистую клетку ответом не по делу. Красное кода остаётся красным."""
    from evals.coverage import run

    seen: Counter[str] = Counter()
    path = run.REPORTS / f"coverage-{name}-sense.jsonl"
    if not path.exists():
        return seen
    from evals.coverage import sense

    opinions = sense.opinions_of(path)
    for r in rows:
        opinion = opinions.get(sense.key_of(r))
        if opinion is None:
            continue
        seen[opinion.verdict] += 1
        code = sense.outcome(r["outcome"], opinion)
        if code != r["outcome"]:
            r["outcome"], r["why"] = code, [f"здравый смысл: {opinion.why}", *(r.get("why") or [])]
    return seen


def write(name: str, *, work: Path = WORK, older: tuple[str, ...] = ()) -> str:
    """Написать карту круга; вернуть первую строку итога. `older` — прежние круги: их записи показаны там, где в этом
    круге клетку не играли (живой круг играет не все), и посчитаны отдельно."""
    from evals.coverage import run

    rows = run.load(name)
    senses = with_sense(name, rows)
    for r in rows:
        r["round"] = name
    have = {(r["cell"], int(r.get("variant") or 0)) for r in rows}
    for past in older:
        extra = [r for r in run.load(past) if (r["cell"], int(r.get("variant") or 0)) not in have]
        senses += with_sense(past, extra)
        for r in extra:
            r["round"] = past
        rows += extra
        have |= {(r["cell"], int(r.get("variant") or 0)) for r in extra}
    live = any(str(r.get("usd") or "0") not in ("0", "0.0000") for r in rows)
    mode = "настоящая модель" if live else "встроенные правила, без модели"
    m = build(name, rows)
    m.senses = senses
    work.mkdir(parents=True, exist_ok=True)
    (work / "COVERAGE.md").write_text(markdown(m, mode) + "\n", encoding="utf-8", newline="\n")
    (work / "coverage.html").write_text(page(m, mode), encoding="utf-8", newline="\n")
    return headline(m)[0].replace("**", "")
