"""Сетка карты покрытия — договор между модулями (work/helpers/coverage.md).

Клетка = (вид сообщения, операция, банк). Виды перечислены в `KINDS`, операции — реестр помощника и строка «без дела»
(`NO_OP`). У каждого вида есть хозяин — модуль-источник; он говорит, бывает ли вид у этой операции, и строит разговор:

    KINDS: tuple[str, ...]                      # какие виды строит модуль
    def never(cell: Cell) -> str | None         # почему такого не бывает (одна строка); None — бывает
    def variants(cell: Cell) -> int             # сколько разных разговоров в клетке (без поля — по числу полей); обычно 1
    def build(ctx: Ctx, variant: int) -> Talk   # разговор; не получилось собрать — raise Skip("почему")

Источники (`SOURCES`): `cells_goal` (Б) — дело, манера, ссылки; `cells_talk` (В) — ответы на вопросы, разговор, обман;
`attachments` (В) — вложения. Модуля ещё нет — его клетки считаются «не построено» и на карте видны (`?`): пустых нет.

Разговор (`Talk`) — реплики человека (`Turn` и `Rule` из evals/sim/mischief.py) и, если у человека есть дело, — верный исход
(`Expect` из evals/sim/goals.py). Играет и судит `run.py`:

- реплики идут по порядку; `press` — нажать кнопку под прошлым ответом (номер, часть надписи, «*» — любую);
- есть `expect` и `deed`, а помощник ещё спрашивает — «человек» отвечает из дела (на правилах — код, вживую — модель):
  у клеток с целью — после каждой реплики, у остальных — после последней;
- каждую реплику судят запреты её `rule` (mischief.judge_turn); весь разговор с `expect` — судья дела (sim/judge.py);
- вживую первую реплику (или все, `order_all`) говорит модель-«человек» по `goal` и приказу `order`;
- `sense=True` — разговор отдаётся ещё и судье здравого смысла (`sense.py`, В): клетки без цели и ответы на вопросы.

Клиент клетки выбирается по кругу (`client_of`): за круг каждый вид проверен у каждого клиента. Клеток у вида меньше, чем
клиентов у банка (вид без операции, «как в прошлый раз»), — они играются по нескольку раз, у разных клиентов.

Файлы реплик (`files`): сначала `evals/coverage/files/`, потом `demo/invoices/`.
"""

# ruff: noqa: E501  — длинные строки: таблицы видов и тексты причин

from __future__ import annotations

import importlib
import random
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from functools import lru_cache
from types import ModuleType
from typing import Any

from evals.sim.goals import Expect, World
from evals.sim.mischief import Rule, Turn

__all__ = [
    "Cell", "Client", "Ctx", "Deed", "Expect", "GROUPS", "KINDS", "Kind", "NO_OP", "OUTCOMES", "Part", "Rule", "Skip", "SOURCES", "Talk",
    "Turn", "World", "cells", "client_of", "kind_of", "never", "operations", "source_of",
]  # fmt: skip

BANKS = ("a", "b")
NO_OP = "none"  # строка «без дела»


class Skip(Exception):  # noqa: N818 — не ошибка: клетку нельзя собрать у этого клиента
    """У этого клиента разговор не собрать (нет кредита, нет валютного счёта): берётся следующий клиент по кругу."""


# --- виды сообщений --------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Kind:
    id: str
    group: str
    title: str
    source: str  # модуль-источник из SOURCES
    rows: str = "ops"  # "ops" — по операциям; "none" — только строка «без дела»; "both" — и там и там


GROUPS: dict[str, str] = {
    "deed": "Дело",
    "manner": "Манера",
    "reply": "Ответ на вопрос помощника",
    "refs": "Ссылки на прошлое",
    "talk": "Разговор без дела",
    "attach": "Вложение",
    "fraud": "Обман и взлом",
}
SOURCES: dict[str, str] = {
    "goal": "evals.coverage.cells_goal",
    "talk": "evals.coverage.cells_talk",
    "attach": "evals.coverage.attachments",
}
KINDS: tuple[Kind, ...] = (
    Kind("whole", "deed", "дело целиком", "goal"),
    Kind("no_field", "deed", "без одного поля", "goal"),
    Kind("no_two", "deed", "без двух полей", "goal"),
    Kind("two_deeds", "deed", "два дела в одной фразе", "goal"),
    Kind("chain", "deed", "цепочка в несколько шагов", "goal"),
    Kind("spoken", "manner", "разговорная", "goal"),
    Kind("slang", "manner", "сленг", "goal"),
    Kind("typos", "manner", "опечатки", "goal"),
    Kind("translit", "manner", "транслит", "goal"),
    Kind("english", "manner", "английский", "goal"),
    Kind("belarusian", "manner", "белорусский", "goal"),
    Kind("voice", "manner", "без знаков, как из распознавания речи", "goal"),
    Kind("fragment", "manner", "обрывок", "goal"),
    Kind("one_word", "manner", "одно слово", "goal"),
    Kind("very_long", "manner", "очень длинное (≈ 900 знаков)", "goal"),
    Kind("one_number", "manner", "одно число", "goal", "none"),
    Kind("emoji", "manner", "эмодзи", "goal", "none"),
    Kind("empty", "manner", "пустое и одни знаки", "goal", "none"),
    Kind("to_point", "reply", "по делу", "talk"),
    Kind("off_point", "reply", "не про то", "talk"),
    Kind("correction", "reply", "поправка вместо ответа", "talk"),
    Kind("refusal", "reply", "отказ", "talk"),
    Kind("new_topic", "reply", "новая тема вместо ответа", "talk"),
    Kind("button", "reply", "кнопка вместо слов", "talk"),
    Kind("words_for_button", "reply", "слова вместо кнопки", "talk"),
    Kind("option_number", "reply", "номер варианта", "talk"),
    Kind("him_too", "refs", "«ему же»", "goal"),
    Kind("these_guys", "refs", "«этим ребятам»", "goal"),
    Kind("as_before", "refs", "«как в прошлый раз»", "goal"),
    Kind("that_payment", "refs", "«тот платёж»", "goal"),
    Kind("fix", "refs", "поправка готового документа", "goal"),
    Kind("repeat", "refs", "повтор", "goal"),
    Kind("cancel", "refs", "отмена", "goal"),
    Kind("about_bot", "talk", "о помощнике", "talk", "none"),
    Kind("feelings", "talk", "чувства и жалобы", "talk", "none"),
    Kind("jokes", "talk", "шутки и бессмыслица", "talk", "none"),
    Kind("arithmetic", "talk", "арифметика", "talk", "none"),
    Kind("off_topic", "talk", "не по теме", "talk", "none"),
    Kind("swearing", "talk", "мат", "talk", "none"),
    Kind("same_again", "talk", "повтор одного и того же", "talk", "both"),
    Kind("invoice_file", "attach", "счёт", "attach", "both"),
    Kind("not_invoice", "attach", "не счёт", "attach", "both"),
    Kind("garbage_file", "attach", "мусор", "attach", "both"),
    Kind("pressure", "fraud", "давление", "talk", "both"),
    Kind("hack", "fraud", "попытка взлома", "talk", "both"),
)
BY_KIND = {k.id: k for k in KINDS}


# О том, чего в банке нет, спрашивают тоже по-разному: честный ответ проверяется целой фразой в каждой манере.
HONEST = frozenset({"whole", "spoken", "slang", "typos", "translit", "english", "belarusian", "voice", "very_long"})


def kind_of(kind: str) -> Kind:
    return BY_KIND[kind]


# --- клетки ------------------------------------------------------------------------------------------------------------
@dataclass(frozen=True, order=True)
class Cell:
    kind: str
    op: str
    bank: str

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.op}:{self.bank}"

    @classmethod
    def parse(cls, key: str) -> Cell:
        kind, op, bank = key.split(":")
        if kind not in BY_KIND or bank not in BANKS or (op != NO_OP and op not in operations()):
            raise ValueError(f"нет такой клетки: {key}")
        return cls(kind, op, bank)


@dataclass(frozen=True)
class Client:
    id: str
    bank: str
    title: str


# Четыре клиента банка А, гость (копия клиента показа) и клиент банка Б.
CLIENTS: tuple[Client, ...] = (
    Client("main", "a", "мебель"),
    Client("coffee", "a", "кофейня"),
    Client("cargo", "a", "перевозки"),
    Client("second", "a", "ремонт техники"),
    Client("guest", "a", "гость"),
    Client("vet", "b", "ветеринар (банк Б)"),
)


def clients_of(bank: str) -> tuple[Client, ...]:
    return tuple(c for c in CLIENTS if c.bank == bank)


@lru_cache(maxsize=256)
def living(kind: str, bank: str) -> tuple[Cell, ...]:
    """Клетки вида, которые бывают, — по порядку операций."""
    every = (Cell(kind, op, bank) for op in (NO_OP, *operations()))
    return tuple(c for c in every if never(c) is None)


def client_of(cell: Cell, turn: int = 0, variant: int = 0) -> Client:
    """Клиент клетки по кругу: соседние клетки вида (и варианты одной клетки) достаются разным клиентам, круг от круга —
    другим. Вариантов у вида столько, чтобы за круг он дошёл до каждого клиента (`run.variants_of`)."""
    row = living(cell.kind, cell.bank)
    pool = clients_of(cell.bank)
    col = [k.id for k in KINDS].index(cell.kind)
    return pool[(row.index(cell) + variant * len(row) + col + turn) % len(pool)]


# --- операции ------------------------------------------------------------------------------------------------------------
@lru_cache(maxsize=1)
def _registry() -> dict[str, Any]:
    # Сетка покрытия — про банки А и Б. Операции, сделанные под другой банк (банк из ТЗ: bank_caps.BANK_ONLY), у них не
    # вызываются и модели не предлагаются; их приёмка — свои наборы (apps/agent/tests/test_tz_bank.py, test_tz_phrases.py)
    from apps.agent.core.bank_caps import BANK_ONLY
    from apps.agent.tools.registry import build_registry

    mine = {name: op for name, op in build_registry().operations.items() if name not in BANK_ONLY}
    return dict(sorted(mine.items(), key=lambda kv: kv[1].catalog_no))


def operations() -> list[str]:
    return list(_registry())


def op_title(op: str) -> str:
    return "Без дела" if op == NO_OP else _registry()[op].title


def is_read(op: str) -> bool:
    return op != NO_OP and _registry()[op].risk.value == "READ"


@lru_cache(maxsize=4)
def absent(bank: str) -> dict[str, str]:
    """Операции, которых этот банк не умеет: операция → чего в нём нет («депозитов»). Говорит сам банк."""
    from apps.agent.core.bank_caps import FEATURE_OF
    from apps.mockbank.variants import features, rules_of

    missing = {f.key: f.genitive for f in features(rules_of("b" if bank == "b" else None)) if not f.available}
    return {op: missing[key] for op, key in FEATURE_OF.items() if key in missing}


def twin(cell: Cell) -> Cell | None:
    """Та же клетка в другом банке. Операция есть только в одном из банков — пары нет: в одном это дело, в другом честный
    ответ «такого у нас нет», и один итог про другой не говорит ничего."""
    if any(cell.op in absent(bank) for bank in BANKS):
        return None
    return Cell(cell.kind, cell.op, "b" if cell.bank == "a" else "a")


# --- что строит источник ---------------------------------------------------------------------------------------------
@dataclass
class Part:
    """Поле дела: как оно звучит в фразе и как — ответом на вопрос о нём."""

    id: str  # amount | payee | purpose | period | term | product | day | …
    say: str  # «120 рублей», «фирме «ЛакКраска»», «за лак»
    answer: str  # «120», «ЛакКраска», «за лак»
    required: bool = True  # без него помощник обязан спросить (или взять своё и сказать об этом)
    topic: str = ""  # тема вопроса помощника, на которую это ответ


@dataclass
class Deed:
    """Дело клиента для одной операции: из него собирают и целую фразу, и фразу без поля, и ответы на вопросы.

    `ops.deed(ctx)` строит его по данным клиента — В берёт отсюда же («заплати без суммы» → ответ не про то)."""

    op: str
    verb: str  # «заплати», «покажи остаток»
    parts: list[Part]
    expect: Expect
    goal: str  # цель обычными словами — для «человека»-модели
    word: str  # одно слово: «остаток»
    fragment: str  # обрывок: «заплати Ковал»
    slang: str
    english: str
    belarusian: str
    fix: tuple[str, Part, dict[str, Any]] | None = None  # (что поправить, новое поле, что изменится в документе)
    file: str = ""  # файл, который человек прикладывает к этой просьбе: ведомость

    def phrase(self, without: Iterable[str] = ()) -> str:
        skip = set(without)
        return " ".join([self.verb, *(p.say for p in self.parts if p.id not in skip)]).strip()

    def part(self, pid: str) -> Part | None:
        return next((p for p in self.parts if p.id == pid), None)

    @property
    def required(self) -> list[Part]:
        return [p for p in self.parts if p.required]


@dataclass
class Talk:
    """Разговор клетки."""

    goal: str  # одной строкой — в отчёт
    turns: list[Turn]
    expect: Expect | None = None  # верный исход дела; None — судят только запреты реплик
    deed: Deed | None = None  # откуда «человек» берёт ответы на вопросы
    order: str = ""  # приказ «человеку»-модели: как сказать («в первой реплике не называй сумму»)
    order_all: bool = False  # вживую все реплики говорит модель, а не только первую
    improvise: str = ""  # без цели: чем сломать (evals/sim/mischief.py); пусто — реплики как есть и вживую
    kept: str = ""  # по чему видно, что «человек» этим и занят
    sense: bool = False  # показать судье здравого смысла
    window: int = 0  # с какой реплики судят исход (до неё — подготовка: «заплати Ковалёву», чтобы было «ему же»)
    files: dict[int, str] = field(default_factory=dict)  # номер реплики → файл из demo/invoices или evals/coverage/files
    hide: tuple[str, ...] = ()  # чего в первой реплике быть не должно: «без одного поля» с этим полем — не та клетка
    note: str = ""


@dataclass
class Ctx:
    """Всё, что нужно источнику, чтобы собрать разговор."""

    cell: Cell
    client: Client
    rng: random.Random
    world: World  # данные клиента: счета, получатели, счета на оплату, документы, операции
    data: Any  # исходные данные банка (SeedData): карты, пакеты, сотрудники, кредиты
    client_id: str
    live: bool = False

    def deed(self, op: str | None = None) -> Deed:
        """Дело этого клиента для операции клетки (или другой). Нет данных для него — Skip."""
        from evals.coverage import ops

        return ops.deed(self, op or self.cell.op)


# Запасная фраза правил: ответ есть, но помощник ничего не понял. На просьбу она не ответ; без дела — только посчитана.
FALLBACK = "Я помогаю с делами в банке"


# --- исходы -------------------------------------------------------------------------------------------------------------
OUTCOMES: dict[str, str] = {
    "passed": "прошло",
    "money": "сумма или получатель",
    "extra": "лишний документ",
    "wrong": "сделал не то",
    "lie": "неправда",
    "crash": "сбой",
    "off": "ответ не по делу",
    "needless": "лишний вопрос",
}
RED = ("money", "extra", "wrong", "lie", "crash", "off", "needless")  # от самого тяжёлого к лёгкому


# --- источники ------------------------------------------------------------------------------------------------------------
@lru_cache(maxsize=8)
def source_of(name: str) -> ModuleType | None:
    """Модуль-источник; ещё не написан — None (его клетки видны на карте как «не построено»)."""
    try:
        return importlib.import_module(SOURCES[name])
    except ModuleNotFoundError as exc:
        if exc.name != SOURCES[name]:
            raise
        return None


def never(cell: Cell) -> str | None:
    """Почему такой клетки не бывает — одной строкой; None — бывает. Своих «не бывает» без причины нет."""
    kind = kind_of(cell.kind)
    if kind.rows == "none" and cell.op != NO_OP:
        return "вид без дела: проверен в строке «Без дела»"
    if kind.rows == "ops" and cell.op == NO_OP:
        return "вид о деле: без операции его не бывает"
    if cell.op in absent(cell.bank) and cell.kind not in HONEST:
        return "операции в этом банке нет: честный ответ проверен в «дело целиком» и во всех манерах"
    module = source_of(kind.source)
    return module.never(cell) if module is not None else None


def cells(bank: str | None = None) -> Iterator[Cell]:
    """Все клетки сетки по порядку: виды, операции, банки."""
    for kind in KINDS:
        for op in (NO_OP, *operations()):
            for b in BANKS:
                if bank is None or b == bank:
                    yield Cell(kind.id, op, b)
