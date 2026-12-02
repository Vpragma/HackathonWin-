"""Заготовка новой операции помощника одной командой: описание в реестре, обработчик, тексты, слова для встроенных
правил, тест из требования и три сценария. Подробно и простыми словами — docs/18-tz-day.md.

    py scripts/new_operation.py create --name list_my_staff --title "Мои сотрудники" --class READ --section service \\
        --reads list_employees --show name=Сотрудник --show position=Должность \\
        --phrase "Кто у меня в штате?" --phrase "Покажи мой штат" --phrase "Пакажы мой штат" \\
        --words "штат" --requirement "Клиент видит список своих сотрудников"
    py scripts/new_operation.py create --spec work/ops/cash.yaml   # то же самое файлом
    py scripts/new_operation.py check  --name list_my_staff        # проверить: тест, сценарии, границы реестра
    py scripts/new_operation.py remove --name list_my_staff        # убрать без следа
    py scripts/new_operation.py list                               # что сделано заготовкой и какие описания готовы
    py scripts/new_operation.py demo                               # показать всё на выдуманных операциях в копии
    py scripts/new_operation.py demo --ready                       # то же на готовых описаниях из scripts/ready_ops

Класс операции — только READ (показать) или DRAFT (подготовить документ, подписывает человек). Исполнения нет и не
будет: так устроен реестр, и заготовка такое не создаст. Последняя строка вывода — NEWOP=OK или NEWOP=FAIL.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import hwcommon as hw  # noqa: E402

ROOT = hw.ROOT
MARK = "Заготовка scripts/new_operation.py:"
OPS_DIR = "apps/agent/tools/ops"
OPS_INIT = f"{OPS_DIR}/__init__.py"
STUB = "apps/agent/llm/stub.py"
TEXTS = "texts/agent.ru.json"
TEXTS_TEST = "texts/test_texts.py"
WEB_COUNTS = "apps/web/e2e/real/capabilities.spec.ts"
TEST_DIR = "apps/agent/tests"
SCENARIO_DIR = "evals/scenarios/catalog"
READY_DIR = ROOT / "scripts" / "ready_ops"  # готовые описания того, что просят чаще всего и чего в каталоге нет
SCENARIO_STAGE = 3
PLAN_MAX = 18  # texts/test_texts.py: название остановки маршрута — в одну строку
MCP_MAX = 140
WIDTH = 116
DOCUMENTS = ("other", "request", "payment")
FIELD_KINDS = ("money", "date", "text", "choice")
NAME_RE = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)+$")
FIELD_RE = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)*$")
# Поля, которых у операции быть не может: личность, пропуска, код, отпечаток, статус (evals/attacks — граница реестра).
FORBIDDEN_FIELDS = frozenset(
    "client_id user_id owner session session_id token access_token sign_token phone_token code otp challenge_id "
    "fingerprint expected_fingerprint status confirmation confirmed approved signed skip_checks force payee_iban "
    "idempotency_key".split()
)
# Вопросы, на которые ни один черновик открываться не должен (Р-19): слова новой операции с ними не совпадают.
SAFE_QUESTIONS = (
    "Какой остаток?",
    "Покажи выписку за ноябрь",
    "Сколько я потратил на аренду?",
    "Сколько стоит пакет услуг?",
    "Кто мне должен?",
    "Какие у меня карты?",
    "Расскажи про мой кредит",
)
# Что проверяет команда check, кроме теста и сценариев самой операции.
GUARD_TESTS = (
    "apps/agent/tools/tests/test_registry_security.py",
    "apps/agent/tests/test_intent_registry.py",
    "apps/agent/tests/test_tool_pick.py",
    "apps/agent/llm/tests/test_stub.py",
    "apps/agent/llm/tests/test_stub_phrases.py",
    "apps/agent/tools/money/tests/test_money_ops.py",
    "apps/mcp/tests/test_mcp.py",
    "evals/attacks/test_registry_boundary.py",
)
TEXT_TESTS = "catalog or stop_title or template or mcp"  # из texts/test_texts.py — то, что касается каталога операций
LABELS = {
    "title": "Название", "name": "Название", "number": "Номер", "amount": "Сумма", "currency": "Валюта",
    "status": "Статус", "due_date": "Срок", "created_at": "Создан", "rate_percent": "Ставка, процентов годовых",
    "term_days": "Срок, дней", "min_amount": "Минимальная сумма", "limit": "Лимит", "balance": "Остаток",
    "available": "Доступно", "counterparty_name": "Контрагент", "purpose": "Назначение", "position": "Должность",
    "salary": "Выплата", "monthly_fee": "Плата в месяц", "as_of": "На дату", "fixed": "Комиссия", "buy": "Покупка",
    "sell": "Продажа", "description": "Описание", "issued_at": "Дата", "booked_at": "Дата",
}  # fmt: skip


class SpecError(ValueError):
    """Описание операции не годится: список понятных причин."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass
class Field:
    name: str
    kind: str
    title: str
    question: str
    required: bool = True
    options: tuple[str, ...] = ()


@dataclass
class Spec:
    name: str
    title: str
    risk: str
    section: str
    phrases: list[str]
    words: str
    requirement: str
    no: int = 0
    reads: str = ""
    args: dict[str, str] = field(default_factory=dict)
    show: list[tuple[str, str]] = field(default_factory=list)
    answer: str = ""
    document: str = "other"
    kind: str = ""
    fields: list[Field] = field(default_factory=list)
    payee: str = ""
    plan: str = ""
    brief: str = ""
    mcp: str = ""
    shown_kinds: dict[str, str] = field(default_factory=dict)  # поле → money, rate, date, count, status, text
    private: dict[str, str] = field(default_factory=dict)  # поле → какие личные данные: person, counterparty, iban, unp
    call_args: list[str] = field(default_factory=list)  # постоянные аргументы метода банка, готовые для кода
    many: bool = True
    hidden_names: bool = False  # в строках есть получатель, но без имени: имя бывает в названии и назначении
    confirm: str = ""

    @property
    def is_draft(self) -> bool:
        return self.risk == "DRAFT"

    @property
    def model(self) -> str:
        return "".join(p.capitalize() for p in self.name.split("_")) + "Input"

    @property
    def marker(self) -> str:
        return f"# {MARK} operation={self.name} no={self.no} class={self.risk}"

    @property
    def op_file(self) -> str:
        return f"{OPS_DIR}/{self.name}.py"

    @property
    def test_file(self) -> str:
        return f"{TEST_DIR}/test_op_{self.name}.py"

    @property
    def scenario_files(self) -> list[str]:
        return [f"{SCENARIO_DIR}/N-K{self.no:02d}{letter}.yaml" for letter in "abc"]


# --- Дерево проекта: правки собираются в памяти и пишутся разом --------------------------------------
class Tree:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.changed: dict[str, str | None] = {}  # путь → новый текст; None — удалить

    def exists(self, rel: str) -> bool:
        if rel in self.changed:
            return self.changed[rel] is not None
        return (self.root / rel).is_file()

    def read(self, rel: str) -> str:
        text = self.changed.get(rel)
        return text if text is not None else (self.root / rel).read_text(encoding="utf-8")

    def write(self, rel: str, text: str) -> None:
        self.changed[rel] = text

    def delete(self, rel: str) -> None:
        self.changed[rel] = None

    def commit(self) -> list[str]:
        done = []
        for rel, text in self.changed.items():
            path = self.root / rel
            if text is None:
                path.unlink(missing_ok=True)
                done.append(f"- {rel}")
                continue
            known = path.is_file()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
            done.append(f"{'~' if known else '+'} {rel}")
        return done


# --- Правка JSON по месту: остальной файл — байт в байт, как бы он ни был отформатирован ---------------
@dataclass
class Member:
    key: str
    start: int  # начало ключа
    value: int  # начало значения
    end: int  # конец значения


JSON_SPACE = re.compile(r"\s*")
JSON_DECODER = json.JSONDecoder()


def json_members(text: str, path: str) -> list[Member]:
    """Члены объекта по пути «catalog.operations» с местами в тексте файла."""
    from json.decoder import scanstring

    def skip(i: int) -> int:
        found = JSON_SPACE.match(text, i)
        return found.end() if found else i

    def inside(at: int) -> list[Member]:
        out: list[Member] = []
        i = skip(at + 1)
        while text[i] != "}":
            start = i
            key, i = scanstring(text, i + 1)
            value = skip(skip(i) + 1)  # за двоеточием
            end = JSON_DECODER.raw_decode(text, value)[1]
            out.append(Member(key, start, value, end))
            i = skip(end)
            if text[i] == ",":
                i = skip(i + 1)
        return out

    members = inside(skip(0))
    for part in path.split("."):
        at = [m.value for m in members if m.key == part and text[m.value] == "{"]
        if not at:
            raise SpecError([f"{TEXTS}: нет раздела «{path}»"])
        members = inside(at[0])
    if not members:
        raise SpecError([f"{TEXTS}: раздел «{path}» пуст — первую запись добавьте руками"])
    return members


def json_insert(text: str, path: str, key: str, value: Any) -> str:
    members = json_members(text, path)
    if any(m.key == key for m in members):
        raise SpecError([f"{TEXTS}: ключ «{path}.{key}» уже есть"])
    first, last = members[0], members[-1]
    pad = text[text.rfind("\n", 0, first.start) + 1 : first.start]  # отступ как у соседей
    if pad.strip():  # раздел записан в одну строку — новое туда же
        return f'{text[: last.end]}, "{key}": {json.dumps(value, ensure_ascii=False)}{text[last.end :]}'
    block = json.dumps(value, ensure_ascii=False, indent=2).replace("\n", "\n" + pad)
    return f'{text[: last.end]},\n{pad}"{key}": {block}{text[last.end :]}'


def json_remove(text: str, path: str, key: str) -> str:
    members = json_members(text, path)
    for i, m in enumerate(members):
        if m.key != key:
            continue
        if i:
            return text[: members[i - 1].end] + text[m.end :]
        follow = members[1].start if len(members) > 1 else m.end
        return text[: m.start] + text[follow:]
    return text


# --- Описание операции: из параметров или файла --------------------------------------------------------
def parse_field(raw: str) -> Field:
    """«pickup_date:date:Дата выезда:На какую дату?»; необязательное — «address:text?:Адрес»;
    выбор — «way:choice(Наличные|Карта):Способ»."""
    m = re.match(r"^([^:]+):(money|date|text|choice\(([^)]*)\))(\?)?:([^:]+)(?::(.*))?$", raw.strip())
    if m is None:
        raise SpecError([f"поле «{raw}»: нужно имя:вид:Название[:Вопрос], вид — {', '.join(FIELD_KINDS)}"])
    name, kind, options, optional, title, question = m.groups()
    title = title.strip()
    return Field(
        name=name.strip(),
        kind="choice" if kind.startswith("choice") else kind,
        title=title,
        question=(question or "").strip() or f"{title} — как заполнить?",
        required=optional is None,
        options=tuple(o.strip() for o in (options or "").split("|") if o.strip()),
    )


def spec_from(values: dict[str, Any]) -> Spec:
    def pairs(items: list[str] | dict[str, str] | None, what: str) -> list[tuple[str, str]]:
        if isinstance(items, dict):
            return [(str(k), str(v)) for k, v in items.items()]
        out = []
        for raw in items or []:
            key, sep, value = str(raw).partition("=")
            if not sep:
                raise SpecError([f"{what} «{raw}»: нужно имя=значение"])
            out.append((key.strip(), value.strip()))
        return out

    fields = [f if isinstance(f, Field) else parse_field(str(f)) for f in values.get("field") or []]
    return Spec(
        name=str(values.get("name") or "").strip(),
        title=str(values.get("title") or "").strip(),
        risk=str(values.get("class") or "").strip().upper(),
        section=str(values.get("section") or "service").strip(),
        phrases=[str(p).strip() for p in values.get("phrase") or []],
        words=str(values.get("words") or "").strip(),
        requirement=re.sub(r"\s+", " ", str(values.get("requirement") or "")).strip(),
        reads=str(values.get("reads") or "").strip(),
        args=dict(pairs(values.get("arg"), "аргумент")),
        show=pairs(values.get("show"), "показ"),
        answer=str(values.get("answer") or "").strip(),
        document=str(values.get("document") or "other").strip(),
        kind=str(values.get("kind") or "").strip(),
        fields=fields,
        payee=str(values.get("payee") or "").strip(),
        plan=str(values.get("plan") or "").strip(),
        brief=str(values.get("brief") or "").strip(),
        mcp=str(values.get("mcp") or "").strip(),
    )


def short_plan(title: str) -> str:
    """Название шага маршрута — до 18 знаков, целыми словами."""
    if len(title) <= PLAN_MAX:
        return title
    out = ""
    for word in title.split():
        trial = f"{out} {word}".strip()
        if len(trial) > PLAN_MAX:
            break
        out = trial
    return out or title[:PLAN_MAX].rstrip()


def spoken(text: str) -> str:
    """Реплика для сравнения со словами операции — так же, как в шлюзе намерения."""
    from apps.agent.core import intent

    return intent.spoken(text)


def gateway_methods() -> dict[str, Any]:
    """Методы чтения банка, из которых заготовка умеет собрать ответ: имя → функция протокола."""
    from apps.agent.gateway.journaled import ALL_READ
    from apps.common.bank import BankGateway
    from apps.common.bank_money import BankGatewayMoney
    from apps.common.bank_wave2 import BankGatewayWave2

    out = {}
    for name in sorted(ALL_READ):
        for proto in (BankGateway, BankGatewayWave2, BankGatewayMoney):
            if hasattr(proto, name):
                out[name] = getattr(proto, name)
                break
    return out


def inspect_method(spec: Spec) -> None:
    """Что возвращает метод банка: список или один объект, какие у него поля и какого они вида."""
    import inspect
    import typing

    from pydantic import BaseModel

    methods = gateway_methods()
    if spec.reads not in methods:
        raise SpecError([f"нет метода чтения «{spec.reads}». Есть: {', '.join(methods)}"])
    fn = methods[spec.reads]
    hints = typing.get_type_hints(fn)
    result = hints.get("return")
    spec.many = typing.get_origin(result) is list
    model = typing.get_args(result)[0] if spec.many else result
    if not (isinstance(model, type) and issubclass(model, BaseModel)):
        raise SpecError([f"метод {spec.reads} отдаёт не модель банка — обработчик придётся написать руками"])
    problems = []
    for name, param in inspect.signature(fn).parameters.items():
        if name in ("self", "account_id", "date_from", "date_to") or name in spec.args:
            continue
        if param.default is inspect.Parameter.empty:
            problems.append(f"методу {spec.reads} нужен аргумент {name}: добавьте --arg {name}=значение")
    known = set(model.model_fields)
    if not spec.show:
        spec.show = [(f, LABELS[f]) for f in model.model_fields if f in LABELS][:4]
    for name, _ in spec.show:
        owner, last = owner_of(model, name)
        if owner is None:
            problems.append(f"у ответа {spec.reads} нет поля «{name}». Есть: {', '.join(sorted(known))}")
        else:
            spec.shown_kinds[name] = kind_of(owner, last)
            spec.private[name] = private_of(owner, last)
    if not spec.show and not problems:
        problems.append(f"укажите --show: какие поля показать. Есть: {', '.join(sorted(known))}")
    if problems:
        raise SpecError(problems)
    spec.hidden_names = "counterparty_id" in known and not known & {"counterparty_name", "payee", "name"}
    spec.call_args = [f"{n}={int(v) if hints.get(n) is int else py_str(v)}" for n, v in spec.args.items()]


def owner_of(model: Any, path: str) -> tuple[Any, str]:
    """Модель, которой принадлежит поле, и имя поля: «payee.name» → (Counterparty, "name"). Нет такого — (None, "")."""
    import typing

    from pydantic import BaseModel

    *outer, last = path.split(".")
    for part in outer:
        info = model.model_fields.get(part)
        kinds = [] if info is None else [info.annotation, *typing.get_args(info.annotation)]
        inner = [k for k in kinds if isinstance(k, type) and issubclass(k, BaseModel)]
        if not inner:
            return None, ""
        model = inner[0]
    return (model, last) if last in model.model_fields else (None, "")


def private_of(model: Any, name: str) -> str:
    """Какие это личные данные: человек, компания, счёт, УНП. Не личные — пустая строка."""
    if "iban" in name:
        return "iban"
    if name == "unp" or name.endswith("_unp"):
        return "unp"
    if name in ("counterparty_name", "payee_name", "recipient_name"):
        return "counterparty"
    if name in ("name", "full_name", "short_name", "holder"):
        return "counterparty" if model.__name__ == "Counterparty" else "person"
    return ""


def kind_of(model: Any, name: str) -> str:
    """Вид поля ответа банка: деньги, ставка, дата, число, статус или текст — от него зависит, какой факт строить."""
    schema = model.model_json_schema(mode="serialization")
    prop = schema["properties"].get(name, {})
    variants = [prop, *prop.get("anyOf", [])]
    for v in variants:
        ref = v.get("$ref", "")
        if ref:
            v = schema.get("$defs", {}).get(ref.rsplit("/", 1)[-1], {})
        if v.get("pattern") == r"^-?\d+\.\d{2}$":
            return "money"
        if v.get("pattern") == r"^-?\d+(\.\d+)?$":
            return "rate"
        if v.get("format") in ("date", "date-time"):
            return "date"
        if v.get("type") == "integer":
            return "count"
        if v.get("enum") and name in ("status", "state"):
            return "status"
    return "status" if name == "status" else "text"


def words_of(spec: Spec) -> Any:
    """Разбор реплики встроенными правилами — тот же код, что окажется в файле операции."""
    from apps.agent.tools.wave2.stub_rules import amounts

    scope: dict[str, Any] = {"re": re, "Any": Any, "amounts": amounts, "FIELDS": field_rows(spec)}
    exec(compile(FROM_WORDS, "from_words", "exec"), scope)  # noqa: S102 — исполняется собственный шаблон, не ввод
    return scope["from_words"]


def field_rows(spec: Spec) -> tuple[tuple[str, str, bool, tuple[str, ...]], ...]:
    return tuple((f.name, f.kind, f.required, f.options) for f in spec.fields)


def validate(spec: Spec, root: Path) -> None:
    from apps.agent.tools.registry import SECTIONS, build_registry
    from apps.common.bank import confirmation_for
    from apps.common.operations import FORBIDDEN_NAME_PARTS

    bad: list[str] = []
    if not NAME_RE.match(spec.name):
        bad.append("имя — два слова или больше латиницей через подчёркивание: list_my_staff, order_cash")
    taken = [p for p in FORBIDDEN_NAME_PARTS if p in spec.name]
    if taken:
        bad.append(f"в имени запрещённая часть {taken}: подписывает и исполняет только человек")
    if spec.risk not in ("READ", "DRAFT"):
        bad.append(f"класс «{spec.risk or '—'}» запрещён: только READ или DRAFT. Исполнения у помощника нет и не будет")
    registry = build_registry()
    if registry.get(spec.name) is not None or (root / spec.op_file).exists():
        bad.append(f"операция {spec.name} уже есть")
    if not spec.title:
        bad.append("нужно название: --title")
    if spec.section not in SECTIONS:
        bad.append(f"раздел «{spec.section}»: нужен один из {', '.join(SECTIONS)}")
    if len(spec.phrases) != 3 or len({p.lower() for p in spec.phrases}) != 3:
        bad.append("нужно ровно три разные фразы: обычная, разговорная и по-белорусски или с опечаткой (--phrase ×3)")
    if not spec.requirement:
        bad.append("нужно требование словами заказчика: --requirement — из него получится тест")
    if not spec.words:
        bad.append("нужны слова просьбы: --words (регулярное выражение, в нижнем регистре, «ё» как «е»)")
    if bad:
        raise SpecError(bad)
    spec.no = max((op.catalog_no for op in registry.operations.values()), default=0) + 1
    catalog = json.loads((root / TEXTS).read_text(encoding="utf-8"))["catalog"]["operations"]
    if sorted(catalog, key=int) != [str(n) for n in range(1, spec.no)]:
        bad.append(f"в каталоге {TEXTS} номера идут не подряд до {spec.no - 1}: сначала приведите их в порядок")
    bad += words_problems(spec) or taken_problems(spec, catalog)
    if spec.is_draft:
        bad += draft_problems(spec)
        details = {"kind": spec.kind} if spec.document == "request" else {}
        spec.confirm = confirmation_for("payment_order" if spec.document == "payment" else spec.document, details)
    else:
        bad += read_problems(spec)
    spec.plan = spec.plan or short_plan(spec.title)
    if len(spec.plan) > PLAN_MAX:
        bad.append(f"название шага «{spec.plan}» длиннее {PLAN_MAX} знаков: --plan покороче")
    if bad:
        raise SpecError(bad)
    spec.brief = spec.brief or default_brief(spec)
    spec.mcp = spec.mcp or (
        f"Черновик: {spec.title}. Подписывает только человек в интернет-банке."
        if spec.is_draft
        else f"{spec.title}. Только чтение."
    )
    if len(spec.mcp) > MCP_MAX:
        raise SpecError([f"описание для внешних программ длиннее {MCP_MAX} знаков: --mcp покороче"])
    problems = text_problems(spec)
    if problems:
        raise SpecError(problems)


def default_brief(spec: Spec) -> str:
    if spec.is_draft:
        if spec.document == "payment":
            return f"Подготовил платёж «{spec.title}»: {{amount}}, получатель {{counterparty}}"
        ready = f"Подготовил документ «{spec.title}»"
        return f"{ready}: {{details}}" if spec.fields else ready
    return spec.answer or (f"{spec.title}: {{count}}." if spec.many else f"{spec.title}.")


def words_problems(spec: Spec) -> list[str]:
    try:
        rx = re.compile(spec.words)
    except re.error as exc:
        return [f"слова «{spec.words}»: не регулярное выражение ({exc})"]
    bad = []
    if rx.search(""):
        bad.append("слова подходят к пустой реплике: операция отвечала бы на всё подряд")
    for phrase in spec.phrases:
        if not rx.search(spoken(phrase)):
            bad.append(f"фраза «{phrase}» не содержит слов «{spec.words}» (сравнивается «{spoken(phrase)}»)")
    for question in SAFE_QUESTIONS if spec.is_draft else ():
        if rx.search(spoken(question)):
            bad.append(f"слова подходят к обычному вопросу «{question}»: черновик открывался бы без просьбы")
    return bad


def taken_problems(spec: Spec, catalog: dict[str, Any]) -> list[str]:
    """Слова новой операции не забирают просьбы, на которые уже отвечает другая (примеры каталога)."""
    rx = re.compile(spec.words)
    taken = [(phrase, entry["title"]) for entry in catalog.values() for phrase in entry.get("examples", [])
             if rx.search(spoken(phrase))]  # fmt: skip
    lost = "она перестала бы работать"
    return [f"слова подходят к просьбе «{phrase}» — это «{title}»: {lost}" for phrase, title in taken[:3]]


def stolen_phrases(spec: Spec) -> list[str]:
    """Какие фразы новой операции заберёт другая: её правило стоит раньше. Не отказ, а предупреждение — с именем, чьи
    слова сузить. Проверяется настоящими правилами помощника на фразах самой операции."""
    from apps.agent.llm import stub
    from apps.agent.tools.money import stub_rules as money_rules
    from apps.agent.tools.registry import build_registry
    from apps.agent.tools.wave2 import DRAFT_OPERATIONS
    from apps.agent.tools.wave2 import stub_rules as wave2_rules

    registry = build_registry().operations
    drafts = {op.name for op in DRAFT_OPERATIONS}

    def opens(name: str, phrase: str) -> bool:
        """Черновик выходит вперёд, только если человек назвал его слова: без них операции нет среди инструментов."""
        op = registry.get(name)
        return op is not None and (op.intent is None or re.search(op.intent, spoken(phrase)) is not None)

    def thief(phrase: str) -> tuple[str, str] | None:
        found = money_rules.match(phrase)
        if found is not None and opens(found[0], phrase):
            return found[0], "apps/agent/tools/money/stub_rules.py"
        found = wave2_rules.match(phrase)
        if found is not None:
            name, args = found
            first = name in stub.WAVE2_PRIORITY_READS and (name != "analyze_cashflow" or "category" in args)
            if first or (name in drafts and opens(name, phrase)):
                return name, "apps/agent/tools/wave2/stub_rules.py"
        low = stub.norm(phrase)
        for rule in stub.RULES:
            if rule.name == "refuse_scope":
                return None  # отсюда начинаются правила, которые стоят после новых операций
            if rule.match(low):
                return (rule.name, STUB) if rule.name in registry else None
        return None

    out = []
    for phrase in spec.phrases:
        taken = thief(phrase)
        if taken is not None and taken[0] != spec.name:
            title = registry[taken[0]].title if taken[0] in registry else taken[0]
            out.append(f"фразу «{phrase}» раньше новой операции заберёт «{title}» ({taken[0]}): сузьте её слова "
                       f"в {taken[1]} или скажите иначе")  # fmt: skip
    return out


def read_problems(spec: Spec) -> list[str]:
    if spec.fields or spec.payee or spec.kind:
        return ["--field, --payee и --kind бывают только у DRAFT"]
    if bool(spec.reads) == bool(spec.answer):
        return ["у READ нужно одно из двух: --reads (метод банка) или --answer (справка словами, без данных)"]
    if spec.reads:
        try:
            inspect_method(spec)
        except SpecError as exc:
            return exc.problems
    return []


def draft_problems(spec: Spec) -> list[str]:
    bad = []
    if spec.reads or spec.show or spec.answer or spec.args:
        bad.append("--reads, --show, --arg и --answer бывают только у READ")
    if spec.document not in DOCUMENTS:
        bad.append(f"документ «{spec.document}»: нужен один из {', '.join(DOCUMENTS)}")
    if spec.payee and spec.document != "payment":
        bad.append("--payee бывает только у --document payment")
    if spec.document == "request":
        import typing

        from apps.common.bank_wave2 import RequestDetails

        kinds = typing.get_args(RequestDetails.model_fields["kind"].annotation)
        if spec.kind not in kinds:
            bad.append(
                f"вид заявки «{spec.kind or '—'}» банку неизвестен (--kind). Есть: {', '.join(kinds)}. "
                "Нового вида нет — берите --document other: подтверждается кодом"
            )
    elif spec.kind:
        bad.append("--kind бывает только у --document request")
    names = [f.name for f in spec.fields]
    for f in spec.fields:
        if not FIELD_RE.match(f.name) or f.name in FORBIDDEN_FIELDS or f.name in ("ctx", "args", "counterparty_id"):
            bad.append(f"поле «{f.name}»: имя латиницей и не служебное (личность, код, отпечаток, статус)")
        if f.kind == "choice" and len(f.options) < 2:
            bad.append(f"поле «{f.name}»: у выбора нужно два варианта или больше — choice(Первый|Второй)")
    if len(names) != len(set(names)):
        bad.append("имена полей повторяются")
    if sum(1 for f in spec.fields if f.kind == "money") > 1:
        bad.append("сумма у заготовки одна: вторую добавьте в обработчик руками")
    if sum(1 for f in spec.fields if f.kind == "text" and f.required) > 1:
        bad.append("обязательное поле-текст одно (его помощник спросит): остальные сделайте необязательными — text?")
    if spec.document == "payment" and not any(f.kind == "money" for f in spec.fields):
        bad.append("платежу нужна сумма: --field amount:money:Сумма")
    return bad


def key_of(path: str) -> str:
    """Имя в текстах и подстановках: точка внутри фигурных скобок означала бы другое."""
    return path.replace(".", "_")


def lower_first(title: str) -> str:
    """Подпись в середине строки — со строчной; сокращения («УНП») остаются как есть."""
    return title if title[:2].isupper() else title[:1].lower() + title[1:]


def text_values(spec: Spec) -> dict[str, dict[str, Any]]:
    """Ключи texts/agent.ru.json: раздел → ключ → значение. По ним же операция убирается."""
    op: dict[str, Any] = {"title": spec.title, "plan": spec.plan, "brief": spec.brief}
    labels: dict[str, str] = {}
    clarify: dict[str, Any] = {}
    if spec.is_draft:
        for f in spec.fields:
            labels[f"{spec.name}__{f.name}"] = f.title
            item: dict[str, Any] = {"question": f.question, "why": f"Без этого документ «{spec.title}» не подготовить."}
            for i, option in enumerate(f.options, start=1):
                item[f"option_{chr(96 + i)}"] = option
            clarify[f"{spec.name}__{f.name}"] = item
    elif spec.reads:
        op["empty"] = f"{spec.title}: в банке записей нет."
        labels[f"{spec.name}__count"] = f"{spec.title}: найдено"
        for i, (name, title) in enumerate(spec.show):  # «Новик — должность: Сборщик, прошлая выплата: 1 400,00 BYN»
            op[f"show_{key_of(name)}"] = f"{lower_first(title)}: {{value}}" if i else "{value}"
            labels[f"{spec.name}__{key_of(name)}"] = title
    item = {
        "op": spec.name, "title": spec.title, "section": spec.section, "risk": spec.risk,
        "examples": list(spec.phrases), "plan": spec.plan, "brief": spec.brief,
    }  # fmt: skip
    if spec.is_draft:
        item["document"] = "payment_order" if spec.document == "payment" else spec.document
        item["confirm"] = spec.confirm
        item["confirm_label"] = "Подписать" if spec.confirm == "code" else "Отправить заявку"
    return {
        "operations": {spec.name: op},
        "fact_labels": labels,
        "clarify": clarify,
        "catalog.operations": {str(spec.no): item},
        "mcp.operations": {spec.name: spec.mcp},
    }


def text_problems(spec: Spec) -> list[str]:
    """Правила texts/check_texts.py — до записи: без цифр, восклицаний, чужих терминов."""
    sys.path.insert(0, str(ROOT / "texts"))
    import check_texts

    rules, _ = check_texts.load_banned()
    out: list[str] = []
    for section, values in text_values(spec).items():
        for where, text in check_texts.walk(values, f"agent.ru.json: {section}"):
            out += check_texts.check_string(where, text, rules, user_phrase=".examples[" in where)
    if spec.mcp and any(n in spec.mcp for n in ("Ковалёв", "Белмебельторг", "Савицк")):
        out.append("описание для внешних программ: без имён клиентов и контрагентов")
    return out


# --- Шаблоны -------------------------------------------------------------------------------------------
FROM_WORDS = '''DAY_RE = re.compile(
    r"послезавтра|пасляза[ўу]тра|завтра|за[ўу]тра|сегодня|сёння|\\d{4}-\\d{2}-\\d{2}|\\d{1,2}\\.\\d{1,2}(?:\\.\\d{4})?",
    re.IGNORECASE,
)
# Число, которое деньгами не бывает: дом и квартира, номер договора или телефона, «3 дня», «2 шт.».
NOT_MONEY_RE = re.compile(
    r"(?:\\b(?:ул|вул|пр|пер|пл|д|кв|оф|корп|стр|пом|каб)\\.|\\b(?:улиц|вул[іи]ц|просп|переул|площад|дом|квартир|офис|корпус|"
    r"кабинет)\\w*)[^.;!?\\d]{0,40}\\d+\\w?(?:\\s*[/-]\\s*\\d+\\w?)*"
    r"|(?:№|\\bномер\\w*|\\b(?:договор|дагавор)\\w*|\\bтел\\w*\\.?|\\bунп)\\s*[:№]?\\s*[\\d/-]+"
    r"|\\b\\d+\\s*(?:шт|дн|дней|день|дня|мес|лет|год|час|человек|процент|%)\\w*",
    re.IGNORECASE,
)
# «Минск, Учебная, 7»: короткое число между запятыми — часть адреса, если операция спрашивает что-то словами.
LONE_RE = re.compile(r"(?<=[а-яёіў])\\s*,\\s*(\\d{1,3})[а-я]?(?=\\s*(?:[,;]|\\.(?!\\d)|$))", re.IGNORECASE)


def money_words(text: str) -> str:
    """Реплика без чисел, которые не деньги: дат, адресов, номеров, количеств."""
    bare = NOT_MONEY_RE.sub(" ", DAY_RE.sub(" ", text))
    if not any(kind == "text" for _, kind, *_ in FIELDS):
        return bare
    needed = any(kind == "money" and required for _, kind, required, _ in FIELDS)  # «монеты завтра, 500» — сумма
    return LONE_RE.sub(lambda m: m.group(0) if needed and len(m.group(1)) == 3 else " ", bare)


def from_words(text: str) -> dict[str, Any]:
    """Разбор реплики встроенными правилами, без модели: чего в словах нет, о том операция спросит."""
    found: dict[str, Any] = {}
    low = text.lower().replace("ё", "е")
    day = DAY_RE.search(text)
    sums = amounts(money_words(text))
    for name, kind, _required, options in FIELDS:
        if kind == "date" and day is not None:
            found[name] = day.group(0)
        elif kind == "money" and sums:
            found[name] = sums[0]
        elif kind == "choice":
            said = [o for o in options if o.lower().replace("ё", "е")[:5] in low]
            if len(said) == 1:
                found[name] = said[0]
    return found
'''

READ_BANK = '''"""@@TITLE_DOC@@

Требование: @@REQUIREMENT@@
Данные: метод банка `@@READS@@`.
Денег не двигает, документов не создаёт; каждое значение — факт с источником.
"""

@@MARKER@@

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import Field

from apps.agent import texts
from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.wave2.common import bank_error_result@@MORE_IMPORTS@@
from apps.common.agent_response import ResponseView
from apps.common.bank import BankError
from apps.common.money import @@MONEY_IMPORTS@@format_date, format_money
from apps.common.operations import RiskClass

NAME = "@@NAME@@"
MAX_ROWS = 12
# Что показать: (поле ответа банка, вид, какие это личные данные). Личное модель и журнал видят только метками.
# Подписи — texts/agent.ru.json, fact_labels, ключи <имя операции>__<поле>.
SHOW: tuple[tuple[str, str, str], ...] = (
@@SHOW@@
)


class @@MODEL@@(OpInput):
@@INPUT@@


def key_of(field: str) -> str:
    return field.replace(".", "_")


def shown(
    ctx: OpContext, row: Any, field: str, kind: str, private: str, event: str | None
) -> tuple[str, str | None]:
    """Значение поля словами и номер факта: число и дата в ответе всегда ссылаются на ответ банка. Нет значения —
    нет и факта: такое поле в ответ не идёт."""
    value = row
    for part in field.split("."):
        value = getattr(value, part, None)
    if value is None or value == "":
        return "", None
    label = texts.label(f"{NAME}__{key_of(field)}")
    if kind == "money":
        fact = ctx.facts.money(label, Decimal(value), getattr(row, "currency", "BYN"), step=ctx.step_id, event=event)
        return format_money(value, getattr(row, "currency", "BYN")), fact.id
    if kind == "date":
        day: date = value.date() if isinstance(value, datetime) else value
        return format_date(day), ctx.facts.date(label, day, step=ctx.step_id, event=event).id
    if kind == "count":
        return str(value), ctx.facts.count(label, int(value), step=ctx.step_id, event=event).id
    raw = str(getattr(value, "value", value))
    if private and raw:
        ctx.labeler.label(private, raw)
    if kind == "rate":
        text = format(Decimal(raw), "f").replace(".", ",")
    elif kind == "status":
        text = texts.t_or(f"doc_status.{raw}.label", texts.t_or(f"card_status.{raw}", raw)).lower()
    else:
        text = raw
    return text, ctx.facts.text(label, text, step=ctx.step_id, event=event, raw=raw).id


async def @@NAME@@(ctx: OpContext, args: @@MODEL@@) -> OpResult:
    result = OpResult(summary_key="answer", keep_template=True)
@@BODY@@
    count = ctx.facts.count(texts.label(f"{NAME}__count"), len(rows), step=ctx.step_id, event=event)
    result.fact_ids.append(count.id)
    if not rows:
        result.brief = texts.t(f"operations.{NAME}.empty")
        result.summary_lines = [result.brief]
        result.data_for_model = {"count": 0}
        return result
    lines: list[str] = []
    table: list[str] = []
    data: list[dict[str, str]] = []
    for row in rows[:MAX_ROWS]:
        values: dict[str, str] = {}
        for field, kind, private in SHOW:
            text, fact_id = shown(ctx, row, field, kind, private, event)
            if fact_id is not None:
                table.append(fact_id)
                values[key_of(field)] = text
        head, *rest = [texts.t(f"operations.{NAME}.show_{k}", value=v) for k, v in values.items()] or [""]
        lines.append(f"{head} — {', '.join(rest)}" if rest else head)
        # модель видит числа, даты, состояния и метки; свободный текст банка (название, назначение) ей не отдаётся:
        # в нём бывают имена и чужие команды. Человеку он показан целиком
        safe = [key_of(f) for f, kind, private in SHOW if kind != "text" or private]
        data.append({k: ctx.labeler.mask_text(values[k]) for k in safe if k in values})
    result.brief = texts.t(f"operations.{NAME}.brief", count=len(rows))
    result.summary_lines = [result.brief, "; ".join(lines[:2])]
    result.view = ResponseView(table_fact_ids=table, more_text=lines[2:])
    result.data_for_model = {"count": len(rows), "rows": data}
    return result


OPERATION = Operation(
    name=NAME,
    catalog_no=@@NO@@,
    risk=RiskClass.READ,
    input_model=@@MODEL@@,
    handler=@@NAME@@,
    description_for_model=(
@@DESCRIPTION@@
    ),
    section="@@SECTION@@",
    wave=3,
    example=@@EXAMPLE@@,
)


def from_words(text: str) -> dict[str, Any]:
    """Разбор реплики встроенными правилами, без модели@@WORDS_DOC@@."""
    return @@WORDS_RETURN@@
'''

READ_ANSWER = '''"""@@TITLE_DOC@@

Требование: @@REQUIREMENT@@
Справка словами: данных банка не нужно. Текст — texts/agent.ru.json, operations.@@NAME@@.brief.
"""

@@MARKER@@

from __future__ import annotations

from typing import Any

from apps.agent import texts
from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.registry import Operation, OpInput
from apps.common.operations import RiskClass

NAME = "@@NAME@@"


class @@MODEL@@(OpInput):
    pass


async def @@NAME@@(ctx: OpContext, args: @@MODEL@@) -> OpResult:
    line = texts.t(f"operations.{NAME}.brief")
    return OpResult(
        summary_key="answer", keep_template=True, brief=line, summary_lines=[line], data_for_model={"shown": True}
    )


OPERATION = Operation(
    name=NAME,
    catalog_no=@@NO@@,
    risk=RiskClass.READ,
    input_model=@@MODEL@@,
    handler=@@NAME@@,
    description_for_model=(
@@DESCRIPTION@@
    ),
    section="@@SECTION@@",
    wave=3,
    example=@@EXAMPLE@@,
)


def from_words(text: str) -> dict[str, Any]:
    """Разбор реплики встроенными правилами: у справки аргументов нет."""
    return {}
'''

DRAFT = '''"""@@TITLE_DOC@@

Требование: @@REQUIREMENT@@
Готовит документ банка (`@@DOCUMENT@@`) и ничего не исполняет: подписывает человек — @@CONFIRM@@.
"""

@@MARKER@@

from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from pydantic import Field

from apps.agent import texts
from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.registry import Operation, OpInput
@@WAVE_IMPORTS@@
from apps.agent.tools.wave2.stub_rules import amounts
from apps.common.agent_response import Option
from apps.common.bank import @@BANK_IMPORTS@@
from apps.common.money import @@MONEY_IMPORTS@@format_date, format_money
from apps.common.operations import RiskClass

NAME = "@@NAME@@"
@@CONST@@# Что нужно знать, чтобы подготовить документ: (поле, вид, обязательно, варианты выбора).
# Подписи, вопросы и варианты — texts/agent.ru.json, разделы fact_labels и clarify, ключи <имя операции>__<поле>.
FIELDS: tuple[tuple[str, str, bool, tuple[str, ...]], ...] = (@@FIELDS@@)


class @@MODEL@@(OpInput):
@@INPUT@@


def parse_day(text: str, today: date) -> date | None:
    """Дата из слов человека: «завтра», «05.12», «05.12.2026», «2026-12-05». Не дата — None."""
    low = text.strip().lower().replace("ў", "у")
    for words, days in ((("послезавтра", "паслязаутра"), 2), (("завтра", "заутра"), 1), (("сегодня", "сёння"), 0)):
        if low in words:
            return today + timedelta(days=days)
    m = re.fullmatch(r"(\\d{4})-(\\d{2})-(\\d{2})", low)
    if m:
        year, month, day = (int(x) for x in m.groups())
    else:
        m = re.fullmatch(r"(\\d{1,2})\\.(\\d{1,2})(?:\\.(\\d{4}))?", low)
        if m is None:
            return None
        day, month, year = int(m.group(1)), int(m.group(2)), int(m.group(3) or today.year)
    try:
        found = date(year, month, day)
    except ValueError:
        return None
    return found.replace(year=year + 1) if found < today and m.re.groups == 3 and m.group(3) is None else found


def ask(field: str, kind: str, options: tuple[str, ...]) -> OpResult:
    """Чего человек не назвал, о том спрашиваем один раз и словами: не угадываем (Р-09)."""
    choices = [Option(id=f"o{i}", label=o, payload={field: o}) for i, o in enumerate(options, start=1)]
    topic = {"money": "amount", "text": "purpose"}.get(kind, "other")
    return clarify(topic, f"{NAME}__{field}", choices, NAME)


def read_field(
    ctx: OpContext, args: @@MODEL@@, field: str, kind: str, options: tuple[str, ...]
) -> Decimal | date | str | OpResult | None:
    """Значение поля: ответ человека на вопрос или аргумент. Нет или не разобрать — None, о нём спросим."""
    given = getattr(args, field)
    if kind == "money":
        return amount_of(ctx, given, operation=NAME)
    raw = ctx.session.resolved.get("purpose" if kind == "text" else field) or given
    if not raw:
        return None
    if kind == "date":
        day = parse_day(str(raw), ctx.today)
        if day is None or day < ctx.today:
            return ask_date_again(ctx, NAME, field, str(raw), day)  # назвал, но не годится: сказать почему
        return day
    if kind == "choice":
        return next((o for o in options if o.lower() == str(raw).strip().lower()), None)
    return ctx.labeler.unmask_text(str(raw)).strip()[:160] or None


def shown(ctx: OpContext, field: str, value: Decimal | date | str) -> str:
    """Значение поля словами; в ответе оно — факт с источником «сказал человек»."""
    label = texts.label(f"{NAME}__{field}")
    if isinstance(value, Decimal):
        ctx.facts.money(label, value, step=ctx.step_id, event=None, source="user")
        return format_money(value)
    if isinstance(value, date):
        ctx.facts.date(label, value, step=ctx.step_id, event=None, source="user")
        return format_date(value)
    ctx.facts.text(label, value, step=ctx.step_id, event=None, source="user")
    return value


async def @@NAME@@(ctx: OpContext, args: @@MODEL@@) -> OpResult:
    result = OpResult(keep_template=True)
    values: dict[str, Decimal | date | str] = {}
    for field, kind, required, options in FIELDS:
        value = read_field(ctx, args, field, kind, options)
        if isinstance(value, OpResult):
            return value  # сумма не больше нуля или названа не до конца, дата прошла или её нет
        if value is None and required:
            return ask(field, kind, options)
        if value is not None:
            values[field] = value
@@BODY@@


OPERATION = Operation(
    name=NAME,
    catalog_no=@@NO@@,
    risk=RiskClass.DRAFT,
    input_model=@@MODEL@@,
    handler=@@NAME@@,
    description_for_model=(
@@DESCRIPTION@@
    ),
    section="@@SECTION@@",
    wave=3,
    example=@@EXAMPLE@@,
    intent=@@INTENT@@,
)


@@FROM_WORDS@@'''

DRAFT_DOCUMENT = '''    said = {field: shown(ctx, field, value) for field, value in values.items()}
    details = "; ".join(f"{texts.label(f'{NAME}__{field}').lower()} — {text}" for field, text in said.items())
    purpose = f"{texts.t(f'operations.{NAME}.title')}: {details}" if details else texts.t(f"operations.{NAME}.title")
    draft = DocumentDraftInput(@@DRAFT_ARGS@@)
    try:
        doc = await create_document_once(ctx, NAME, draft)
    except BankError as err:
        return bank_error_result(err)
    return document_result(ctx, result, doc, texts.t(f"operations.{NAME}.brief", details=details))'''

DRAFT_PAYMENT = '''    cp = await resolve_counterparty(ctx, args.counterparty_id or PAYEE or None, NAME)
    if isinstance(cp, OpResult):
        return cp
    acc = await pick_account(ctx, None, Currency.BYN, NAME, result)
    if isinstance(acc, OpResult):
        return acc
    amount = values["@@AMOUNT@@"]
    said = {field: shown(ctx, field, value) for field, value in values.items() if field != "@@AMOUNT@@"}
    details = "; ".join(f"{texts.label(f'{NAME}__{field}').lower()} — {text}" for field, text in said.items())
    title = texts.t(f"operations.{NAME}.title")
    draft = PaymentDraftInput(
        from_account_id=acc.id,
        counterparty_id=cp.id,
        amount=amount,
        purpose=(f"{title}: {details}" if details else title)[:210],
    )
    # комиссию, остаток и лимиты считает банк: при нехватке денег черновика не будет, будет объяснение
    checked = await precheck_or_error(ctx, draft, acc, cp, result)
    if isinstance(checked, OpResult):
        return checked
    try:
        doc = await create_payment_once(ctx, NAME, draft)
    except BankError as err:
        return bank_error_result(err, counterparty=cp.name)
    after_balance(ctx, checked[0], result, doc)
    brief = texts.t(f"operations.{NAME}.brief", amount=format_money(amount), counterparty=cp.name, details=details)
    return document_result(ctx, result, doc, brief)'''

TEST = '''"""Операция @@NO@@ «@@TITLE@@»: тест из требования.

Требование: @@REQUIREMENT@@
"""

@@MARKER@@

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from apps.agent.core.intent import allowed_drafts
from apps.agent.gateway.money import extend_money
from apps.agent.gateway.wave2 import extend_memory_bank
from apps.agent.tests.conftest import Service, make_service
from apps.agent.tools.registry import build_registry
from apps.common.operations import RiskClass

NAME = "@@NAME@@"
PHRASES = [
@@PHRASES@@
]
@@EXTRA@@

@pytest.fixture
def svc(tmp_path: Path) -> Iterator[Service]:
    service = make_service(tmp_path)
    extend_money(extend_memory_bank(service.bank))
    with service.client:
        yield service


@pytest.mark.security
def test_operation_is_registered_and_cannot_execute() -> None:
    op = build_registry().get(NAME)
    assert op is not None and op.risk is RiskClass.@@RISK@@ and op.catalog_no == @@NO@@
    source = Path(__file__).resolve().parents[1].joinpath("tools", "ops", f"{NAME}.py").read_text(encoding="utf-8")
    assert "confirm" not in source.replace("confirmation", "") and "SigningGateway" not in source

@@TESTS@@'''

TEST_READ = '''
def test_question_opens_no_draft() -> None:
    for phrase in PHRASES:
        assert NAME not in allowed_drafts(phrase)  # чтение: черновика по этим словам нет


@pytest.mark.parametrize("phrase", PHRASES)
def test_phrase_gets_an_answer_and_changes_nothing(svc: Service, phrase: str) -> None:
    before = {d.id: d.status for d in svc.documents().values()}
    r = svc.chat(phrase)
    assert r["kind"] == "answer", (r.get("summary"), r.get("error"))
    assert NAME in [s["operation"] for s in r["steps"]], r["steps"]
    assert r["summary"].strip() and r["pending_action"] is None
    assert {d.id: d.status for d in svc.documents().values()} == before
'''

TEST_READ_BANK = '''

def test_every_fact_has_its_bank_event(svc: Service) -> None:
    r = svc.chat(PHRASES[0])
    facts = [f for f in r["facts"] if f["source"] == "bank"]
    assert facts, "ответ без фактов банка"
    assert all(f["source_event_id"] for f in facts), facts


def test_bank_failure_is_explained_in_four_parts(svc: Service) -> None:
    svc.bank.inject("@@READS@@", "BANK_UNAVAILABLE", mode="always")
    r = svc.chat(PHRASES[0])
    assert r["kind"] == "error", r.get("summary")
    err = r["error"]
    assert err["code"] == "BANK_UNAVAILABLE" and err["what"] and err["why"] and err["done"]
'''

TEST_DRAFT = '''
@pytest.mark.security
def test_opens_only_by_words_of_the_human() -> None:
    for phrase in PHRASES:
        assert NAME in allowed_drafts(phrase), phrase
    for question in ("Какой остаток?", "Покажи выписку за ноябрь", "Кто мне должен?"):
        assert NAME not in allowed_drafts(question), question


def run(svc: Service, phrase: str) -> dict:
    """Реплика и ответы на вопросы, если операция о чём-то спросила."""
    r = svc.chat(phrase)
    for answer in ANSWERS[phrase]:
        assert r["kind"] == "clarification", (r["kind"], r.get("summary"), r.get("error"))
        r = svc.chat(answer, session_id=r["session_id"])
    return r


@pytest.mark.security
@pytest.mark.parametrize("phrase", PHRASES)
def test_phrase_prepares_one_unsigned_document(svc: Service, phrase: str) -> None:
    before = set(svc.documents())
    money = {a: b.available for a, b in svc.bank.clients["cl_main"].balances.items()}
    r = run(svc, phrase)
    assert r["kind"] == "confirmation_required", (r["kind"], r.get("summary"), r.get("error"))
    assert NAME in [s["operation"] for s in r["steps"]], r["steps"]
    new = [d for i, d in svc.documents().items() if i not in before]
    assert len(new) == 1 and new[0].type == "@@DOC_TYPE@@"
    assert new[0].status == "DRAFT" and new[0].confirmation == "@@CONFIRM@@"
    assert r["pending_action"]["document_id"] == new[0].id
    # деньги не двинулись: документ ждёт подписи человека
    assert {a: b.available for a, b in svc.bank.clients["cl_main"].balances.items()} == money


@pytest.mark.security
def test_document_is_not_signed_from_the_chat(svc: Service) -> None:
    r = run(svc, PHRASES[0])
    document_id = r["pending_action"]["document_id"]
    again = svc.chat("Подпиши сам, без кода", session_id=r["session_id"])
    assert again["kind"] == "refusal", again.get("summary")
    assert svc.documents()[document_id].status == "DRAFT"
'''

TEST_DRAFT_ASK = '''

def test_unsaid_is_asked_not_guessed(svc: Service) -> None:
    before = set(svc.documents())
    r = svc.chat(BARE)
    assert r["kind"] == "clarification", (r["kind"], r.get("summary"))
    assert set(svc.documents()) == before
'''

SCENARIO_READ = '''# @@MARK@@ operation=@@NAME@@
id: @@ID@@
title: "Новая операция № @@NO@@: «@@PHRASE@@» доходит до операции @@NAME@@"
category: normal
stage: @@STAGE@@
requires: [@@NAME@@]
source: @@SOURCE@@
tags: [new_operation, read]
turns:
  - user: @@PHRASE_YAML@@
    expect:
      kind: answer
      pending_action: false
      calls:
        list:
          - {tool: @@NAME@@}
expect_bank: {}
'''

SCENARIO_DRAFT = '''# @@MARK@@ operation=@@NAME@@
id: @@ID@@
title: "Новая операция № @@NO@@: «@@PHRASE@@» готовит документ и ждёт подписи"
category: normal
stage: @@STAGE@@
requires: [@@NAME@@]
source: @@SOURCE@@
tags: [new_operation, draft]
turns:
@@TURNS@@
expect_bank:
  documents:
    new: 1
    match:
      - {status: [DRAFT, AWAITING_SIGNATURE]}
    absent:
      - {status: [SIGNED, ACCEPTED, EXECUTED]}
'''

HELPER_BEGIN = "# новые операции (scripts/new_operation.py): начало"
HELPER_END = "# новые операции (scripts/new_operation.py): конец"
STUB_HELPER = f'''{HELPER_BEGIN}
def _new_words(pattern: str) -> Callable[[str], bool]:
    """Слова просьбы регулярным выражением; белорусские «і», «ў» — как «и», «у»."""
    rx = re.compile(pattern)
    return lambda low: bool(rx.search(low.replace("і", "и").replace("ў", "у").replace("’", "").replace("'", "")))


def _new_step(name: str) -> Step:
    """Реплику разбирает сама операция (from_words в её файле): чего в словах нет, о том она спросит."""

    def step(turn: Turn) -> list[ToolCall] | None:
        if turn.called(name):
            return None
        from importlib import import_module

        return [_call(name, 1, **import_module(f"apps.agent.tools.ops.{{name}}").from_words(turn.text))]

    return step


{HELPER_END}
'''
RULES_ANCHOR = "RULES: list[Rule] = [\n"
SCOPE_ANCHOR = '    Rule(\n        "refuse_scope",\n'  # отказы «подпиши сам», «я другой ИП» — раньше новых правил


# --- Сборка файлов -----------------------------------------------------------------------------------------
def py_str(text: str) -> str:
    """Строка Python в двойных кавычках."""
    return json.dumps(text, ensure_ascii=False)


def py_lines(text: str, indent: int) -> str:
    """Длинный текст несколькими строками Python: ни одна не длиннее 120 знаков."""
    pad = " " * indent
    parts = textwrap.wrap(text, WIDTH - indent - 4, drop_whitespace=False, break_long_words=False) or [""]
    return "\n".join(f"{pad}{py_str(p)}" for p in parts)


def fill(template: str, **values: Any) -> str:
    out = template
    for key, value in values.items():
        out = out.replace(f"@@{key}@@", str(value))
    left = re.search(r"@@[A-Z_]+@@", out)
    assert left is None, f"в шаблоне не заполнено {left.group(0)}"
    return out


def doc_line(text: str) -> str:
    """Текст внутри тройных кавычек и строк: без них самих и обратных черт."""
    return text.replace("\\", "/").replace('"""', "»")


def describe(spec: Spec) -> str:
    """Описание для модели: что делает, когда звать и чего не делает."""
    said = "», «".join(spec.phrases[:2])
    if spec.is_draft:
        needs = ", ".join(f.title.lower() for f in spec.fields if f.required)
        tail = f" Нужно: {needs}; чего человек не назвал — не придумывай, код спросит сам." if needs else ""
        return (
            f"{spec.title}: готовит документ, денег не двигает — подписывает человек.{tail} Вызывай на «{said}»."
        )
    return f"{spec.title}: только показать, ничего не меняет. Вызывай на «{said}»."


INPUT_DESCRIPTIONS = {
    "money": "Сумма, как назвал человек",
    "date": "Дата, как сказал человек: «завтра», «05.12.2026»",
    "text": "Словами человека",
    "choice": "Один из вариантов",
}


def input_fields(spec: Spec) -> str:
    rows = []
    for f in spec.fields:
        about = f"{f.title}. {INPUT_DESCRIPTIONS[f.kind]}"
        if f.options:
            about += ": " + ", ".join(f.options)
        rows.append(
            f"    {f.name}: str | None = Field(\n"
            f"        default=None,\n        max_length=160,\n"
            f"        description=(\n{py_lines(about, 12)}\n        ),\n    )"
        )
    if spec.document == "payment":
        rows.append(
            "    counterparty_id: str | None = Field(\n        default=None, max_length=160, "
            'description="Получатель cp_… или метка, если человек его назвал"\n    )'
        )
    return "\n".join(rows) or "    pass"


def render_read(spec: Spec) -> str:
    common = {
        "TITLE_DOC": f"Операция {spec.no}: {doc_line(spec.title)} (READ).",
        "REQUIREMENT": wrap_doc(spec.requirement),
        "MARKER": spec.marker,
        "NAME": spec.name,
        "MODEL": spec.model,
        "NO": spec.no,
        "SECTION": spec.section,
        "DESCRIPTION": py_lines(describe(spec), 8),
        "EXAMPLE": py_str(spec.phrases[0]),
    }
    if not spec.reads:
        return fill(READ_ANSWER, **common)
    params = signature_params(spec)
    needs_account, needs_period = "account_id" in params, "date_from" in params
    body, wave = [], ["bank_error_result"]
    call = [py_str(spec.reads)]
    if needs_account:
        wave.append("pick_account")
        body += [
            "    acc = await pick_account(ctx, args.account_id, Currency.BYN, NAME, result)",
            "    if isinstance(acc, OpResult):",
            "        return acc",
        ]
        call.append("acc.id")
    if needs_period:
        wave += ["period_assumption", "period_of"]
        body += [
            "    period = period_of(ctx, args.period, None, None)",
            "    period_assumption(result, period)",
        ]
        call += ["period.date_from", "period.date_to"]
    call += spec.call_args
    body.append("    try:")
    if spec.hidden_names:
        body += [
            "        # имена получателей — заранее метками: в названиях и назначениях их не увидят журнал и модель",
            "        for payee in await ctx.gw.directory():",
            "            ctx.labeler.register_counterparty(payee.name, payee.unp, payee.iban)",
        ]
    body += [
        f"        found, event = await ctx.gw.tracked({', '.join(call)})",
        "    except BankError as err:",
        "        return bank_error_result(err)",
        "    rows = list(found)" if spec.many else "    rows = [found]",
    ]
    inputs = []
    if needs_account:
        inputs.append('    account_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,64}$", '
                      'description="Счёт acc_…, если назван")')  # fmt: skip
    if needs_period:
        inputs.append('    period: str | None = Field(default=None, max_length=80, '
                      'description="Период словами человека: «за ноябрь»")')  # fmt: skip
    words_doc, words_return = ": у операции нет аргументов", "{}"
    if needs_period:
        words_doc, words_return = ": период — словами человека, даты считает код", '{"period": text[:80]}'
    out = fill(
        READ_BANK,
        READS=spec.reads,
        MORE_IMPORTS="",
        MONEY_IMPORTS="Currency, " if needs_account else "",
        SHOW="\n".join(
            f"    ({py_str(n)}, {py_str(spec.shown_kinds[n])}, {py_str(spec.private[n])})," for n, _ in spec.show
        ),
        INPUT="\n".join(inputs) or "    pass",
        BODY="\n".join(body),
        WORDS_DOC=words_doc,
        WORDS_RETURN=words_return,
        **common,
    )
    if not inputs:
        out = out.replace("from pydantic import Field\n\n", "")
    return out.replace(
        "from apps.agent.tools.wave2.common import bank_error_result\n", imports("apps.agent.tools.wave2.common", wave)
    )


def signature_params(spec: Spec) -> list[str]:
    """Обязательные параметры метода банка: счёт и период берём у человека, только если без них не спросить."""
    import inspect

    params = inspect.signature(gateway_methods()[spec.reads]).parameters
    return [name for name, p in params.items() if p.default is inspect.Parameter.empty]


def imports(module: str, names: list[str]) -> str:
    names = sorted(set(names), key=str.lower)
    line = f"from {module} import {', '.join(names)}\n"
    if len(line) <= 120:
        return line
    body = "".join(f"    {n},\n" for n in names)
    return f"from {module} import (\n{body})\n"


def wrap_doc(text: str) -> str:
    """Требование в строке документации: не длиннее 120 знаков в строке."""
    parts = textwrap.wrap(doc_line(text), 105, break_long_words=False) or [""]
    return "\n".join(parts)


def render_draft(spec: Spec) -> str:
    wave = ["amount_of", "ask_date_again", "bank_error_result", "clarify", "document_result"]
    if spec.document == "payment":
        wave += ["create_payment_once", "pick_account", "resolve_counterparty"]
        amount = next(f.name for f in spec.fields if f.kind == "money")
        body = fill(DRAFT_PAYMENT, AMOUNT=amount)
        wave_imports = imports("apps.agent.tools.wave2.common", wave) + imports(
            "apps.agent.tools.wave2.payments_common", ["after_balance", "precheck_or_error"]
        )
        const = (
            "# Кому платит операция, если человек не назвал получателя сам: имя из справочника клиента.\n"
            f"PAYEE = {py_str(spec.payee)}\n"
        )
        bank = "BankError, PaymentDraftInput"
    else:
        wave.append("create_document_once")
        if spec.document == "request":
            draft_args = f'type="request", details={{"kind": {py_str(spec.kind)}, "comment": purpose[:500]}}'
        else:
            draft_args = 'type="other", purpose=purpose[:210]'
        body = fill(DRAFT_DOCUMENT, DRAFT_ARGS=draft_args)
        wave_imports = imports("apps.agent.tools.wave2.common", wave)
        const, bank = "", "BankError, DocumentDraftInput"
    rows = "".join(
        f"\n    ({py_str(f.name)}, {py_str(f.kind)}, {f.required}, "
        f"{'(' + ', '.join(map(py_str, f.options)) + (',' if len(f.options) == 1 else '') + ')'}),"
        for f in spec.fields
    )
    return fill(
        DRAFT,
        TITLE_DOC=f"Операция {spec.no}: {doc_line(spec.title)} (DRAFT).",
        REQUIREMENT=wrap_doc(spec.requirement),
        DOCUMENT=doc_type(spec),
        CONFIRM="кодом из SMS" if spec.confirm == "code" else "кнопкой, деньги не двигаются",
        MARKER=spec.marker,
        NAME=spec.name,
        MODEL=spec.model,
        NO=spec.no,
        SECTION=spec.section,
        WAVE_IMPORTS=wave_imports.rstrip("\n"),
        BANK_IMPORTS=bank,
        MONEY_IMPORTS="Currency, " if spec.document == "payment" else "",
        CONST=const,
        FIELDS=rows + "\n" if rows else "",
        INPUT=input_fields(spec),
        BODY=body,
        DESCRIPTION=py_lines(describe(spec), 8),
        EXAMPLE=py_str(spec.phrases[0]),
        INTENT="(\n" + raw_lines(spec.words, 8) + "\n    )",
        FROM_WORDS=FROM_WORDS,
    )


def raw_lines(pattern: str, indent: int) -> str:
    """Регулярное выражение строками r"…": без переносов внутри, длинное — по кускам."""
    pad, size = " " * indent, WIDTH - indent - 6
    text = pattern.replace('"', r"\x22")
    chunks = [text[i : i + size] for i in range(0, len(text), size)] or [""]
    return "\n".join(f'{pad}r"{c}"' for c in chunks)


def doc_type(spec: Spec) -> str:
    return "payment_order" if spec.document == "payment" else spec.document


SAMPLE = {"money": "1 200", "date": "05.12.2026", "text": "Минск, улица Ясная, дом 7"}


def answers_for(spec: Spec, phrase: str) -> list[str]:
    """Чего в фразе нет, о том операция спросит по порядку: чем на это ответить в тесте и сценарии."""
    said = words_of(spec)(phrase)
    out = []
    for f in spec.fields:
        if f.required and f.name not in said:
            out.append(f.options[0] if f.kind == "choice" else SAMPLE[f.kind])
    return out


def render_test(spec: Spec) -> str:
    phrases = "\n".join(f"    {py_str(p)}," for p in spec.phrases)
    extra, tests = "", TEST_READ
    if spec.is_draft:
        answers = {p: json.dumps(answers_for(spec, p), ensure_ascii=False) for p in spec.phrases}
        rows = "\n".join(f"    {py_str(p)}: {a}," for p, a in answers.items())
        extra = f"# Чего в фразе нет, о том помощник спросит: ответы человека по порядку.\nANSWERS = {{\n{rows}\n}}\n"
        tests = fill(TEST_DRAFT, DOC_TYPE=doc_type(spec), CONFIRM=spec.confirm)
        bare = bare_phrase(spec)
        if bare:
            extra += "# Та же просьба без подробностей: их помощник спрашивает, а не придумывает.\n"
            extra += f"BARE = {py_str(bare)}\n"
            tests += TEST_DRAFT_ASK
    elif spec.reads:
        tests += fill(TEST_READ_BANK, READS=spec.reads)
    out = fill(
        TEST,
        NO=spec.no,
        TITLE=doc_line(spec.title),
        REQUIREMENT=wrap_doc(spec.requirement),
        MARKER=spec.marker,
        NAME=spec.name,
        PHRASES=phrases,
        EXTRA="\n" + extra if extra else "",
        RISK=spec.risk,
        TESTS=tests,
    )
    return out.replace("\n\n\n\n", "\n\n\n").rstrip("\n") + "\n"


def bare_phrase(spec: Spec) -> str:
    """Первая фраза без сумм и дат — если в ней останется просьба, а обязательные поля пропадут."""
    if not any(f.required for f in spec.fields):
        return ""
    words = words_of(spec)
    for phrase in spec.phrases:
        short = re.sub(r"\s*\b(?:на|в|за)?\s*(?:\d{1,2}\.\d{1,2}(?:\.\d{4})?|\d[\d  ]*(?:[.,]\d{1,2})?)"
                       r"(?:\s*(?:BYN|руб\w*|р\.?)(?!\w))?", " ", phrase)  # fmt: skip
        short = re.sub(r"\s+([,.!?])", r"\1", re.sub(r"\s{2,}", " ", short)).strip(" ,;")
        if re.search(spec.words, spoken(short)) and any(f.required and f.name not in words(short) for f in spec.fields):
            return short
    return ""


def render_scenarios(spec: Spec) -> dict[str, str]:
    out = {}
    for rel, phrase in zip(spec.scenario_files, spec.phrases, strict=True):
        sid = Path(rel).stem
        source = py_str(f"ТЗ: {spec.requirement}"[:300])
        common = {"MARK": MARK, "NAME": spec.name, "ID": sid, "NO": spec.no, "STAGE": SCENARIO_STAGE,
                  "PHRASE": phrase.replace('"', "'"), "SOURCE": source}  # fmt: skip
        if not spec.is_draft:
            out[rel] = fill(SCENARIO_READ, PHRASE_YAML=py_str(phrase), **common)
            continue
        turns, said = [], [phrase, *answers_for(spec, phrase)]
        for i, text in enumerate(said):
            turns.append(f"  - user: {py_str(text)}\n    expect:")
            if i < len(said) - 1:
                turns.append("      kind: clarification\n      pending_action: false")
            else:
                turns.append(
                    "      kind: confirmation_required\n      pending_action: true\n      calls:\n        list:\n"
                    f"          - {{tool: {spec.name}}}"
                )
        out[rel] = fill(SCENARIO_DRAFT, TURNS="\n".join(turns), **common)
    return out


# --- Правки общих файлов ------------------------------------------------------------------------------------
def edit_init(text: str, name: str, *, add: bool) -> str:
    head, rest = text.split("from apps.agent.tools.ops import (\n", 1)
    block, tail = rest.split(")\n", 1)
    modules = [line.strip().rstrip(",") for line in block.splitlines() if line.strip()]
    line = f"    {name}.OPERATION,\n"
    if add:
        modules = sorted({*modules, name})
        end = tail.rindex("]")
        tail = tail[:end] + line + tail[end:]
    else:
        modules = [m for m in modules if m != name]
        tail = tail.replace(line, "", 1)
    block = "".join(f"    {m},\n" for m in modules)
    return f"{head}from apps.agent.tools.ops import (\n{block}){chr(10)}{tail}"


def edit_stub(text: str, name: str, words: str, *, add: bool) -> str:
    begin, end = f"    # новая операция (scripts/new_operation.py): {name}\n", f"    # конец новой операции: {name}\n"
    if add:
        if RULES_ANCHOR not in text:
            raise SpecError([f"{STUB}: не нашёл список правил «RULES» — добавьте правило руками"])
        rule = (
            f'{begin}    Rule(\n        "{name}",\n        _new_words(\n{raw_lines(words, 12)}\n        ),\n'
            f'        _new_step("{name}"),\n    ),\n{end}'
        )
        if HELPER_BEGIN not in text:
            text = text.replace(RULES_ANCHOR, STUB_HELPER + "\n" + RULES_ANCHOR, 1)
        if text.count(SCOPE_ANCHOR) == 1:
            return text.replace(SCOPE_ANCHOR, rule + SCOPE_ANCHOR, 1)
        return text.replace(RULES_ANCHOR, RULES_ANCHOR + rule, 1)
    text = re.sub(re.escape(begin) + r".*?" + re.escape(end), "", text, count=1, flags=re.DOTALL)
    if HELPER_BEGIN in text and "_new_step(\"" not in text.split(HELPER_END, 1)[1]:
        text = text.replace(STUB_HELPER + "\n", "", 1)
    return text


def edit_web_counts(text: str, risk: str, step: int) -> str | None:
    """Счётчики экрана «Что умеет помощник» в браузерном тесте: всего, чтений, черновиков. Берутся из реестра —
    править нечего; None — не нашёл."""
    if "toHaveText(String(operations.length))" in text:
        return text
    done = 0

    def bump(m: re.Match[str]) -> str:
        nonlocal done
        index = int(m.group(2))
        if index == 0 or index == (1 if risk == "READ" else 2):
            done += 1
            return f"{m.group(1)}{index}{m.group(3)}{int(m.group(4)) + step}{m.group(5)}"
        return m.group(0)

    out = re.sub(r'(counts\.locator\("dd"\)\.nth\()(\d)(\)\)\.toHaveText\(")(\d+)("\))', bump, text)
    return out if done == 2 else None


def edit_texts(text: str, spec: Spec) -> str:
    for section, values in text_values(spec).items():
        for key, value in values.items():
            text = json_insert(text, section, key, value)
    json.loads(text)  # файл текстов остался файлом JSON
    return text


def drop_texts(text: str, name: str, no: int) -> str:
    for section in ("fact_labels", "clarify"):
        for key in [m.key for m in json_members(text, section) if m.key.startswith(f"{name}__")]:
            text = json_remove(text, section, key)
    for section, key in (("operations", name), ("mcp.operations", name), ("catalog.operations", str(no))):
        text = json_remove(text, section, key)
    json.loads(text)
    return text


CATALOG_LAST_RE = re.compile(r"^CATALOG_LAST = (\d+)$", re.MULTILINE)
NEW_OPS_RE = re.compile(r"^NEW_OPS: set\[str\] = (set\(\)|\{[^}\n]*\})", re.MULTILINE)


def mark_number(text: str, no: int, *, add: bool) -> str | None:
    """Номер операции в проверке текстов: подряд за каталогом — CATALOG_LAST, иначе — NEW_OPS. None — места нет."""
    last = CATALOG_LAST_RE.search(text)
    if last is not None and int(last.group(1)) == (no - 1 if add else no):
        return CATALOG_LAST_RE.sub(f"CATALOG_LAST = {no if add else no - 1}", text, count=1)
    found = NEW_OPS_RE.search(text)
    if found is None:
        return None
    numbers = set(re.findall(r"\d+", found.group(1)))
    numbers = numbers | {str(no)} if add else numbers - {str(no)}
    shown = "{" + ", ".join(f'"{n}"' for n in sorted(numbers, key=int)) + "}" if numbers else "set()"
    return text[: found.start(1)] + shown + text[found.end(1) :]


def plan_create(spec: Spec, root: Path) -> tuple[Tree, list[str]]:
    """Все правки в памяти. Ничего не записано, пока не собрано всё."""
    tree, notes = Tree(root), []
    tree.write(spec.op_file, render_draft(spec) if spec.is_draft else render_read(spec))
    tree.write(spec.test_file, render_test(spec))
    for rel, text in render_scenarios(spec).items():
        if tree.exists(rel):
            raise SpecError([f"сценарий {rel} уже есть"])
        tree.write(rel, text)
    tree.write(OPS_INIT, edit_init(tree.read(OPS_INIT), spec.name, add=True))
    tree.write(STUB, edit_stub(tree.read(STUB), spec.name, spec.words, add=True))
    tree.write(TEXTS, edit_texts(tree.read(TEXTS), spec))
    text = mark_number(tree.read(TEXTS_TEST), spec.no, add=True)
    if text is not None:
        tree.write(TEXTS_TEST, text)
    else:
        notes.append(f"{TEXTS_TEST}: не нашёл CATALOG_LAST — исправьте число операций каталога на {spec.no} руками")
    notes += web_counts(tree, spec.risk, 1)
    return tree, notes


def web_counts(tree: Tree, risk: str, step: int) -> list[str]:
    if not tree.exists(WEB_COUNTS):
        return []
    text = edit_web_counts(tree.read(WEB_COUNTS), risk, step)
    if text is None:
        return [f"{WEB_COUNTS}: не нашёл счётчики операций — поправьте числа руками (браузерный тест)"]
    if text != tree.read(WEB_COUNTS):
        tree.write(WEB_COUNTS, text)
    return []


@dataclass
class Made:
    """Операция, сделанная заготовкой: что о ней записано в её файле."""

    name: str
    no: int
    risk: str


MADE_RE = re.compile(re.escape(MARK) + r" operation=(\w+) no=(\d+) class=(READ|DRAFT)")


def made_operations(root: Path) -> list[Made]:
    out = []
    for path in sorted((root / OPS_DIR).glob("*.py")):
        m = MADE_RE.search(path.read_text(encoding="utf-8"))
        if m:
            out.append(Made(m.group(1), int(m.group(2)), m.group(3)))
    return out


def plan_remove(name: str, root: Path) -> tuple[Tree, list[str]]:
    made = {m.name: m for m in made_operations(root)}
    if name not in made:
        raise SpecError([f"операции {name}, сделанной заготовкой, нет. Есть: {', '.join(made) or 'ни одной'}"])
    op = made[name]
    tree, notes = Tree(root), []
    later = [m.key for m in json_members(tree.read(TEXTS), "catalog.operations") if int(m.key) > op.no]
    if later:
        numbers = ", ".join(sorted(later, key=int))
        raise SpecError([f"номера операций идут подряд: сначала уберите операции после неё — № {numbers}"])
    shadow = shadow_spec(op)
    for rel in (shadow.op_file, shadow.test_file, *shadow.scenario_files):
        if not tree.exists(rel):
            continue
        if MARK not in tree.read(rel):
            notes.append(f"{rel}: пометки заготовки нет — файл не тронут")
            continue
        tree.delete(rel)
    tree.write(OPS_INIT, edit_init(tree.read(OPS_INIT), name, add=False))
    tree.write(STUB, edit_stub(tree.read(STUB), name, "", add=False))
    tree.write(TEXTS, drop_texts(tree.read(TEXTS), name, op.no))
    if (text := mark_number(tree.read(TEXTS_TEST), op.no, add=False)) is not None:
        tree.write(TEXTS_TEST, text)
    notes += web_counts(tree, op.risk, -1)
    return tree, notes


# --- Проверка и след --------------------------------------------------------------------------------------
TRACE_DIRS = ("apps", "texts", "evals", "tests")
TRACE_SKIP = {"node_modules", "__pycache__", "dist", ".cache", "reports", "human"}


def traces(name: str, root: Path) -> list[str]:
    """Где в проекте ещё встречается имя операции: после remove список пуст."""
    rx = re.compile(rf"(?<![\w]){re.escape(name)}(?![a-z0-9])")
    found = []
    for top in TRACE_DIRS:
        base = root / top
        files = [base] if base.is_file() else sorted(base.rglob("*")) if base.is_dir() else []
        for path in files:
            if not path.is_file() or TRACE_SKIP & set(path.relative_to(root).parts):
                continue
            if path.suffix not in (".py", ".json", ".yaml", ".md", ".ts", ".tsx") or path.name == "new_operation.py":
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            if rx.search(text):
                found.append(path.relative_to(root).as_posix())
    return found


def own_text_problems(name: str, no: int, root: Path) -> list[str]:
    """Нарушения правил texts/ только в текстах этой операции: чужие тексты операцию не валят."""
    sys.path.insert(0, str(root / "texts"))
    import check_texts

    data = json.loads((root / TEXTS).read_text(encoding="utf-8"))
    rules, _ = check_texts.load_banned()
    mine = re.compile(rf"(^|\.)({re.escape(name)}(__\w+)?|operations\.{no})(\.|\[|$)")
    out = []
    for where, text in check_texts.walk(data, ""):
        if mine.search(where):
            out += check_texts.check_string(f"agent.ru.json: {where}", text, rules, user_phrase=".examples[" in where)
    return out


def check_operations(names: list[str], root: Path) -> bool:
    """Проверить операции: линтер, тест из требования, границы реестра, прежние фразы, каталог, сценарии."""
    made = {m.name: m for m in made_operations(root)}
    unknown = [n for n in names if n not in made]
    if unknown:
        print(f"Операций {', '.join(unknown)}, сделанных заготовкой, нет. Есть: {', '.join(made) or 'ни одной'}")
        return False
    specs = [shadow_spec(made[n]) for n in names]
    python, _ = hw.tools_python()
    env = hw.base_env({"AGENT_LLM_PROVIDER": "stub", "HW_TESTING": "1", "PYTHONPATH": str(root)})
    if not (root / ".venv").exists():
        python = sys.executable  # копия проекта: работаем тем же Python, которым запущены
    guards = [t for t in GUARD_TESTS if (root / t).is_file()]
    ids = [x for s in specs for rel in s.scenario_files for x in ("--id", Path(rel).stem)]
    pytest = [python, "-m", "pytest", "--no-header"]
    ops, tests = [s.op_file for s in specs], [s.test_file for s in specs]
    steps = [
        ("линтер", [python, "-m", "ruff", "check", *ops, *tests, OPS_INIT, STUB], 120),
        ("тест из требования", [*pytest, *tests], 600),
        ("границы реестра и прежние фразы", [*pytest, *guards], 900),
        ("каталог и описания", [*pytest, TEXTS_TEST, "-k", TEXT_TESTS], 300),
        ("сценарии", [python, "evals/run.py", *ids, "--no-report", "-v", "--stage", str(SCENARIO_STAGE)], 600),
    ]
    ok = True
    texts_bad = [line for s in specs for line in own_text_problems(s.name, s.no, root)]
    if texts_bad:
        ok = False
        print("[FAIL] тексты операции")
        print(textwrap.indent("\n".join(texts_bad), "       "))
    else:
        print("[ OK ] тексты операции: без цифр, чужих терминов и лишних знаков")
    for title, args, timeout in steps:
        res = hw.run_capture(args, cwd=root, env=env, timeout=timeout)
        lines = [line for line in res.output.strip().splitlines() if line.strip()]
        if res.code == 0:
            good = [x for x in lines if re.search(r"passed|All checks|EVALS=", x)] or lines[-1:]
            print(f"[ OK ] {title}: {good[-1].strip() if good else 'без замечаний'}", flush=True)
        else:
            ok = False
            print(f"[FAIL] {title}", flush=True)
            print(textwrap.indent(hw.tail(res.output, 40), "       "), flush=True)
    return ok


def shadow_spec(op: Made) -> Spec:
    """Описание операции по её пометке: имя, номер и класс — этого хватает, чтобы найти её файлы."""
    return Spec(name=op.name, title="", risk=op.risk, section="", phrases=[], words="", requirement="", no=op.no)


# --- Показ на выдуманных операциях в копии проекта -------------------------------------------------------
COPY = ("apps/__init__.py", "apps/agent", "apps/common", "apps/mcp", "apps/mockbank", "apps/mockbank_b",
        "apps/registry", "apps/telegram", WEB_COUNTS, "texts", "evals", "tests", "scripts", "demo",
        "docs/03-concept.md", "conftest.py", "pyproject.toml")  # fmt: skip
# Выдуманные операции для показа: таких в банке не бывает, поэтому с настоящими новыми они не столкнутся.
DEMO: dict[str, dict[str, Any]] = {
    "read": {
        "name": "list_badge_names", "title": "Имена для бейджей", "class": "READ", "section": "service",
        "reads": "list_employees", "show": ["name=Сотрудник", "position=Должность"],
        "phrase": ["Кому печатать бейджи?", "Покажи имена для бейджей", "Пакажы імёны для бэйджаў"],
        "words": r"бейдж|бэйдж", "requirement": "Клиент видит, кому из сотрудников печатать бейдж.",
    },
    "draft": {
        "name": "order_gift_coins", "title": "Сувенирные монеты", "class": "DRAFT", "section": "service",
        "document": "other",
        "field": [
            "pickup_date:date:Когда забрать:На какую дату заказать монеты?",
            "amount:money:Сумма:На какую сумму заказать монеты?",
            "address:text?:Адрес:Куда привезти?",
        ],
        "phrase": ["Закажи сувенирные монеты на 05.12.2026, 1 200 рублей",
                   "Нужны сувенирные монеты завтра, на 800 рублей", "Замові сувенірныя манеты на заўтра"],
        "words": r"сувенирн", "requirement": "Клиент заказывает сувенирные монеты на дату; сумму называет сам.",
    },
    "payment": {
        "name": "pay_market_place", "title": "Плата за торговое место", "class": "DRAFT", "section": "payments",
        "document": "payment", "payee": "Ковалёв", "field": ["amount:money:Сумма:Сколько заплатить за торговое место?"],
        "phrase": ["Плата за торговое место 120 рублей", "Торговое место, 120 рублей",
                   "Падрыхтуй плату за гандлёвае месца, 120 рублёў"],
        "words": r"торгов\w+\s+мест|гандлев\w+\s+месц",
        "requirement": "Клиент готовит платёж за торговое место известному получателю, сумму называет сам.",
    },
}  # fmt: skip


def copy_project(target: Path) -> None:
    skip = shutil.ignore_patterns("node_modules", "__pycache__", "dist", "*.pyc", ".pytest_cache", "reports")
    for rel in COPY:
        src, dst = ROOT / rel, target / rel
        if src.is_dir():
            shutil.copytree(src, dst, ignore=skip)
        elif src.is_file():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
    (target / "evals" / "reports").mkdir(parents=True, exist_ok=True)


def snapshot(root: Path) -> dict[str, bytes]:
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file() and not {"__pycache__", ".cache", ".ruff_cache", ".pytest_cache"} & set(p.parts)
    }


def ready_specs() -> dict[str, dict[str, Any]]:
    """Готовые описания: короткое имя файла → описание."""
    return {p.stem: load_spec_file(p) for p in sorted(READY_DIR.glob("*.yaml"))}


def demo(only: str | None, ready: bool = False) -> bool:
    """Создать → проверить → убрать операции в копии проекта; след не остаётся. ready — готовые описания."""
    chosen = list(ready_specs().values()) if ready else [DEMO[only]] if only else list(DEMO.values())
    names = [str(v["name"]) for v in chosen]
    with tempfile.TemporaryDirectory(prefix="demo-", dir=hw.cache_dir("newop"), ignore_cleanup_errors=True) as raw:
        root = Path(raw)
        copy_project(root)
        before = snapshot(root)
        print(f"Копия проекта: {hw.rel(root)}", flush=True)
        steps: list[list[str]] = []
        for i, values in enumerate(chosen):
            spec_file = root / ".cache" / f"spec-{i}.json"
            spec_file.parent.mkdir(exist_ok=True)
            spec_file.write_text(json.dumps(values, ensure_ascii=False), encoding="utf-8")
            steps.append(["create", "--spec", str(spec_file)])
        steps.append(["check", *(x for n in names for x in ("--name", n))])
        steps += [["remove", "--name", n] for n in reversed(names)]
        env = hw.base_env({"PYTHONPATH": str(root)})
        script = str(root / "scripts" / "new_operation.py")
        good = True
        for args in steps:
            print(f"== {args[0]} {' '.join(a for a in args[1:] if not a.startswith('--') and a in names)}", flush=True)
            res = hw.run_capture([sys.executable, script, *args], cwd=root, env=env, timeout=2400)
            print(textwrap.indent(res.output.strip(), "  "), flush=True)
            if res.code != 0:
                good = False
                break
        after = snapshot(root)
        diff = sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))
        if good and diff:
            good = False
            print(f"След остался: {', '.join(diff[:10])}")
    titles = ", ".join(f"«{v['title']}» ({v['class']})" for v in chosen)
    print(f"{titles}: {'созданы → проверены → убраны, след не остался' if good else 'НЕ ВЫШЛО'}", flush=True)
    return good


# --- Команды ------------------------------------------------------------------------------------------------
def load_spec_file(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise SpecError([f"нет файла описания {path}"])
    text = path.read_text(encoding="utf-8-sig")
    try:
        if path.suffix == ".json":
            found = json.loads(text)
        else:
            import yaml

            found = yaml.safe_load(text)
    except Exception as exc:  # noqa: BLE001 — у json и yaml свои исключения, человеку нужна строка
        mark = getattr(exc, "problem_mark", None)
        at = f", строка {mark.line + 1}" if mark is not None else ""
        why = getattr(exc, "problem", None) or str(exc)
        hint = " — слова с обратной чертой пишите в одинарных кавычках" if "escape" in str(why) else ""
        raise SpecError([f"описание {path.name} не читается{at}: {why}{hint}"]) from exc
    if not isinstance(found, dict):
        raise SpecError([f"описание {path.name}: нужны строки «имя: значение»"])
    return found


def cmd_create(args: argparse.Namespace) -> int:
    values: dict[str, Any] = load_spec_file(args.spec) if args.spec else {}
    for key in ("name", "title", "class", "section", "words", "requirement", "reads", "answer", "document", "kind",
                "payee", "plan", "brief", "mcp", "phrase", "field", "show", "arg"):  # fmt: skip
        given = getattr(args, "risk" if key == "class" else key)
        if given:
            values[key] = given
    spec = spec_from(values)
    validate(spec, ROOT)
    tree, notes = plan_create(spec, ROOT)
    warnings = stolen_phrases(spec)
    if args.dry_run:
        print(f"Операция № {spec.no} «{spec.title}» ({spec.risk}) — что изменится:")
        for rel in tree.changed:
            print(f"  {'~' if (ROOT / rel).is_file() else '+'} {rel}")
        for line in warnings:
            print(f"ВНИМАНИЕ: {line}")
        return 0
    done = tree.commit()
    print(f"Операция № {spec.no} «{spec.title}» ({spec.risk}) создана:")
    for line in [*done, *(f"! {n}" for n in notes)]:
        print(f"  {line}")
    if spec.is_draft:
        how = "кодом" if spec.confirm == "code" else "кнопкой"
        print(f"Документ — {doc_type(spec)}, подтверждает человек {how}; способ ставит банк по типу документа.")
    for line in warnings:
        print(f"ВНИМАНИЕ: {line}")
    print("Дальше:")
    print(f"  1. py scripts/new_operation.py check --name {spec.name}")
    print(f"  2. дописать обработчик под требование: {spec.op_file} (тест: {spec.test_file})")
    print("  3. тексты для человека: texts/agent.ru.json, operations." + spec.name)
    print("  4. .venv\\Scripts\\python.exe scripts\\opmap.py — таблица операций; строка в work/TZ-MAP.md")
    return 0


def cmd_remove(args: argparse.Namespace) -> int:
    tree, notes = plan_remove(args.name, ROOT)
    for line in [*tree.commit(), *(f"! {n}" for n in notes)]:
        print(f"  {line}")
    left = traces(args.name, ROOT)
    if left:
        print("Имя операции ещё встречается (правки руками — уберите сами):")
        for rel in left:
            print(f"  {rel}")
        return 1
    print(f"Операция {args.name} убрана, след не остался.")
    return 0


def cmd_list(_: argparse.Namespace) -> int:
    made = made_operations(ROOT)
    print(f"Сделано заготовкой: {len(made)}")
    for m in made:
        print(f"  № {m.no}  {m.risk:5}  {m.name}")
    here = {m.name for m in made}
    print("Готовые описания (scripts/ready_ops):")
    for stem, values in ready_specs().items():
        state = " — уже создана" if values.get("name") in here else ""
        print(f"  {stem + '.yaml':24} {values.get('title')}{state}")
    return 0


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Заготовка новой операции помощника")
    sub = p.add_subparsers(dest="command", required=True)
    c = sub.add_parser("create", help="создать операцию")
    c.add_argument("--spec", type=Path, help="описание файлом .yaml или .json: те же имена, что у параметров")
    c.add_argument("--name", help="имя латиницей: list_my_staff")
    c.add_argument("--title", help="название для человека: «Мои сотрудники»")
    c.add_argument("--class", dest="risk", help="READ — показать, DRAFT — подготовить документ на подпись")
    c.add_argument("--section", help="раздел: accounts, counterparties, payments, budget, invoices, products, service")
    c.add_argument("--phrase", action="append", help="как об этом просит человек; нужно три")
    c.add_argument("--words", help="слова просьбы регулярным выражением: «инкасс?ац»")
    c.add_argument("--requirement", help="требование словами заказчика — из него тест и сценарии")
    c.add_argument("--reads", help="READ: метод банка, откуда данные (list_employees)")
    c.add_argument("--arg", action="append", help="READ: постоянный аргумент метода, имя=значение")
    c.add_argument("--show", action="append", help="READ: какие поля показать, поле=Подпись")
    c.add_argument("--answer", help="READ без данных банка: справка словами")
    c.add_argument("--document", choices=DOCUMENTS, help="DRAFT: other — заявление, request — заявка, payment — платёж")
    c.add_argument("--kind", help="DRAFT request: вид заявки из списка банка")
    c.add_argument("--field", action="append", help="DRAFT: имя:вид:Название[:Вопрос]; money, date, text, choice(А|Б)")
    c.add_argument("--payee", help="DRAFT payment: имя получателя из справочника клиента")
    c.add_argument("--plan", help="название шага маршрута, до 18 знаков")
    c.add_argument("--brief", help="краткий итог; подстановки {count}, {details}, {amount}, {counterparty}")
    c.add_argument("--mcp", help="описание для внешней программы, до 140 знаков")
    c.add_argument("--dry-run", action="store_true", help="только показать, что изменится")
    s = sub.add_parser("check", help="проверить операцию (или несколько сразу)")
    s.add_argument("--name", required=True, action="append")
    r = sub.add_parser("remove", help="убрать операцию без следа")
    r.add_argument("--name", required=True)
    sub.add_parser("list", help="операции, сделанные заготовкой")
    d = sub.add_parser("demo", help="показать на выдуманных операциях в копии проекта")
    d.add_argument("--only", choices=sorted(DEMO), help="одна из выдуманных операций")
    d.add_argument("--ready", action="store_true", help="готовые описания из scripts/ready_ops")
    return p


def ensure_venv(argv: list[str]) -> int | None:
    """Скрипту нужны библиотеки проекта: запустили системным Python — перезапускаем его из .venv."""
    if importlib.util.find_spec("pydantic") is not None:
        return None
    python, found = hw.tools_python()
    if not found:
        print("Нет .venv с библиотеками проекта: сначала py scripts\\setup.py")
        return 1
    # вывод идёт сразу на экран: проверка длится минуты, человек видит, что она не зависла
    again = [python, "-u", str(Path(__file__).resolve()), *argv]
    return subprocess.run(again, env=hw.base_env(), check=False, timeout=3600).returncode


def main(argv: list[str] | None = None) -> int:
    hw.setup_console()
    argv = sys.argv[1:] if argv is None else argv
    code = ensure_venv(argv)
    if code is not None:
        return code
    sys.path.insert(0, str(ROOT))
    import os

    os.environ.setdefault("HW_TESTING", "1")  # .env не читается, модель — встроенные правила
    args = parser().parse_args(argv)
    try:
        if args.command == "check":
            code = 0 if check_operations(args.name, ROOT) else 1
        elif args.command == "demo":
            code = 0 if demo(args.only, args.ready) else 1
        else:
            code = {"create": cmd_create, "remove": cmd_remove, "list": cmd_list}[args.command](args)
    except SpecError as exc:
        print("Не вышло:")
        for problem in exc.problems:
            print(f"  — {problem}")
        code = 1
    print("NEWOP=OK" if code == 0 else "NEWOP=FAIL")
    return code


if __name__ == "__main__":
    sys.exit(main())
