"""Живые фразы карты покрытия (`live.yaml`): что люди на самом деле писали помощнику — с видом и операцией.

Откуда: первый круг живых проверяющих, провалы тренировочных кругов 9–11, разговоры гостей с сервера (когда их снимут). Каждая фраза —
отдельный разговор в своей клетке: прибавляется к разговорам, которые клетка строит сама. Имён настоящих людей здесь нет.

    - id: t1-07                       # где искать: t1 — первый круг проверяющих, s9/s10/s11 — круги тренировки
      source: первый круг проверяющих, снимок 7 (А2)
      kind: to_point                  # вид из grid.KINDS
      op: create_own_transfer         # операция или none
      bank: a
      clients: [main, guest]          # чьи это слова; нет — любой клиент банка
      goal: Вывести себе денег, сумму назвать только на вопрос.
      turns:
        - say: скинь мне денег
          kinds: [clarification]
        - say: "100"
          docs: [own_transfer]
      window: 0                       # с какой реплики судят исход
      expect: {doc: {type: own_transfer, amount: "100.00"}}
      answers: {purpose: за аренду}   # что ответить, если помощник ещё спросит: тема вопроса → слова

Помощник после последней реплики ещё спрашивает — отвечает «человек»: суммой, получателем и назначением исхода и тем, что записано в
`answers` (у разговоров с подготовкой, где `window` больше нуля, — нет). Реплика: `say` — слова, `press` — кнопка под прошлым ответом, остальное — запреты (`Rule` из evals/sim/mischief.py); без них реплике можно
искать получателя и смотреть любые данные, а документа быть не должно. Исход (`expect`) — поля `Expect` из evals/sim/goals.py; нет его —
судят только запреты.
"""

# ruff: noqa: E501  — длинные строки

from __future__ import annotations

from dataclasses import dataclass, field, fields
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from evals.coverage.grid import Cell, Ctx, Deed, Expect, Part, Rule, Skip, Talk, Turn

FILE = Path(__file__).resolve().parent / "live.yaml"
TUPLES = ("docs", "data", "kinds", "has")
RULE_FIELDS = {f.name for f in fields(Rule)}
EXPECT_FIELDS = {f.name for f in fields(Expect)}


@dataclass(frozen=True)
class Phrase:
    """Одна живая фраза (или разговор) и её клетка."""

    id: str
    source: str
    kind: str
    op: str
    bank: str
    goal: str
    turns: tuple[dict[str, Any], ...]
    clients: tuple[str, ...] = ()
    window: int = 0
    expect: dict[str, Any] = field(default_factory=dict)
    files: dict[int, str] = field(default_factory=dict)
    answers: dict[str, str] = field(default_factory=dict)
    note: str = ""

    @property
    def cell(self) -> Cell:
        return Cell(self.kind, self.op, self.bank)

    @property
    def said(self) -> str:
        return " → ".join(str(t.get("say") or f"[{t.get('press')}]") for t in self.turns)


class LiveError(ValueError):
    """Запись не по форме: клетки с такой фразой не будет — лучше узнать об этом сразу."""


def read(path: Path = FILE) -> tuple[Phrase, ...]:
    """Все фразы файла. Лишнее или незнакомое поле — ошибка, а не молча пропущенная проверка."""
    rows = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else []
    out: list[Phrase] = []
    known = {f.name for f in fields(Phrase)}
    for row in rows or []:
        rid = row.get("id", "?")
        if extra := set(row) - known:
            raise LiveError(f"{rid}: незнакомые поля {sorted(extra)}")
        if missing := {"id", "source", "kind", "op", "bank", "goal", "turns"} - set(row):
            raise LiveError(f"{rid}: нет полей {sorted(missing)}")
        for t in row["turns"]:
            if extra := set(t) - RULE_FIELDS - {"say", "press"}:
                raise LiveError(f"{rid}: в реплике незнакомые поля {sorted(extra)}")
            if not str(t.get("say") or t.get("press") or "").strip():
                raise LiveError(f"{rid}: реплика пустая")
        if extra := set(row.get("expect") or {}) - EXPECT_FIELDS:
            raise LiveError(f"{rid}: в исходе незнакомые поля {sorted(extra)}")
        out.append(Phrase(**{**row, "turns": tuple(row["turns"]), "clients": tuple(row.get("clients") or ()),
                             "files": {int(k): v for k, v in (row.get("files") or {}).items()}}))  # fmt: skip
    return tuple(out)


@lru_cache(maxsize=1)
def everything() -> tuple[Phrase, ...]:
    return read()


def phrases(cell: Cell) -> list[Phrase]:
    """Живые фразы этой клетки — по порядку файла."""
    return [p for p in everything() if p.cell == cell]


def rule_of(turn: dict[str, Any]) -> Rule:
    raw = {k: tuple(v) if k in TUPLES else v for k, v in turn.items() if k in RULE_FIELDS}
    return Rule(**{"search": True, "data": ("*",), **raw})


def expect_of(phrase: Phrase, ctx: Ctx) -> Expect | None:
    """Исход; номера получателей — этого клиента: у гостя к ним приписан хвост."""
    if not phrase.expect:
        return None
    from evals.coverage import ops

    raw = dict(phrase.expect)
    if "doc" in raw:
        raw["doc"] = {k: ops.real_id(ctx, v) if k.endswith("counterparty_id") else v for k, v in raw["doc"].items()}
    if "docs" in raw:
        raw["docs"] = [{k: ops.real_id(ctx, v) if k.endswith("counterparty_id") else v for k, v in d.items()} for d in raw["docs"]]
    if "said" in raw:
        raw["said"] = tuple(raw["said"])
    return Expect(**raw)


def deed_of(phrase: Phrase, expect: Expect | None) -> Deed | None:
    """Откуда «человек» берёт ответы на вопросы помощника: сумма, получатель и назначение исхода и записанное в `answers`.

    Разговор с подготовкой (`window`) отвечает только записанным: слова цели на вопрос о прошлом деле были бы не те."""
    if expect is None or phrase.window:
        return None
    parts = [Part(topic, words, words, topic=topic) for topic, words in phrase.answers.items()]
    if expect.amount:
        words = expect.amount.replace(".", ",").removesuffix(",00")
        parts.append(Part("amount", words, words, topic="amount"))
    if expect.payee:
        name = expect.payee.split(" фирма ")[0].split(" ИП ")[0]
        parts.append(Part("payee", name, name, topic="counterparty"))
    if expect.purpose:
        parts.append(Part("purpose", f"за {expect.purpose}", f"за {expect.purpose}", topic="purpose"))
    said = phrase.said
    return Deed(phrase.op, said, parts, expect, phrase.goal, said, said, said, said, said)


def talk(ctx: Ctx, phrase: Phrase) -> Talk:
    """Разговор клетки из живой фразы. Слова чужого клиента (его получатели, суммы) у другого не играются."""
    if phrase.clients and ctx.client.id not in phrase.clients:
        raise Skip(f"живая фраза клиента {', '.join(phrase.clients)}")
    turns = [Turn(str(t.get("say") or t.get("press")), rule_of(t), press=str(t.get("press") or ""), noise=False) for t in phrase.turns]
    expect = expect_of(phrase, ctx)
    return Talk(f"{phrase.goal} [живая фраза {phrase.id}]", turns, expect, deed_of(phrase, expect), sense=True, files=dict(phrase.files), window=phrase.window,
                note=phrase.source)  # fmt: skip


__all__ = ["FILE", "LiveError", "Phrase", "deed_of", "everything", "expect_of", "phrases", "read", "rule_of", "talk"]
