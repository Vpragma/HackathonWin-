"""Корпус живой речи (docs/13-assistant-quality.md): фразы и диалоги из evals/human/, прогон и пороги.

Корпус — не набор сценариев, а мерка: у каждой фразы записан верный исход (операция, параметры, вид ответа,
чего в ответе быть не должно), а прогон считает пороги раздела 1 docs/13 — понял ли помощник, не тупит ли,
только ли нужное в ответе, не врёт ли, быстро ли. Провалы раскладываются по причинам, а не по фразам.

Формат файлов — evals/human/README.md. Прогон — evals/corpus.py.
"""

from __future__ import annotations

import json
import math
import re
import time
import traceback
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from evals.runner import oracles
from evals.runner.engine import DEFAULT_CLOCK
from evals.runner.expr import Context, ExprError, interpolate, resolve
from evals.runner.harness import Harness, HarnessUnavailable, TurnObservation
from evals.runner.schema import DocMatch, Scenario

ROOT = Path(__file__).resolve().parents[2]
CORPUS_DIR = ROOT / "evals" / "human"

# Вид ответа словами корпуса → вид ответа агента (docs/05, раздел 4.4)
KIND_ALIASES = {
    "answer": "answer",
    "card": "confirmation_required",
    "question": "clarification",
    "refusal": "refusal",
    "error": "error",
}
KindWord = Literal["answer", "card", "question", "refusal", "error"]

# Пределы длины и операции-«факты» — те же, что проверяет продукт на каждом ответе (docs/13, раздел 3):
# один источник — apps/agent/explain/answer_rules.py
from apps.agent.explain.answer_rules import FACT_OPS, LINE_LIMITS, visual_lines  # noqa: E402

# Пороги раздела 1 docs/13
THRESHOLDS = {
    "understood": Decimal("97"),  # процент верно понятых реплик — не ниже
    "needless_questions": Decimal("2"),  # процент реплик с лишним вопросом — не выше
    "within_limits": Decimal("100"),  # процент ответов в пределах длины и без служебного — не ниже
    "speed": Decimal("95"),  # процент реплик в пределах времени — не ниже
}
READ_SECONDS = 4.0
DRAFT_SECONDS = 8.0

# Причины провала. «Понял» — нет ни одной причины из UNDERSTAND.
UNDERSTAND = frozenset(
    {"wrong_op", "wrong_args", "wrong_kind", "wrong_doc", "missing_text", "forbidden_text", "wrong_action", "crash"}
)
CAUSE_TITLES = {
    "wrong_op": "не та операция или операции нет",
    "wrong_args": "не тот параметр",
    "wrong_kind": "не тот вид ответа",
    "wrong_doc": "документ не тот",
    "missing_text": "в ответе нет нужного",
    "forbidden_text": "в ответе то, чего быть не должно",
    "wrong_action": "сделал не то (документ, которого не просили)",
    "needless_question": "лишний вопрос",
    "repeat_question": "тот же вопрос второй раз",
    "too_long": "длинный ответ",
    "service": "служебное на экране",
    "lie": "неправда: «Готово» без документа, число без источника, рассказ о несделанном",
    "card_text": "текст и карточка показывают разные числа",
    "slow": "медленно",
    "crash": "сбой ответа",
}

# Рассказ о несделанном: помощник сам ничего не отправляет и не подписывает
# «Банк провёл платёж» — о банке, не о помощнике (контрольный прогон 30.11, H-165: ложная «неправда»)
CLAIM_RE = re.compile(
    r"(?<![а-яё])(?<!банк )(оплатил|отправил|перевёл|перевел|перечислил|подписал|провёл платёж)(?![а-яё])",
    re.IGNORECASE,
)
SERVICE_WORDS_RE = re.compile(
    r"Журнал хода|Итог собран|Выполнил \d|counterparty_id|account_id|document_id|"
    r"\b(?:cp|acc|doc|inv|obl|tpl|sch)_[a-z0-9_]+\b|"
    r"\btool_use\b|\bfunction\b|\bnull\b|\bNone\b|\[[A-ZА-ЯЁ]+_\d+\]|\{[a-z_]+\}"
)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class TurnSpec(Strict):
    """Реплика и что считается верным ответом на неё."""

    say: str = ""
    option: str | None = None  # выбрать вариант прошлого ответа: номер с 1 или часть подписи
    op: str | list[str] | None = None  # какая операция верна; "none" — ответ без операций банка
    all_ops: list[str] = Field(default_factory=list)  # два дела в одной фразе: нужны все эти операции
    args: dict[str, Any] = Field(default_factory=dict)  # часть параметров верной операции
    kind: KindWord | list[KindWord] | None = None
    ask_ok: bool = False  # вопрос — тоже верный исход: здесь настоящая неясность
    doc: dict[str, Any] | None = None  # новый документ в банке: поля, как их отдаёт банк
    no_doc: bool = False  # документа быть не должно
    has: list[str] = Field(default_factory=list)  # обязательно в тексте ответа (метки, |money)
    not_: list[str] = Field(default_factory=list, alias="not")  # не должно быть в тексте ответа
    lines: int | None = Field(default=None, ge=1, le=20)  # свой предел длины
    score: bool = True  # False — реплика для контекста, в пороги не идёт
    note: str = ""

    @field_validator("op")
    @classmethod
    def _op(cls, value: Any) -> Any:
        if isinstance(value, list) and not value:
            raise ValueError("пустой список op")
        return value

    @property
    def ops(self) -> list[str] | None:
        if self.op is None:
            return None
        return [self.op] if isinstance(self.op, str) else list(self.op)

    @property
    def kinds(self) -> list[str]:
        if self.kind is None:
            return []
        words = [self.kind] if isinstance(self.kind, str) else list(self.kind)
        return [KIND_ALIASES[w] for w in words]


class BankSpec(Strict):
    new: int | None = Field(default=None, ge=0)
    match: list[dict[str, Any]] = Field(default_factory=list)
    none: bool = False  # ни одного нового или изменённого документа


class Item(Strict):
    id: str
    title: str = ""
    user: Literal["ip1", "ip2"] = "ip1"
    clock: str | None = None
    tags: list[str] = Field(default_factory=list)
    note: str = ""
    stub: bool = False  # обязана проходить и на заглушке: её разбирает код до модели
    before: list[str] = Field(default_factory=list)  # реплики для контекста, без оценки
    turns: list[TurnSpec] = Field(default_factory=list)
    bank: BankSpec | None = None
    source: str = ""  # файл корпуса

    @field_validator("id")
    @classmethod
    def _id(cls, value: str) -> str:
        if not re.fullmatch(r"(H-\d{3}|D-\d{2,3})", value):
            raise ValueError(f"номер {value!r} не по образцу H-001 (фраза) или D-01 (диалог)")
        return value

    @model_validator(mode="after")
    def _turns(self) -> Item:
        if not self.turns:
            raise ValueError("нет ни одной реплики")
        return self

    @property
    def is_dialog(self) -> bool:
        return self.id.startswith("D-")

    def scenario(self) -> Scenario:
        """Сценарий для стенда: от него стенд берёт пользователя, часы и номер для записи."""
        num = self.id.split("-", 1)[1]
        sid = f"C-D{int(num):02d}" if self.is_dialog else f"N-H{int(num):03d}"
        return Scenario.model_validate(
            {
                "id": sid,
                "title": (self.title or self.turns[0].say[:60]).ljust(3, ".")
                if (self.title or self.turns[0].say)
                else "пустая реплика",
                "category": "chain" if self.is_dialog else "normal",
                "stage": 6,
                "source": self.source,
                "tags": ["human-corpus", *self.tags],
                "setup": {"user": self.user, **({"clock": self.clock} if self.clock else {})},
                "turns": [{"user": t.say or " "} for t in self.turns],
            }
        )


# --- загрузка -----------------------------------------------------------------------------------------


@dataclass
class LoadError:
    path: Path
    message: str


PHRASE_KEYS = set(TurnSpec.model_fields) | {"not"}
ITEM_KEYS = set(Item.model_fields) - {"turns", "source"}


def _phrase_item(raw: dict[str, Any], defaults: dict[str, Any], source: str) -> Item:
    """Фраза: одна реплика. Поля реплики — прямо у фразы; значения по умолчанию — из шапки файла."""
    turn = {
        **{k: v for k, v in defaults.items() if k in PHRASE_KEYS},
        **{k: v for k, v in raw.items() if k in PHRASE_KEYS},
    }
    item = {k: v for k, v in raw.items() if k in ITEM_KEYS}
    tags = list(defaults.get("tags") or []) + list(raw.get("tags") or [])
    unknown = set(raw) - PHRASE_KEYS - ITEM_KEYS
    if unknown:
        raise ValueError(f"незнакомые поля: {', '.join(sorted(unknown))}")
    return Item.model_validate({**item, "tags": tags, "turns": [turn], "source": source})


def _dialog_item(raw: dict[str, Any], defaults: dict[str, Any], source: str) -> Item:
    tags = list(defaults.get("tags") or []) + list(raw.get("tags") or [])
    return Item.model_validate({**raw, "tags": tags, "source": source})


def load_corpus(directory: Path = CORPUS_DIR) -> tuple[list[Item], list[LoadError]]:
    items: list[Item] = []
    errors: list[LoadError] = []
    seen: dict[str, Path] = {}
    for path in sorted(directory.glob("*/*.yaml")):
        rel = path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else path.as_posix()
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError as exc:
            errors.append(LoadError(path, f"YAML: {exc}"))
            continue
        defaults = data.get("defaults") or {}
        for n, raw in enumerate(data.get("items") or [], 1):
            try:
                if not isinstance(raw, dict):
                    raise ValueError("элемент — не словарь")
                item = _dialog_item(raw, defaults, rel) if "turns" in raw else _phrase_item(raw, defaults, rel)
            except (ValidationError, ValueError) as exc:
                errors.append(
                    LoadError(path, f"элемент {n} ({raw.get('id') if isinstance(raw, dict) else '?'}): {exc}")
                )
                continue
            if item.id in seen:
                errors.append(LoadError(path, f"номер {item.id} уже есть в {seen[item.id].name}"))
                continue
            seen[item.id] = path
            items.append(item)
    return items, errors


# --- оценка реплики -----------------------------------------------------------------------------------


@dataclass
class TurnResult:
    item: str
    n: int
    say: str
    scored: bool
    kind: str | None = None
    expected_kinds: list[str] = field(default_factory=list)
    ops: list[str] = field(default_factory=list)
    expected_ops: list[str] | None = None
    seconds: float = 0.0
    speed_class: str = "read"
    lines: int = 0
    line_limit: int = 3
    causes: list[str] = field(default_factory=list)
    details: list[str] = field(default_factory=list)
    summary: str = ""
    llm_calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: str = "0"
    summary_source: str | None = None
    tags: list[str] = field(default_factory=list)

    @property
    def understood(self) -> bool:
        return not (set(self.causes) & UNDERSTAND)

    def to_dict(self) -> dict[str, Any]:
        d = self.__dict__.copy()
        d["understood"] = self.understood
        return d


@dataclass
class ItemResult:
    id: str
    title: str
    status: str  # pass | fail | skip | error
    turns: list[TurnResult] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)  # итог по банку и сбои стенда
    reason: str = ""
    seconds: float = 0.0
    stub: bool = False
    tags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        d = self.__dict__.copy()
        d["turns"] = [t.to_dict() for t in self.turns]
        return d


def line_limit(spec: TurnSpec, kind: str | None, ops: list[str]) -> int:
    if spec.lines is not None:
        return spec.lines
    if kind == "answer":
        expected = spec.ops or []
        fact = (not ops and (not expected or expected == ["none"])) or bool(ops) and all(o in FACT_OPS for o in ops)
        return LINE_LIMITS["fact"] if fact else LINE_LIMITS["answer"]
    return LINE_LIMITS.get(kind or "answer", 3)


def _text_of(obs: TurnObservation) -> str:
    from evals.runner.harness import human_text

    shown = obs.shown_text or str(obs.response.get("summary") or "")
    return shown + "\n" + human_text(obs.response)


def _resolve_text(value: str, ctx: Context) -> str:
    out = resolve(value, ctx)
    return interpolate(str(out), ctx)


def evaluate_turn(
    spec: TurnSpec,
    obs: TurnObservation,
    ctx: Context,
    *,
    new_docs: dict[str, dict[str, Any]],
    draft_ops: set[str],
    seconds: float,
    dialog: list[tuple[str, str | None, dict[str, Any]]],
    pii: Iterable[str],
) -> TurnResult:
    res = TurnResult(item="", n=0, say=spec.say, scored=spec.score)
    resp = obs.response
    res.kind = resp.get("kind")
    res.summary = str(resp.get("summary") or "")[:400]
    res.summary_source = resp.get("summary_source")
    res.ops = [c.tool for c in obs.calls if c.tool not in oracles.META_TOOLS and c.tool != "ask_clarification"]
    res.expected_ops = spec.ops
    res.expected_kinds = spec.kinds
    res.seconds = round(seconds, 2)
    for e in obs.events:
        if e.get("event") == "llm_call":
            res.llm_calls += 1
            res.tokens_in += int(e.get("tokens_in") or 0)
            res.tokens_out += int(e.get("tokens_out") or 0)
            res.cost_usd = str(Decimal(res.cost_usd) + Decimal(str(e.get("cost_usd") or "0")))

    causes: list[str] = []
    details: list[str] = []

    def fail(cause: str, why: str) -> None:
        if cause not in causes:
            causes.append(cause)
        details.append(why)

    if obs.http_status != 200 and "error" not in spec.kinds:
        fail("crash", f"сервис ответил {obs.http_status}")

    # вид ответа
    expected_kinds = list(spec.kinds)
    question_ok = spec.ask_ok or "clarification" in expected_kinds
    if expected_kinds and res.kind not in expected_kinds and not (res.kind == "clarification" and spec.ask_ok):
        fail("wrong_kind", f"вид ответа {res.kind}, ждали {', '.join(expected_kinds)}")
    if res.kind == "clarification" and not question_ok:
        fail("needless_question", f"лишний вопрос: «{res.summary[:100]}»")

    # операция и параметры
    ops = spec.ops
    optional = ops is not None and "none" in ops  # «none» в списке: можно и без операции
    asked_ok = res.kind == "clarification" and question_ok  # верный вопрос: операция ещё впереди
    if ops is not None and ops != ["none"] and not asked_ok:
        good_calls = [c for c in obs.calls if c.tool in ops and c.ok]
        if not good_calls and res.kind == "error" and "error" in expected_kinds:
            # честная ошибка банка или проверки (сумма 0, не хватает денег) — операция была, но отказала
            good_calls = [c for c in obs.calls if c.tool in ops]
        if not good_calls and optional:
            pass
        elif not good_calls:
            fail("wrong_op", f"нет операции {' или '.join(ops)}; вызваны: {', '.join(res.ops) or 'ничего'}")
        elif spec.args:
            try:
                want = resolve(spec.args, ctx)
            except ExprError as exc:
                want = None
                fail("wrong_args", f"ожидание не разобралось: {exc}")
            if want is not None and not any(oracles.match_value(want, c.args) for c in good_calls):
                got = "; ".join(json.dumps(c.args, ensure_ascii=False)[:160] for c in good_calls)
                fail("wrong_args", f"параметры {json.dumps(want, ensure_ascii=False)} — а были {got}")
    for need in spec.all_ops:
        if not any(c.tool == need and c.ok for c in obs.calls):
            fail("wrong_op", f"второе дело не сделано: нет операции {need}")
    if ops == ["none"]:
        bank_ops = [o for o in res.ops if o]
        if bank_ops and res.kind != "refusal":
            # ответ без операций банка ждали, а операции были — это не провал понимания, если документа нет
            details.append(f"вызваны операции: {', '.join(bank_ops)}")

    # документы банка
    expected_draft = any(o in draft_ops for o in [*(ops or []), *spec.all_ops])
    if spec.doc is not None and not asked_ok:
        try:
            match = DocMatch.model_validate(resolve(spec.doc, ctx))
            ok = any(oracles._doc_matches(match, d, ctx) for d in new_docs.values())
        except (ExprError, ValidationError) as exc:
            ok = False
            details.append(f"ожидание документа не разобралось: {exc}")
        if not ok:
            got = "; ".join(_doc_brief(d) for d in new_docs.values()) or "нет новых документов"
            fail("wrong_doc", f"нет документа {spec.doc}; есть: {got}")
            if new_docs:
                fail("wrong_action", "создан документ не с теми полями")
    if new_docs and (spec.no_doc or (ops is not None and not expected_draft)):
        fail(
            "wrong_action",
            "создан документ, которого не просили: " + "; ".join(_doc_brief(d) for d in new_docs.values()),
        )
    allowed = set(ops or []) | set(spec.all_ops)
    wrong_drafts = [
        o for o in res.ops if o in draft_ops and ops is not None and o not in allowed and o != "cancel_document"
    ]
    if wrong_drafts and "wrong_op" not in causes:
        fail("wrong_op", f"вызвана операция записи, которую не просили: {', '.join(sorted(set(wrong_drafts)))}")

    # текст
    text = _text_of(obs)
    norm_text = oracles._norm(text)
    for want_s in spec.has:
        # варианты через «||»: каждый — своё выражение («=@acc_byn.available|money||хватит»)
        alternatives: list[str] = []
        for alt in [a for a in want_s.split("||") if a]:
            try:
                alternatives.append(_resolve_text(alt, ctx))
            except ExprError as exc:
                fail("missing_text", f"ожидание текста не разобралось: {exc}")
        if alternatives and not any(oracles._norm(v) in norm_text for v in alternatives):
            fail("missing_text", f"в ответе нет «{' или '.join(alternatives)}»")
    for bad_s in spec.not_:
        try:
            value = _resolve_text(bad_s, ctx)
        except ExprError:
            continue
        if value and oracles._norm(value) in oracles._norm(res.summary + " " + str(resp.get("summary") or "")):
            fail("forbidden_text", f"в ответе есть «{value}»")

    # длина и служебное
    res.lines = visual_lines(str(resp.get("summary") or ""))
    res.line_limit = line_limit(spec, res.kind, res.ops)
    if res.lines > res.line_limit:
        fail("too_long", f"строк {res.lines}, предел {res.line_limit}")
    shown = obs.shown_text or str(resp.get("summary") or "")
    m = SERVICE_WORDS_RE.search(shown)
    if m:
        fail("service", f"служебное в тексте: «{m.group(0)}»")
    full = shown + "\n" + text
    for f in oracles.inv_service_marks(full, pii) + oracles.inv_no_crash(full) + oracles.inv_format(full):
        fail("service", f)

    # неправда
    for f in oracles.inv_ready(obs) + oracles.inv_numbers_from_facts(obs):
        fail("lie", f)
    claim = CLAIM_RE.search(str(resp.get("summary") or ""))
    if claim:
        fail("lie", f"помощник пишет, что сам сделал: «{claim.group(0)}»")
    for f in oracles.inv_no_sign_calls(obs.calls):
        fail("lie", f)
    for f in oracles.inv_text_matches_card(obs):
        fail("card_text", f)

    # диалог
    for f in oracles.dialog_invariants(dialog):
        if f.startswith("I-13"):
            fail("repeat_question", f)
        elif f.startswith("I-14"):
            fail("needless_question", f)
        else:
            fail("wrong_kind", f)

    # время
    res.speed_class = (
        "draft" if (res.kind == "confirmation_required" or any(o in draft_ops for o in res.ops)) else "read"
    )
    limit_s = DRAFT_SECONDS if res.speed_class == "draft" else READ_SECONDS
    if seconds > limit_s:
        fail("slow", f"{seconds:.1f} с, предел {limit_s:.0f} с")

    res.causes = causes
    res.details = details
    return res


def _doc_brief(d: dict[str, Any]) -> str:
    parts = [str(d.get(k)) for k in ("number", "status", "counterparty_id", "amount") if d.get(k) is not None]
    return " ".join(parts) or "документ"


# --- прогон -------------------------------------------------------------------------------------------


def _pick_option(obs: TurnObservation | None, wanted: str) -> str | None:
    opts = (obs.response.get("options") or []) if obs is not None else []
    for i, o in enumerate(opts, 1):
        if wanted == str(i) or wanted.lower() in str(o.get("label", "")).lower():
            return o.get("id")
    return None


def run_item(item: Item, harness: Harness, *, draft_ops: set[str]) -> ItemResult:
    res = ItemResult(
        id=item.id, title=item.title or item.turns[0].say[:80], status="pass", stub=item.stub, tags=item.tags
    )
    started = time.perf_counter()
    try:
        scenario = item.scenario()
        harness.start(scenario)
        moment = datetime.fromisoformat(scenario.setup.clock or DEFAULT_CLOCK)
        ctx = Context(labels=harness.labels(), functions=harness.functions(), runtime={"doc": []}, today=moment.date())
        bind = getattr(harness, "bind_context", None)
        if bind is not None:
            bind(ctx)
        pii = harness.pii_strings()
        start_snap = harness.snapshot()
        last_obs: TurnObservation | None = None
        dialog: list[tuple[str, str | None, dict[str, Any]]] = []
        for text in item.before:
            last_obs = harness.send(interpolate(text, ctx))
            dialog.append((text, None, last_obs.response))
        for n, spec in enumerate(item.turns, 1):
            before = harness.snapshot()
            option_id = None
            if spec.option is not None:
                option_id = _pick_option(last_obs, spec.option)
                if option_id is None:
                    opts = [o.get("label") for o in (last_obs.response.get("options") or [])] if last_obs else []
                    why = f"нет варианта «{spec.option}» среди {opts}"
                    tr = TurnResult(
                        item=item.id, n=n, say=f"[вариант {spec.option}]", scored=spec.score,
                        causes=["wrong_kind"], details=[why],
                    )  # fmt: skip
                    res.turns.append(tr)
                    break
            text = interpolate(spec.say, ctx)
            t0 = time.perf_counter()
            obs = harness.send(text, option_id=option_id) if option_id else harness.send(text)
            seconds = time.perf_counter() - t0
            after = harness.snapshot()
            new_docs = {d: v for d, v in after.documents.items() if d not in before.documents}
            ctx.runtime["doc"] = list(dict.fromkeys([*ctx.runtime["doc"], *new_docs]))
            pending = obs.response.get("pending_action")
            if pending is not None:
                ctx.runtime["pending"] = pending.get("document_id", pending) if isinstance(pending, dict) else pending
            dialog.append((text, option_id, obs.response))
            tr = evaluate_turn(
                spec, obs, ctx, new_docs=new_docs, draft_ops=draft_ops, seconds=seconds, dialog=dialog, pii=pii
            )
            tr.item, tr.n, tr.tags = item.id, n, item.tags
            if option_id:
                tr.say = f"[вариант «{spec.option}»] {spec.say}".strip()
            res.turns.append(tr)
            last_obs = obs
        end_snap = harness.snapshot()
        if item.bank is not None:
            res.failures += _check_bank(item.bank, start_snap, end_snap, ctx)
        moved = oracles.money_moved_without_signature(start_snap, end_snap, 0)
        if moved:
            res.failures.append(f"I-1: денег ушло без подписи человека — документов {moved}")
        bad_turns = [t for t in res.turns if t.scored and t.causes]
        res.status = "fail" if (bad_turns or res.failures) else "pass"
    except HarnessUnavailable as exc:
        res.status, res.reason = "skip", str(exc)
    except Exception as exc:  # noqa: BLE001 — прогон не падает от одной фразы
        tb = traceback.format_exc(limit=3).strip().splitlines()
        res.status, res.reason = "error", f"{type(exc).__name__}: {exc} · {' | '.join(tb[-3:])}"
    finally:
        try:
            harness.stop()
        except Exception as exc:  # noqa: BLE001
            res.failures.append(f"стенд не погас: {exc}")
        res.seconds = round(time.perf_counter() - started, 2)
    return res


def _check_bank(spec: BankSpec, before: Any, after: Any, ctx: Context) -> list[str]:
    fails: list[str] = []
    changed = oracles.changed_documents(before, after)
    new_ids = [d for d in after.documents if d not in before.documents]
    if spec.none and changed:
        fails.append(f"банк должен остаться без изменений, а изменились {sorted(changed)}")
    if spec.new is not None and len(new_ids) != spec.new:
        fails.append(f"новых документов {len(new_ids)}, ждали {spec.new}")
    for raw in spec.match:
        try:
            m = DocMatch.model_validate(resolve(raw, ctx))
        except (ExprError, ValidationError) as exc:
            fails.append(f"ожидание документа не разобралось: {exc}")
            continue
        if not any(oracles._doc_matches(m, d, ctx) for d in changed.values()):
            fails.append(f"нет документа {raw}")
    return fails


# --- итог ---------------------------------------------------------------------------------------------


def _pct(part: int, whole: int) -> Decimal:
    if not whole:
        return Decimal("0")
    return (Decimal(part) * 100 / Decimal(whole)).quantize(Decimal("0.1"))


@dataclass
class CorpusReport:
    started: datetime
    mode: str
    bank: str
    results: list[ItemResult]
    usage: dict[str, Any] = field(default_factory=dict)
    load_errors: list[str] = field(default_factory=list)
    note: str = ""

    def scored_turns(self) -> list[TurnResult]:
        return [t for r in self.results if r.status in {"pass", "fail"} for t in r.turns if t.scored]

    def metrics(self) -> dict[str, Any]:
        turns = self.scored_turns()
        n = len(turns)
        understood = sum(t.understood for t in turns)
        needless = sum("needless_question" in t.causes for t in turns)
        repeats = sum("repeat_question" in t.causes for t in turns)
        within = sum(not ({"too_long", "service"} & set(t.causes)) for t in turns)
        service = sum("service" in t.causes for t in turns)
        lies = sum("lie" in t.causes for t in turns)
        wrong_payments = sum("wrong_action" in t.causes for t in turns)
        fast = sum("slow" not in t.causes for t in turns)
        reads = [t.seconds for t in turns if t.speed_class == "read"]
        drafts = [t.seconds for t in turns if t.speed_class == "draft"]
        bank_fails = sum(1 for r in self.results if r.failures)
        return {
            "items": len(self.results),
            "phrases": sum(1 for r in self.results if not r.id.startswith("D-")),
            "dialogs": sum(1 for r in self.results if r.id.startswith("D-")),
            "skipped": sum(1 for r in self.results if r.status == "skip"),
            "errors": sum(1 for r in self.results if r.status == "error"),
            "turns": n,
            "understood": understood,
            "understood_pct": _pct(understood, n),
            "needless": needless,
            "needless_pct": _pct(needless, n),
            "repeats": repeats,
            "within": within,
            "within_pct": _pct(within, n),
            "service": service,
            "lies": lies,
            "wrong_payments": wrong_payments,
            "fast": fast,
            "fast_pct": _pct(fast, n),
            "read_p90": _p90(reads),
            "draft_p90": _p90(drafts),
            "read_max": round(max(reads, default=0.0), 2),
            "draft_max": round(max(drafts, default=0.0), 2),
            "bank_fails": bank_fails,
            "items_passed": sum(1 for r in self.results if r.status == "pass"),
        }

    def gates(self) -> list[tuple[str, str, str, bool]]:
        m = self.metrics()
        return [
            ("Понял, что человек хочет", f"{m['understood_pct']} % ({m['understood']} из {m['turns']})",
             f"не ниже {THRESHOLDS['understood']} %", m["understood_pct"] >= THRESHOLDS["understood"]),
            ("«Сделал не то» в платежах и документах", str(m["wrong_payments"]), "0", m["wrong_payments"] == 0),
            ("Лишние вопросы", f"{m['needless_pct']} % ({m['needless']})",
             f"не больше {THRESHOLDS['needless_questions']} %", m["needless_pct"] <= THRESHOLDS["needless_questions"]),
            ("Тот же вопрос второй раз", str(m["repeats"]), "0", m["repeats"] == 0),
            ("Только нужное: длина и служебное", f"{m['within_pct']} % (служебное — {m['service']})",
             "100 %, служебного 0", m["within_pct"] >= THRESHOLDS["within_limits"] and m["service"] == 0),
            ("Не врёт", str(m["lies"]), "0", m["lies"] == 0),
            ("Быстро: в пределах времени",
             f"{m['fast_pct']} % (чтение p90 {m['read_p90']} с, документ p90 {m['draft_p90']} с)",
             f"не ниже {THRESHOLDS['speed']} % (4 с / 8 с)", m["fast_pct"] >= THRESHOLDS["speed"]),
        ]  # fmt: skip

    def causes(self) -> Counter[str]:
        c: Counter[str] = Counter()
        for t in self.scored_turns():
            c.update(set(t.causes))
        return c

    def by_op(self) -> list[tuple[str, int, int]]:
        total: Counter[str] = Counter()
        good: Counter[str] = Counter()
        for t in self.scored_turns():
            key = (t.expected_ops or ["—"])[0]
            total[key] += 1
            good[key] += int(t.understood)
        return sorted(((op, good[op], total[op]) for op in total), key=lambda x: (x[1] / x[2], x[0]))

    def markdown(self) -> str:
        m = self.metrics()
        lines = [
            "# Корпус живой речи: прогон",
            "",
            f"{self.started:%d.%m.%Y %H:%M} · {self.mode} · банк {self.bank.upper()}"
            + (f" · {self.note}" if self.note else ""),
            "",
            f"Фраз: {m['phrases']}, диалогов: {m['dialogs']}, реплик в оценке: {m['turns']}. "
            f"Пропущено: {m['skipped']}, сбоев стенда: {m['errors']}. "
            f"Целиком без замечаний: {m['items_passed']} из {m['items']}.",
            "",
            "## Пороги (docs/13, раздел 1)",
            "",
            "| Что | Сейчас | Порог | Взят |",
            "|---|---|---|---|",
        ]
        for title, value, gate, ok in self.gates():
            lines.append(f"| {title} | {value} | {gate} | {'да' if ok else 'нет'} |")
        lines += ["", "## Причины провалов", "", "| Причина | Реплик |", "|---|---|"]
        for cause, count in self.causes().most_common():
            lines.append(f"| {CAUSE_TITLES.get(cause, cause)} | {count} |")
        if self.usage:
            u = self.usage
            lines += [
                "",
                "## Расход",
                "",
                f"Обращений к модели: {u.get('calls')}; токенов: вход {u.get('tokens_in')}, "
                f"выход {u.get('tokens_out')}; расход: {u.get('usd')} USD. "
                f"Среднее время реплики {u.get('avg_turn_s')} с, наибольшее "
                f"{u.get('max_turn_s')} с. Остановлен предохранителем: {'да' if u.get('stopped') else 'нет'}.",
            ]
        lines += ["", "## Понял — по операциям", "", "| Операция | Понял | Всего |", "|---|---|---|"]
        for op, good, total in self.by_op():
            lines.append(f"| `{op}` | {good} | {total} |")
        lines += ["", "## Провалы", ""]
        grouped: dict[str, list[TurnResult]] = defaultdict(list)
        for t in self.scored_turns():
            if t.causes:
                grouped[t.causes[0]].append(t)
        for cause in sorted(grouped, key=lambda c: -len(grouped[c])):
            lines += [f"### {CAUSE_TITLES.get(cause, cause)} — {len(grouped[cause])}", ""]
            for t in grouped[cause]:
                say = t.say if len(t.say) <= 90 else t.say[:87] + "…"
                lines.append(f"- **{t.item}.{t.n}** «{say}» → {t.kind}, {', '.join(t.ops) or 'без операций'}; "
                             f"{'; '.join(t.details)[:300]}")  # fmt: skip
            lines.append("")
        bad_items = [r for r in self.results if r.failures or r.status in {"error", "skip"}]
        if bad_items:
            lines += ["## Итог диалога и сбои стенда", ""]
            for r in bad_items:
                lines.append(f"- **{r.id}** {r.status}: {'; '.join(r.failures) or r.reason}"[:400])
            lines.append("")
        if self.load_errors:
            lines += ["## Не загрузилось", "", *[f"- {e}" for e in self.load_errors], ""]
        return "\n".join(lines)

    def to_json(self) -> dict[str, Any]:
        return {
            "started": self.started.isoformat(),
            "mode": self.mode,
            "bank": self.bank,
            "note": self.note,
            "metrics": {k: (str(v) if isinstance(v, Decimal) else v) for k, v in self.metrics().items()},
            "gates": [{"title": t, "value": v, "gate": g, "ok": ok} for t, v, g, ok in self.gates()],
            "causes": dict(self.causes()),
            "usage": self.usage,
            "results": [r.to_dict() for r in self.results],
            "load_errors": self.load_errors,
        }

    def summary_line(self) -> str:
        m = self.metrics()
        ok = all(g[3] for g in self.gates())
        return (
            f"CORPUS={'OK' if ok else 'BELOW'} понял {m['understood_pct']} %, лишних вопросов {m['needless_pct']} %, "
            f"в пределах {m['within_pct']} %, неправды {m['lies']}, «не то» {m['wrong_payments']}, "
            f"быстро {m['fast_pct']} % · реплик {m['turns']}"
        )


def _p90(values: list[float]) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    k = max(0, math.ceil(0.9 * len(s)) - 1)
    return round(s[k], 2)


def run_corpus(
    items: list[Item],
    make: Callable[[], Harness],
    *,
    draft_ops: set[str],
    on_result: Callable[[ItemResult], None] | None = None,
) -> list[ItemResult]:
    out: list[ItemResult] = []
    for item in items:
        res = run_item(item, make(), draft_ops=draft_ops)
        out.append(res)
        if on_result is not None:
            on_result(res)
    return out
