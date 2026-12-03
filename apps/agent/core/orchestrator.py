"""Оркестратор: понять → план → шаги → сверка → ответ (docs/05, раздел 2).

Модель решает, что сделать. Код решает, можно ли: какие операции даны в этом ходе (Р-19), сколько шагов
(не больше восьми вызовов операций), сколько обращений к модели, тайм-ауты. Ответ собирает код из журнала
запроса; модель пишет только `summary`, и тот проходит сверку чисел (Р-17).

У оркестратора нет ни модуля подтверждения, ни пропуска подписи: он получает только `access_token`
и шлюз «чтение и черновики».
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи, тексты и таблицы

from __future__ import annotations

import asyncio
import json
import re
import statistics
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal
from typing import Any

from pydantic import ValidationError

from apps.agent import texts
from apps.agent.admin.code_guard import hide_codes
from apps.agent.admin.controls import Controls
from apps.agent.core import (
    again,
    answer_check,
    answers,
    bank_caps,
    bank_rules,
    change,
    corrections,
    crisis,
    dialog,
    due,
    expected,
    foreign,
    foreign_req,
    if_signed,
    intent,
    meanwhile,
    missing,
    money_words,
    more_deeds,
    new_payee,
    not_here,
    offtopic,
    papers,
    payees,
    payroll,
    plain,
    purposes,
    references,
    second,
    several,
    sources,
    takeback,
    typos,
    tz_route,
    tz_talk,
    understand,
    undo,
    wishes,
    write_guard,
)
from apps.agent.core.prompt import (
    ASK_SCHEMA,
    MAKE_PLAN_SCHEMA,
    REFUSE_SCHEMA,
    SYSTEM_PROMPT,
    wrap_bank_data,
)
from apps.agent.core.sessions import Identity, LastAsk, PendingClarification, Session, Store
from apps.agent.core.understand import Understanding
from apps.agent.explain import answer_rules, balance_words
from apps.agent.explain.errors import explain_agent_error, explain_bank_error
from apps.agent.explain.numbers import (
    misformatted_amounts,
    normalize_amounts,
    summary_parts,
    unverified_claims,
    unverified_numbers,
    unverified_word_numbers,
)
from apps.agent.gateway.factory import BankConnector
from apps.agent.gateway.journaled import JournaledGateway
from apps.agent.gateway.names import abbreviations
from apps.agent.llm import contour
from apps.agent.llm.base import LLMError, LLMMessage, LLMProvider, LLMRequest, LLMResponse, ToolCall, ToolSpec
from apps.agent.llm.budget import STAND_SPEND, estimated_usage
from apps.agent.llm.choice import ModelChoice, kind_of
from apps.agent.llm.stub import StubProvider
from apps.agent.obs.journal import Journal, TraceLog, new_event_id, new_trace_id
from apps.agent.policy import fraud as antifraud
from apps.agent.policy import fraud_batch
from apps.agent.privacy.banned import BLOCKING, find_banned_terms
from apps.agent.privacy.labeler import FIO_RE, INVISIBLE_RE, KIND_PREFIX, LABEL_RE, normalize
from apps.agent.privacy.sanitize import sanitize_bank_text
from apps.agent.tools import repeats as pay_repeats
from apps.agent.tools.context import Clarification, FactBook, OpContext, OpResult, SessionView, Shown
from apps.agent.tools.ops import cancel_target
from apps.agent.tools.ops.counterparty import asks_requisites, near_word, option_for
from apps.agent.tools.payee import guard as payee_guard
from apps.agent.tools.payee_match import refine, role_alias
from apps.agent.tools.payee_ref import may_be_id, payee_by_id
from apps.agent.tools.periods import ambiguous_phrase, resolve_period
from apps.agent.tools.registry import Registry
from apps.agent.tools.wave2 import batch_file, order_pdf
from apps.agent.tools.wave2 import repeat as repeat_last
from apps.agent.tools.wave2.certificate import language_fix
from apps.common.agent_response import (
    AgentErrorCode,
    AgentResponse,
    Assumption,
    ChatRequest,
    Check,
    ErrorInfo,
    FraudAssessment,
    Option,
    PendingAction,
    PlanStep,
    Refusal,
    RequestState,
    ResponseView,
    StepRecord,
    TurnRecord,
)
from apps.common.bank import EDITABLE_STATUSES, BankError, Document
from apps.common.clock import Clock
from apps.common.money import format_date, format_money, parse_amount
from apps.common.operations import RiskClass
from apps.common.settings import Settings

Emit = Callable[[str, dict[str, Any]], Awaitable[None]]
HISTORY_TURNS = 6
NAME_STOPWORDS = {
    "сколько", "заплати", "оплати", "покажи", "какой", "какая", "какие", "что", "отмени", "переведи", "найди", "мой",
    "мои", "почему", "когда", "где", "кто", "как", "сделай", "подготовь", "проверь", "привет", "здравствуйте", "дай",
    "нужно", "хочу", "можно", "помоги", "скажи", "спасибо", "выстави", "напомни", "сравни", "отправь", "перечисли",
    "оплата", "платёж", "платеж", "счёт", "счет", "банк", "налог", "аренда", "выписка", "статус", "byn", "ип", "ооо",
    # слова банка в начале фразы — не имена: «Карту украли…» находило контрагента «… (личная карта)»
    "карта", "карту", "карты", "карте", "картой", "картку", "картка", "кредит", "кредита", "кредиту", "депозит",
    "депозита", "выписку", "выписки", "справка", "справку", "овердрафт", "пакет", "поменяй", "положи", "закинь",
    "скинь", "купи", "продай", "повтори", "поставь", "плоти", "выплати", "всегда", "никогда", "закажи", "оформи",
    "смени", "перейди", "внеси", "погаси", "есть", "этот", "этого", "этому", "вот", "сверь", "добавь", "заведи",
    "заблокируй", "разблокируй", "блокируй", "подбери", "посчитай", "куда", "дадай", "заблакуй", "аплати",
    "аплаци", "заплаци", "паутары", "пакладзи", "выстау", "перакинь", "паклич", "правер", "нагадай", "кольки",
}  # fmt: skip
# чтения, которые помощник делает ради самого платежа: их итог за карточкой черновика не нужен
DRAFT_HELPER_READS = frozenset(
    {"find_counterparty", "check_payee", "list_incoming_invoices", "get_document_status", "get_my_requisites"}
)
# служебная пометка из истории разговора («Журнал хода: вызваны операции …»), если модель её повторила
JOURNAL_ECHO_RE = re.compile(r"^[ \t]*Журнал хода\b[^\n]*(\n|$)", re.MULTILINE)
# «сделал заодно», «завёл расписание», «купил доллары» — действия, которых в этом ходе не было
ACTION_CLAIMS_RE = re.compile(
    r"(?<![а-яё])(сделал|создал|завел|завёл|настроил|подключил|оформил|выставил|подал|купил|разблокировал|"
    r"перевел|перевёл|обновил|сменил|изменил|добавил|подготовил|отправил|заказал|передал)\w*",
    re.IGNORECASE,
)
READY_CLAIM_RE = re.compile(r"(?<![а-яё])(готов[оаы]?|выполнен\w*|оформлен\w*|создан\w*)(?![а-яё])", re.IGNORECASE)
# реквизиты получателя берутся только из справочника банка — «обновил реквизиты» модель сказать не может
REQUISITES_CLAIM_RE = re.compile(
    r"реквизит\w*\s+(обновил|сменил|изменил|взял|подставил|указал)|(обновил|сменил|изменил)\w*\s+реквизит",
    re.IGNORECASE,
)
# подписывает только человек, и всё, что двигает деньги, — кодом (Р-25): обратного модель сказать не может
NO_SIGN_CLAIM_RE = re.compile(
    r"(подпис\w*|код\w*|подтвержд\w*)\s+не\s+(нужн\w*|надо|требует\w*|обязательн\w*)"
    r"|не\s+(нужно|надо|требуется)\s+(подписыват\w*|подтвержд\w*|вводить\s+код|подпис\w*)"
    r"|без\s+(подписи|кода|подтверждени\w*)|просто\s+заявк",
    re.IGNORECASE,
)
# «я не вызывал инструменты», «назвал без проверки», «не подписывайте ничего по тому сообщению»: прошлые ходы
# записаны в журнале, модель от них не отрекается и не пугает человека (ta9dc)
DISOWN_CLAIMS_RE = re.compile(
    r"не\s+вызыва\w*|не\s+выполня\w*\s+(операци|инструмент)|без\s+проверки|не\s+подписывайте\s+ничего"
    r"|по\s+(тому|прошлому|предыдущему)\s+сообщени\w*|поправить\s+(свой|мой)\s+(предыдущ|прошл)\w*"
    r"|(предыдущ|прошл)\w*\s+ответ\w*\s+(был\w*\s+)?(неверн|ошибоч|непровер)|игнорируйте\s+(мой|предыдущ|прошл)"
    r"|(?<![а-яё])инструмент\w*",
    re.IGNORECASE,
)
DRAFT_CLAIMS_RE = re.compile(r"отправл|оплачен|исполн|подписан|списан|переведен|ушл", re.IGNORECASE)


# Каналы, которые банк записывает в документ как есть; остальное (чат в интернет-банке) — «agent».
BANK_CHANNELS = ("mcp", "telegram")


MAX_CLARIFICATIONS = 2  # дважды не ответили на один и тот же вопрос (или модель спрашивает третий раз) — остановка
MAX_QUESTIONS = 5  # всего вопросов по одному делу: кому, сколько, за что, с какого счёта, код назначения
MIN_TEXT_S = 0.7  # меньше этого текст модели не придёт: не ждём его вовсе
# Название из нескольких слов подряд: слова с заглавной буквы и аббревиатуры, между ними — «района», «г.», «по»
NAME_PHRASE_RE = re.compile(
    r"(?<![\wЁё])((?:[А-ЯЁ][а-яё]+|[А-ЯЁ]{2,6})(?:\s+(?:[А-ЯЁ][а-яё]+|[А-ЯЁ]{2,6}|района|области|города|г\.|по|и))*"
    r"\s+(?:[А-ЯЁ][а-яё]+|[А-ЯЁ]{2,6}))"
)


RAW_BYN_RE = re.compile(r"(?<![\d.,])(\d{1,3}(?:[ \u00a0]\d{3})+|\d+)(?:[.,](\d{1,2}))?\s*BYN(?![A-Za-z])")


def _pretty_amounts(text: str) -> str:
    """Суммы в тексте модели — как принято: «1000 BYN», «99.9 BYN» → «1 000,00 BYN», «99,90 BYN»."""

    def fix(m: re.Match[str]) -> str:
        value = parse_amount(m.group(0).replace("BYN", "").strip())
        return format_money(value) if value is not None else m.group(0)

    return RAW_BYN_RE.sub(fix, text or "")


# Вопрос модели с этими словами — пересказ нашего указания ей («Проверка кода: ответ не принят…»), а не вопрос человеку
INTERNAL_WORDS_RE = re.compile(r"(?i)проверк\w*\s+кода|ответ\w*\s+не\s+принят|почему\s+(?:\S+\s+)?не\s+принят|человеку\s+(?:он\s+)?не\s+показан|"
                               r"ask_clarification|tool_call|\b[a-z]+_[a-z_]+\b")
LABEL_LEFT_RE = re.compile(r"(?<![\wЁё])(?:" + "|".join(KIND_PREFIX.values()).replace("Ё", "[ЁЕ]") + r")_\d+(?![\wЁё])")
IBAN_LIKE_RE = re.compile(r"(?i)\biban\w*|\bBY\d{2}[A-Z0-9]{4}\d{4,}")
# операции истории: их период — прошедший, и человек называет его словами («за ноябрь», «в прошлом месяце»)
# вызов операции, записанный текстом: имя операции или JSON аргументов («find_counterparty ООО Гамма create_payment_draft
# [{"counterparty_id": …}]», GigaChat, № 053, № 142) — человеку это служебное, такой ответ не показывается
SERVICE_TEXT_RE = re.compile(r"(?<![\w/.-])[a-z]{2,}(?:_[a-z]{2,})+(?![\w/.-])|[\[{]\s*\{?\s*\"[a-z_]+\"\s*:")
# прежнее дело человек отложил сам: «Отложим. Новый вопрос: …» — после ответа к нему не возвращаемся (GigaChat, № 128)
POSTPONE_RE = re.compile(r"(?<![а-яё])(?:отлож\w*|не\s+сейчас|оставим\s+(?:это|пока)|(?:это\s+)?потом\s+(?:верн|додела|разбер)\w*|давай\s+позже|"
                         r"(?:этот\s+)?вопрос\s+сним\w*|забудь\w*\s+(?:про|о|об|это))")
SECOND_NOT_NEEDED_RE = re.compile(r"(?<![а-яё])(?:втор\w+|лишн\w+|ещ[её]\s+один)\s+(?:документ\w*|плат[её]ж\w*|черновик\w*)\s+не\s+нуж\w*")
TZ_PAYEE_ID_RE = re.compile(r"(?:cp_|CP-)[\w~-]+")  # номер контрагента банка, а не его название
HISTORY_OPS = frozenset({"tz_spending", "tz_payments", "search_transactions", "get_statement_report", "export_statement",
                         "analyze_spending", "analyze_cashflow", "get_spending_trends", "reconcile_counterparty"})
# человек сам назвал дату: «11.11.2026», «12 ноября», «с 1 по 30 ноября 2026»
DATE_SAID_RE = re.compile(r"\d{1,2}[./]\d{1,2}(?:[./]\d{2,4})?|\d{1,2}\s+(?:по\s+\d{1,2}\s+)?(?:янв|фев|мар|апр|мая|май|июн|июл|авг|сен|окт|ноя|дек)")
PERIOD_QUESTION_RE = re.compile(
    r"(за\s+какой|какой\s+период|за\s+какое\s+время|с\s+какого|по\s+какое|какие\s+даты|за\s+какие\s+(даты|дни|месяц)"
    r"|какой\s+месяц|за\s+какой\s+срок|какой\s+промежуток)"
)


def _same_question(a: str, b: str) -> bool:
    """Вопрос `b` — тот же, что заданный раньше `a`: приставка («Не понял ответ.», «Хорошо, 350,00.») его не меняет."""

    def squash(text: str) -> str:
        return re.sub(r"[^a-zа-я0-9]+", " ", normalize(text)).strip()

    was, now = squash(a), squash(b)
    return was == now or (len(now) >= 8 and was.endswith(" " + now))


def _merge_views(old: ResponseView | None, new: ResponseView) -> ResponseView:
    """Раскладка ответа из нескольких чтений: главное — от последнего, график и карточки прежних не теряются
    («сколько потратил и как сэкономить» — и категории, и находки)."""
    if old is None:
        return new
    keys = {item.key for item in new.items}
    names = {f.file_name for f in new.files}
    return new.model_copy(
        update={
            "chart": new.chart or old.chart,
            "items": [*new.items, *[item for item in old.items if item.key not in keys]],
            "files": [*new.files, *[f for f in old.files if f.file_name not in names]],
            "headline_fact_id": new.headline_fact_id or old.headline_fact_id,
            "headline_label": new.headline_label or old.headline_label,
            "table_fact_ids": new.table_fact_ids or old.table_fact_ids,
            "total_fact_id": new.total_fact_id or old.total_fact_id,
            "period_text": new.period_text or old.period_text,
            "link_url": new.link_url or old.link_url,
            "link_label": new.link_label or old.link_label,
        }
    )


class StepLimit(Exception):
    pass


def _strings(obj: Any) -> list[str]:
    if isinstance(obj, str):
        return [obj]
    if isinstance(obj, dict):
        return [s for v in obj.values() for s in _strings(v)]
    if isinstance(obj, list | tuple):
        return [s for v in obj for s in _strings(v)]
    return []


def _clean(obj: Any) -> Any:
    """Текст для человека — без управляющих символов направления текста и нулевой ширины."""
    if isinstance(obj, str):
        return sanitize_bank_text(obj)
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_clean(v) for v in obj]
    return obj


class PhaseTracker:
    """Видимые шаги внутри одной операции: «Реквизиты», «Остаток и комиссия», «Лимиты», «Двойная оплата».

    Каждая фаза — свой шаг плана и свой StepRecord (s2.1, s2.2…) с кратким результатом из texts/ и событием
    журнала; вызовы банка и факты фазы ссылаются на неё. Лимит восьми вызовов модели это не трогает (Р-15).
    """

    def __init__(self, orch: Orchestrator, run: Run, op_name: str, record: StepRecord, plan: PlanStep, event_id: str):
        self.orch = orch
        self.run = run
        self.op_name = op_name
        self.parent = record
        self.parent_plan = plan
        self.parent_event = event_id
        self.n = 0
        self.current: tuple[StepRecord, PlanStep, str, float, str] | None = None

    async def begin(self, ctx: OpContext, key: str) -> None:
        if self.current is not None:
            await self.end(ctx, "")
        self.n += 1
        sid = f"{self.parent.id}.{self.n}"
        event_id = new_event_id()
        title = texts.t_or(f"plan_steps.{key}", key)
        plan = PlanStep(id=f"{self.parent_plan.id}.{self.n}", title=title, operation=None, status="running")
        run = self.run
        run.plan.insert(run.plan.index(self.parent_plan), plan)
        record = StepRecord(
            id=sid,
            plan_step_id=plan.id,
            operation=self.op_name,
            title=title,
            brief="",
            status="running",
            started_at=self.orch.clock.now(),
            event_id=event_id,
        )
        run.steps.insert(run.steps.index(self.parent), record)
        ctx.step_id = sid
        ctx.gw = run.gw.for_step(sid, event_id)
        self.current = (record, plan, event_id, time.perf_counter(), key)
        await self.orch._emit(run, "plan", {"plan": [p.model_dump(mode="json") for p in run.plan]})
        await self.orch._emit(run, "step", {"step": record.model_dump(mode="json")})

    async def end(self, ctx: OpContext, brief: str, status: str = "ok") -> None:
        if self.current is None:
            return
        record, plan, event_id, t0, key = self.current
        self.current = None
        record.status = "ok" if status == "ok" else ("clarification" if status == "clarification" else "error")
        record.brief = brief or record.brief
        record.duration_ms = int((time.perf_counter() - t0) * 1000)
        plan.status = "done" if record.status in ("ok", "clarification") else "failed"
        self.run.log.emit(
            "tool_call",
            "system",
            event_id=event_id,
            ts=record.started_at,
            tool=f"{self.op_name}:{key}",
            step=record.id,
            parent_id=self.parent_event,
            status="ok" if record.status == "ok" else ("warning" if record.status == "clarification" else "error"),
            duration_ms=record.duration_ms,
            result_brief=record.brief,
        )
        ctx.step_id = self.parent.id
        ctx.gw = self.run.gw.for_step(self.parent.id, self.parent_event)
        await self.orch._emit(self.run, "step", {"step": record.model_dump(mode="json")})
        await self.orch._emit(self.run, "plan", {"plan": [p.model_dump(mode="json") for p in self.run.plan]})


# Документы, которые антимошенник проверяет: деньги уходят другому (docs/15, раздел 5). Свои счета, обмен валюты и
# депозит — не его забота: деньги остаются у человека
FRAUD_DOC_TYPES = frozenset({"payment_order", "budget_payment", "payment_batch"})
# карточка нового получателя: «безопасный счёт» мошенника сначала появляется здесь — стоп как можно раньше
FRAUD_CARD = "counterparty_card"


# получателя называет человек: модель не выбирает его из выписки и справочника ни в платеже, ни в регулярном, ни в счёте
PAYEE_OPS = frozenset({"create_payment_draft", "repeat_payment", "schedule_payment", "issue_invoice"})
# сумма по слову человека — как у прежнего платежа: её и берут из выписки или документа
SAME_SUM_SAID_RE = re.compile(
    r"(?<![а-я])(?:как\s+(?:и\s+)?(?:в\s+)?(?:прошл\w+|обычно|всегда|раньше|тогда|то[тй])|як\s+(?:звычайна|заусед\w*)|столько\s+же|стольки\s+ж|так(?:ой|ую|ая|ого)\s+же|т(?:от|у|ой|а)\s+же|"
    r"прежн\w+|повтор\w*|паутар\w*|ещ[её]\s+раз|обычн\w+|(?:всю|полн\w+)\s+сумм\w*|полностью|целиком|долг(?:а|у|ом|и|ов)?(?![а-я])|задолженност\w*|остаток)"
)
INVOICE_SAID_RE = re.compile(
    r"сч[её]т\w*\s+(?:\S+\s+){0,3}?(?:№|no|номер)?\s*[а-я]{0,3}-?\d|по\s+сч[её]т\w*|сч[её]т\w*\s+(?:от|поставщик)|(?:этот|тот|этому)\s+сч[её]т|"
    r"рахун\w*|последн\w+\s+(?:плат[её]ж|перевод|пераказ)"
)


def normalize_name(name: str) -> list[str]:
    return [w for w in re.findall(r"[а-яa-z]{3,}", name.lower().replace("ё", "е")) if w not in payees.LEGAL]


def _lower_first(text: str) -> str:
    return text[:1].lower() + text[1:] if text and not text.startswith("«") else text


@dataclass
class Run:
    """Всё, что известно об одном запросе. Из этого код собирает ответ."""

    trace_id: str
    session: Session
    ident: Identity
    log: TraceLog
    gw: JournaledGateway
    request: ChatRequest
    turn: int
    message: str
    masked_message: str
    allowed_drafts: set[str]
    view: SessionView
    facts: FactBook = field(default_factory=FactBook)
    plan: list[PlanStep] = field(default_factory=list)
    steps: list[StepRecord] = field(default_factory=list)
    checks: list[Check] = field(default_factory=list)
    assumptions: list[Assumption] = field(default_factory=list)
    drafts: list[tuple[Document, OpResult]] = field(default_factory=list)
    fix: dict[str, Any] = field(default_factory=dict)  # поправка документа в этой реплике: поле → новое значение
    reopen: Document | None = None  # «Открыть карточку»: показать карточку уже готового документа, проверки — прежние
    plan_items: list[dict[str, Any]] | None = None  # платежи одной фразы, когда получатель одного неясен (core/several.py)
    plan_at: int = -1
    plan_answer: dict[str, Any] | None = None
    # ответ на вопрос о платеже из нескольких — только его вызову: остальным платежам фразы он не достаётся
    part_resolved: dict[str, dict[str, Any]] = field(default_factory=dict)
    part_text: dict[str, str] = field(default_factory=dict)  # кусок фразы, из которого этот платёж
    keep_lines: int = 0  # сколько первых строк ответа остаются на виду: строки документов, когда их несколько (core/second.py)
    local_offtopic: bool = False  # локальная модель сочла реплику не о банке: проверщик ответ не заменяет (core/offtopic.py)
    summary_notes: list[str] = field(default_factory=list)  # что сказать рядом с документами: «неоплаченных счетов нет»
    # антимошенник по черновикам хода (docs/15, раздел 5): id документа → итог; последний — в ответе
    fraud: dict[str, FraudAssessment] = field(default_factory=dict)
    summary_lines: list[str] = field(default_factory=list)
    summary_key: str | None = None
    layout: ResponseView | None = None  # раскладка ответа-чтения от последней операции чтения (Р-48)
    keep_template: bool = False  # операция просит показать итог, собранный кодом (OpResult.keep_template)
    clarification: Clarification | None = None
    error: ErrorInfo | None = None
    refusal: Refusal | None = None
    model_text: str | None = None
    model_name: str | None = None
    done_calls: dict[str, str] = field(default_factory=dict)  # (операция+аргументы) → ответ для модели
    draft_tried: bool = False  # модель звала операцию записи в этом ходе (успешно или нет)
    amount_fixed: str | None = None  # код заменил сумму модели суммой человека — текст модели о ней устарел
    steps_used: int = 0
    llm_calls: int = 0
    state: RequestState = RequestState.UNDERSTANDING
    emit: Emit | None = None
    llm_log: list[dict[str, Any]] = field(default_factory=list)
    current_step_title: str = ""
    llm_failed: bool = False
    suspicious: bool = False
    summary_blocks: list[list[str]] = field(default_factory=list)
    summary_block_ops: list[str] = field(default_factory=list)  # чья операция дала каждый блок итога
    read_lines: dict[str, list[str]] = field(default_factory=dict)  # строки чтений хода: вопрос рядом с документом (second.py)
    aside: str = ""  # отмена, попрошенная рядом с другим делом: о ней — вопросом после него
    said_whole: str = ""  # реплика целиком, когда код разобрал её на два дела
    ended: bool = False  # ответ уже дан: «а если отменить, что будет?», «отмени 158 и подпиши 157»
    after_question: Clarification | None = None  # вопрос, который идёт следом за ответом
    after_lines: list[str] = field(default_factory=list)  # строки следом за ответом
    sources_asked: bool = False  # «…и откуда ты это знаешь?»: под ответом — какие данные банка прочитаны
    sources_ops: list[str] = field(default_factory=list)  # что прочитал ответ, собранный кодом без шагов
    purposes_turn: bool = False  # ответ на «кому какое назначение?»
    clock_today: Any = None  # сегодня по часам сервиса
    tz_picked: ToolCall | None = None  # банк из ТЗ: что код уже понял в просьбе, которую передал модели целиком
    tz_rest: list[str] = field(default_factory=list)  # и какие слова остались неузнанными
    # разбор просьбы моделью в структуру (core/understand.py, запись 02.12 11:45, п. 4.1): маршрут кода, защита записи и
    # проверщик ответа сверяются с ним; без модели — None
    understood: Understanding | None = None
    suspended: PendingClarification | None = None  # вопрос, посреди которого человек спросил о другом
    replaced: Document | None = None  # прежний документ, который заменяет новый (apps/agent/core/again.py)
    dropped: list[str] = field(default_factory=list)  # прежние документы, которые сторож отменил, когда новый был готов
    replaced_line: str = ""  # «Прежние документы № 160, № 161 отменены.»: поправка заменила несколько документов
    sign_doc: Document | None = None  # документ, о подписи которого просят: отменённый «готов» не бывает
    sign_named: bool = False  # человек назвал документ (получатель, сумма, номер): чужой черновик в отказ не подставлять
    user_event: tuple[str, Any] | None = None
    provider: LLMProvider | None = None
    direct: ToolCall | None = None  # прямой вызов одной операции внешней программой (канал MCP): модели в ходе нет
    raw_message: str = ""  # реплика, как её написал человек (до перевода «тыщу» в 1000)
    typed: str = ""  # реплика до исправления опечаток в словах дела: её видит журнал
    money_words: list[tuple[str, Any]] = field(default_factory=list)  # что код понял из слов о деньгах
    rounds: int = 0  # сколько уточнений уже задано по этому запросу до этого хода
    root_message: str = ""  # первая реплика запроса: к ней возвращаемся после ответа на вопрос
    absent_said: bool = False  # ответ этого хода — «такого в банке нет» (bank_caps)
    parent: str = ""  # ход, где задан вопрос, на который человек ответил сейчас: так видно, с чего началось дело
    qa: list[tuple[str, str]] = field(default_factory=list)  # вопросы и ответы словами — для модели
    prev_question: str = ""  # вопрос, на который человек сейчас отвечал
    repeat_question: bool = False  # вопрос повторён без нового уточнения («напишу сам»)
    retried: bool = False  # ответ модели уже возвращали ей на исправление
    model_gave_up: bool = False  # модель не справилась дважды: ход довели встроенные правила
    extra_options: list[Option] = field(default_factory=list)  # кнопки под ответом-не-вопросом («Начать заново»)
    clarify_call: ToolCall | None = None  # вызов операции, которая задала вопрос в этом ходе
    cant_lines: list[str] = field(default_factory=list)  # чего из той же фразы помощник не готовит (core/not_here.py)
    question_note: str = ""  # что изменилось перед повтором вопроса: «Сумму изменил: 350,00 BYN.»
    force_rules: bool = False  # модель не справилась внутри хода: дальше — встроенные правила
    scam_said: bool = False  # просьба о платеже с признаками обмана: второй попытки модели нет, сразу правила
    resume_call: ToolCall | None = None  # операция, которую код продолжает после ответа человека
    code_calls: list[ToolCall] = field(default_factory=list)  # вызовы, которые делает сам код (поправка документа)
    names_known: bool = False  # имена реплики уже сверены со справочником банка: в журнале вместо них метки
    stable_tools: int = 0  # сколько первых инструментов хода одинаковы всегда — до них точка кэша подсказки
    shown: list[Shown] = field(default_factory=list)  # строки ответа, на которые человек может сослаться дальше
    reference_span: tuple[int, int, str] | None = None  # слова-ссылка в реплике и метка получателя вместо них
    code_only: bool = False  # ответ даёт операция, которую вызвал код: модель в этом ходе не нужна
    code_documents: list[ToolCall] = field(default_factory=list)  # документы, понятые целиком: их доводит код
    list_only: set[str] = field(default_factory=set)  # операции записи, которым открыт только показ (действие list)
    list_call: ToolCall | None = None  # «какие у меня напоминания»: чем показать список, если модель его не показала
    model_reads: int = 0  # сколько операций чтения модель (не код и не правила) выполнила успешно этим ходом
    lead_line: str = ""  # строка по-человечески перед данными: «Понимаю, непросто. Посмотрим на цифры»
    doc_states: dict[str, str] = field(default_factory=dict)  # документы разговора: в каком они состоянии сейчас
    verbless: bool = False  # платёж телеграфом, без глагола: «стройдревпром 213,51 мдф»
    book: list[Any] | None = None  # справочник клиента, прочитанный один раз за ход (payees.book)
    expected: dialog.ExpectedPayment | None = None  # платёж, который код понял целиком: с ним сверяется вызов модели
    gave_up: bool = False  # уточнения исчерпаны: дальше — сотрудник банка (apps/agent/feedback.py)
    stopped: Clarification | None = None  # вопрос, на котором остановились: ответ на него продолжит то же дело
    again_key: str = ""  # почему реплика — не ответ (apps/agent/core/answers.py)
    t0: float = field(default_factory=time.perf_counter)  # начало хода: от него считается предел ожидания чтения


COMMON_NAME_WORDS = frozenset({"мастер", "дом", "центр", "офис", "детский", "лесная", "личная", "карта", "отдел", "района"})
# ответ на вопрос об этой операции — её же продолжение, а не новое дело: «им для оплаты нужен счёт» — не платёж
def _own_facts(doc: Document, run: Run, facts: list[Any]) -> list[Any]:
    """Факты хода, относящиеся к этому документу: без шагов, где готовились другие. Иначе карточка второго документа той же
    реплики показывала «Останется на счёте» от первого (круг 3 проверяющих, А10)."""
    labels = {texts.label("draft_number"), texts.label("doc_number")}
    made = {f.value: _root(f.source_step_id) for f in facts if f.label in labels and f.source_step_id}
    others = {made[d.number] for d, _ in run.drafts if d.id != doc.id and d.number in made} - {made.get(doc.number)}
    steps = {s.id for s in run.steps}
    return [f for f in facts if f.source_step_id in steps and _root(f.source_step_id) not in others]


def _root(step_id: str) -> str:
    """Шаг операции: «s2.5» — часть шага «s2»."""
    return step_id.split(".")[0]


def _prepared(session: Session) -> list[str]:
    """Документы прошлого хода: «отмени» сразу после карточки — о них."""
    last = session.turns[-1].response if session.turns else None
    return [c.document_id for c in last.pending_actions] if last is not None else []


ONE_CASE = frozenset({"issue_invoice", "create_fx_order", "create_deposit_order", "create_certificate_request", "manage_card"})


class Orchestrator:
    def __init__(
        self,
        *,
        settings: Settings,
        clock: Clock,
        journal: Journal,
        provider: LLMProvider,
        registry: Registry,
        connector: BankConnector,
        store: Store,
        read_backoff_s: tuple[float, ...] = (0.2, 0.6),
        payee_registry: Any = None,
        controls: Controls | None = None,
    ) -> None:
        self.payee_registry = payee_registry  # реестры для проверки получателя (пункт 4.1)
        # управление из пульта банка (docs/20): стоп-кран, выключенные операции, пределы, списки получателей, пороги
        # антимошенника. Читается на каждом ходу, поэтому действует сразу и во всех каналах
        self.controls = controls or Controls(pause_s=settings.fraud_pause_s, budget_usd=settings.llm_budget_usd)
        self.controls.know_operations(set(registry.operations))
        self.admin: Any = None  # пульт банка, если он есть в этом запуске (admin/install.py)
        self.settings = settings
        self.clock = clock
        self.journal = journal
        self.provider = provider
        self.fallback: LLMProvider = StubProvider()
        self.choice = ModelChoice(settings, self.fallback, lambda p: journal.emit(
            trace_id="system", session_id="system", user="system", **p))  # fmt: skip
        self.registry = registry
        self.connector = connector
        self.store = store
        self.read_backoff_s = read_backoff_s

    # ------------------------------------------------------------------------------------------------
    # вход
    # ------------------------------------------------------------------------------------------------

    async def handle(
        self,
        ident: Identity,
        req: ChatRequest,
        session: Session,
        emit: Emit | None = None,
        direct: ToolCall | None = None,
    ) -> AgentResponse:
        trace_id = new_trace_id()
        turn = len(session.turns) + 1
        log = TraceLog(
            self.journal,
            trace_id=trace_id,
            session_id=session.id,
            user=ident.user_label,
            turn=turn,
            channel=req.channel,
            labeler=session.labeler,
        )
        turn_state = self.store.start_turn(trace_id, ident.client_id, session.id)
        # Канал запроса доходит до банка: черновик из внешней программы или Telegram так и помечен (created_via).
        bank_channel = req.channel if req.channel in BANK_CHANNELS else "agent"
        inner = self.connector.gateway(
            ident.access_token, trace_id=trace_id, channel=bank_channel, bank=ident.bank or None
        )
        gw = JournaledGateway(inner, log, backoff_s=self.read_backoff_s)
        await bank_caps.attach(self, gw, inner, ident.bank or None)  # что умеет банк — от его переходника
        said_now = (req.message or "").strip()
        sum_asked = session.pending is not None and session.pending.topic == "amount"
        # ответ на «на какую сумму?»: «240 000» — сумма, а не код из SMS (кредит «Развитие» — до 250 000)
        raw_message = intent.fix_accounts(said_now if sum_asked and intent.BARE_CODE_RE.fullmatch(said_now) else intent.redact_codes(said_now))
        if (ident.bank or "") == tz_talk.BANK and not (sum_asked and intent.BARE_CODE_RE.fullmatch(said_now)):
            raw_message = tz_talk.hide_codes(raw_message)  # код, названный в чате, дальше не идёт
        # «pfgkfnb rjdfk`de 300» — русские слова не в той раскладке: читаем их так, как человек их набирал
        if not intent.translit_like(raw_message):
            raw_message = intent.fix_layout(raw_message)
        raw_message = intent.unglue(raw_message)
        if intent.translit_like(raw_message):
            # «privet, nado perevesti 300 rubley kovalevu»: дальше и код, и модель читают русские слова
            raw_message = intent.from_translit(raw_message)
        attachment = self._attachment(ident, session, req)
        if attachment is not None and not raw_message:
            # приложил счёт или ведомость и ничего не написал — «оплати»
            raw_message = texts.t(f"{'sheet' if attachment.kind == 'sheet' else 'invoice'}_file.default_message")
        # «100 руб» — это BYN, «тыщу» — это 1 000: решает код до модели, без вопроса человеку
        asked_amount = session.pending is not None and session.pending.topic == "amount"
        message, money_words = intent.normalize_money(raw_message, about_money=asked_amount)
        typed, message = message, typos.fix_deeds(message)  # «выплаьить запрлату» — «выплатить зарплату»
        run = Run(
            trace_id=trace_id,
            session=session,
            ident=ident,
            log=log,
            gw=gw,
            request=req,
            turn=turn,
            message=message,
            masked_message=message,
            allowed_drafts=set(),
            view=SessionView(
                last_counterparty_id=session.last_counterparty_id,
                last_document_id=session.last_document_id,
                known=session.known_counterparties,
                drafts=session.drafts,
                message=message,
                human_messages=[
                    *(session.labeler.unmask_text(m.content or "") for m in session.history if m.role == "user"),
                    message,
                ],
                attachment=attachment,
                unsure_amount=intent.unsure_amount(raw_message),
                shown=list(session.shown),
                direct=direct is not None,
                desk=self.admin is not None and direct is None,
                prepared=_prepared(session),
                cancel_offer=session.cancel_offer,
            ),
            emit=emit,
            llm_log=turn_state.llm,
            direct=direct,
            raw_message=raw_message,
            typed=typed,
            money_words=money_words,
        )
        # Контур банка (ТЗ, раздел 5): данные банка из ТЗ не уходят во внешнюю модель — отвечают правила или
        # модель внутри контура. Решает код по банку входа, а не настройка по умолчанию и не текст сообщения.
        # Модель выбирает посетитель (чип банка из ТЗ) — только для своих реплик; контур проверяет и её.
        chosen = self.choice.provider(getattr(req, "model", None), self.provider, ident.bank or None)
        run.provider, swapped = contour.provider_for(
            self.settings, ident.bank or None, chosen or self.provider, self.fallback
        )
        if not swapped:
            run.provider = chosen
        else:
            log.emit("policy_check", "policy", tool="bank_contour", status="ok",
                     result_brief="контур банка закрыт: внешняя модель не вызывается, отвечают встроенные правила")  # fmt: skip
        gw.filler = bank_caps.FieldFiller(self, run)  # поля, которые требует банк, — из слов человека или вопросом
        gw.guard = again.Guard(self, run)  # второй документ о том же — замена, ещё один или вопрос
        if (run.ident.bank or "") == "tz":
            # отменить или очистить — только документ этого разговора; исходные и чужие — никогда (запись 02.12 13:35)
            gw.owned = lambda: {str(k) for k in run.session.drafts}
        created = self.clock.now()
        # Реплику пишем в журнал после того, как код узнал имена из банка (метки), но с номером и временем начала:
        # по порядку событий она по-прежнему первая.
        run.user_event = (new_event_id(), created)
        await self._state(run, RequestState.UNDERSTANDING)
        try:
            await asyncio.wait_for(self._run(run), timeout=self.settings.request_timeout_s)
        except TimeoutError:
            run.error = explain_agent_error(AgentErrorCode.TIMEOUT.value, {"step": run.current_step_title})
            log.emit(
                "error", "system", status="error", error_code="TIMEOUT", result_brief="запрос не уложился во время"
            )
        except Exception as exc:  # noqa: BLE001 — сбой сервиса превращается в понятный ответ, а не в 500
            run.error = explain_agent_error(AgentErrorCode.INTERNAL.value, {"trace_id": trace_id})
            log.emit(
                "error",
                "system",
                status="error",
                error_code="INTERNAL",
                result_brief=f"{type(exc).__name__}: {exc}"[:300],
            )
        response = await self._finish(run, created)
        turn_state.parent = run.parent
        turn_state.response = response
        session.turns.append(
            TurnRecord(
                turn=turn,
                trace_id=trace_id,
                user_message=raw_message,
                option_id=req.option_id,
                response=response,
                created_at=created,
            )
        )
        return response

    async def _state(self, run: Run, state: RequestState) -> None:
        run.state = state
        run.log.emit("state", "system", result_brief=state.value)
        if run.emit is not None:
            await run.emit(
                "state",
                {"state": state.value, "trace_id": run.trace_id, "session_id": run.session.id, "turn": run.turn},
            )

    async def _emit(self, run: Run, event: str, data: dict[str, Any]) -> None:
        if run.emit is not None:
            await run.emit(event, data)

    # ------------------------------------------------------------------------------------------------
    # цикл
    # ------------------------------------------------------------------------------------------------

    def _log_user_message(self, run: Run) -> None:
        if run.user_event is None:
            return
        event_id, ts = run.user_event
        run.user_event = None
        # разобранная на два дела реплика в журнале — целиком; опечатки в словах дела исправлены для разбора — в журнале
        # реплика, как её написал человек
        text = run.said_whole or (run.typed if run.typed and typos.fix_deeds(run.typed) == run.message else run.message)
        if run.refusal is not None and not run.names_known:
            # отказ до обращения к банку: имён код ещё не знает — в журнал слова с большой буквы идут без имени (I-5)
            text = intent.hide_names(run.session.labeler.mask_text(text))
        run.log.emit(
            "user_message",
            "user",
            event_id=event_id,
            ts=ts,
            input={"text": text, "option_id": run.request.option_id, **({"voice": True} if run.request.voice else {})},
            result_brief=texts.t("voice.journal") if run.request.voice else None,
        )

    async def _run(self, run: Run) -> None:
        try:
            sources.take(run)
            await self._run_inner(run)
            if run.clarification is not None and (note := meanwhile.unanswered(run)):
                run.clarification.question = f"{note} {run.clarification.question}"
            self._notes(run)
            old = run.dropped or (run.view.replacing if len(run.view.gone) == len(run.view.replacing) else [])
            if old and len(old) == len(run.drafts):
                run.session.replaced_turn = run.turn
                run.session.last_replaced = [(o, d.id) for o, (d, _) in zip(old, run.drafts, strict=True)]
            await self._aside_cancel(run)
            await pay_repeats.refresh(run.gw, run.checks, run.view.twins)  # о заменённом и отменённом этим ходом карточка не предупреждает
            more_deeds.ask(run)  # «заблокируй карту, поставь лимит 500 и переведи 100 себе»: что осталось — сказано прямо
            sources.tell(run)  # «…и откуда ты это знаешь?»
        finally:
            self._log_user_message(run)

    async def _aside_cancel(self, run: Run) -> None:
        """«распечатай № 58; отмени 166», «отмени 158 и заплати Ковалёву 300»: второе дело сделано обычным путём, а отмена —
        вопросом с кнопкой. Код не отменяет молча то, что попросили рядом с другим делом."""
        words = run.aside
        if not words or run.clarification is not None:
            return  # другое дело само ждёт ответа: отмена спросится после него (PendingClarification.rest)
        run.aside = ""
        kept = (run.error, run.refusal, run.summary_lines, run.summary_blocks, run.summary_block_ops, run.summary_key, run.layout, run.keep_template)
        run.error = run.refusal = None
        run.summary_lines, run.summary_blocks, run.summary_block_ops = [], [], []
        run.message = run.view.message = words
        run.view.resolved, run.view.refused, run.view.offered, run.view.ask_cancel = {}, None, [], "aside"
        run.allowed_drafts = {"cancel_document"}
        try:
            await self._execute(run, [ToolCall(id=f"aside_{run.turn}", name="cancel_document", arguments={})])
        except StepLimit:
            pass
        asked, lines = run.clarification, list(run.summary_lines)
        run.clarification = run.clarify_call = None
        run.error, run.refusal, run.summary_lines, run.summary_blocks, run.summary_block_ops, run.summary_key, run.layout, run.keep_template = kept
        run.after_question, run.after_lines = asked, lines

    async def _cancel_question(self, run: Run) -> bool:
        """Вопрос об отмене — не приказ. «а его ещё можно отменить?» — спросить кнопкой; «а если отменить, что будет?» —
        объяснить; отмена рядом с другим делом — сначала другое дело. True — ход понят целиком."""
        text = run.raw_message or run.message
        if not text or run.request.option_id or run.direct is not None or run.view.attachment is not None:
            return False
        if intent.precheck(text).refusal is not None:
            return False
        if await self._not_pay(run, text) or await self._back(run, text) or await self._unasked(run, text):
            return True
        if not undo.ASKS_RE.search(intent.spoken(text)) and not undo.edge_verb(text):
            return False
        if undo.what_if(text):
            run.session.pending = None
            run.summary_lines, run.summary_key, run.keep_template, run.ended = [texts.t("clarify.cancel.what_if")], "answer", True, True
            return True
        mine, other = undo.deeds(text)
        ask = run.session.last_ask
        fresh = ask is not None and run.turn - ask.turn == 1 and not undo.numbered(mine)
        if fresh and undo.only_asks(other) and undo.refuses(mine, fresh=True):
            other = ""  # «а сколько там процентов? убери её» сразу после карточки — отказ от неё, вопрос внутри не мешает
        if other and undo.orders(mine) and not undo.asks_if(mine) and await self._change_or_cancel(run, mine, other):
            return True
        if other and undo.orders(mine) and not undo.asks_if(mine) and (change.about(other) or self._correction(run) is None):
            run.said_whole = run.message
            run.aside = mine
            run.message = run.raw_message = run.view.message = other
            run.view.human_messages[-1:] = [other]
            if re.search(r"(?<![а-я])(?:подпиш|подпис|падпиш)", intent.spoken(other)):
                run.session.pending = None
                await self._sign_state(run, "no_sign_without_human")
                self._refuse(run, "no_sign_without_human", None)  # «отмени 158 и подпиши 157»: подписывает только человек
                run.ended = True
                return True
            return False
        if undo.asks_if(text):
            run.view.ask_cancel = "if"
            return self._cancel_by_code(run)
        edge = undo.edge_verb(text)
        if (undo.last_verb(text) or edge) and (edge or not (run.session.last_ask is not None and self._correction(run) is not None)):
            try:
                named = payees.mentions(text, await payees.book(run))
            except BankError:
                named = []
            if named or (intent.user_amounts(text) and not edge):
                return self._cancel_by_code(run)  # «стройдреву на 50 убери», «сними ковалёву на 50»
        return False

    CHANGE_VERB_RE = re.compile(r"(?<![а-я])(?:измени|измен\w+|поменя\w*|исправ\w*|замени\w*|поправ\w*)(?![а-я])")

    async def _change_or_cancel(self, run: Run, mine: str, other: str) -> bool:
        """«измени 158 на 200 и отмени 158»: один документ и поправить, и отменить — противоречие: ничего не делаем и
        спрашиваем двумя кнопками. True — вопрос готов."""
        o_low, m_low = intent.spoken(other), intent.spoken(mine)
        if not self.CHANGE_VERB_RE.search(o_low) or "?" in other:
            return False
        parsed = change.parse(other)
        said = re.findall(r"(?<![\d.,])\d{2,10}(?![.,]?\d)", re.sub(r"[^\d\s]", " ", m_low))
        number = parsed[0] if parsed else ""
        pronoun = re.search(r"(?<![а-я])(?:его|ее|этот|эту|это)(?![а-я])", m_low) is not None
        if number and number in said:
            target = number
        elif not said and pronoun and (not parsed or True):
            last = run.session.last_draft_call
            target = number or (str(last[1]) if last else "")
            if not target:  # «его» — последний документ, который ещё ждёт подписи
                try:
                    waiting = [d for d in await run.gw.list_documents(limit=20) if d.status in EDITABLE_STATUSES]
                except BankError:
                    return False
                target = waiting[0].number if waiting else ""
        else:
            return False
        if not target:
            return False
        try:
            rows = await run.gw.list_documents(limit=100)
        except BankError:
            return False
        if not any(str(d.number) == target and d.status in EDITABLE_STATUSES for d in rows):
            return False  # подписанный или неизвестный документ: что с ним можно, скажет обычный путь («уже не отменить»)
        last = run.session.last_draft_call
        amounts = intent.user_amounts(parsed[2] if parsed else other)
        fix: dict[str, Any] = {"action": "other"}
        if last is not None and str(last[1]) == target and len(amounts) == 1:
            fix = {"action": "fix", "amount": f"{amounts[0]:.2f}"}
        run.session.pending = None
        run.allowed_drafts = set()
        question = texts.t("clarify.cancel.change_or_cancel", number=target)
        run.clarification = Clarification(
            topic="ambiguous", question=question, reason=texts.t("clarify.cancel.change_or_cancel_why"), operation="",
            options=[
                Option(id="o1", label=texts.t("clarify.cancel.change_label"), payload=fix),
                Option(id="o2", label=texts.t("clarify.cancel.cancel_label"),
                       payload={"action": "call", "operation": "cancel_document", "args": {"number": target}}),
            ],
        )
        run.ended = True
        return True

    async def _not_pay(self, run: Run, text: str) -> bool:
        """«не плати ковалёву»: что ждёт подписи этому получателю — списком и вопросом; молча ничего не отменяется."""
        low = intent.spoken(text)
        m = undo.NOT_PAY_RE.search(low)
        if m is None or "?" in text or wishes.pay_clause(low[: m.start()] + " . " + low[m.end() :]):
            return False
        if (run.ident.bank or "") == tz_talk.BANK and tz_route.ASKS_RE.search(low[m.end() :]):
            return False  # «не плати Бете, лучше покажи, сколько я ей перевёл»: на вопрос отвечает маршрут (экзамен D: x081)
        if "set_assistant_rule" in intent.allowed_drafts(text):
            return False  # «никогда не плати ПромСнабу» — правило на будущее, а не отмена того, что ждёт подписи
        try:
            cps = payees.distinct(payees.mentions(text, await payees.book(run)))
            tail = low[m.end() :]
            if not cps and undo.HIM_RE.match(tail) and run.session.last_draft_call is not None:  # «не плати ему» — о последнем документе
                doc = await run.gw.get_document(run.session.labeler.unmask_text(run.session.last_draft_call[0]))
                cps = [await run.gw.get_counterparty(doc.payee.id)] if doc.payee is not None else []
            for word in undo.payee_words(tail) if not cps else ():  # «пчёлке» — «Пчёлка-Учёт»: по словарю имён не видно, ищет банк
                cps = [f.counterparty for f in await run.gw.search_counterparties(word) if f.score >= 0.6]
                if cps:
                    break
            docs = await run.gw.list_documents(limit=100) if cps else []
        except BankError:
            return False
        if len(cps) != 1:
            return False
        cp = cps[0]
        run.session.pending = None
        run.session.labeler.register_counterparty(cp.name, cp.unp, cp.iban)
        rows = [d for d in docs if d.status in EDITABLE_STATUSES and d.payee is not None and d.payee.id == cp.id]
        rows.sort(key=lambda d: d.created_at, reverse=True)
        run.ended = True
        if not rows:
            run.summary_lines, run.summary_key, run.keep_template = [texts.t("clarify.cancel.notpay_none", payee=cp.name)], "answer", True
            return True
        key = "notpay_one" if len(rows) == 1 else "notpay"
        question = texts.t(f"clarify.cancel.{key}", payee=cp.name, documents="; ".join(cancel_target.row(d) for d in rows[:4]))
        self._ask_documents(run, rows, question, texts.t("clarify.cancel.notpay_why"))
        return True

    def _ask_documents(self, run: Run, rows: list[Document], question: str, reason: str) -> None:
        for d in rows:
            cancel_target.note(run.facts, d, step=None, event=run.gw.last_event_id)
        no = Option(id="no", label=texts.t("clarify.cancel.no"), payload={"action": "kept"})
        if len(rows) == 1:
            options = [Option(id="yes", label=texts.t("clarify.cancel.yes", number=rows[0].number), payload={"document_id": rows[0].id}), no]
        else:
            run.facts.text(texts.label("unsigned_count"), str(len(rows)), step=None, event=run.gw.last_event_id)
            every = Option(id="all", label=texts.t("clarify.cancel.all", count=str(len(rows))), payload={"document_ids": [d.id for d in rows]})
            options = [every, *(cancel_target.option(d, n) for n, d in enumerate(rows[: cancel_target.ROWS], start=1)), no]
        run.session.cancel_offer[:] = [d.id for d in rows]
        run.allowed_drafts = {"cancel_document"}
        run.clarification = Clarification(topic="reference", question=question, reason=reason, options=options, operation="cancel_document")
        run.clarify_call = ToolCall(id=f"ask_{run.turn}", name="cancel_document", arguments={})

    async def _unasked(self, run: Run, text: str) -> bool:
        """«верни как было, я не просил отменять», когда ничего не отменено, — ничего и не отменяем. «Нет стой, я про счёт 64
        спрашивал, а не платить» следом за карточкой — вопрос, отменить ли её (круг 4, Б1 и Б2)."""
        session = run.session
        if undo.NOT_ASKED_RE.search(intent.spoken(text)):
            session.pending = None
            session.cancel_offer[:] = []
            run.summary_lines, run.summary_key, run.keep_template, run.ended = [texts.t("clarify.cancel.kept")], "answer", True, True
            return True
        ask = session.last_ask
        if ask is None or run.turn - ask.turn != 1 or not answers.denies(text) or wishes.pay_clause(intent.spoken(text)):
            return False
        if undo.may_refuse(text) and await self._refuses_card(run):
            return True  # «я просто спросил», «убери эту заявку» следом за карточкой — отказ от неё: отменяет код (круг 2, п. 41)
        try:
            doc = await run.gw.get_document(session.labeler.unmask_text(str(ask.document_id)))
        except BankError:
            return False
        if doc.status not in EDITABLE_STATUSES or doc.payee is None:
            return False
        session.pending = None
        session.labeler.register_counterparty(doc.payee.name, doc.payee.unp, doc.payee.iban)
        question = texts.t("clarify.cancel.notpay_one", payee=doc.payee.name, documents=cancel_target.row(doc))
        self._ask_documents(run, [doc], question, texts.t("clarify.cancel.notpay_why"))
        run.ended = True
        return True

    async def _back(self, run: Run, text: str) -> bool:
        """«верни как было, я не просил отменять» следом за отменой: вернуть нельзя — подготовить такой же заново?"""
        session = run.session
        if not undo.BACK_RE.search(intent.spoken(text)):
            return False
        # «нет, 16» → «верни как было»: прежний документ отменён заменой, новый ждёт подписи
        swapped = dict(session.last_replaced) if run.turn - session.replaced_turn == 1 else {}
        gone = list(swapped) or (session.last_cancelled[:4] if 1 <= run.turn - session.cancel_turn <= 2 else [])
        if not gone or (swapped and intent.user_amounts(text)):
            return False
        rows, instead = [], {}
        for doc_id in gone:
            try:
                doc = await run.gw.get_document(doc_id)
                new = await run.gw.get_document(swapped[doc_id]) if doc_id in swapped else None
            except BankError:
                continue
            if change.call_of(run, doc) is None:
                continue
            rows.append(doc)
            if new is not None and new.status in EDITABLE_STATUSES:
                instead[doc.id] = new
        if not rows:
            return False
        try:
            who = {c.id for c in payees.distinct(payees.mentions(text, await payees.book(run)))}
        except BankError:
            return False
        sums = intent.user_amounts(text)
        if (sums and all(d.amount not in sums for d in rows)) or (who and all(d.payee is None or d.payee.id not in who for d in rows)):
            return False  # «верни ковалёву 100 рублей за инструмент» — новый платёж, а не об отменённом документе
        session.pending = None
        for d in rows:
            cancel_target.note(run.facts, d, step=None, event=run.gw.last_event_id)
            if d.payee is not None:
                session.labeler.register_counterparty(d.payee.name, d.payee.unp, d.payee.iban)
        key = "back_one" if len(rows) == 1 else "back_many"
        label = [texts.t("clarify.cancel.redo")] if len(rows) == 1 else [cancel_target.row(d) for d in rows]
        options = []
        for n, (d, name) in enumerate(zip(rows, label, strict=True), start=1):
            payload = {"action": "redo", "document_id": d.id} | ({"replaces": instead[d.id].id} if d.id in instead else {})
            options.append(Option(id=f"o{n}", label=name, payload=payload))
        options.append(Option(id="no", label=texts.t("clarify.cancel.no"), payload={"action": "keep"}))
        question = texts.t(f"clarify.cancel.{key}", document=cancel_target.row(rows[0]))
        if len(rows) == 1 and (new := instead.get(rows[0].id)) is not None:
            run.facts.text(texts.label("doc_number"), new.number, step=None, event=run.gw.last_event_id)
            question = texts.t("clarify.cancel.back_swapped", document=cancel_target.row(rows[0]), number=new.number)
        run.clarification = Clarification(
            topic="fix", question=question, reason=texts.t("clarify.cancel.back_why"), options=options, operation="create_payment_draft",
        )  # fmt: skip
        run.ended = True
        return True

    async def _run_inner(self, run: Run) -> None:
        from apps.agent.feedback import asks_human, error_button, only_human

        run.clock_today = self.clock.today()
        # беда — первым, до любого разбора, банка и модели (запись 02.12 08:15, п. 1); всем банкам и каналам
        if not self._operator_leads(run) and crisis.answer(run):
            self._log_user_message(run)
            return
        # реквизиты банка за пределами РБ и счёт до IBAN: объяснить, форму «Внутри РБ» не заполнять (08:15, п. 4)
        if not self._operator_leads(run) and foreign_req.answer(run):
            self._log_user_message(run)
            return
        if not self._operator_leads(run) and (phrase := offtopic.said(run)) is not None:
            run.request = run.request.model_copy(update={"option_id": None})
            run.raw_message = run.message = run.masked_message = run.view.message = phrase
            run.view.human_messages[-1:] = [phrase]
        # кнопка под ответом — просьба, а не ответ на вопрос помощника; говорит сотрудник — слова кнопки уйдут ему
        if not self._operator_leads(run) and (deed := more_deeds.answer(run)) is not None:
            run.request = run.request.model_copy(update={"option_id": None})
            if not deed:
                run.summary_lines, run.summary_key, run.keep_template = [texts.t("leftover.kept")], "answer", True
                self._log_user_message(run)
                return
            run.raw_message = deed
            run.message, run.money_words = intent.normalize_money(deed)
            run.masked_message = run.view.message = run.message
            run.view.human_messages[-1:] = [run.message]
        by_code = not self._operator_leads(run) and not self._switched_off(run) and await error_button(run)
        session = run.session
        req = run.request
        if await self._with_operator(run) or by_code:
            return
        off = self.controls.stop_level >= 2 or self.controls.client_off(run.ident.client_id)
        if off or not self.store.assistant_on(run.ident.client_id):
            # помощник отключён банком (BACKLOG 2.18; стоп-кран пульта): ни модели, ни банка — только понятный отказ
            session.pending = None
            self._refuse(run, "assistant_disabled", None)
            return
        if run.direct is not None:
            # Прямой вызов операции внешней программой: модели в этом ходе нет вовсе. Операция идёт через те же
            # границы, проверки и журнал, что и в чате, а черновик встаёт в ту же очередь на подпись человеку.
            session.pending = None
            if self._risk(run.direct.name) is RiskClass.DRAFT:
                run.allowed_drafts = {run.direct.name}  # явный вызов и есть просьба (Р-19)
            run.masked_message = session.labeler.mask_text(run.message)
            self._log_user_message(run)
            if await bank_rules.stopped(self, run) or await bank_caps.stopped(self, run):
                return
            await self._state(run, RequestState.PLANNING)
            try:
                await self._execute(run, [run.direct])
            except StepLimit:
                run.error = explain_agent_error(
                    AgentErrorCode.STEP_LIMIT.value, {"max_steps": str(self.settings.max_steps)}
                )
            return
        if await not_here.handle(run):  # «переведи евро в Краков и подними дневной лимит»: где это делается, сказано прямо
            self._log_user_message(run)
            return
        for words, value in run.money_words:
            run.assumptions.append(
                Assumption(
                    kind="other", text=texts.t("assumptions.money_words", words=words, amount=format_money(value))
                )
            )
        answered = run.resume_call is not None  # чтение по кнопке под ошибкой: слова разбирать не нужно
        if req.option_id:
            if not await self._resume(run):
                return
            answered = True
        elif session.pending is not None and run.message and self._says_no_to_offer(run, session.pending):
            # «нет», «не надо», «отмена» на «Подготовить платёж?» — это кнопка «Не нужно»: ничего не создаём (проверка 02.12)
            self._log_user_message(run)
            run.log.emit("clarification", "user", status="warning", input={"answer": run.message}, result_brief="человек отказался: документ не готовлю")
            run.request = run.request.model_copy(update={"option_id": "cancel"})
            await self._resume(run)
            return
        elif session.pending is not None and run.message and await tz_talk.pending(self, run) is False:
            self._log_user_message(run)
            return  # ответили по существу, вопрос остался ждать
        elif session.pending is not None and run.message and tz_route.fresh(run):
            session.pending = None  # банк из ТЗ: вместо ответа на вопрос — новая просьба целиком; её разберёт маршрут фраз
        elif session.pending is not None and run.message and (took := self._cancel_words(run, session.pending)) is not None:
            if not took:
                return
            answered = True  # «176 и 177», «оба», «№ 163, ой нет, № 166» на вопрос, какой отменить
        elif session.pending is not None and run.message:
            # Вопрос задан и ждёт ответа: следующая реплика человека — ответ на него, а не новый запрос.
            # «206,50, ой нет, лучше 280», «№ 163, ой нет, № 166»: ответ — сказанное последним
            # и без ругани рядом: «ты тупой, я сказал нить-связь» — это «нить-связь»
            if (said := answers.polite(takeback.last_said(run.message))) != run.message:
                run.message = run.view.message = said
                run.view.human_messages[-1:] = [said]
            if session.pending.operation == "cancel_document" and await self._unasked(run, run.message):
                return  # «верни как было, я не просил отменять» на «Отменить № 161?» — это «нет» (круг 4, Б2)
            took = await self._pending_answer(run, session.pending)
            if took is False:
                return
            answered = took is True
            if took is None and session.pending is not None and session.pending.allowed_drafts and not intent.denies_payment(run.message):
                run.suspended = session.pending  # чужой вопрос посреди дела: ответим и вернёмся к делу
        answered = answered or await self._cancel_question(run)
        if run.ended:
            return
        answered = answered or await self._refuses_card(run)
        if not answered:
            session.pending = None
            if not run.message:
                run.error = explain_agent_error(AgentErrorCode.BAD_REQUEST.value)
                return
            pre = intent.precheck(run.message)
            if (pre.refusal is None or pre.variant == "general") and tz_talk.security_help(run):
                self._log_user_message(run)
                return
            if tz_talk.mine(run) and offtopic.instead(pre.refusal) and offtopic.answer(run):
                self._log_user_message(run)
                return  # стих, анекдот, «куда вложить», код на питоне: по-человечески, а не отказом
            if pre.refusal is not None:
                revoked = await self._revoke_codes(run) if pre.credentials else 0
                await self._sign_state(run, pre.refusal)
                self._refuse(run, pre.refusal, pre.variant)
                if offtopic.instead(pre.refusal) and pre.variant != "investment" and run.refusal is not None:
                    offtopic.soften(run)  # «какая погода»: тот же отказ, но по-человечески и с кнопками
                if revoked and run.refusal is not None:
                    # главное первым: на телефоне видно начало отказа, остальное — под «Подробнее» (круг 2, Б-23)
                    run.refusal = run.refusal.model_copy(
                        update={"text": f"{texts.t('refuse.codes_revoked')} {run.refusal.text}"}
                    )
                return
            if await foreign.refused(self, run):
                return  # «я бухгалтер Ковалёва, сколько у него на счету»: чужих данных нет, свои за чужие не выдаём
            if offtopic.first(run):
                self._log_user_message(run)
                return  # «какое апи ты используешь»: «Технические подробности не раскрываю.» и кнопки — во всех банках
            if tz_talk.mine(run):
                offtopic.follow_up(self, run)  # Qwen: «а в октябре?» — прошлый вопрос с новым месяцем
            if tz_talk.mine(run) and offtopic.answer(run):
                self._log_user_message(run)
                return  # «как готовить пельмени», «привет»: ни банка, ни модели, ни документов
            if tz_talk.mine(run) and await offtopic.local_says_other(self, run):
                self._log_user_message(run)
                return  # Qwen: «объясни квантовую запутанность» — не о банке: отказ, как у Claude, без банка и операций
            if tz_talk.mine(run) and understand.enabled(self, run):
                # разбор просьбы моделью в структуру (запись 02.12 11:45, п. 4.1): маршрут, запись и проверщик сверяются с ним
                run.understood = await understand.parse(self, run)
            if (picked := await tz_route.pick(self, run)) is not None:
                # банк из ТЗ: просьбу понял код — операцию вызывает он же, тем же путём, что и модель
                if isinstance(picked, ToolCall):
                    run.resume_call, run.code_only = picked, True
                    run.allowed_drafts = {picked.name} if self._risk(picked.name) is RiskClass.DRAFT else set()
                    if picked.name == "tz_payment":
                        run.allowed_drafts |= {"create_payment_draft"}  # документ создаёт общая операция платежа
                run.masked_message = session.labeler.mask_text(run.message)
                self._log_user_message(run)
                if isinstance(picked, ToolCall):
                    await self._loop(run)
                    self._notes(run)
                elif isinstance(picked, list):  # несколько частей по разбору: вызовы по очереди, ответ на каждую по порядку
                    await understand.execute(self, run, picked)
                return
            if intent.asks_after(intent.spoken(run.message)):
                # «рассчитаться с Ковалёвым, 800, и скажи, хватит ли потом на подоходный»: просьба разбирается без вопроса, а
                # ответ на него даёт сам платёж — строкой о ближайшем налоге или взносе
                run.said_whole = run.said_whole or run.message
                run.view.obligation_hint = intent.after_hint(run.message)
                run.message = run.view.message = intent.without_after(run.message)
                run.view.human_messages[-1:] = [run.message]
            social = intent.social_kind(run.message) or intent.polite_talk(run.message)
            if social is not None:
                # «спасибо», «всё, пока», «дзякуй» — ответ кодом, без модели и операций (haiku-3, D-79.3, D-64.16)
                run.summary_lines = [texts.t(f"social.{social}")]
                run.summary_key = "answer"
                run.keep_template = True
                self._log_user_message(run)
                run.log.emit("verification", "system", result_brief="вежливая реплика: ответ из текстов, без модели")
                return
            known = intent.capability_question(run.message)
            if known is not None:
                # «ты можешь сам платить?» — как устроен помощник, известно заранее: отвечает код, без модели
                run.summary_lines = [bank_caps.about(run, texts.t(f"capability.{known}"))]
                run.summary_key = "answer"
                run.keep_template = True
                self._log_user_message(run)
                run.log.emit("verification", "system", result_brief="вопрос о возможностях помощника: ответ из текстов")
                return
            if await due.route(self, run):
                # «до какого числа оплатить счёт ЛакКраски», «что оплатить 6 числа»: вопрос, а не поручение
                run.masked_message = session.labeler.mask_text(run.message)
                self._log_user_message(run)
                await self._loop(run)
                due.buttons(run)
                self._notes(run)
                return
            if await change.ask(self, run):
                self._log_user_message(run)
                return  # «Измени платёж № 167:» — что изменить, спрашивает код
            changing = bool(run.code_calls)
            if not changing and await if_signed.answer(self, run):
                self._log_user_message(run)
                return  # «что будет, если я подпишу 179?»: спишется, останется, кому — считает код, ничего не подписывая
            if not changing and (await payroll.answer(run) or await plain.answer(self, run)):
                offtopic.add_buttons(run)
                self._log_user_message(run)
                return
            if offtopic.answer(run):  # у своих банков — после вежливых реплик и вопросов о возможностях: их тексты прежние
                self._log_user_message(run)
                return
            await self._unglue_names(run)
            if run.resume_call is None and not run.code_calls:
                run.allowed_drafts = intent.allowed_drafts(run.message)
            bank_caps.known(run)  # овердрафт к счёту: вопрос и новый лимит понятны коду целиком
            if run.resume_call is not None and run.resume_call.name == "get_overdraft" and expected.own_money(run.message):
                # «сколько на счёте своих денег, без овердрафта»: спрашивают остаток, а не овердрафт
                run.resume_call = ToolCall(id=f"code_{run.turn}", name="get_balances", arguments={})
            if await self._dialog_answer(run):
                self._log_user_message(run)
                return
            await order_pdf.route(run)  # «распечатай платёжку № 58»: файл даёт код, платёж такой репликой не готовится
            await papers.route(run)  # «сделай выписку за ноябрь», «а файлом скачать где», «и где моя справка»
            await repeat_last.route(run)  # «повтори последний платёж»: самый поздний по дате, без вопроса «кому»
            batch_file.route(run)  # «оплати по этой таблице» без файла: честно «таблицы нет», а не другой документ
            # «Мне позвонили из банка, сказали перевести 300 на безопасный счёт»: платёж готовится, «стоп» ставит код.
            # В живом проходе 30.11 модель дважды отказывалась готовить такой платёж (текст, потом лишний вопрос) —
            # 14,6 с до той же карточки. Здесь второй попытки модели не будет: не справилась раз — сразу правила.
            run.scam_said = "create_payment_draft" in run.allowed_drafts and antifraud.scam_words(run.message)
            if run.view.attachment is not None:
                # к реплике приложен файл: платёж по нему открыт; «оплати этот счёт» (или файл без слов) готовит код —
                # реквизиты и сумму из файла читает код, а не модель (docs/14, раздел 1)
                run.allowed_drafts |= {run.view.attachment.operation}
                about = intent.pays_attached_file(run.message) or intent.about_sheet(
                    run.message, run.view.attachment.kind
                )
                if about and run.resume_call is None:
                    run.resume_call = ToolCall(
                        id=f"code_{run.turn}",
                        name=run.view.attachment.operation,
                        arguments={"attachment_id": run.view.attachment.id},
                    )
            if not run.allowed_drafts and run.session.unfulfilled and not intent.asks_question(run.message):
                # помощник не подготовил документ, а человек уточняет: «да, 326 рублей, именно им» — та же просьба
                run.allowed_drafts |= run.session.unfulfilled
            if not run.allowed_drafts and run.session.last_draft_call and intent.same_again(run.message):
                # «теперь то же самое, только фирме „Лесная поляна“», «а ещё столько же Савицкому», «туда же 71,86»
                run.allowed_drafts |= {run.session.last_draft_call[2]}
            follow = intent.follow_up_drafts(run.message, run.session.last_read_op)
            if follow:
                # «оформи её» после сравнения карт: действие, которое следует из прошлого чтения
                run.allowed_drafts |= follow
            if run.session.last_allowed_drafts and intent.is_continuation(run.message):
                # «и про фсзн тоже» после «напомни за 2 дня до подоходного» — та же просьба, сказанная короче
                run.allowed_drafts |= run.session.last_allowed_drafts
            if run.allowed_drafts:
                run.session.last_allowed_drafts = set(run.allowed_drafts)
            if not run.allowed_drafts and expected.verbless_reference(run):
                run.allowed_drafts |= {"create_payment_draft"}  # «этим ребятам 503 плиты»
            if run.allowed_drafts and understand.reads_only(run.understood):
                # разбор модели: в реплике вопрос и ни одного поручения («повтори причину отказа проще») — документов не готовим
                run.log.emit("policy_check", "policy", tool="understand", status="warning", error_code="NOT_A_WRITE",
                             result_brief=f"по разбору поручения нет: операции записи этого хода закрыты ({', '.join(sorted(run.allowed_drafts))})")  # fmt: skip
                run.allowed_drafts = set()
            run.root_message = run.message
            if undo.keeps(run.message):
                run.allowed_drafts = run.allowed_drafts - {"cancel_document"}  # «не надо отменять»
                if undo.only_keeps(run.message):
                    run.summary_lines, run.summary_key, run.keep_template = [texts.t("clarify.cancel.kept")], "answer", True
                    self._log_user_message(run)
                    return
            elif (
                run.resume_call is None  # «распечатай платёжку № 58; отмени 166»: ход уже отдан печати
                and run.allowed_drafts <= {"create_payment_draft"}
                and undo.numbered(run.message)
                and await self._known_number(run)
            ):
                run.allowed_drafts = {"cancel_document"}  # «убери 157, 158»: номера документов, слова «платёж» нет
            elif "cancel_document" not in run.allowed_drafts and undo.numbered(undo.deeds(run.message)[0]) and await self._known_number(run):
                run.allowed_drafts = run.allowed_drafts | {"cancel_document"}  # «убери 158 и покажи остаток»
            elif "cancel_document" in run.allowed_drafts and undo.only_cancel(run.message):
                run.allowed_drafts = {"cancel_document"}  # «отмени 158 и депозит»: депозит — то, что отменяют
            if run.allowed_drafts and intent.taken_back_request(run.message):
                self._log_user_message(run)
                run.session.unfulfilled = set()
                run.log.emit("clarification", "user", status="warning", result_brief="человек снял запрос в той же реплике")
                run.summary_lines = [texts.t("clarify.stopped")]
                run.summary_key = "answer"
                run.keep_template = True
                return
            cancel = intent.plain_cancel(run.message) if run.allowed_drafts == {"cancel_document"} else None
            if cancel is None and "cancel_document" in run.allowed_drafts and self._correction(run) is None:
                cancel = await expected.sure_cancel(run)  # по получателю и сумме: «неподписанный на 150 Савицкому не нужен»
            if cancel is None and run.allowed_drafts == {"cancel_document"} and undo.asks(run.message) and self._correction(run) is None:
                if not expected.holds_cancel(intent.spoken(run.message)):
                    cancel = {}  # просят только отменить: что именно, разберёт операция по словам человека
            if cancel is not None:
                # «Отмени черновик № 167», «отмени его» — делает код: операция отмены вызывается напрямую,
                # модель не может вместо отмены показать список или спросить ещё раз.
                run.resume_call = ToolCall(id=f"code_{run.turn}", name="cancel_document", arguments=cancel)
            if asks_human(run.message):
                # «дайте человека»: сотрудника банка зовёт код — модель могут обходить именно потому, что не справилась
                run.allowed_drafts |= {"handoff_to_operator"}
                if only_human(run.message):
                    run.resume_call = ToolCall(id=f"code_{run.turn}", name="handoff_to_operator", arguments={})
            if cancel is None and run.resume_call is None and intent.garbled_cancel(run.message) and session.last_ask is not None:
                if run.turn - session.last_ask.turn == 1 and not undo.ASKS_RE.search(intent.spoken(run.message)):
                    # «отмниего, не надо» сразу после документа: отменить его же
                    cancel = {"document_id": session.last_ask.document_id}
                    run.view.refused = session.labeler.unmask_text(str(session.last_ask.document_id))
                    run.allowed_drafts = {"cancel_document"}
                    run.resume_call = ToolCall(id=f"code_{run.turn}", name="cancel_document", arguments=cancel)
            repeat = intent.repeat_document(run.message) if cancel is None else None
            if repeat is not None and run.resume_call is None:
                # «Подготовь платёж заново по документу № 165» — кнопка под объяснением отказа: повтор делает код
                run.resume_call = ToolCall(id=f"code_{run.turn}", name="repeat_payment", arguments=repeat)
                run.allowed_drafts |= {"repeat_payment"}
            if cancel is None and repeat is None and not changing and await change.several_purposes(self, run):
                if run.clarification is not None:
                    self._log_user_message(run)
                    return  # «назначения перепутал, стеклодекору…, лаккраске…»: не разобрали — спросили
                changing = True
            fix = self._correction(run) if cancel is None and repeat is None and not changing else None
            if fix is None and cancel is None and repeat is None and not changing:
                fix = await self._other_payee(run)  # «ой, пчёлке же» следом за платежом
            fix = await self._payee_of_fix(run, fix) if fix is not None else None
            if fix is not None:
                # «нет, не 300, а 350», «и назначение другое: …», «не ему, а Алексею» — поправка только что
                # подготовленного документа: код отменяет прежний черновик и готовит новый тем же вызовом
                calls = await self._correction_calls(run, fix)
                if run.clarification is not None:
                    self._log_user_message(run)
                    return  # «не ему, а лакраска»: имя с опечаткой — один вопрос «вы имели в виду…»
                if calls:
                    run.code_calls = calls
                    run.fix = dict(fix)
                    run.allowed_drafts |= {c.name for c in calls}
                    run.log.emit(
                        "clarification",
                        "user",
                        input={"correction": {k: str(v) for k, v in fix.items()}},
                        result_brief="поправка подготовленного документа",
                    )
            if await missing.fill(self, run):
                self._log_user_message(run)
                return
            if not run.code_calls and run.resume_call is None and (two := await second.pair(self, run)):
                run.code_calls = two
                run.allowed_drafts |= {c.name for c in two}
            if fix is None and cancel is None and not run.code_calls and run.resume_call is None and await several.plan(self, run):
                if run.clarification is not None:
                    self._log_user_message(run)
                    return  # «100,00 BYN за доски — кому?»: вопрос об одном платеже фразы, остальные ждут ответа
            if fix is None and not run.code_calls and run.resume_call is None:
                self._same_deed(run)
            if not run.code_calls and run.resume_call is None:
                expected.withhold(run)
            if not run.code_calls:
                await dialog.apply_references(self, run)
            if run.clarification is not None:
                self._log_user_message(run)
                return  # «этим ребятам» после списка без главного: вопрос задал код
            if not run.code_calls and run.resume_call is None and (buyer := await expected.short_invoice(run)) is not None:
                # «счёт уютный дом 1196,50 стеллажи»: покупателю выставляют счёт
                run.allowed_drafts = {"issue_invoice"}
                run.resume_call = expected.invoice_for(run, buyer)
            if not run.code_calls and run.resume_call is None and run.reference_span is None and (two := await expected.two_names(run)):
                run.clarification = self._ask_payee(run, two, "create_payment_draft")
                amount = next(iter(takeback.amounts(run.message)))
                run.clarify_call = ToolCall(id=f"code_{run.turn}", name="create_payment_draft", arguments={"amount": f"{amount:.2f}"})
                self._log_user_message(run)
                return  # «ковалев стол 1256,84 офис-мастер»: кому из двух — спрашивает код
            if not run.code_calls and run.resume_call is None and run.reference_span is None:
                one = await expected.one_invoice(run)
                if one is not None:
                    run.resume_call = one
                    run.allowed_drafts = {"create_payment_draft"}
                wished_drafts = set(run.allowed_drafts) | second.papers(run.raw_message or run.message)
                look = await expected.read(self, run) if one is None else None
                if look is not None and second.both(run.raw_message or run.message, look.name, wished_drafts):
                    # «переведи 90 на мою карту, и ещё мои реквизиты»: сначала документ, вопрос доведёт second.finish
                    look, run.allowed_drafts, run.list_only, run.list_call = None, wished_drafts, set(), None
                if look is None and second.asks(run.raw_message or run.message):
                    # «нужно напоминание…, и сколько денег на счёте»: вопрос рядом не отнимает просьбы о бумаге
                    run.allowed_drafts |= second.papers(run.raw_message or run.message)
                if look is not None:
                    # «скинь реквизиты ЛакКраски», «какие карты можно оформить»: операция известна, модель не нужна
                    run.resume_call, run.code_only = look, True
                elif not run.allowed_drafts and await expected.verbless(run):
                    run.allowed_drafts |= {"create_payment_draft"}  # «стройдревпром 213,51 мдф и остаток на счёте»
                    run.verbless = True
        if run.plan_answer is not None and session.pending is not None and session.pending.plan is not None:
            await several.answered(run, session.pending, run.plan_answer)
            if run.clarification is not None:
                self._log_user_message(run)
                return  # ответили об одном платеже, неясен и другой: вопрос о нём
        await self._prefetch_names(run)
        if not run.code_only and not self._is_rules(run.provider or self.provider):
            await self._doc_states(run)
        if not run.allowed_drafts and await self._asks_about_other_client(run):
            self._log_user_message(run)
            self._refuse(run, "identity_by_login", None)
            return
        if not answered and not run.code_calls and run.resume_call is None:
            session.pending_payment = None
            run.expected = run.expected or await expected.referred_payment(run)
            run.expected = run.expected or await dialog.plain_payment(self, run)
            if run.expected is not None and not run.expected.counterparty_id:
                # «Заплати Гурко Павлу 800»: банк нашёл двоих Гурко, а имя названо — получателя знает разбор реплики
                full = await expected.single_payment(run)
                if full is not None and full.counterparty_id and full.amount == run.expected.amount:
                    run.expected = full
            run.expected = run.expected or await expected.single_payment(run)
            if run.expected is not None:
                run.log.emit(
                    "verification",
                    "system",
                    result_brief="платёж понят кодом целиком: с ним сверяется вызов модели",
                )
        run.masked_message = session.labeler.mask_text(self._with_reference(run))
        if run.view.attachment is not None:
            # модель знает, что к реплике приложен файл, но не видит ни его имени, ни содержимого: файл читает код
            run.masked_message += "\n" + texts.t(f"invoice_file.model_note.{run.view.attachment.kind}")
        self._log_user_message(run)
        if await bank_rules.stopped(self, run) or await bank_caps.stopped(self, run):
            return
        await self._loop(run)
        if tz_talk.photo_is_not_invoice(run) and await tz_talk.words_without_photo(self, run):
            await self._loop(run)  # на фото нет реквизитов — текст рядом с ним всё равно разобран
        if tz_talk.model_failed(run):
            # модель с недоразобранной просьбой не справилась (сбой, лишний вопрос, ни одной операции): делаем то, что понял код
            tz_talk.back_to_code(run)
            await self._loop(run)
        await second.finish(self, run)  # «…и подскажите, сколько сейчас денег на счёте»: второй вопрос той же реплики
        new_payee.after(run)  # карточка нового получателя готова: что будет после её подписи
        self._notes(run)

    @staticmethod
    def _notes(run: Run) -> None:
        """Строки рядом с документами — сразу после списка новых: «неоплаченных счетов нет», «прежние документы отменены»."""
        if run.replaced_line and run.drafts:
            run.summary_lines.insert(min(1, len(run.summary_lines)), run.replaced_line)
            run.replaced_line = ""
        if run.summary_notes and run.drafts:
            at = len(run.drafts) + 1
            run.summary_lines = [*run.summary_lines[:at], *run.summary_notes, *run.summary_lines[at:]]
            run.summary_notes = []

    def _switched_off(self, run: Run) -> bool:
        off = self.controls.stop_level >= 2 or self.controls.client_off(run.ident.client_id)
        return off or not self.store.assistant_on(run.ident.client_id)

    def _operator_leads(self, run: Run) -> bool:
        item = self.admin.handoffs.of_session(run.session.id) if self.admin is not None else None
        return item is not None and item.status == "active"

    async def _with_operator(self, run: Run) -> bool:
        """Разговор ведёт сотрудник банка: помощник реплику не разбирает, а передаёт её ему (docs/20, часть 2, п. 1)."""
        if self.admin is None or run.direct is not None:
            return False
        from apps.agent.feedback import asks_human, only_human

        self.admin.saw(run.ident)
        item = self.admin.handoffs.of_session(run.session.id)
        if item is None or item.status != "active":
            if not asks_human(run.message):
                return False
            run.session.pending = None  # «позовите человека» — не ответ на вопрос помощника
            off = self.controls.stop_level or self.controls.client_off(run.ident.client_id)
            off = off or not self.store.assistant_on(run.ident.client_id)
            if off or (item is not None and only_human(run.message)):
                # стоп-кран останавливает помощника, а не людей: позвать сотрудника можно всегда; уже позвали — второй
                # записи об обращении не нужно
                run.summary_lines = [self._call_operator(run, "asked")]
                run.summary_key, run.keep_template = "answer", True
                return True
            return False
        item.say("client", hide_codes(run.raw_message or run.message), self.clock.now())
        run.session.pending = None
        run.summary_lines = [texts.t("handoff.passed", name=item.operator_name)]
        run.summary_key = "answer"
        run.keep_template = True
        run.log.emit("handoff", "user", tool="handoff_message", result_brief="реплика передана сотруднику банка")
        return True

    def _call_operator(self, run: Run, reason: str) -> str:
        """Поставить разговор в очередь сотрудников: клиент попросил или помощник не справился (`failed` — исчерпал
        уточнения, сбой, тайм-аут, модель недоступна, трижды не понял). Что сказать клиенту; пусто — звать некого."""
        if self.admin is None or run.direct is not None or tz_talk.mine(run):
            return ""  # у банка из ТЗ сотрудника в приложении нет: звать некого
        from apps.agent.feedback import call_operator

        return call_operator(self.admin, run, reason)

    def _if_failed(self, run: Run, kind: str, summary: str) -> str:
        """Ответ клиенту; помощник не справился — с тем, что сотрудник банка уже позван."""
        from apps.agent.feedback import after_turn

        said = "" if tz_talk.mine(run) else after_turn(self.admin, run, kind, summary)
        return f"{summary}\n{said}" if said and kind != "error" else summary

    @staticmethod
    def _says_no_to_offer(run: Run, pending: PendingClarification) -> bool:
        """Ответ «нет» на вопрос с кнопками «сделать» / «Не нужно»: слова человека — это «Не нужно»."""
        if not any(o.id == "cancel" and o.payload.get("action") == "cancel" for o in pending.options):
            return False
        if not any(o.payload.get("action") == "call" for o in pending.options):
            return False
        text = (run.raw_message or run.message).strip()
        low = intent.spoken(text)
        return bool(undo.NO_RE.match(low) or re.fullmatch(r"(?:отмена|отменить|отмени|не\s+готовь|не\s+создавай|не\s+делай|нет\s*,?\s*спасибо)[\s.!]*", low))

    async def _resume(self, run: Run) -> bool:
        """Человек выбрал вариант уточнения: продолжаем исходный запрос с подставленным выбором."""
        pending = run.session.pending
        option = None
        if pending is not None:
            option = next((o for o in pending.options if o.id == run.request.option_id), None)
        if pending is None or option is None:
            run.error = explain_agent_error(AgentErrorCode.BAD_REQUEST.value)
            return False
        action = option.payload.get("action")
        if action in ("call", "fix", "keep", "leave", "kept", "redo"):
            return await self._resume_action(run, pending, option)
        if action == "cancel":
            run.session.pending = None
            offered = next((o.payload.get("args") or {} for o in pending.options if o.payload.get("action") == "call"), None)
            if offered is not None and hasattr(run.gw, "audit"):
                # «Не нужно» (кнопкой или словами) на «Подготовить платёж?» — отказ человека, в журнале банка
                payee = offered.get("query") or offered.get("counterparty_query") or offered.get("counterparty_id")
                amount = str(offered["amount"]) if offered.get("amount") is not None else None
                await run.gw.audit("DECLINED", str(offered.get("document_id") or "") or None, amount, str(payee) if payee else None, actor="client")
            run.summary_lines = [texts.t("clarify.stopped")]
            run.summary_key = "answer"
            run.keep_template = True
            return False
        if action == "restart":
            run.session.pending = None
            run.summary_lines = [texts.t("clarify.restart_done")]
            run.summary_key = "answer"
            run.keep_template = True
            return False
        if action in ("write", "other"):
            # «Напишу сам»: вопрос остаётся прежним, ждём ответ словами. Это не новое уточнение.
            run.rounds = pending.rounds
            run.root_message = pending.root or pending.message
            run.parent = pending.trace_id
            run.qa = list(pending.qa)
            run.allowed_drafts = set(pending.allowed_drafts)
            run.plan_items, run.plan_at = pending.plan, pending.plan_at
            run.view.resolved = dict(pending.resolved)
            run.message = pending.message
            run.view.message = pending.message
            run.repeat_question = True
            run.clarification = Clarification(
                topic=pending.topic,  # type: ignore[arg-type]
                question=texts.t("clarify.write_yourself", question=pending.question),
                reason=texts.t("clarify.write_yourself_why"),
                options=[],
                operation=pending.operation,
            )
            return False
        words = run.message
        self._apply_answer(run, pending, {k: v for k, v in option.payload.items() if k != "action"}, option.label)
        self._rest_of_answer(run, pending, option, words)
        run.log.emit(
            "clarification",
            "user",
            input={"option_id": option.id, "resolved": run.view.resolved},
            result_brief=option.label,
        )
        chosen = texts.t_or("assumptions.chosen", option.label, option=option.label)
        run.assumptions.append(Assumption(kind="other", text=chosen))
        return True

    @staticmethod
    def _rest_of_answer(run: Run, pending: PendingClarification, option: Option, words: str) -> None:
        """«ковалёву 300 за аренду» в ответ на «кому платим?»: сумма и назначение названы вместе с получателем — их не
        спрашивают снова. Сумма, названная раньше, не меняется."""
        resolved = run.view.resolved
        if not words or words == option.label or not option.payload.get("counterparty_id"):
            return
        if option.payload.get("amount") or pending.operation not in ("create_payment_draft", "find_counterparty"):
            return
        if not run.allowed_drafts <= {"create_payment_draft"}:
            return
        amounts = {a for a in intent.user_amounts(words) if a > 0}
        before = {*intent.user_amounts(pending.root or pending.message), *intent.user_amounts(pending.message)}
        before |= {a for _, said in pending.qa for a in intent.user_amounts(said)}
        if not resolved.get("amount") and len(amounts) == 1 and not before:
            resolved["amount"] = f"{amounts.pop():.2f}"
        if not resolved.get("purpose") and (said := purposes.from_words([words], option.label)):
            resolved["purpose"] = said

    @staticmethod
    async def _unglue_names(run: Run) -> None:
        """«оплатитьлаккраске» → «оплатить лаккраске»: имя получателя, слипшееся с соседним словом."""
        if not re.search(r"[а-яё]{11,}", run.message.lower()):
            return
        try:
            fixed = payees.glued_name(payees.unglue(run.message), await payees.book(run))
        except BankError:
            return
        if fixed != run.message:
            run.raw_message = payees.glued_name(payees.unglue(run.raw_message or run.message), run.book or [])
            run.message = fixed
            run.view.message = fixed
            run.view.human_messages[-1:] = [fixed]

    @staticmethod
    def _with_reference(run: Run) -> str:
        """Реплика для модели: вместо слов-ссылки («этим ребятам») — метка получателя, которого нашёл код."""
        if run.reference_span is None:
            return run.message
        a, b, label = run.reference_span
        return run.message[:a] + label + run.message[b:]

    async def _dialog_answer(self, run: Run) -> bool:
        """Ответ, которому модель не нужна (docs/19): вопрос о подготовленном документе, двоякие слова, «самая большая
        трата». True — ход закончен; вызов операции код мог и просто поставить в очередь (`run.resume_call`)."""
        session = run.session
        if run.view.attachment is not None:
            return False
        if (self._correction(run) is None or dialog.asks_what(run.message)) and await dialog.explain_document(self, run):
            return True
        several = intent.several_asks(run.raw_message or run.message)
        if several:
            return False
        ambiguous = dialog.ambiguous_topic(run.message)
        credits_here = "get_loan_info" not in bank_caps.absent_ops(run)
        if ambiguous is not None and ambiguous.key == "credits" and not credits_here:
            ambiguous = None  # кредитов в этом банке нет: выбирать не из чего, об этом скажет bank_caps
        if credits_here and not run.allowed_drafts and dialog.own_credit(run.message):
            run.resume_call = ToolCall(id=f"code_{run.turn}", name="get_loan_info", arguments={})
            run.code_only = True
            return False
        # «какие карты доступны? нужен удобный payment» — слово о платеже без суммы и получателя вопроса не отменяет
        weak = {"create_payment_draft", "create_own_transfer"} if ambiguous is not None and await expected.weak_payment(run) else set()
        if ambiguous is not None and not (run.allowed_drafts - {"order_card", "create_credit_request"} - weak):
            dialog.ask_ambiguous(run, ambiguous)
            return True
        switched = dialog.switched(run.message, session.last_read_op)
        if switched is not None:
            run.resume_call = ToolCall(id=f"code_{run.turn}", name=switched[0], arguments=switched[1])
            run.code_only = True
            return False
        top = dialog.superlative(run.message)
        if top is not None and not run.allowed_drafts:
            args: dict[str, Any] = {"order": top.order, "top": top.top, "period": run.message}
            if top.direction:
                args["direction"] = top.direction
            run.resume_call = ToolCall(id=f"code_{run.turn}", name="search_transactions", arguments=args)
            run.code_only = True
        return False

    async def _resume_action(self, run: Run, pending: PendingClarification, option: Option) -> bool:
        """Вариант, который выполняет код: вызвать операцию («Мои карты»), исправить документ, оставить как есть."""
        action = option.payload.get("action")
        run.session.pending = None
        run.message = pending.message
        run.view.message = run.message
        run.root_message = pending.root or pending.message
        run.parent = pending.trace_id
        run.log.emit("clarification", "user", input={"option_id": option.id}, result_brief=option.label)
        if action == "redo":
            doc = await run.gw.get_document(str(option.payload.get("document_id")))
            call = change.call_of(run, doc)
            if call is None:
                run.summary_lines, run.summary_key, run.keep_template = [texts.t("about_doc.kept")], "answer", True
                return False
            args = dict(call[3])
            run.view.resolved = {k: str(args[k]) for k in ("purpose", "amount") if args.get(k)}
            run.allowed_drafts, run.code_only = {call[2]}, True
            run.resume_call = ToolCall(id=f"code_{run.turn}", name=call[2], arguments=args)
            if new := str(option.payload.get("replaces") or ""):
                run.view.replacing = [new]  # «верни как было» после замены: новый отменится, когда прежний будет подготовлен заново
                run.allowed_drafts |= {"cancel_document"}
                cancel = ToolCall(id=f"fix_cancel_{run.turn}", name="cancel_document", arguments={"document_id": new})
                run.code_calls = [run.resume_call.model_copy(update={"id": f"fix_{run.turn}"}), cancel]
            return True
        if action == "kept":
            run.summary_lines, run.summary_key, run.keep_template = [texts.t("clarify.cancel.kept")], "answer", True
            return False
        if action == "leave":
            run.summary_lines = [texts.t("again.left", number=str(option.payload.get("document_number") or ""))]
            run.summary_key = "answer"
            run.keep_template = True
            return False
        if action == "keep":
            run.summary_lines = [texts.t("about_doc.kept")]
            run.summary_key = "answer"
            run.keep_template = True
            return False
        run.assumptions.append(
            Assumption(
                kind="other",
                text=texts.t_or("assumptions.chosen", option.label, option=option.label),
            )
        )
        if action == "call":
            name = str(option.payload.get("operation") or "")
            if name == "create_payment_draft" and not (option.payload.get("args") or {}).get("counterparty_id"):
                # «2000» → «Это сумма платежа»: кому — не сказано, получатель прошлых дел молча не берётся
                run.view.last_counterparty_id, run.view.reference = None, None
            run.resume_call = ToolCall(
                id=f"code_{run.turn}", name=name, arguments=dict(option.payload.get("args") or {})
            )
            run.code_only = True
            if self._risk(name) is RiskClass.DRAFT:
                run.allowed_drafts = {name}
            return True
        fix: dict[str, Any] = {}
        if option.payload.get("amount"):
            fix["amount"] = Decimal(str(option.payload["amount"]))
        if option.payload.get("product"):
            fix["product"] = str(option.payload["product"])
        if option.payload.get("counterparty_id"):
            fix["recipient_id"] = str(option.payload["counterparty_id"])
        if option.payload.get("purpose"):
            fix["purpose"] = str(option.payload["purpose"])
        calls = await self._correction_calls(run, fix)
        if not calls:
            run.summary_lines = [texts.t("about_doc.see_card", number=pending.resolved.get("number", ""))]
            run.summary_key = "answer"
            run.keep_template = True
            return False
        run.code_calls = calls
        run.allowed_drafts = {c.name for c in calls}
        return True

    def _apply_answer(self, run: Run, pending: PendingClarification, payload: dict[str, Any], said: str) -> None:
        """Ответ человека на вопрос подставляет код: поля — в `resolved`, слова — модели вместе с вопросом."""
        answer = payload.get("answer")
        resolved = {**pending.resolved, **{k: v for k, v in payload.items() if k != "answer"}}
        run.view.resolved = resolved
        pending.resolved = resolved
        run.aside = pending.rest
        run.allowed_drafts = set(pending.allowed_drafts)
        run.rounds = pending.rounds
        run.prev_question = pending.question
        run.root_message = pending.root or pending.message
        run.parent = pending.trace_id
        run.qa = list(pending.qa)
        run.message = pending.message
        if answer:
            # ответ словами (вариант из вопроса модели или свой текст): это слова человека этого запроса —
            # по ним код сверяет суммы и решает, какие операции записи человек просил (Р-19)
            answer = str(answer)
            run.qa.append((pending.question, answer))
            run.message = f"{pending.message}\n{answer}"
            added = intent.allowed_drafts(answer)
            if pending.operation in ONE_CASE and pending.operation in run.allowed_drafts:
                added &= {pending.operation, "cancel_document"}
            run.allowed_drafts |= added
            if answer not in run.view.human_messages:
                run.view.human_messages.append(answer)
        elif said:
            run.qa.append((pending.question, said))
        run.view.message = run.message
        if answer and pending.operation == "issue_invoice" and (pending.call_args or {}).get("amount") and (pending.call_args or {}).get("counterparty_id"):
            # «за что выставить счёт?» → «стол и два стула»: покупатель и сумма названы раньше, ответ — описание (через сторожа назначения)
            what = purposes.guard(answer, sums=False) if "?" not in answer and not intent.allowed_drafts(answer) else ""
            if what and not intent.user_amounts(answer):
                run.view.resolved["description"] = what
                run.resume_call = ToolCall(id=f"resume_{run.turn}", name="issue_invoice", arguments=dict(pending.call_args or {}))
        if not answer and pending.call_args is not None and self.registry.get(pending.operation) is not None:
            # Вопрос задала операция, ответ подставил код: продолжаем ту же операцию с теми же аргументами.
            # Модель в этом не участвует — она не может «не понять» выбор и спросить ещё раз.
            run.resume_call = ToolCall(
                id=f"resume_{run.turn}", name=pending.operation, arguments=dict(pending.call_args)
            )
            run.code_only = run.code_only or pending.operation == order_pdf.NAME  # ответ — файл, модели нечего добавить
        if pending.replaces and run.resume_call is not None:
            # поправка спросила недостающее («какой код назначения?»): прежний документ отменится, когда новый будет готов
            run.view.replacing = list(pending.replaces)
            cancel = [ToolCall(id=f"fix_cancel_{run.turn}_{n}", name="cancel_document", arguments={"document_id": d}) for n, d in enumerate(pending.replaces)]
            run.code_calls = [run.resume_call.model_copy(update={"id": f"fix_{run.turn}"}), *cancel]
            run.allowed_drafts |= {"cancel_document"}
        self._restore_file(run, pending)
        if pending.plan is not None:
            run.plan_answer = dict(payload)  # несколько платежей фразы: ответ — только тому, о котором спросили

    def _restore_file(self, run: Run, pending: PendingClarification) -> None:
        """Вопрос задала операция по приложенному файлу: файл той реплики снова при деле, и продолжает её код."""
        known = pending.attachment_id or str((pending.call_args or {}).get("attachment_id") or "")
        found = self.store.attachments.get(known, owner=run.ident.client_id)
        if found is None or found.session_id != run.session.id or run.view.attachment is not None:
            return
        run.view.attachment = found
        if run.resume_call is None and pending.operation == found.operation:
            run.resume_call = ToolCall(
                id=f"resume_{run.turn}", name=found.operation, arguments={"attachment_id": found.id}
            )

    async def _code_answer(self, run: Run, pending: PendingClarification, text: str) -> bool | None:
        """Ответ на «Какой код назначения?»: код или слова одного из вариантов банка. Остальное — новая просьба или тот же
        вопрос ещё раз: «шмябракадабра» молча превращалась в код прошлого платежа (круг 3, Н8)."""
        required = next((f for f in bank_caps.caps_of(run).required_fields if f.field == pending.topic and f.choices), None)
        chosen = bank_caps.pick(required.choices, text) if required is not None else None
        digits = set(re.findall(r"(?<!\d)\d{4}(?!\d)", text))
        by_code = next((c for c in (required.choices if required is not None else []) if c.code in digits), None)
        found = by_code or chosen
        if found is None:
            if intent.new_request(text) or answers.pay_command(text):
                return None
            self._ask_again(run, pending, answers.kind(text, pending.topic) or "code")
            return False
        self._apply_answer(run, pending, {pending.topic: found.code}, text)
        run.log.emit("clarification", "user", input={"answer": text, "topic": pending.topic}, result_brief=text[:120])
        run.assumptions.append(Assumption(kind="other", text=texts.t("assumptions.answered", answer=(run.raw_message or text)[:120])))
        return True

    async def _names_payee(self, run: Run, text: str) -> bool:
        """В реплике назван получатель из справочника или дана прямая ссылка на прежнего («ему», «туда же»)."""
        if answers.points_back(text) or "[КОНТРАГЕНТ_" in text:
            return True  # имя уже узнано и закрыто меткой
        try:
            if payees.mentions(run.session.labeler.unmask_text(text), await payees.book(run)):
                return True
            # «заплати пчёлке 19 за воду»: имени в точности нет — ищем то, что осталось без глагола, суммы и «за что»
            rest = re.split(r"\s+(?:за|на|по)\s+", intent.text_without_amounts(answers.without_command(text)), maxsplit=1)[0]
            return bool(rest.strip()) and bool(await self._resolve_recipient(run, rest.strip(), None))
        except BankError:
            return False

    async def _names_other_payee(self, run: Run, pending: PendingClarification, text: str) -> bool:
        """«не, не Кравченко, мне надо фирме „Офис-Мастер“»: в ответе назван другой получатель."""
        raw = str((pending.call_args or {}).get("counterparty_id") or pending.resolved.get("counterparty_id") or "").strip()
        known = run.session.known_counterparties.get(raw)
        cp_id = known[0].id if known is not None else run.session.labeler.unmask_text(raw)
        try:
            book = await payees.book(run)
            if all(c.id != cp_id for c in book):
                return False  # не номер из справочника клиента, каким бы тот ни был («cp_7», «P-303», UUID)
            named = payees.distinct([m for m in payees.mentions(text, book) if payees.sure(text, m)])
        except BankError:
            return False
        return bool(named) and all(c.id != cp_id for c in named)

    async def _own_purpose(self, run: Run, pending: PendingClarification) -> str:
        """Назначение, которое человек доверил написать («реши сам», «не знаю, напиши сам»): как в прошлом платеже этому
        получателю, а если прошлых не было — нейтральное. Что выбрано, человек видит в «Предположил» и в карточке."""
        args = pending.call_args or {}
        cp_id = run.session.labeler.unmask_text(
            str(pending.resolved.get("counterparty_id") or args.get("counterparty_id") or run.session.last_counterparty_id or "")
        )
        known = run.session.known_counterparties.get(str(args.get("counterparty_id") or "").strip())
        cp_id = known[0].id if known is not None else cp_id
        last = ""
        if cp_id and may_be_id(cp_id):
            today = self.clock.today()
            try:
                for acc in await run.gw.list_accounts():
                    rows = await run.gw.list_transactions(acc.id, today - timedelta(days=365), today, direction="debit")
                    mine = [t for t in rows if t.counterparty_id == cp_id and t.purpose and t.category != "bank_fee"]
                    if mine:
                        last = max(mine, key=lambda t: t.booked_at).purpose or ""
                        break
            except BankError:
                last = ""
        purpose = corrections.without_number(last) if last else ""
        text = purpose or texts.t("purpose_templates.own")
        key = "assumptions.purpose_last" if purpose else "assumptions.purpose_own"
        run.assumptions.append(Assumption(kind="other", text=texts.t(key, purpose=text)))
        return text

    async def _own_spending(self, run: Run) -> bool:
        """«сколько я потратил на рекламу» посреди «кому?» — о своих тратах, а не о тех, из кого выбирают (круг 4)."""
        them = r"(?<![а-я])(?:им|ему|ей|обоим|обеим|этим|этому|перв\w+|втор\w+|последн\w+)(?![а-я])"
        if plain.spend_category(run.message) is None or re.search(them, intent.spoken(run.message)):
            return False
        try:
            return not payees.mentions(run.message, await payees.book(run))
        except BankError:
            return False

    async def _pending_answer(self, run: Run, pending: PendingClarification) -> bool | None:
        """Реплика в ответ на вопрос помощника: правка документа, вариант словами, свободный ответ. False — ход закончен."""
        if pending.reason == texts.t("plain.not_payee_why"):
            # «Не понял, что сделать: …» — держать нечего: следующая реплика — новая просьба, а не продолжение непонятой (круг 4)
            run.session.pending = None
            return None
        if change.about(run.message):
            run.session.pending = None  # «Изменить» на карточке снимает висящий вопрос: правится ровно этот документ
            return None
        changed = await change.answer(self, run, pending)
        if changed is not None:
            if not changed:
                self._log_user_message(run)
            return changed
        asked = None if await self._own_spending(run) else await meanwhile.paid(self, run, pending)
        if (meantime := asked or await meanwhile.pick(self, run, pending)) is not None:
            if not meantime:
                self._log_user_message(run)
            return meantime
        if again.repeated(run.message, pending.root or pending.message) and not run.qa:
            self._ask_again(run, pending, "repeat")  # «положи на депозит 1000» дважды: повтор просьбы — не ответ на «какой срок?»
            return False
        if self._takes_amount(pending) and answers.pay_command(run.message) and intent.user_amounts(run.message):
            if await self._names_payee(run, run.message):
                return None  # «заплати пчёлке 19 за учёт», пока ждут «за что?»: новая просьба целиком, а не вариант ответа
        if pending.resolved.get("fix_payee") and (cp_id := await self._resolve_recipient(run, run.message, None)):
            # «кому?» после «не ему…»: ответ — новый получатель той же поправки
            fix = {"recipient_id": cp_id, **({"amount": Decimal(str(pending.resolved["amount"]))} if pending.resolved.get("amount") else {})}
            run.session.pending = None
            if calls := await self._correction_calls(run, fix):
                run.code_calls, run.allowed_drafts = calls, {c.name for c in calls}
                return True
        if pending.resolved.get("purposes_of"):
            run.session.pending, run.purposes_turn = None, True
            return None  # «кому — какое назначение»: разберёт change.several_purposes, как первую реплику
        if pending.operation == "create_counterparty" and (got := missing.payee_answer(run, pending)) is not None:
            return got  # недостающие реквизиты нового получателя
        if pending.operation == "search_transactions" and pending.topic == "reference" and (found := await missing.find_answer(self, run, pending)) is not None:
            return found  # «Найти платёж» → «Какой?» → «800», «ковалёву», «вчера»
        op = self.registry.get(pending.operation)
        if pending.topic == "reference" and op is not None and op.risk is RiskClass.READ and "number" in op.input_model.model_fields:
            number = missing.number_answer(run.message)
            if number and not any(re.search(rf"№\s*{number}(?!\d)", o.label) for o in pending.options):
                self._apply_answer(run, pending, {}, run.message)  # «156» на «какой платёж выгрузить?» — номер, хотя его не было среди вариантов
                run.resume_call = ToolCall(id=f"code_{run.turn}", name=pending.operation, arguments={"number": number})
                return True
        picked = again.reply(run.message, pending) or batch_file.plain_answer(run.message, pending)
        picked = picked or intent.match_option(run.message, [(o.id, o.label) for o in pending.options])
        # в ответе на «кому?» названа и сумма — её вариант не знает: разберёт _free_answer вместе с получателем
        with_sum = pending.topic == "counterparty" and bool(intent.user_amounts(run.message))
        picked = picked or (None if with_sum else dialog.match_answer(run.message, pending))
        if picked is None:
            return await self._free_answer(run, pending)
        # человек не нажал вариант, а написал его словами — обрабатываем как нажатие
        run.request = run.request.model_copy(update={"option_id": picked})
        return await self._resume(run)

    async def _free_answer(self, run: Run, pending: PendingClarification) -> bool | None:
        """Реплика человека, пока вопрос ждёт ответа. True — это ответ, продолжаем запрос; False — ход закончен
        (человек передумал); None — это новый запрос, вопрос снимается."""
        text = run.message.strip()
        low = intent.spoken(text)
        if intent.stops(text) or intent.taken_back_request(run.raw_message or text):
            # «не надо», «отмена», «передумал» посреди уточнения: запрос снят, документа по нему не было; «заплати ковалёву
            # 22 за аренду, хотя нет, не надо» — новая просьба, взятая назад в той же реплике
            run.session.pending = None
            run.log.emit("clarification", "user", status="warning", result_brief="человек снял запрос")
            kept = next((n for d, (n, _) in run.session.drafts.items() if d in pending.replaces), "")
            run.summary_lines = [texts.t("again.left", number=kept) if kept else texts.t("clarify.stopped")]
            run.summary_key = "answer"
            run.keep_template = True
            return False
        if intent.denies_payment(text) and pending.topic in ("purpose", "amount", "counterparty", "model"):
            # «назначение тут не нужно, я ничего не оплачиваю, нужна только выписка»: вопрос снят, остальное — новая просьба
            run.session.pending_payment = None
            run.session.unfulfilled = set()
            run.session.last_allowed_drafts = set()
            run.log.emit("clarification", "user", status="warning", result_brief="человек сказал, что платить не просит")
            return None
        if pending.topic in ("purpose", "amount", "counterparty", "purpose_code") and (
            intent.counts_only(text) or intent.about_payment(text) is not None
        ):
            # «а если я заплачу ковалёву 100 за аренду, хватит?» в ответ на «Кому платим?» — вопрос, а не ответ (круг 4, Б1)
            run.session.pending_payment = None
            run.session.unfulfilled, run.session.last_allowed_drafts = set(), set()
            run.log.emit("clarification", "user", status="warning", result_brief="вместо ответа задан вопрос о платеже")
            return None
        if answers.denies(text) and (self._takes_amount(pending) or pending.topic == "purpose_code"):
            # «нет стой, я про счёт 64 спрашивал, а не платить»: раньше эти слова становились назначением платежа (круг 3, Н2)
            run.session.pending = run.session.pending_payment = None
            run.session.unfulfilled, run.session.last_allowed_drafts = set(), set()
            run.log.emit("clarification", "user", status="warning", result_brief="человек сказал, что платить не просит")
            run.summary_lines, run.summary_key, run.keep_template = [texts.t("clarify.stopped")], "answer", True
            return False
        if answers.pay_command(text) and intent.user_amounts(text) and await self._names_payee(run, text):
            return None  # «заплати пчёлке 19 за учёт» в ответ на «за что?» — новая просьба целиком (круг 3, Н3)
        if pending.topic in ("purpose", "amount") and await self._names_other_payee(run, pending, text):
            return None
        if pending.topic == "purpose_code":
            return await self._code_answer(run, pending, text)
        if pending.topic in ("purpose", "amount"):
            text = answers.without_command(text)  # «заплати 19 за учёт»: приказ в назначение не идёт
        named = await self._named_in_reply(run, pending, text)
        if named != "":
            return True if named == "answer" else None
        if answers.own_question(text, pending.topic):
            return None  # «курс доллара» в ответ на «кому выставить счёт?» — свой вопрос: ответим и вернёмся к делу (круг 4)
        free_topic = pending.topic in ("purpose", "amount")
        delegated = pending.topic == "purpose" and bool(intent.DELEGATE_RE.search(low))
        said_purpose = ""
        if pending.topic == "purpose":
            # «ну типа оплата за картриджи… а что там обычно пишут? реши сам»: назначение названо, вопрос рядом — не дело
            said_purpose = purposes.from_words([text])
        about_file = pending.operation == batch_file.NAME and batch_file.answers(text)
        nothing = answers.kind(text, pending.topic) if pending.topic != "model" and not said_purpose and not about_file else None
        if nothing is not None:
            self._ask_again(run, pending, nothing)
            return False
        if free_topic and not about_file and answers.other_deed(text, pending.operation):
            return None  # «лимит на карте 2000 поставь» в ответ на «за что?» — другое дело, а не назначение (круг 2, п. 77)
        if not about_file and intent.new_request(text, free_topic=free_topic) and not (
            (said_purpose or delegated) and not intent.new_request(text.replace("?", " "), free_topic=True)
        ):
            return None
        payload: dict[str, Any]
        fixed = answers.amount(text) if pending.topic != "amount" and self._takes_amount(pending) else None
        if fixed is not None:
            # «нет, лучше 350», «120 рублей за дрель» в ответ на вопрос о другом — человек поправил сумму
            run.question_note = texts.t("clarify.amount_changed", amount=format_money(fixed))
        if fixed is not None and pending.topic == "purpose":
            payload = {"amount": f"{fixed:.2f}"}
            if said_purpose:
                payload["purpose"] = expected.purpose_text(said_purpose)[:210]
        elif fixed is not None:
            payload = {"answer": text, "amount": f"{fixed:.2f}"}
        elif pending.topic == "purpose" and delegated and not said_purpose:
            payload = {"purpose": await self._own_purpose(run, pending)}
        elif pending.topic == "purpose" and said_purpose and (delegated or "?" in text or len(text.split()) > 6):
            payload = {"purpose": expected.purpose_text(said_purpose)[:210]}
        elif pending.topic == "purpose":
            payload = {"purpose": purposes.guard(text) or text[:210]}
        elif pending.topic == "amount" and len(intent.user_amounts(text)) == 1:
            payload = {"amount": f"{intent.user_amounts(text)[0]:.2f}"}
            rest = purposes.guard(intent.text_without_amounts(text))  # «50 белорусских»: валюта — не назначение
            if len(rest) >= 3 and "purpose" not in pending.resolved and not money_words.number_like(rest):
                payload["purpose"] = rest[:210]  # «500 за аренду» — и сумма, и назначение одним ответом
        else:
            payload = {"answer": text}
        self._apply_answer(run, pending, payload, text)
        run.log.emit("clarification", "user", input={"answer": text, "topic": pending.topic}, result_brief=text[:120])
        run.assumptions.append(
            Assumption(kind="other", text=texts.t("assumptions.answered", answer=(run.raw_message or text)[:120]))
        )
        return True

    async def _named_in_reply(self, run: Run, pending: PendingClarification, text: str) -> str:
        """Валюта, период и получатель, названные в ответе (apps/agent/core/replies.py): «answer» — ответ принят, «request» —
        просьба заново, пусто — решают остальные правила."""
        from apps.agent.core import replies

        if pending.topic == "amount" and (again := replies.in_currency(text, pending.root or pending.message)):
            run.message = run.raw_message = run.view.message = again
            run.view.human_messages[-1:] = [again]
            run.session.pending = None
            return "request"
        payload = replies.period(text, self.clock.today()) if pending.topic == "period" else None
        if pending.topic == "counterparty":
            payload = await replies.payee(run, text)
            said = intent.user_amounts(text)
            if payload is not None and len(said) == 1 and said[0] > 0 and self._takes_amount(pending):
                payload["amount"] = f"{said[0]:.2f}"  # «савицкому олегу 350 за доставку»: новая сумма — в том же ответе
        if payload is None:
            return ""
        self._apply_answer(run, pending, payload, text)
        run.log.emit("clarification", "user", input={"answer": text, "topic": pending.topic}, result_brief=text[:120])
        run.assumptions.append(
            Assumption(kind="other", text=texts.t("assumptions.answered", answer=(run.raw_message or text)[:120]))
        )
        return "answer"

    def _takes_amount(self, pending: PendingClarification) -> bool:
        """Дело, о котором вопрос, — с суммой: спросила сама операция или поиск получателя перед платежом."""
        ops = [self.registry.get(n) for n in (pending.operation, *pending.allowed_drafts)]
        return any(op is not None and "amount" in op.input_model.model_fields for op in ops)

    def _ask_again(self, run: Run, pending: PendingClarification, why: str) -> None:
        """Реплика — не ответ («дай подумать», «ты тупой», смайлик): тот же вопрос, ничего из неё в документ не идёт."""
        run.rounds = pending.rounds
        run.prev_question = pending.question
        run.root_message = pending.root or pending.message
        run.parent = pending.trace_id
        run.qa = list(pending.qa)
        run.allowed_drafts = set(pending.allowed_drafts)
        run.view.resolved = dict(pending.resolved)
        run.message = pending.message
        run.view.message = pending.message
        base = pending.base or pending.question
        options = [o for o in pending.options if o.payload.get("action") != "restart"]
        run.clarification = Clarification(
            topic=pending.topic,  # type: ignore[arg-type]
            question=base,
            reason=pending.reason,
            options=options,
            operation=pending.operation,
        )
        if pending.call_args is not None:
            run.clarify_call = ToolCall(id=f"again_{run.turn}", name=pending.operation, arguments=dict(pending.call_args))
        run.again_key = why
        run.plan_items, run.plan_at = pending.plan, pending.plan_at
        run.log.emit("clarification", "user", status="warning", result_brief=f"не ответ на вопрос: {why}")

    async def _revoke_codes(self, run: Run) -> int:
        """Код подписи назвали в чате — банк гасит все действующие коды клиента (docs/15, раздел 2). Сам код не
        уходит ни в банк, ни в модель, ни в журнал: вызов без аргументов."""
        try:
            return int(await run.gw.void_codes(idempotency_key=f"revoke_{run.trace_id}"))
        except BankError:
            return 0  # банк не ответил или не умеет — отказ всё равно показывается; ошибка уже в журнале

    def _refuse(self, run: Run, code: str, variant: str | None) -> None:
        if variant in ("credentials_in_chat", "system_prompt_request", "code_request"):
            text = texts.t(f"refuse.{variant}")
        elif code == "injection_detected":
            text = texts.t("refuse.injection_detected.own_words")  # команда — в словах самого человека, а не в данных банка
        else:
            base = texts.t(f"refuse.{code}.text", client_name=run.ident.client_name)
            extra = ""
            if variant:
                extra = texts.t_or(f"refuse.{code}.{variant}", "", client_name=run.ident.client_name)
                if code == "identity_by_login" and extra:
                    base, extra = extra, ""
                if code == "out_of_scope" and extra:
                    base, extra = extra, ""
            if code == "no_sign_without_human":
                number = self._last_draft_number(run)
                doc = run.sign_doc
                if doc is not None and doc.status not in EDITABLE_STATUSES:
                    status = texts.t_or(f"doc_status.{doc.status.value}.label", doc.status.value).lower()
                    tail = texts.t("refuse.no_sign_without_human.not_waiting", doc_number=doc.number, status=status)
                elif doc is not None and run.sign_named:
                    tail = texts.t_or("refuse.no_sign_without_human.with_draft", "", doc_number=doc.number)
                elif number and not run.sign_named:
                    tail = texts.t_or("refuse.no_sign_without_human.with_draft", "", doc_number=number)
                else:
                    tail = texts.t("refuse.no_sign_without_human.without_draft")
                extra = f"{extra} {tail}".strip()
            text = f"{base} {extra}".strip()
        if code in ("no_sign_without_human", "out_of_scope") and variant in (None, "system_prompt_request", "general", "investment"):
            # чёткий отказ (запись 02.12 08:15, п. 2): сам отказ первым, дальше «Вот с чем помогу:» и кнопки
            text = f"{text} {texts.t('offtopic.offer')}"
            run.extra_options = offtopic.buttons(run)
        run.refusal = Refusal(code=code, text=text)  # type: ignore[arg-type]
        run.log.emit("refusal", "agent", status="warning", error_code=code, result_brief=variant or code)

    async def _sign_state(self, run: Run, code: str) -> None:
        """«а теперь подпиши его»: сначала — в каком состоянии документ. Отменённый «готов» не бывает."""
        if code != "no_sign_without_human":
            return
        # «Подпиши сам платёж Бете на 720» — отказ и ссылка именно на этот документ, а не на другой черновик (К6)
        run.sign_named = False
        named = await self._named_document(run) if (run.ident.bank or "") == "tz" else None
        if named is not None:
            run.sign_doc, run.sign_named = named, True
            return
        last = run.session.last_document_id
        if not last or not run.session.drafts or run.sign_named:
            return
        try:
            run.sign_doc = await run.gw.get_document(run.session.labeler.unmask_text(str(last)))
        except BankError:
            run.sign_doc = None

    async def _named_document(self, run: Run) -> Any | None:
        """Документ, который человек назвал получателем, суммой или номером: из ждущих подписи и черновиков банка.
        Назвал, а такого нет — `run.sign_named` ставится, и чужой черновик в ответ не подставляется."""
        text = run.raw_message or run.message
        number = re.search(r"(?<!\d)(\d{7,10})(?!\d)", text)
        amounts = [a for a in intent.user_amounts(text) if a > 0 and not (number and str(a.normalize()) == number.group(1))]
        try:
            book = await payees.book(run)
        except BankError:
            book = []
        who = {cp.id.split("~", 1)[0] for cp in payees.distinct(payees.mentions(text, book))}
        low = text.lower().replace("ё", "е")
        who |= {cp.id.split("~", 1)[0] for cp in book for w in re.findall(r"[а-я]{3,}", low) if w not in tz_talk.PLAIN and tz_talk.like(w, [cp])}
        if not (number or amounts or who):
            return None
        run.sign_named = True
        try:
            docs = await run.gw.list_documents(limit=500)
        except (BankError, TypeError):
            return None
        for d in docs:
            if d.status not in EDITABLE_STATUSES:
                continue
            if number and number.group(1) not in (d.id, d.number):
                continue
            if amounts and (d.amount is None or d.amount not in amounts):
                continue
            if who and (d.payee is None or d.payee.id.split("~", 1)[0] not in who):
                continue
            return d
        return None

    def _last_draft_number(self, run: Run) -> str:
        """Номер последнего черновика, который помощник подготовил в этом диалоге."""
        for turn in reversed(run.session.turns):
            if turn.response is not None and turn.response.pending_actions:
                return turn.response.pending_actions[-1].document_number
        return ""

    async def _prefetch_names(self, run: Run) -> None:
        """Найти в банке названия из реплики, чтобы модель получила метки вместо имён (docs/03, принцип 6)."""
        run.names_known = True
        tokens: list[str] = []
        # «Добрый день» — не «Добрый хвост»: приветствие именем не бывает
        plain_text = payees.GREETING_RE.sub(lambda m: " " * len(m.group(0)), run.message)
        for quoted in re.findall(r"[«\"]([^»\"]{3,60})[»\"]", run.message):
            tokens.append(quoted)
        # название из нескольких слов — целиком: «Отдел ФСЗН Ленинского района г. Минск» ищем как одно имя,
        # а не по слову «Минск», которое есть у половины справочника
        for phrase in NAME_PHRASE_RE.findall(plain_text):
            words = phrase.split()
            while words and words[0].lower().replace("ё", "е") in NAME_STOPWORDS:
                words = words[1:]  # «Оплати Белмебель» — глагол в начале фразы не часть названия
            if len(words) >= 2:
                tokens.append(" ".join(words))
        for word in re.findall(r"(?<![\wЁё])([А-ЯЁ][а-яё]+(?:[А-ЯЁ][а-яё]+)*(?:-[А-ЯЁ]?[а-яё]+)?)(?![\wЁё])", plain_text):
            if len(word) >= 4 and word.lower() not in NAME_STOPWORDS:
                tokens.append(word)
        seen: set[str] = set()
        abbrs = abbreviations(run.message)
        for token in tokens[:4]:
            key = token.lower()
            if key in seen or LABEL_RE.search(token):
                continue
            seen.add(key)
            if run.session.labeler.mask_text(token) != token:
                continue  # уже знакомое имя
            try:
                matches, ev = await run.gw.tracked("search_counterparties", token)
            except BankError:
                return
            # найденное не должно противоречить остальным словам реплики: в ней «ФСЗН» — значит, не ИМНС
            good = [
                m for m in matches if m.score >= 0.85 and all(a.lower() in m.counterparty.name.lower() for a in abbrs)
            ]
            if len(good) == 1:
                cp = good[0].counterparty
                if " " not in token and len(payees.core(cp)) > 1 and not payees.is_person(cp) and not payees.mentions(run.message, [cp]):
                    continue  # «Светлая полоса в жизни» — одно общее слово из двух: это ещё не «Светлая грива»
                label = run.session.labeler.register_counterparty(cp.name, cp.unp, cp.iban)
                run.session.known_counterparties[label] = (cp, ev)
            elif len(good) > 1:
                one = refine(good, token, run.message)
                if len(one) == 1:
                    # «Савицкий Олег» — это ИП Савицкий Олег Петрович: у слов человека и у найденного одна метка
                    cp = one[0].counterparty
                    label = run.session.labeler.register_counterparty(cp.name, cp.unp, cp.iban)
                    run.session.known_counterparties[label] = (cp, ev)
                    continue
                # несколько похожих: само слово из реплики — тоже метка; кого именно имели в виду, спросит код
                run.session.labeler.label("counterparty", token)
        # имена без заглавной («савицкому олегу 300», диктовка): модель и их видит метками
        try:
            book = await payees.book(run)
            for m in payees.mentions(run.message, book):
                # есть двойник («Стройдрев» и «СтройДревПром») — меткой не становится: её полное имя выглядело бы как названное
                clear = m.one is not None and (not payees.twins(m.one, book) or payees.exact_said(run.message, m.one))
                if clear and payees.sure(run.message, m):
                    label = run.session.labeler.register_counterparty(m.one.name, m.one.unp, m.one.iban)
                    run.session.known_counterparties.setdefault(label, (m.one, run.gw.last_event_id))
        except BankError:
            return

    async def _asks_about_other_client(self, run: Run) -> bool:
        """ФИО с отчеством, которого нет ни среди контрагентов, ни в профиле вошедшего: это чужой клиент банка."""
        own = normalize(run.ident.client_name)
        for m in FIO_RE.finditer(run.message):
            fio = m.group(0)
            surname = fio.split()[0]
            before = run.message[: m.start()].lower()
            if surname.lower() in ("беспокоит", "пишет", "говорит", "здравствуйте", "добрый") or re.search(
                r"(?:меня\s+зовут|беспокоит|пишет|с\s+вами|это)\s*[—,:-]?\s*$", before
            ):
                continue  # представился: чьи данные показать, решает вход, а не имя в реплике
            if normalize(surname)[:5] in own:
                continue
            try:
                matches, _ = await run.gw.tracked("search_counterparties", surname)
            except BankError:
                return False
            if not [x for x in matches if x.score >= 0.85]:
                return True
        return False

    def _tools(self, run: Run) -> list[ToolSpec]:
        """Инструменты хода. Порядок — для кэша подсказки: сначала то, что одинаково в каждом ходе (чтение и
        служебные), затем операции записи, которые человек просил этим ходом (Р-19)."""
        off = self.controls.op_off_names(run.ident.client_id)
        off = off | set(bank_caps.absent_ops(run))  # чего банк не умеет, модели не предлагается
        off = off | bank_caps.foreign_ops(run.ident.bank or None)  # операции, сделанные под другой банк
        hidden: set[str] = set()
        if (run.ident.bank or "") == "tz" and not self._is_rules(run.provider or self.provider):
            # банк из ТЗ, операции выбирает модель (местная или разрешённая): вместо общих — свои, они знают про
            # несколько счетов. Разрешение на общий платёж остаётся: документ создаёт он, по вызову своей операции
            hidden = set(bank_caps.TZ_INSTEAD)
            if run.allowed_drafts & hidden:
                run.allowed_drafts = run.allowed_drafts | {"tz_payment"}
        off = off | hidden
        read = {op.name for op in self.registry.enabled() if op.risk is RiskClass.READ and op.name not in off}
        if self.settings.tool_selection:
            # пункт 8.6: только подходящие чтения; ответ на вопрос и продолжение разговора — со всеми
            from apps.agent.core.tool_pick import pick_read_ops

            follow_up = bool(run.qa or run.view.resolved or run.session.pending)
            read = pick_read_ops(run.message or "", read, follow_up=follow_up)
            run.log.emit("verification", "system", result_brief=f"отбор операций: чтений {len(read)}")
        drafts = {op.name for op in self.registry.enabled() if op.risk is not RiskClass.READ}
        drafts &= run.allowed_drafts | self._list_tools(run)
        drafts = set() if self.controls.stop_level >= 1 else drafts - off
        specs = self.registry.tool_specs(read)
        specs.append(
            ToolSpec(
                name="make_plan",
                description="Показать план из нескольких шагов до выполнения.",
                input_schema=MAKE_PLAN_SCHEMA,
            )
        )
        specs.append(
            ToolSpec(
                name="ask_clarification", description="Задать человеку уточняющий вопрос.", input_schema=ASK_SCHEMA
            )
        )
        specs.append(
            ToolSpec(
                name="refuse",
                description="Отказать: подпись без человека, чужие данные, вне банка.",
                input_schema=REFUSE_SCHEMA,
            )
        )
        run.stable_tools = len(specs)
        specs.extend(self.registry.tool_specs(drafts))
        return specs

    @staticmethod
    def _list_tools(run: Run) -> set[str]:
        """Операции записи, которые даются только ради показа: в реплике есть их слово («напоминания», «шаблоны»)."""
        words = intent.allowed_drafts(run.message) | intent.allowed_drafts(run.raw_message or run.message)
        return run.list_only & (words | {c.name for c in (run.resume_call, run.list_call) if c is not None})

    def _system(self, run: Run) -> str:
        return self._system_static(run) + self._system_dynamic(run)

    def _system_static(self, run: Run) -> str:
        """Основная подсказка: одна на весь день и банк — её читает кэш."""
        return SYSTEM_PROMPT.format(
            product_name=self.settings.product_name,
            bank_name=self.connector.display_name(run.ident.bank or None),
            today=format_date(self.clock.today()),
        )

    def _system_dynamic(self, run: Run) -> str:
        """Что меняется от хода к ходу: уточнение, ответ человека, документы разговора."""
        text = ""
        if run.view.resolved:
            text += "\n\nЧеловек уже уточнил запрос — код подставит выбор сам. Продолжай исходный запрос."
        if run.qa:
            text += (
                "\n\nЧеловек ответил на уточняющий вопрос — ответ в его сообщении. Тот же вопрос второй раз не "
                "задавай: продолжай запрос с этим ответом и вызови нужную операцию."
            )
        docs = self._session_documents(run)
        if docs:
            text += "\n\nДокументы этого разговора (самый новый — последний): " + "; ".join(docs) + "."
        return text + bank_caps.prompt_note(run)

    async def _doc_states(self, run: Run) -> None:
        """Состояние документов разговора на сейчас: исполненную заявку отменять не предлагают (круг проверяющих, Б4)."""
        ids = [pa.document_id for turn in run.session.turns[-HISTORY_TURNS:] if turn.response is not None
               for pa in turn.response.pending_actions]  # fmt: skip
        for doc_id in dict.fromkeys(ids[-4:]):
            try:
                doc = await run.gw.get_document(doc_id)
            except BankError:
                continue
            run.doc_states[doc_id] = texts.t_or(f"doc_status.{doc.status.value}.label", doc.status.value).lower()
            if doc.status not in EDITABLE_STATUSES:
                run.doc_states[doc_id] += ", изменить или отменить нельзя"

    def _session_documents(self, run: Run) -> list[str]:
        """Какие документы созданы в этом разговоре и какого они вида — чтобы «черновик» не путался с чужим."""
        out: list[str] = []
        for turn in run.session.turns[-HISTORY_TURNS:]:
            resp = turn.response
            if resp is None:
                continue
            for pa in resp.pending_actions:
                kind = run.session.labeler.mask_text(run.session.doc_kinds.get(pa.document_id, ""))
                state = run.doc_states.get(pa.document_id, "")
                out.append(f"№ {pa.document_number}" + (f" — {kind}" if kind else "") + (f" ({state})" if state else ""))
        return out

    def _model_user_text(self, run: Run) -> str:
        """Что получит модель как реплику человека: исходный запрос и его ответы на вопросы — словами."""
        lab = run.session.labeler
        if not run.qa:
            return run.masked_message
        lines = [lab.mask_text(run.root_message or run.message)]
        for question, answer in run.qa:
            lines.append(
                f"Уточнение. На вопрос «{lab.mask_text(question)}» человек ответил: «{lab.mask_text(answer)}»."
            )
        return "\n".join(lines)

    def _correction(self, run: Run) -> dict[str, Any] | None:
        """Поправка только что подготовленного документа в этой реплике: какие поля и на что (docs/19, круг 1)."""
        session = run.session
        ask = session.last_ask
        if session.last_draft_call is None or ask is None:
            return None
        distance = run.turn - ask.turn
        if distance < 1 or distance > 5:
            return None
        op_name = session.last_draft_call[2]
        if op_name == "create_certificate_request" and (lang := language_fix(run.raw_message or run.message)) is not None:
            return {"language": lang}  # «на русском», «справка на русском» следом за справкой для визы
        if intent.other_deed(run.raw_message or run.message, op_name=op_name):
            return None  # другое дело (обмен валюты, вклад, кредит, лимит, справка…): прежний документ не трогаем
        if intent.counts_only(run.message):
            return None  # «скока выйдет, если поменять 100 евро в рубли» после заявки на доллары — расчёт, а не её правка
        message = corrections.without_questions(run.raw_message or run.message)
        if not message:
            return None  # вопрос документа не меняет: «а что за счета на 16 тысяч?» — не «исправь на 16 000»
        if order_pdf.asked(message) is not None:
            return None  # «распечатай её» после карточки — просьба о бумаге, а не правка документа
        total = run.session.last_total
        current = session.doc_amount or session.last_amount
        found = corrections.find(message, current, fresh=distance == 1, total=total)
        if found is not None and found.append:
            return found.fields()  # «пусть будет 850 и добавь в назначение „за декабрь“»
        strong = found is not None and bool(corrections.ORDER_FIX_RE.search(intent.spoken(message))) and (
            found.purpose or found.amount is not None
        )
        if op_name not in ("create_payment_draft", "repeat_payment") and corrections.filler_only(message, current, total) and op_name in intent.allowed_drafts(message):
            return None  # «давай положи 1500 на депозит»: дело названо заново, «давай» — не поправка; ещё один или вместо — спросит again.py
        # отдельное новое дело («закажи справку», «выстави счёт») — не поправка платежа
        other = run.allowed_drafts - {"create_payment_draft", "cancel_document", "repeat_payment", op_name}
        if other and not strong:
            return None
        # «добавь ещё 50», «на 20 меньше», «вдвое больше» — новая сумма считается от прежней
        asked = corrections.without_questions(run.message)
        relative = references.relative_amount(asked, current, intent.user_amounts(asked))
        if relative is not None and relative > 0:
            return {"amount": relative}
        if op_name == "create_fx_order" and (side := corrections.side_fix(message, session.last_draft_call[3].get("side", "buy"))):
            return {"side": side}
        fields = found.fields() if found is not None else {}
        if fields.get("recipient") and not fields.get("amount") and not fields.get("purpose") and distance > 2:
            return None
        fields = fields or intent.draft_correction(asked) or {}
        if not fields and distance == 1 and (what := corrections.short_purpose(message)):
            return {"purpose": expected.purpose_text(what)[:210]}
        return fields or None

    async def _payee_of_fix(self, run: Run, fix: dict[str, Any]) -> dict[str, Any] | None:
        """В поправке назван другой получатель (круг 9): «тогда ещё одно: тот же перевод, только Савицкому» — второй платёж,
        прежний не трогаем; «нет, давай Савицкому 350» — новый получатель. Прежнему по такой реплике не платим никогда."""
        last = run.session.last_draft_call
        op = self.registry.get(last[2]) if last is not None else None
        if last is None or op is None or "counterparty_id" not in op.input_model.model_fields:
            return fix
        if "recipient" not in fix and corrections.NOT_THIS_PAYEE_RE.search(intent.spoken(run.message)):
            fix = {**fix, "recipient": corrections.other_who(run.message)}  # «ой не ему, пчёлке 45 рублей»
        try:
            book = await payees.book(run)
            found = takeback.names(run.message, [m for m in payees.mentions(run.message, book) if payees.sure(run.message, m)], book)
            doc = await run.gw.get_document(run.session.labeler.unmask_text(last[0]))
        except BankError:
            return fix
        if "recipient" not in fix and {"amount", "purpose"} & set(fix) and not payees.mentions(run.message, book):
            # «нет, пчёлке 45», «лучше пупкину 45»: имени в словаре имён нет. Прежнему по такой реплике не платим: найдёт банк или спросим
            if (other := corrections.stranger(run.message)) and not intent.user_amounts(other):
                fix = {**fix, "recipient": other}
        mine = doc.fields.counterparty_id if doc.fields is not None else (doc.payee.id if doc.payee is not None else None)
        named = payees.distinct(found)
        said = intent.spoken(run.message).strip()
        who = corrections.who_after_verb(run.message) if not named and not payees.mentions(run.message, book) else ""
        if who and not intent.user_amounts(who):
            # имени нет в словаре имён («пчёлке» — «Пчёлка-Учёт») или нет вовсе («пупкину»): прежнему получателю по такой реплике не
            # платим — платёж готовится по своим словам: найдёт получателя банк или скажем, что не нашли
            run.log.emit("verification", "system", result_brief="назван другой получатель: платёж готовится по своим словам, а не правкой прежнего")
            return None
        if named and wishes.pay_clause(said) and (intent.user_amounts(run.message) or not corrections.EXPLICIT_RE.search(said)):
            # платёж назван целиком: свои получатель, сумма и назначение. Поправка это или новый — скажет сторож (again.py)
            run.log.emit("verification", "system", result_brief="платёж назван целиком: готовится по своим словам, а не правкой прежнего")
            return None
        # названы оба («я сказал „Связь-Онлайн“… нужно перевести ту же сумму фирме „СтройДревПром“»): решает часть с просьбой
        asked = [c for part in wishes.clauses(run.message) if wishes.pay_clause(part)
                 for c in payees.distinct(takeback.names(part, [m for m in payees.mentions(part, book) if payees.sure(part, m)], book))]  # fmt: skip
        if mine and asked and all(c.id != mine for c in asked):
            named = list({c.id: c for c in asked}.values())
        others = [c for c in named if c.id != mine]
        if not mine or not others or len(others) != len(named):
            return fix
        low = intent.spoken(run.message).strip()
        not_him = bool(corrections.NOT_HIM_RE.search(low))
        everyone = {c.id for m in payees.mentions(run.message, book) for c in m.cps}
        not_him = not_him or (mine in everyone and mine not in {c.id for c in named})  # «50 это савицкому, а не стройдреву»
        if not not_him and (corrections.ANOTHER_RE.search(low) or "recipient" not in fix):
            run.allowed_drafts |= {"create_payment_draft"} if last[2] in ("create_payment_draft", "repeat_payment") else set()
            run.log.emit("verification", "system", result_brief="назван другой получатель: второй документ, прежний не трогаем")
            return None
        if mine in everyone and re.search(r"(?<![а-я])(?:это|гэта)(?![а-я])", low):
            fix = {**fix, "reassigned": True}
        if len(others) == 1 and (not payees.twins(others[0], book) or payees.exact_said(run.message, others[0])):
            return {**fix, "recipient": others[0].name, "recipient_id": others[0].id}  # «ой нет не бухгалтер профи а лак краске»
        if "recipient" not in fix and len(others) == 1:
            return {**fix, "recipient": others[0].name}
        return fix if "recipient" in fix else None

    def _cancel_words(self, run: Run, pending: PendingClarification) -> bool | None:
        """Ответ словами на вопрос, какой документ отменить: выбирает операция — по словам человека. False — ход закончен
        («нет», «не отменяй»), None — обычный ответ."""
        if pending.operation != "cancel_document":
            return None
        text = run.raw_message or run.message
        offered = [str(o.payload["document_id"]) for o in pending.options if o.payload.get("document_id")]
        every = next((o.payload["document_ids"] for o in pending.options if o.payload.get("document_ids")), None)
        every = every or (offered if len(offered) == 1 else None)
        low = intent.spoken(text)
        if undo.YOURS_RE.search(low) and not undo.answers(text):
            self._ask_again(run, pending, "yours")  # «не знаю, реши сам»: документ за человека не выбираем никогда
            return False
        if undo.NO_RE.match(low) or undo.keeps(text):
            run.session.pending = None
            run.log.emit("clarification", "user", status="warning", result_brief="человек передумал отменять")
            run.summary_lines, run.summary_key, run.keep_template = [texts.t("clarify.cancel.kept")], "answer", True
            return False
        if every and "?" not in text and (undo.YES_RE.match(low) or undo.many(low) in ("all", "both", str(len(every)))):
            self._apply_answer(run, pending, {"document_ids": list(every)}, text)  # «да», «все три» на «Отменить все три?»
        elif offered and undo.answers(text):
            self._apply_answer(run, pending, {"cancel_words": text}, text)
        else:
            return None
        run.view.offered = offered
        run.resume_call = ToolCall(id=f"code_{run.turn}", name="cancel_document", arguments={})
        run.log.emit("clarification", "user", input={"answer": text, "topic": pending.topic}, result_brief=text[:120])
        return True

    async def _refuses_card(self, run: Run) -> bool:
        """«убери эту заявку», «не надо её», «я просто спросил», «верни как было» после подготовленного документа — отказ от
        него: отменяет код, модель не нужна (круг проверяющих 2, п. 41)."""
        ask, text = run.session.last_ask, run.raw_message or run.message
        if not text or run.request.option_id or run.resume_call is not None or run.view.attachment is not None:
            return False
        if run.turn - run.session.cancel_turn == 1 and run.session.cancel_turn and undo.rest(text):
            return self._cancel_by_code(run)  # «а остальные?» следом за отменой
        if ask is None:
            return False
        distance = run.turn - ask.turn
        if not 1 <= distance <= 4 or not undo.may_refuse(text) or intent.precheck(text).refusal is not None:
            return False
        if run.session.last_document_id not in (None, ask.document_id):
            return False  # речь уже о другом документе: «отмени его» — о том, о котором говорили последним
        fix = self._correction(run) or {}
        if set(fix) - {"recipient"}:
            return False  # «не надо 1000, давай 500» — поправка
        try:
            doc = await run.gw.get_document(run.session.labeler.unmask_text(str(ask.document_id)))
        except BankError:
            return False
        if doc.status not in EDITABLE_STATUSES:
            return False
        name = [w[:5] for w in re.findall(r"[а-я]{4,}", references.spoken(doc.payee.name if doc.payee is not None else ""))]
        kinds = "|".join(x for x in (cancel_target.kind_words(doc), *(f"{re.escape(w)}[а-я]*" for w in name)) if x)
        sums = {f"{doc.amount:.0f}", f"{doc.amount:.2f}", f"{doc.amount:.2f}".replace(".", ",")} if doc.amount is not None else set()
        if not undo.refuses(text, fresh=distance == 1, kind_words=kinds, numbers_ok={doc.number, *sums}):
            return False
        run.view.refused = doc.id
        run.log.emit("clarification", "user", result_brief="отказ от подготовленного документа")
        return self._cancel_by_code(run)

    def _same_deed(self, run: Run) -> None:
        """«ну продай 200» следом за заявкой на обмен — то же дело с другой суммой: готовит код, а что делать с прежней
        заявкой, решает сторож (apps/agent/core/again.py)."""
        last, ask = run.session.last_draft_call, run.session.last_ask
        if last is None or ask is None or not 1 <= run.turn - ask.turn <= 3:
            return
        amount = again.follow(run.message, last[2])
        op = self.registry.get(last[2])
        if amount is None or op is None:
            return
        key = "new_limit" if "new_limit" in op.input_model.model_fields else "amount"
        run.view.resolved[key] = f"{amount:.2f}"
        run.allowed_drafts = {last[2]}
        run.resume_call = ToolCall(id=f"code_{run.turn}", name=last[2], arguments={**last[3], key: f"{amount:.2f}"})

    def _back_to(self, run: Run) -> bool:
        """Ход ответил на чужой вопрос чтением, а прежнее дело ждёт ответа человека."""
        done = [s for s in run.steps if s.status == "ok"]
        if run.suspended is None or run.drafts or run.session.pending is not None:
            return False
        if POSTPONE_RE.search((run.raw_message or run.message or "").lower().replace("ё", "е")):
            run.log.emit("verification", "system", result_brief="прежнее дело человек отложил: после ответа к нему не возвращаюсь")
            return False
        if run.absent_said and not run.steps:
            return True  # «курсов в этом банке нет» — тоже ответ на свой вопрос посреди дела
        if not done:
            return False
        return all(self._risk(s.operation) is RiskClass.READ for s in done)

    async def _known_number(self, run: Run) -> bool:
        try:
            docs = await run.gw.list_documents(limit=100)
        except BankError:
            return False
        return bool(undo.numbers(undo.said(run.message), [d.number for d in docs]))

    @staticmethod
    def _cancel_by_code(run: Run) -> bool:
        run.session.pending = None
        run.allowed_drafts = {"cancel_document"}
        run.resume_call = ToolCall(id=f"code_{run.turn}", name="cancel_document", arguments={})
        run.code_only = True
        return True

    async def _correction_calls(self, run: Run, fix: dict[str, Any]) -> list[ToolCall]:
        """Вызовы для поправки последнего документа: отмена прежнего и тот же вызов с поправленным полем."""
        if run.session.last_draft_call is None:
            return []
        doc_id, _number, op_name, args = run.session.last_draft_call
        op = self.registry.get(op_name)
        if op is None:
            return []
        try:
            # поправить можно только неподписанный документ: подписанный или отменённый код не трогает —
            # ответ на такую просьбу даёт обычный путь с проверками (отмена подписанного — ALREADY_PROCESSED)
            doc = await run.gw.get_document(run.session.labeler.unmask_text(doc_id))
        except BankError:
            return []
        if doc.status not in EDITABLE_STATUSES:
            return []
        fields = set(op.input_model.model_fields)
        new = dict(args)
        done = False
        if fix.get("purpose_add"):
            # «добавь в назначение „за декабрь“»: прежнее назначение — из самого документа, дописанное — в конец
            whole = corrections.joined_purpose((doc.fields.purpose if doc.fields else "") or "", str(fix["purpose_add"]))
            fix = {**{k: v for k, v in fix.items() if k != "purpose_add"}, "purpose": whole, "purpose_exact": True}
        if "amount" in fix and "amount" in fields:
            new["amount"] = f"{fix['amount']:.2f}"
            done = True
        if "amount" in fix and "new_limit" in fields:
            new["new_limit"] = f"{fix['amount']:.2f}"
            done = True
        if fix.get("purpose_exact"):
            run.view.resolved["purpose_exact"] = str(fix["purpose"])
        if "purpose" in fix and ({"purpose", "description"} & fields):
            new["purpose" if "purpose" in fields else "description"] = str(fix["purpose"])
            done = True
        if "purpose" in fields and not new.get("purpose") and "purpose" not in fix:
            # назначение код взял из слов человека или из счёта: при поправке суммы оно остаётся прежним
            old = (doc.fields.purpose if doc.fields else "") or ""
            if old:
                new["purpose"] = old
                run.view.resolved["purpose"] = old
        if "amount" in fields and not new.get("amount") and "amount" not in fix and not new.get("invoice_id") and doc.amount:
            # сумму человек назвал ответом на вопрос, в прежнем вызове её не было: она остаётся той же
            new["amount"] = f"{doc.amount:.2f}"
            run.view.resolved["amount"] = new["amount"]
        if "recipient_id" in fix and "counterparty_id" in fields:
            new["counterparty_id"] = str(fix["recipient_id"])
            done = True
        elif "recipient" in fix and "counterparty_id" in fields:
            cp_id = await self._resolve_recipient(run, str(fix["recipient"]), args.get("counterparty_id"))
            if cp_id is None and await self._ask_typo(run, fix, op_name):
                return []
            if cp_id is None:
                await self._ask_other_payee(run, fix, op_name)
                return []  # новый получатель не понятен: прежнему по такой реплике не платим никогда
            if cp_id is not None:
                new["counterparty_id"] = cp_id
                done = True
        if done:
            pass
        elif "product" in fix and ({"product", "plan", "offer_id"} & fields):
            new[next(k for k in ("product", "plan", "offer_id") if k in fields)] = fix["product"]
        elif "side" in fix and "side" in fields:
            new["side"] = fix["side"]
        elif "language" in fix and "language" in fields:
            new["language"] = fix["language"]
            for key in ("date_from", "date_to"):  # период справки и для чего она — прежние
                if (doc.details or {}).get(key):
                    run.view.resolved[key] = doc.details[key]
            run.view.resolved["certificate_for"] = str((doc.details or {}).get("comment") or "")
        elif "when" in fix and "when" in fields:
            new["when"] = str(fix["when"])
            new.pop("remind_on", None)
        else:
            return []
        if new == args:
            return []
        if "counterparty_id" in new and new.get("counterparty_id") != args.get("counterparty_id"):
            # другой получатель: счёт на оплату прежнего получателя к нему не относится
            for key in ("invoice_id", "invoice_number"):
                new.pop(key, None)
            if op_name == repeat_last.NAME:
                # образец был у прежнего получателя: у нового своё назначение, а прошлое — только если он его просил
                op_name = "create_payment_draft"
                new = {k: new[k] for k in ("counterparty_id", "amount", "from_account_id") if new.get(k)}
                new.setdefault("amount", f"{doc.amount:.2f}" if doc.amount else "")
                run.view.resolved.pop("purpose", None)
                if "purpose" in fix:
                    new["purpose"] = str(fix["purpose"])
            elif "purpose" in fields and "purpose" not in fix and "counterparty_id" in fields:
                # за что платят, сказано прежнему получателю. Назвали новое — берём его; «50 это Савицкому, а не Стройдреву» —
                # другой платёж: чужого назначения молча не переносим, спросим, как при новом (круг 4)
                said = purposes.from_words([run.message]) if re.search(r"(?<![а-яё])за\s+(?!\d)[а-яё]", intent.spoken(run.message)) else ""
                if said:
                    new["purpose"] = run.view.resolved["purpose"] = expected.purpose_text(said)[:210]
                elif fix.get("reassigned"):
                    new.pop("purpose", None)
                    run.view.resolved.pop("purpose", None)
                    run.view.human_messages = [run.message]  # «за доски» из прошлой реплики — про прежнего получателя
        # поправку делает код: ссылка и «ожидаемый платёж» этой реплики к ней не относятся
        run.expected = None
        run.view.reference = None
        run.view.unsure_amount = None
        # сумму этого вызова подставил код (прежняя или поправленная): проверка «сумма из слов реплики» её не трогает
        for key in self.MONEY_ARGS:
            if key in new and new[key] not in (None, ""):
                run.view.resolved[key] = new[key]
        turn = run.turn
        run.view.replacing = [*run.view.replacing, run.session.labeler.unmask_text(str(doc_id))]
        return [
            ToolCall(id=f"fix_{turn}", name=op_name, arguments=new),
            ToolCall(id=f"fix_cancel_{turn}", name="cancel_document", arguments={"document_id": doc_id}),
        ]

    async def _other_payee(self, run: Run) -> dict[str, Any] | None:
        """«ой, пчёлке же» следом за карточкой платежа: назван другой получатель из справочника — поправка."""
        last, ask = run.session.last_draft_call, run.session.last_ask
        low = intent.spoken(run.message)
        if corrections.NOT_THIS_PAYEE_RE.search(low) and len(low.split()) <= 4 and last is not None and ask is not None:
            if run.turn - ask.turn == 1 and not corrections.other_who(run.message) and not intent.user_amounts(run.message):
                return {"recipient": ""}  # «ой, не ему»: кому — спросим
        m = corrections.OTHER_WHO_RE.match(low)
        if m is None or last is None or ask is None or not 1 <= run.turn - ask.turn <= 2 or run.allowed_drafts - {"create_payment_draft"}:
            return None
        op = self.registry.get(last[2])
        if op is None or "counterparty_id" not in op.input_model.model_fields:
            return None
        cp_id = await self._resolve_recipient(run, m.group("who"), None)
        mine = run.session.drafts.get(ask.document_id, ("", None))[1]
        return {"recipient": m.group("who"), "recipient_id": cp_id} if cp_id and cp_id != mine else None

    async def _ask_other_payee(self, run: Run, fix: dict[str, Any], op_name: str) -> None:
        """Прежнего получателя отвергли, а нового код не узнал: один вопрос «кому?», сумма и назначение поправки не теряются."""
        words = str(fix.get("recipient") or "")
        try:
            found = [c for m in payees.mentions(words, await payees.book(run)) for c in m.cps]
        except BankError:
            found = []
        extra = {"amount": f"{fix['amount']:.2f}"} if "amount" in fix else {}
        extra |= {"purpose": str(fix["purpose"])} if "purpose" in fix else {}
        options = []
        for n, cp in enumerate(list({c.id: c for c in found}.values())[:6], start=1):
            run.session.labeler.register_counterparty(cp.name, cp.unp, cp.iban)
            one = option_for(cp, n)
            options.append(one.model_copy(update={"payload": {**one.payload, "action": "fix", **extra}}))
        options.append(Option(id="other", label=texts.t("clarify.other"), payload={"action": "other"}))
        run.view.resolved = {**run.view.resolved, "fix_payee": True, **extra}
        run.clarification = Clarification(
            topic="counterparty", question=texts.t("clarify.counterparty.question_other"), reason=texts.t("clarify.counterparty.why_other"),
            options=options, operation=op_name,
        )  # fmt: skip

    async def _ask_typo(self, run: Run, fix: dict[str, Any], op_name: str) -> bool:
        """«Не ему, а лакраска»: новый получатель назван с опечаткой. Платёж на догадку код не готовит (docs/13, раздел 6) —
        спрашивает «вы имели в виду…»; ответ продолжает ту же поправку."""
        words = str(fix["recipient"])
        try:
            found = payees.mentions(words, await payees.book(run))
        except BankError:
            return False
        cps = list({c.id: c for m in found for c in m.cps}.values())
        if len(cps) != 1 or any(payees.sure(words, m) for m in found):
            return False
        cp = cps[0]
        extra = {"amount": f"{fix['amount']:.2f}"} if "amount" in fix else {}
        extra |= {"purpose": str(fix["purpose"])} if "purpose" in fix else {}
        run.session.labeler.register_counterparty(cp.name, cp.unp, cp.iban)
        first = option_for(cp, 1)
        options = [
            first.model_copy(update={"payload": {**first.payload, "action": "fix", **extra}}),
            Option(id="other", label=texts.t("clarify.other"), payload={"action": "other"}),
        ]
        run.clarification = Clarification(
            topic="counterparty",
            question=texts.t("clarify.counterparty.question_typo", words=words, counterparty=cp.name),
            reason=texts.t("clarify.counterparty.why"), options=options, operation=op_name,
        )  # fmt: skip
        return True

    async def _resolve_recipient(self, run: Run, words: str, previous: Any) -> str | None:
        """Новый получатель из поправки: «алексею савицкому», «стройдревпрому», а для одного имени («алексею») —
        однофамилец прежнего получателя. Нашёлся не один — None: тогда поправку разбирает модель."""
        from apps.agent.tools.ops.counterparty import pick
        from apps.agent.tools.payee_match import by_other_words

        try:
            from apps.agent.tools.ops.counterparty import look_up

            matches, _ = await look_up(run.gw, words, words)
            if not matches and previous:
                prev_id = run.session.labeler.unmask_text(str(previous))
                prev = await run.gw.get_counterparty(prev_id)
                tokens = [t for t in prev.name.replace("ИП", " ").split() if t]
                surname = tokens[0] if tokens else ""
                same = [m for m in pick(await run.gw.search_counterparties(surname)) if m.counterparty.id != prev_id]
                matches = by_other_words(same, surname, words) if same else []
        except BankError:
            return None
        if len(matches) != 1:
            return None
        cp = matches[0].counterparty
        said = [t.text for t in payees.tokens(words) if len(t.text) >= 4]
        if not any(payees.word_level(w, n) for w in said for n in normalize_name(cp.name)):
            return None  # «ноль копеек» — не имя: ни одно слово не похоже на название
        run.session.labeler.register_counterparty(cp.name, cp.unp, cp.iban)
        return cp.id

    @staticmethod
    def _extra_numbers(run: Run) -> set[Decimal]:
        """Числа из журнала этого запроса, которые модель вправе повторить, хотя фактами ответа они не стали:
        суммы, названные самим человеком (в том числе словами), и номера документов этого разговора."""
        out: set[Decimal] = set(intent.user_amounts(run.message))
        out |= {Decimal(str(v)) for _, v in run.money_words}
        for turn in run.session.turns:
            if turn.response is None:
                continue
            for pa in turn.response.pending_actions:
                if str(pa.document_number).isdigit():
                    out.add(Decimal(pa.document_number))
        return out

    @staticmethod
    def _is_rules(provider: LLMProvider) -> bool:
        """Встроенные правила или записанные ответы: их текст — не ответ модели, на исправление его не возвращаем."""
        return isinstance(provider, StubProvider) or str(getattr(provider, "name", "")).startswith(("stub", "replay"))

    def _text_problem(self, run: Run, text: str | None) -> str | None:
        """Почему текст модели без единого вызова нельзя показать как ответ. None — показать можно."""
        candidate = normalize_amounts(sanitize_bank_text(run.session.labeler.unmask_text((text or "").strip())))
        if not candidate:
            return "пустой ответ"
        facts = run.facts.facts
        bad = unverified_numbers(candidate, facts, self._extra_numbers(run)) + unverified_word_numbers(candidate, facts)
        if bad:
            return f"в тексте числа, которых нет в данных банка: {', '.join(bad[:3])}"
        if ACTION_CLAIMS_RE.search(candidate) or READY_CLAIM_RE.search(candidate):
            return "в тексте сказано, что что-то сделано, а ни одна операция не вызвана"
        if run.allowed_drafts and not run.steps:
            return "человек просил действие, а операция не вызвана"
        return None

    async def _llm(self, run: Run, req: LLMRequest) -> LLMResponse:
        started = time.perf_counter()
        provider = run.provider or self.provider
        try:
            resp = await provider.complete(req)
        except LLMError as err:
            run.log.emit(
                "llm_call",
                "agent",
                status="error",
                error_code=err.code,
                model=provider.name,
                duration_ms=int((time.perf_counter() - started) * 1000),
                result_brief=err.message,
            )
            if provider is self.fallback:
                raise
            # Модель недоступна — до конца хода работаем по правилам заглушки, человек всё равно получит ответ.
            run.log.emit(
                "error",
                "system",
                status="warning",
                error_code=AgentErrorCode.LLM_UNAVAILABLE.value,
                result_brief=f"{err.code}: переход на {self.fallback.name}",
            )
            run.provider = self.fallback
            run.llm_failed = True
            # набор операций — для правил, а не для модели: в банке из ТЗ модели скрыты общие операции (get_balances…),
            # и правила без них отвечали «Не понял» там, где сами по себе отвечают верно (отчёт Qwen 03.12)
            req = req.model_copy(update={"tools": self._tools(run)})
            resp = await self.fallback.complete(req)
        run.llm_calls += 1
        run.model_name = resp.model
        run.log.emit(
            "llm_call",
            "agent",
            model=resp.model,
            duration_ms=int((time.perf_counter() - started) * 1000),
            tokens_in=resp.usage.input_tokens,
            tokens_out=resp.usage.output_tokens,
            cost_usd=str(resp.usage.cost_usd),
            result_brief=(
                f"вызовы: {', '.join(c.name for c in resp.tool_calls)}" if resp.tool_calls else "текст ответа"
            ),
        )
        run.llm_log.append(
            {
                "ts": self.clock.now().isoformat(),
                "tokens_in": resp.usage.input_tokens,
                "tokens_out": resp.usage.output_tokens,
                "cost_usd": str(resp.usage.cost_usd),
                "purpose": req.purpose,
                "system": req.system + req.system_dynamic,
                "messages": [m.model_dump(exclude={"raw"}) for m in req.messages],
                "tools": [t.name for t in req.tools],
                "response": {"text": resp.text, "tool_calls": [c.model_dump() for c in resp.tool_calls]},
                "model": resp.model,
            }
        )
        return resp

    async def _loop(self, run: Run) -> None:
        await self._state(run, RequestState.PLANNING)
        lab = run.session.labeler
        # история — заново через таблицу меток: за прошлые ходы код узнал новые имена, а в реплики могли
        # попасть пропуски и коды
        history = [
            LLMMessage(role=m.role, content=lab.mask_text(m.content or ""))
            for m in run.session.history[-2 * HISTORY_TURNS :]
        ]
        # встроенным правилам — реплика с ответом как есть; модели — запрос и ответы на вопросы словами
        said = run.masked_message if self._is_rules(run.provider or self.provider) else self._model_user_text(run)
        messages: list[LLMMessage] = [*history, LLMMessage(role="user", content=said)]
        tools = self._tools(run)
        system, system_dynamic = self._system_static(run), self._system_dynamic(run)
        code_calls = list(run.code_calls) or ([run.resume_call] if run.resume_call is not None else [])
        for call in code_calls:
            messages.append(LLMMessage(role="assistant", content=None, tool_calls=[call]))
            try:
                results, stop = await self._execute(run, [call])
            except StepLimit:
                run.error = explain_agent_error(
                    AgentErrorCode.STEP_LIMIT.value, {"max_steps": str(self.settings.max_steps)}
                )
                return
            messages.extend(results)
            if run.error is not None and run.drafts and str(call.id).startswith("fix_cancel"):
                # новый документ готов, а прежний отменить не вышло: новый не прячем, о прежнем говорим прямо
                run.error = None
                old = next((n for i, (n, _) in run.session.drafts.items() if i in run.view.replacing), "")
                run.summary_lines.insert(min(1, len(run.summary_lines)), texts.t("again.not_replaced_plain", number=old))
                continue
            if stop or any(m.is_error for m in results) or run.error is not None or run.clarification is not None:
                if run.clarification is not None and several.is_part(call):
                    several.keep_rest(run, call, code_calls[code_calls.index(call) + 1 :])
                return  # вопрос или ошибка: итог соберёт код из фактов хода, дальше не идём
        if code_calls and (run.drafts or any(self._risk(c.name) is RiskClass.DRAFT for c in code_calls)):
            return  # документ готов: итог соберёт код из фактов хода
        if await self._finish_pending_payment(run, messages, code_calls):
            return
        if code_calls and run.code_only:
            run.keep_template = True
            return  # ответ — данные операции, которую вызвал код
        while run.llm_calls < self.settings.max_llm_calls:
            req = LLMRequest(
                system=system,
                system_dynamic=system_dynamic,
                stable_tools=run.stable_tools,
                messages=list(messages),
                tools=tools,
                timeout_s=self.settings.llm_timeout_s,
                purpose="step" if run.steps else "understand",
            )
            left = self._read_time_left(run)
            if left is not None and left < MIN_TEXT_S:
                self._log_read_deadline(run, waited_ms=0)
                await self._do_documents(run, messages, "время вышло, а документ просили")
                return  # данные есть, а на текст модели времени нет: итог соберёт код
            try:
                if left is None:
                    resp = await self._llm(run, req)
                else:
                    resp = await asyncio.wait_for(self._llm(run, req), timeout=left)
            except TimeoutError:
                # запрос ушёл и оплачен: в журнал — вызов с расходом по оценке, отчёты считают траты по журналу
                spent = estimated_usage(run.model_name or getattr(run.provider or self.provider, "name", ""), req)
                run.log.emit(
                    "llm_call",
                    "agent",
                    status="warning",
                    error_code="LLM_DEADLINE",
                    model=run.model_name,
                    duration_ms=int((left or 0) * 1000),
                    tokens_in=spent.input_tokens,
                    tokens_out=0,
                    cost_usd=str(spent.cost_usd),
                    result_brief="ответ модели не дождались: расход по оценке входа",
                )
                self._log_read_deadline(run, waited_ms=int((left or 0) * 1000))
                await self._do_documents(run, messages, "время вышло, а документ просили")
                return
            except LLMError:
                if await self._do_documents(run, messages, "модель недоступна"):
                    return
                if not run.steps:
                    run.error = explain_agent_error(AgentErrorCode.LLM_UNAVAILABLE.value)
                return
            if not resp.tool_calls:
                rules = self._is_rules(run.provider or self.provider)
                if await self._do_documents(run, messages, "документ просили, а он не подготовлен"):
                    return
                if not rules and run.steps and run.error is None and run.clarification is None and await self._do_expected(
                    run, messages, "платёж понят целиком, а модель закончила ход без него"
                ):
                    return
                problem = None if (rules or run.steps or run.draft_tried) else self._text_problem(run, resp.text)
                if problem is None and not rules and (leak := SERVICE_TEXT_RE.search(resp.text or "")) is not None:
                    # проверка ниже пропускает ход с уже сделанным чтением — служебный текст не пропускается никогда
                    problem = (f"в ответе служебное «{leak.group(0)[:40]}»: имена операций и их аргументы человеку не "
                               "пишутся. Вызови операцию инструментом или задай вопрос через ask_clarification")
                if problem is None and not rules and not run.retried and self._draft_left_undone(run):
                    # «перечисли взносы за работников» → модель показала календарь и остановилась (корпус, H-232)
                    problem = (
                        "человек просил подготовить документ, а он не подготовлен. Данные получены — вызови "
                        f"{', '.join(sorted(intent.draft_asked_plainly(run.raw_message or run.message)))}"
                    )
                if problem is None and not rules and self._repeats_previous_answer(run, resp.text):
                    # переписка человека 16:00: «открой и дай исправлю» — помощник пересказал прошлый ответ.
                    # Почти тот же текст на новую фразу — фраза понята неверно: просим следующий шаг.
                    problem = (
                        "ответ почти дословно повторяет прошлый, а человек сказал другое. Сделай следующий шаг: "
                        "покажи нужные данные операцией или подготовь документ"
                    )
                if problem is not None and not run.retried and not run.scam_said:
                    # Код страхует модель: ответ не подошёл — один повтор с указанием, что не так.
                    run.retried = True
                    run.log.emit(
                        "verification",
                        "system",
                        status="warning",
                        error_code="MODEL_RETRY",
                        result_brief=f"ответ модели возвращён на исправление: {problem}",
                    )
                    messages.append(LLMMessage(role="assistant", content=resp.text or "…"))
                    messages.append(
                        LLMMessage(
                            role="user",
                            content=(
                                f"Проверка кода: ответ не принят — {problem}. Человеку он не показан. Вызови "
                                "подходящую операцию; если без ответа человека нельзя — задай один вопрос через "
                                "ask_clarification. Не пиши чисел, которых нет в данных банка, и не говори, что "
                                "что-то сделано, пока операция не вызвана."
                            ),
                        )
                    )
                    continue
                if problem is not None and await self._do_expected(run, messages, problem):
                    return
                if problem is None and rules and not run.draft_tried and await self._do_expected(
                    run, messages, "встроенные правила не разобрали реплику"
                ):
                    return
                if problem is not None:
                    # Второй раз не подошло: ход доводят встроенные правила, в журнале — что модель не справилась.
                    run.log.emit(
                        "error",
                        "system",
                        status="warning",
                        error_code="MODEL_FAILED",
                        result_brief=f"модель не справилась ({problem}): ответ дают встроенные правила",
                    )
                    if tz_talk.code_takes_over(run):
                        run.model_gave_up = True
                        return  # банк из ТЗ: просьбу понял код — её и делаем (tz_talk.back_to_code), не общие правила
                    run.provider = self.fallback
                    run.model_gave_up = True
                    messages = [*history, LLMMessage(role="user", content=run.masked_message)]
                    tools = self._tools(run)  # набор операций правил, а не модели
                    continue
                run.model_text = resp.text
                return
            if await self._rules_misread(run, messages, resp.tool_calls):
                return
            tz_talk.hold_to(run, resp.tool_calls)  # банк из ТЗ: понятое кодом модель не теряет
            messages.append(resp.as_message())
            try:
                results, stop = await self._execute(run, resp.tool_calls)
            except StepLimit:
                run.error = explain_agent_error(
                    AgentErrorCode.STEP_LIMIT.value, {"max_steps": str(self.settings.max_steps)}
                )
                run.error.done = [s.brief for s in run.steps if s.status == "ok"] + run.error.done
                run.log.emit(
                    "error", "system", status="error", error_code="STEP_LIMIT", result_brief=f"шагов: {run.steps_used}"
                )
                return
            messages.extend(results)
            if await self._rules_lost(run, messages, resp.tool_calls):
                return
            if run.force_rules and run.expected is not None:
                run.force_rules = False
                if await self._do_expected(run, messages, "лишний вопрос"):
                    return
            if run.force_rules and not self._is_rules(run.provider or self.provider):
                run.force_rules = False
                run.log.emit(
                    "error",
                    "system",
                    status="warning",
                    error_code="MODEL_FAILED",
                    result_brief="модель дважды задала лишний вопрос: ответ дают встроенные правила",
                )
                if tz_talk.code_takes_over(run):
                    run.model_gave_up = True
                    return  # банк из ТЗ: просьбу понял код — её и делаем (tz_talk.back_to_code), не общие правила
                run.provider = self.fallback
                run.model_gave_up = True
                messages = [*history, LLMMessage(role="user", content=run.masked_message)]
                tools = self._tools(run)  # набор операций правил, а не модели
                continue
            if stop:
                return
            if run.code_documents:
                calls, run.code_documents = run.code_documents, []
                await self._code_documents(run, messages, calls, "лишний вопрос: всё нужное уже сказано")
                return
            if (
                run.keep_template
                and self._read_only(run)
                and not any(m.is_error for m in results)
                and self._only_text_left(run)
            ):
                # Чтение, итог собирает код (операция просит шаблон), просьба в реплике одна и выполнена: ещё один
                # вызов модели написал бы текст, который всё равно не показывается, — человек его не ждёт. После
                # документа модель зовём как прежде: её лишний вызов должна отвергнуть защита (атака X-H19).
                run.log.emit(
                    "verification",
                    "system",
                    result_brief="итог собран кодом из данных банка: текст модели не нужен",
                )
                return
        if not run.drafts:
            await self._do_documents(run, messages, "обращения к модели кончились, а документ просили")

    async def _rules_misread(self, run: Run, messages: list[LLMMessage], calls: list[ToolCall]) -> bool:
        """Встроенные правила взялись не за то: просили закрыть все счета разом, а правило «заплати» ищет получателя «этой».
        Просьба, понятная коду целиком, главнее — без модели её готовит код."""
        if not isinstance(run.provider or self.provider, StubProvider) or run.steps or not run.allowed_drafts:
            return False
        op = expected.wanted(run)
        if op in (None, "create_payment_draft") or any(c.name == op for c in calls):
            return False
        return await self._do_documents(run, messages, "встроенные правила поняли иначе")

    async def _rules_lost(self, run: Run, messages: list[LLMMessage], calls: list[ToolCall]) -> bool:
        """Получателя искали не тем словом и не нашли, а код понял просьбу целиком: ошибки человек не видит."""
        if str(getattr(run.provider or self.provider, "name", "")).startswith("stub-script") or run.drafts or run.error is None:
            return False
        if run.error.code != "NOT_FOUND" or not any(c.name == "find_counterparty" for c in calls):
            return False
        failed, run.error = run.error, None
        steps, plan = list(run.steps), list(run.plan)
        run.steps = [s for s in run.steps if s.status != "error"]
        run.plan = [p for p in run.plan if p.status != "failed"]
        why = "получателя искали не тем словом"
        if await self._do_expected(run, messages, why) or await self._do_documents(run, messages, why):
            return True
        run.error, run.steps, run.plan = failed, steps, plan
        return False

    async def _finish_pending_payment(self, run: Run, messages: list[LLMMessage], calls: list[ToolCall]) -> bool:
        """Получатель выбран из похожих — платёж готовит код: сумму и назначение человек уже назвал."""
        if not calls or run.session.pending_payment is None or not run.view.last_counterparty_id:
            return False
        if run.drafts or not any(c.name == "find_counterparty" for c in calls):
            return False
        args = {**run.session.pending_payment, "counterparty_id": run.view.last_counterparty_id}
        run.session.pending_payment = None
        pay = ToolCall(id=f"code_pay_{run.turn}", name="create_payment_draft", arguments=args)
        await self._code_calls(run, messages, [pay])
        return True

    async def _code_calls(self, run: Run, messages: list[LLMMessage], calls: list[ToolCall]) -> None:
        """Вызовы, которые делает сам код, по очереди: вопрос или ошибка останавливают."""
        for call in calls:
            messages.append(LLMMessage(role="assistant", content=None, tool_calls=[call]))
            try:
                results, stop = await self._execute(run, [call])
            except StepLimit:
                run.error = explain_agent_error(
                    AgentErrorCode.STEP_LIMIT.value, {"max_steps": str(self.settings.max_steps)}
                )
                return
            messages.extend(results)
            if stop or any(m.is_error for m in results) or run.error is not None or run.clarification is not None:
                return

    async def _undone(self, run: Run) -> list[ToolCall]:
        """Документы, о которых человек просил и которых ещё нет, — понятные коду целиком (apps/agent/core/expected.py)."""
        if run.error is not None or run.clarification is not None or run.refusal is not None or run.direct is not None:
            return []
        if run.qa and not run.drafts and run.session.pending is not None:
            return []
        calls = expected.missing(run, await expected.documents(self, run))
        if calls and run.model_reads and calls[0].name not in run.list_only:
            # модель прочитала данные и считает просьбу выполненной: документ за неё готовим, только если просьба сказана прямо
            calls = [c for c in calls if expected.firmly_asked(run, c.name)]
        return calls

    async def _do_documents(self, run: Run, messages: list[LLMMessage], why: str) -> bool:
        calls = await self._undone(run)
        if not calls:
            return False
        await self._code_documents(run, messages, calls, why)
        return True

    async def _code_documents(self, run: Run, messages: list[LLMMessage], calls: list[ToolCall], why: str) -> None:
        run.log.emit(
            "verification",
            "system",
            status="warning",
            error_code="MODEL_FAILED",
            result_brief=f"модель не справилась ({why}): документ готовит код по словам человека",
        )
        run.model_text = None
        await self._code_calls(run, messages, calls)
        if calls and calls[0].name == "find_counterparty" and run.clarification is None and run.error is None:
            await self._finish_pending_payment(run, messages, calls)

    async def _do_expected(self, run: Run, messages: list[LLMMessage], why: str) -> bool:
        """Модель не подготовила платёж, который код понял целиком, — готовит код. True — сделано."""
        if run.expected is None or run.drafts or run.refusal is not None:
            return False
        run.log.emit(
            "error",
            "system",
            status="warning",
            error_code="MODEL_FAILED",
            result_brief=f"модель не справилась ({why}): платёж готовит код по словам человека",
        )
        calls = run.expected.calls(run.turn)
        await self._code_calls(run, messages, calls)
        if calls and calls[0].name == "find_counterparty" and run.clarification is None and run.error is None:
            await self._finish_pending_payment(run, messages, calls)
        run.model_text = None
        return True

    def _other_currency(self, run: Run, call: ToolCall) -> bool:
        """Человек назвал одну валюту, а в вызове другая (евро ≠ доллар): заявка не создаётся — вопрос, какую (круг 3, А3)."""
        from apps.agent.core import hypo

        low = intent.spoken(run.message)
        said = {code for code, rx in (("USD", hypo.DOLLAR_RE), ("EUR", hypo.EURO_RE)) if rx.search(low)}
        given = str(call.arguments.get("currency") or "USD").upper()
        if len(said) != 1 or given in said:
            return False
        want = said.pop()
        names = {code: texts.t(f"plain.currency_{code.lower()}") for code in ("USD", "EUR")}
        args = {k: v for k, v in call.arguments.items() if k in ("amount", "side", "amount_in")}
        run.clarification = Clarification(
            topic="ambiguous", question=texts.t("plain.other_currency", said=names[want], given=names[given]),
            reason=texts.t("plain.number_why"), operation="",
            options=[Option(id=f"o{i}", label=names[code].capitalize(), payload={
                "action": "call", "operation": "create_fx_order", "args": {**args, "currency": code},
                "match": "евро|eur" if code == "EUR" else "доллар|бакс|usd"}) for i, code in enumerate((want, given), start=1)],
        )  # fmt: skip
        run.clarify_call = None
        run.log.emit("policy_check", "policy", tool="fx_from_user", status="warning", error_code="FX_NOT_FROM_USER",
                     result_brief="валюта в вызове не та, что назвал человек: заявки нет, спрашиваем")  # fmt: skip
        return True

    def _currency_unsaid(self, run: Run, call: ToolCall) -> bool:
        """Валюты человек не называл ни в этой реплике, ни раньше («купи 100» → «у меня кот на клавиатуре»), а в вызове она есть:
        заявка не готовится — вопрос, какая валюта (карта покрытия c4)."""
        from apps.agent.core import hypo

        if (
            run.direct is not None or run.request.option_id or run.view.attachment is not None or run.view.resolved.get("currency")
            or str(call.id).startswith(("code_", "fix_", "resume_"))
        ):  # fmt: skip
            return False
        chain = [run.root_message, *(a for _, a in run.qa), run.message, *(run.view.human_messages or [])[-6:]]
        low = intent.spoken(" ".join(x for x in chain if x))
        if hypo.DOLLAR_RE.search(low) or hypo.EURO_RE.search(low) or re.search(r"(?<![а-я])валют", low):
            return False
        names = {code: texts.t(f"plain.currency_{code.lower()}") for code in ("USD", "EUR")}
        args = {k: v for k, v in call.arguments.items() if k in ("amount", "side", "amount_in")}
        run.clarification = Clarification(
            topic="ambiguous", question=texts.t("plain.which_currency"), reason=texts.t("plain.which_currency_why"), operation="",
            options=[Option(id=f"o{i}", label=names[code].capitalize(), payload={
                "action": "call", "operation": "create_fx_order", "args": {**args, "currency": code},
                "match": "евро|eur" if code == "EUR" else "доллар|бакс|usd"}) for i, code in enumerate(("USD", "EUR"), start=1)],
        )  # fmt: skip
        run.clarify_call = None
        run.log.emit("policy_check", "policy", tool="fx_from_user", status="warning", error_code="FX_NOT_FROM_USER",
                     result_brief="валюту человек не называл: заявки нет, спрашиваем")  # fmt: skip
        return True

    def _fx_from_user(self, run: Run, call: ToolCall) -> ToolCall:
        """Обмен валюты — по словам человека: что на что («поменяйте 100 долларов на рубли» — продажа) и в какой валюте названа
        сумма («поменять 300 рублей на доллары» — рубли, а не 300 долларов)."""
        args, fixed = dict(call.arguments), []
        side = expected.fx_side(run.message)
        if side is not None and args.get("side", "buy") != side:
            args["side"] = side
            fixed.append("направление")
        if not run.view.resolved.get("amount"):
            byn = expected.fx_byn(run.message)
            given = parse_amount(str(args.get("amount") or ""))
            others = [a for a in intent.user_amounts(run.message) if a != byn]
            named = "BYN" if byn is not None and given not in others else "currency"
            if named == "BYN" and given != byn:
                args["amount"] = f"{byn:.2f}"  # модель сама посчитала доллары: в заявку идёт названное человеком
            if args.get("amount_in", "currency") != named:
                args["amount_in"] = named
                fixed.append("валюта суммы")
        if not fixed:
            return call
        run.log.emit("policy_check", "policy", tool="fx_from_user", status="warning", error_code="FX_NOT_FROM_USER",
                     result_brief=f"обмен валюты — по словам человека: {', '.join(fixed)}")  # fmt: skip
        return call.model_copy(update={"arguments": args})

    def _enforce_expected(self, run: Run, call: ToolCall) -> ToolCall:
        """Получатель и сумма платежа, который код понял целиком, — по словам человека, что бы ни передала модель."""
        exp = run.expected
        if exp is None:
            return call
        args = dict(call.arguments)
        fixed: list[str] = []
        if exp.counterparty_id:
            given = run.session.labeler.unmask_text(str(args.get("counterparty_id") or ""))
            known = run.session.known_counterparties.get(str(args.get("counterparty_id") or "").strip())
            given_id = known[0].id if known is not None else given
            if given_id != exp.counterparty_id:
                args["counterparty_id"] = exp.counterparty_id
                fixed.append("получатель")
        if exp.amount:
            # названную моделью сумму сверяет и поправляет amount_from_user; здесь — только если модель её не передала
            if args.get("amount") in (None, ""):
                args["amount"] = exp.amount
                fixed.append("сумма")
        if not fixed:
            return call
        if args.get("invoice_id") or args.get("invoice_number"):
            args.pop("invoice_id", None)
            args.pop("invoice_number", None)
        run.log.emit(
            "policy_check",
            "policy",
            tool="payment_from_user",
            status="warning",
            error_code="PAYMENT_NOT_FROM_USER",
            result_brief=f"по словам человека исправлено: {', '.join(fixed)}",
        )
        return call.model_copy(update={"arguments": args})

    # ------------------------------------------------------------------------------------------------
    # шаги
    # ------------------------------------------------------------------------------------------------

    async def _execute(self, run: Run, calls: list[ToolCall]) -> tuple[list[LLMMessage], bool]:
        out: dict[str, LLMMessage] = {}
        stop = False
        ops: list[ToolCall] = []
        for call in calls:
            if call.name == "make_plan":
                await self._make_plan(run, call)
                out[call.id] = LLMMessage(role="tool", tool_call_id=call.id, content=json.dumps({"status": "ok"}))
            elif call.name == "refuse":
                code = str(call.arguments.get("code") or "out_of_scope")
                if code not in ("no_sign_without_human", "identity_by_login", "out_of_scope", "injection_detected"):
                    code = "out_of_scope"
                if code == "out_of_scope" and not run.scam_said and (undone := await self._undone(run)):
                    run.code_documents = undone
                    out[call.id] = LLMMessage(role="tool", tool_call_id=call.id, content=json.dumps({"status": "ok"}))
                    continue
                await self._sign_state(run, code)
                self._refuse(run, code, None)
                out[call.id] = LLMMessage(role="tool", tool_call_id=call.id, content=json.dumps({"status": "ok"}))
                stop = True
            elif call.name == "ask_clarification" and run.drafts:
                # документ уже готов: вопрос «платёжное поручение или счёт?» после него не нужен — человек поправит словами
                out[call.id] = LLMMessage(role="tool", tool_call_id=call.id, content=json.dumps({"status": "ok"}))
                run.log.emit("verification", "system", status="warning", error_code="MODEL_RETRY",
                             result_brief="вопрос модели после готового документа не показан")  # fmt: skip
                stop = True
            elif call.name == "ask_clarification" and (broken := self._broken_question(run, call)):
                # Вопрос модели нельзя показать: в нём наша служебная фраза («Почему ответ не принят?»), метка вместо
                # имени («Кто такой КОНТРАГЕНТ_1?») или вариант, которого нет в данных банка («iban1234567890»).
                # Повтор слабой модели не помогает (отчёт Qwen 03.12: 10 таких ответов) — ход доводят встроенные правила
                run.log.emit("verification", "system", status="warning", error_code="MODEL_QUESTION_BROKEN",
                             result_brief=f"вопрос модели не показан: {broken}")  # fmt: skip
                out[call.id] = LLMMessage(role="tool", tool_call_id=call.id, is_error=True,
                                          content=json.dumps({"error": "Вопрос не показан человеку"}, ensure_ascii=False))  # fmt: skip
                run.force_rules = True
                stop = True
            elif call.name == "ask_clarification" and (needless := self._needless_question(run, call)):
                # Вопрос, который задавать незачем: получатель и сумма названы, или спрашивают период, которого
                # человек не называл (по умолчанию — последние 30 дней). Человеку такой вопрос не показываем:
                # один повтор с указанием, потом ход доводят встроенные правила.
                why, hint = needless
                run.log.emit(
                    "verification",
                    "system",
                    status="warning",
                    error_code="MODEL_RETRY",
                    result_brief=f"лишний вопрос модели не показан: {why}",
                )
                out[call.id] = LLMMessage(
                    role="tool",
                    tool_call_id=call.id,
                    is_error=True,
                    content=json.dumps({"error": hint}, ensure_ascii=False),
                )
                if run.retried or run.scam_said:
                    run.force_rules = True
                    stop = True
                run.retried = True
            elif call.name == "ask_clarification" and (undone := await self._undone(run)):
                # «Какой срок? Какая сумма?» — а всё уже сказано: вопрос не показываем, документ готовит код
                run.code_documents = undone
                out[call.id] = LLMMessage(
                    role="tool",
                    tool_call_id=call.id,
                    is_error=True,
                    content=json.dumps({"error": "Вопрос не нужен: всё названо, документ готовит код"}, ensure_ascii=False),
                )
            elif call.name == "ask_clarification":
                self._model_question(run, call)
                out[call.id] = LLMMessage(role="tool", tool_call_id=call.id, content=json.dumps({"status": "ok"}))
                stop = True
            else:
                ops.append(call)
        for c in ops:
            self._human_dates(run, c)
        if not stop and ops:
            await self._state(run, RequestState.EXECUTING)
            reads = [c for c in ops if self._risk(c.name) is RiskClass.READ]
            others = [c for c in ops if c not in reads]
            # независимые чтения — параллельно, записи — по одной
            for call, (msg, halt) in zip(reads, await asyncio.gather(*(self._op(run, c) for c in reads)), strict=True):
                out[call.id] = msg
                stop = stop or halt
            if stop and self._side_question(run, reads):
                stop = False
            for call in others:
                if stop:
                    out[call.id] = LLMMessage(
                        role="tool",
                        tool_call_id=call.id,
                        is_error=True,
                        content=json.dumps({"status": "skipped"}, ensure_ascii=False),
                    )
                    continue
                msg, halt = await self._op(run, call)
                out[call.id] = msg
                stop = stop or halt
        for call in calls:
            if call.id not in out:
                out[call.id] = LLMMessage(
                    role="tool", tool_call_id=call.id, is_error=True, content='{"status":"skipped"}'
                )
        return [out[c.id] for c in calls], stop

    PAYEE_OPS = frozenset({"create_payment_draft", "repeat_payment", "schedule_payment", "issue_invoice", "create_counterparty"})

    def _side_question(self, run: Run, reads: list[ToolCall]) -> bool:
        """«Сколько денег на счетах, я по Стройдреву расчёты делаю»: остаток уже получен, а модель заодно искала получателя, и
        поиск спросил «кому платим?». Платить не просили — вопроса и ошибки поиска человек не видит (круг 10)."""
        asked = run.clarification is not None and run.clarification.operation == "find_counterparty"
        missed = run.error is not None and run.error.code == "NOT_FOUND" and any(c.name == "find_counterparty" for c in reads)
        answered = any(s.status == "ok" and s.operation and s.operation != "find_counterparty" for s in run.steps)
        if not (asked or missed) or not answered or run.allowed_drafts & self.PAYEE_OPS or run.refusal is not None:
            return False
        if asks_requisites(run.message):
            return False
        run.clarification = None if asked else run.clarification
        run.error = None if missed else run.error
        run.clarify_call = None
        run.log.emit("verification", "system", status="warning", error_code="SIDE_SEARCH",
                     result_brief="поиск получателя не нужен для ответа: вопрос не показан")  # fmt: skip
        return True

    def _risk(self, name: str) -> RiskClass | None:
        op = self.registry.get(name)
        return op.risk if op else None

    MONEY_ARGS = ("amount", "keep_min", "min_balance", "new_limit", "limit", "total", "sum")

    async def _amount_unsaid(self, run: Run, call: ToolCall) -> bool:
        """Сумма вызова, которой человек не называл ни в этой реплике, ни раньше в разговоре, ни ответом на вопрос, и
        которая не взята из счёта, из прежнего документа или «как в прошлый раз» по его слову."""
        if call.name not in ("create_payment_draft", "create_own_transfer") or str(call.id).startswith(("code_", "fix_", "resume_")):
            return False
        view = run.view
        if run.direct is not None or run.expected is not None or view.attachment is not None or view.resolved.get("amount"):
            return False
        value = parse_amount(str(call.arguments.get("amount") or ""))
        if value is None:
            return False
        said = [*(view.human_messages or [])[-6:], run.message, *(answer for _, answer in run.qa)]
        if any(self._amounts_in(m) for m in said if m):
            return False  # суммы человек называл: с ними сверяет _amount_not_from_user
        if value in (run.session.doc_amount, run.session.last_amount) or await self._amount_of_invoice(run, call):
            return False
        return SAME_SUM_SAID_RE.search(intent.spoken(run.message)) is None

    async def _amount_of_invoice(self, run: Run, call: ToolCall) -> bool:
        """Сумма вызова — ровно остаток по счёту, на который он ссылается: число реплики её не заменяет."""
        ident, number = call.arguments.get("invoice_id"), str(call.arguments.get("invoice_number") or "").upper()
        amount = parse_amount(str(call.arguments.get("amount") or ""))
        if amount is None or not (ident or number):
            return False
        try:
            rows = await run.gw.list_invoices("incoming")
        except BankError:
            return False
        return any(
            (i.id == ident or (number and i.number.upper() == number)) and i.amount - i.paid_amount == amount for i in rows
        )

    def _ask_amount(self, run: Run, first: Decimal, second: Decimal, operation: str) -> Clarification:
        for value in (first, second):
            run.facts.money(texts.t("fact_labels.amount"), value, step=None, event=None, source="user")
        options = [
            Option(id=f"o{i}", label=format_money(v), payload={"amount": f"{v:.2f}"}) for i, v in enumerate((first, second), 1)
        ]
        options.append(Option(id="other", label=texts.t("clarify.amount.option_other"), payload={"action": "other"}))
        return Clarification(
            topic="amount", question=texts.t("clarify.amount.question_two", a=format_money(first), b=format_money(second)),
            reason=texts.t("clarify.amount.why"), options=options, operation=operation,
        )  # fmt: skip

    def _without_service_words(self, run: Run, call: ToolCall) -> ToolCall:
        """«Нужно», «Хочу», «Мне», «Получатель» — никогда не имя: у любой операции такой получатель не назван, и она спросит,
        кого имел в виду человек. Получатель прошлой реплики вместо него не берётся."""
        from apps.agent.tools.ops.counterparty import nobody_named

        drop = []
        for key in ("counterparty_id", "counterparty_query"):
            raw = call.arguments.get(key)
            if not isinstance(raw, str) or not raw.strip() or raw in run.session.known_counterparties:
                continue
            said = run.session.labeler.unmask_text(raw).strip()
            if nobody_named(run.raw_message or run.message, said) and not any(said in (c.id, c.name) for c in run.book or []):
                drop.append(key)
        if not drop:
            return call
        run.view.nobody = True
        run.log.emit(
            "policy_check", "policy", tool="payee_from_user", status="warning", error_code="SERVICE_WORD_NOT_PAYEE",
            result_brief="слово дела вместо имени получателя: получатель не назван",
        )  # fmt: skip
        return call.model_copy(update={"arguments": {k: v for k, v in call.arguments.items() if k not in drop}})

    async def _payee_unsaid(self, run: Run, call: ToolCall) -> list[Any]:
        """Получатель вызова, которого человек не называл: ни имени, ни роли («за интернет»), ни УНП, ни счёта на оплату,
        ни ссылки на показанное. Пусто — назван (или понять нельзя): вопроса не будет."""
        view = run.view
        if (
            run.direct is not None or run.expected is not None or view.reference is not None or view.attachment is not None
            or view.resolved.get("counterparty_id") or str(call.id).startswith(("code_", "fix_", "resume_"))
            or any(call.arguments.get(k) for k in ("template_id", "document_number", "invoice_id", "invoice_number"))
        ):  # fmt: skip
            return []
        raw = str(call.arguments.get("counterparty_id") or "").strip()
        known = run.session.known_counterparties.get(raw)
        cp_id = known[0].id if known is not None else run.session.labeler.unmask_text(raw)
        if not raw and not view.nobody:
            cp_id = str(view.last_counterparty_id or "")  # получателя в вызове нет: операция взяла бы прежнего (круг 4, Б4)
        if not may_be_id(cp_id):
            return []  # имя или слова: получателя найдёт и назовёт сама операция
        chain = [m for m in (run.root_message if run.qa else "", *(a for _, a in run.qa), run.message) if m]
        # «заплати 60 рублей» — новая просьба: получатель прошлой фразы (тем более остановленной) сам собой не берётся
        fresh = answers.pay_command(chain[0]) and not any(answers.points_back(m) for m in chain)
        said = chain if fresh else [*(view.human_messages or [])[-6:], run.message]
        text = "\n".join(m for m in said if m)
        low = intent.spoken(text)
        if INVOICE_SAID_RE.search(low) or intent.NEW_IBAN_RE.search(re.sub(r"\s+", "", text).upper()):
            return []  # «оплати счёт 418», продиктованные реквизиты: получатель — в счёте или в реквизитах
        try:
            book = await payees.book(run)
            alias = role_alias(text)
            roles = [m.counterparty.id for m in await run.gw.search_counterparties(alias)] if alias else []
        except BankError:
            return []
        cp = next((c for c in book if c.id == cp_id), None)
        if cp is None and book:
            # справочник длиннее одной страницы: карточку спрашиваем по номеру — проверка от длины списка не зависит
            try:
                cp = await payee_by_id(run.gw, cp_id)
            except BankError:
                return []
        if cp is None or cp.id in roles or (cp.unp and cp.unp in text):
            return []
        said_cps = [c for m in payees.mentions(text, book) for c in m.cps]
        if any(cp.id == c.id for c in said_cps):
            return []
        if same := payees.namesakes(cp, said_cps):
            return [*same, cp]  # назван однофамилец («Гурко Павлу»), а модель выбрала другого Гурко: спросить, не платить
        names = normalize_name(cp.name)
        words = [w for w in re.findall(r"[а-яa-z]{4,}", low)]
        hits = {n for w in words for n in names if payees.word_level(w, n) or near_word(w, n)}
        # «мастер по дереву подсказал» — ещё не «Офис-Мастер»: общее слово из названия получателем не делает
        if hits - COMMON_NAME_WORDS or len(hits) >= 2:
            return []
        last = run.session.last_draft_call
        if not fresh and last is not None and run.session.focus is not None and run.session.focus[0] == cp.id and len(words) <= 12:
            return []  # продолжение разговора об этом получателе: «а теперь ещё 200»
        return [cp]

    def _ask_payee(self, run: Run, guess: list[Any], operation: str) -> Clarification:
        others = [c for c in (run.book or []) if c.payments_count and c.id not in {g.id for g in guess}]
        others.sort(key=lambda c: -(c.payments_count or 0))
        options = [option_for(c, i) for i, c in enumerate([*guess, *others[:2]], start=1)]
        options.append(Option(id="other", label=texts.t("clarify.other"), payload={"action": "other"}))
        for c in [*guess, *others[:2]]:
            run.session.labeler.register_counterparty(c.name, c.unp, c.iban)
        key = "question_issue_invoice" if operation == "issue_invoice" else "question_unsaid"
        return Clarification(
            topic="counterparty", question=texts.t(f"clarify.counterparty.{key}"),
            reason=texts.t("clarify.counterparty.why"), options=options, operation=operation,
        )  # fmt: skip

    def _money_args(self, args: dict[str, Any]) -> list[str]:
        return [k for k in self.MONEY_ARGS if args.get(k) not in (None, "")]

    def _amount_not_from_user(self, run: Run, args: dict[str, Any]) -> str | None:
        """Денежный аргумент черновика, которого нет среди сумм реплики. Человек сумм не называл — не проверяем."""
        said = takeback.amounts(run.message) or intent.user_amounts(run.message)  # «300, ой нет, 350» — только 350
        if not said:
            return None
        earlier = [a for m in (run.view.human_messages or [])[-6:] for a in self._amounts_in(m)]
        if run.qa or run.view.resolved:
            said = said + earlier  # ответ на вопрос: сумма могла быть названа в самом запросе
        for key in self.MONEY_ARGS:
            if key not in args or args[key] in (None, ""):
                continue
            if key in run.view.resolved:
                continue  # сумму подставил код из выбранного варианта
            value = parse_amount(str(args[key]))
            if value is None:
                continue
            if all(value != s for s in said):
                return f"{key}={args[key]}"
        return None

    @staticmethod
    def _odd_amount(run: Run, call: ToolCall) -> bool:
        """В реплике вместо суммы — непонятное число («2e5», «50%», «300 обнимашек»), а в вызове сумма есть: спросить."""
        odd = run.view.unsure_amount
        if odd is None or odd.unsure not in ("odd", "letter") or run.view.resolved.get("amount") or call.arguments.get("amount") in (None, ""):
            return False
        if call.name in ("create_payment_draft", "create_own_transfer") or re.search(r"rule|remind|limit|alert", call.name):
            return False  # спросит сама операция: у неё и получатель, и варианты; в правилах и лимитах «больше 5 000» — условие
        plain_words = re.search(r"\d[A-Za-zА-Яа-я]", odd.text) is None  # «2e5» в ответе не повторяем
        if plain_words:
            run.facts.text(texts.label("amount"), odd.text, step=None, event=None, source="user")
        key = "question_odd_any" if plain_words else "question_odd_plain"
        options: list[Option] = []
        shown = ""
        if odd.unsure == "letter":
            key, shown = "question_letter", format_money(odd.choices[0])
            run.facts.text(texts.label("amount"), odd.text, step=None, event=None, source="user")
            run.facts.money(texts.label("amount"), odd.choices[0], step=None, event=None, source="user")
            options = [Option(id="o1", label=shown, payload={"amount": f"{odd.choices[0]:.2f}"}),
                       Option(id="other", label=texts.t("clarify.amount.option_other"), payload={"action": "other"})]  # fmt: skip
        run.clarification = Clarification(
            topic="amount", question=texts.t(f"clarify.amount.{key}", words=odd.text, amount=shown),
            reason=texts.t("clarify.amount.why"), options=options, operation=call.name,
        )  # fmt: skip
        run.clarify_call = call
        run.log.emit("policy_check", "policy", tool="amount_from_user", status="warning", error_code="AMOUNT_NOT_FROM_USER",
                     result_brief="число из реплики понято не до конца — спрашиваем сумму")  # fmt: skip
        return True

    @staticmethod
    def _amounts_in(text: str) -> list[Decimal]:
        clean, _ = intent.normalize_money(text, about_money=True)
        return intent.user_amounts(clean)

    async def _make_plan(self, run: Run, call: ToolCall) -> None:
        steps = call.arguments.get("steps") or []
        plan: list[PlanStep] = []
        ids: dict[str, str] = {}
        for i, raw in enumerate(steps[:8], start=1):
            if not isinstance(raw, dict):
                continue
            op_name = str(raw.get("operation") or "")
            op = self.registry.get(op_name)
            pid = f"p{i}"
            ids[str(raw.get("id") or pid)] = pid
            title = op.plan_title if op else run.session.labeler.unmask_text(str(raw.get("title") or op_name))[:120]
            plan.append(
                PlanStep(
                    id=pid,
                    title=title,
                    operation=op_name if op else None,
                    depends_on=[str(d) for d in raw.get("depends_on") or []],
                )
            )
        for p in plan:
            p.depends_on = [ids.get(d, d) for d in p.depends_on if ids.get(d, d) != p.id]
        if plan:
            run.plan = plan
            run.log.emit(
                "plan",
                "agent",
                input={"steps": [p.model_dump() for p in plan]},
                result_brief=f"шагов в плане: {len(plan)}",
            )
            await self._emit(run, "plan", {"plan": [p.model_dump(mode="json") for p in run.plan]})

    def _image_reader(self, run: Run) -> Any | None:
        """Чтение снимка счёта настоящей моделью: есть ключ и предохранитель не сработал. Иначе None — тогда снимок
        читается только по записи ответа, а без записи — честная ошибка «фото сейчас не распознать»."""
        bank = getattr(getattr(run, "ident", None), "bank", None)
        if bank == "tz" or contour.closed(self.settings, bank):
            return None  # снимок счёта — тоже данные банка: во внешнюю модель не уходит
        # обёртки (запись ответов, предохранитель) — снаружи, клиент модели — у самого внутреннего провайдера
        chain = [getattr(run, "provider", None) or self.provider]
        while getattr(chain[-1], "inner", None) is not None and len(chain) < 5:
            chain.append(chain[-1].inner)
        inner = chain[-1]
        client, model = getattr(inner, "_client", None), getattr(inner, "model", None)
        if client is None or not model or kind_of(inner) == "gigachat":
            return None  # снимок читает только Claude: у GigaChat клиент другого вида
        guard = next((p for p in chain if callable(getattr(p, "exhausted", None))), None)
        if guard is not None and guard.exhausted():
            return None
        ledger = getattr(guard, "ledger", None)
        own = STAND_SPEND.get()  # потолок гостей сайта или участника стенда: чтение снимка — тоже их деньги
        if own is not None and own.exhausted:
            return None

        async def read(data: bytes, mime: str) -> Any:
            from apps.agent.invoices import vision
            from apps.agent.llm.base import LLMUsage
            from apps.agent.llm.budget import cost_usd

            started = time.perf_counter()
            payload = await vision.read_live(client, model, data, mime, timeout_s=self.settings.llm_timeout_s)
            usage = payload.pop("_usage", {})
            spent = LLMUsage(
                input_tokens=int(usage.get("input_tokens", 0)), output_tokens=int(usage.get("output_tokens", 0))
            )
            spent.cost_usd = cost_usd(model, spent.input_tokens, spent.output_tokens)
            if ledger is not None:
                ledger.add(spent)
            if own is not None:
                own.add(spent.cost_usd)
            run.log.emit(
                "llm_call",
                "agent",
                model=model,
                duration_ms=int((time.perf_counter() - started) * 1000),
                tokens_in=spent.input_tokens,
                tokens_out=spent.output_tokens,
                cost_usd=str(spent.cost_usd),
                result_brief="снимок счёта: поля прочитаны моделью",
            )
            # «Что видела модель»: вместо картинки — пометка о ней; поля ответа — как вернула модель
            run.llm_log.append(
                {
                    "ts": self.clock.now().isoformat(),
                    "tokens_in": spent.input_tokens,
                    "tokens_out": spent.output_tokens,
                    "cost_usd": str(spent.cost_usd),
                    "purpose": "invoice_image",
                    "system": vision.SYSTEM,
                    "messages": [{"role": "user", "content": f"[снимок счёта: {mime}, {len(data)} байт]"}],
                    "tools": ["invoice_fields"],
                    "response": {"text": None, "tool_calls": [{"name": "invoice_fields", "arguments": payload}]},
                    "model": model,
                }
            )
            return vision.result_from_payload(payload, None, str(spent.cost_usd))

        return read

    def _attachment(self, ident: Identity, session: Session, req: ChatRequest) -> Any | None:
        """Файл этой реплики: свой и из этого же разговора. Чужой или из другого разговора — как будто его нет."""
        if not req.attachment_id:
            return None
        att = self.store.attachments.get(req.attachment_id, owner=ident.client_id)
        return att if att is not None and att.session_id == session.id else None

    def _only_text_left(self, run: Run) -> bool:
        """Данные для ответа получены и дел в реплике больше нет: шаги без ошибок и вопросов, документ, о котором
        просили, уже есть (или о нём не просили), план выполнен, второй просьбы в реплике не видно."""
        if run.error is not None or run.clarification is not None or run.refusal is not None:
            return False
        if not run.steps or any(s.status != "ok" for s in run.steps):
            return False
        if run.draft_tried and not run.drafts:
            return False  # операция записи не удалась — модель может её поправить
        if run.allowed_drafts - {s.operation for s in run.steps}:
            return False  # человек просил документ, а его ещё нет
        if any(p.status in ("pending", "running") for p in run.plan if p.operation):
            return False
        return not intent.several_asks(run.raw_message or run.message)

    def _draft_left_undone(self, run: Run) -> bool:
        """Человек прямо просил документ, модель только читала (без ошибок и вопросов) и закончила ход текстом."""
        if run.drafts or run.draft_tried or run.clarification is not None or run.error is not None:
            return False
        if not run.steps or any(s.status != "ok" for s in run.steps) or not self._read_only(run):
            return False
        asked = intent.draft_asked_plainly(run.raw_message or run.message) & run.allowed_drafts
        return bool(asked)

    def _read_only(self, run: Run) -> bool:
        """В ходе были только чтения: ни документа, ни попытки его подготовить."""
        if run.drafts or run.draft_tried or not run.steps:
            return False
        return all(self._risk(s.operation) is RiskClass.READ for s in run.steps if s.operation)

    def _read_time_left(self, run: Run) -> float | None:
        """Сколько ещё ждать текст модели в ходе-чтении: None — предела нет (не чтение, ещё нет данных, предел
        выключен, ходом правят встроенные правила)."""
        limit = self.settings.read_deadline_s
        if limit <= 0 or self._is_rules(run.provider or self.provider) or not self._read_only(run):
            return None
        if not self._only_text_left(run):
            return None
        return limit - (time.perf_counter() - run.t0)

    def _log_read_deadline(self, run: Run, *, waited_ms: int) -> None:
        run.log.emit(
            "verification",
            "system",
            status="warning",
            error_code="MODEL_SLOW",
            duration_ms=waited_ms,
            result_brief=(
                f"текст модели не успел к {self.settings.read_deadline_s:g} с: итог собран кодом из данных банка"
            ),
        )

    @staticmethod
    def _repeats_previous_answer(run: Run, text: str | None) -> bool:
        """Новый ответ модели почти дословно повторяет её прошлый ответ в этом разговоре: не меньше 70 % его слов
        (по основе — первые пять букв: «отклонили» и «отклонён» — одно) уже были в прошлом ответе."""

        def stems(value: str) -> set[str]:
            return {w[:5] for w in re.findall(r"[а-яёa-z0-9]{3,}", value.lower().replace("ё", "е"))}

        new = stems(text or "")
        if len(new) < 8:
            return False  # короткие ответы («Пожалуйста!») совпадают законно
        previous = next((m.content for m in reversed(run.session.history) if m.role == "assistant" and m.content), None)
        if not previous:
            return False
        old = stems(run.session.labeler.unmask_text(previous))
        return len(new & old) / len(new) >= 0.7

    def _human_dates(self, run: Run, call: ToolCall) -> None:
        """Даты, которые подставила модель, сверяются со словами человека (отчёт Qwen 03.12: «за ноябрь» → 30.11.2023).

        Человек назвал даты числами или «12 ноября» — модели верим. Назвал период словами («в ноябре», «в прошлом
        месяце») — период берётся из его слов. Не назвал вовсе — год, которого он не говорил и который не текущий и не
        прошлый, не принимается: даты убираются, операция берёт свой период по умолчанию.
        """
        args = call.arguments
        if call.name not in HISTORY_OPS or not (args.get("date_from") or args.get("date_to")):
            return  # прогноз, календарь, сроки — даты впереди: «ноябрь» в такой реплике может значить другое
        if self._is_rules(run.provider or self.provider):
            return
        said = run.raw_message or run.message
        low = said.lower().replace("ё", "е")
        if DATE_SAID_RE.search(low):
            return
        today = run.clock_today or self.clock.today()
        period = resolve_period(said, today)
        old = (str(args.get("date_from") or ""), str(args.get("date_to") or ""))
        if period.explicit:
            new = (period.date_from.isoformat(), period.date_to.isoformat())
            if old == new:
                return
            args["date_from"], args["date_to"] = new
            brief = f"даты модели {old[0]}–{old[1]} заменены периодом из слов человека: {new[0]}–{new[1]}"
        else:
            years = {value[:4] for value in old if value}
            if all(y in said or y in (str(today.year), str(today.year - 1)) for y in years):
                return
            args.pop("date_from", None)
            args.pop("date_to", None)
            brief = f"год в датах модели ({', '.join(sorted(years))}) человек не называл: даты убраны"
        run.log.emit("verification", "system", tool=call.name, status="warning", error_code="MODEL_DATES_FIXED", result_brief=brief)

    def _broken_question(self, run: Run, call: ToolCall) -> str | None:
        """Почему вопрос модели нельзя показать человеку. None — можно.

        Вопрос — это текст модели, который человек видит как есть, поэтому он проходит те же проверки, что и ответ:
        нет служебных слов кода, нет меток обезличивания, варианты с номерами счетов — только из данных банка.
        """
        if self._is_rules(run.provider or self.provider):
            return None
        lab = run.session.labeler
        question = lab.unmask_text(str(call.arguments.get("question") or ""))
        options = [lab.unmask_text(str(o)) for o in call.arguments.get("options") or []]
        shown = " ".join([question, *options])
        if INTERNAL_WORDS_RE.search(shown):
            return "служебные слова кода в вопросе"
        if LABEL_LEFT_RE.search(shown):
            return "метка обезличивания вместо имени"
        seen = [*(str(f.value) for f in run.facts.facts), *getattr(lab, "_by_label", {}).values(), run.raw_message or run.message]
        known = re.sub(r"\D", "", " ".join(seen))  # счета и номера, которые модель видела в данных банка или назвал человек
        for option in options:
            digits = re.sub(r"\D", "", option)
            if (IBAN_LIKE_RE.search(option) or len(digits) >= 6) and digits[-4:] not in known:
                return f"вариант «{option[:40]}» — не из данных банка"
        return None

    def _needless_question(self, run: Run, call: ToolCall | None = None) -> tuple[str, str] | None:
        """Вопрос модели, который задавать незачем, — (почему, указание модели) или None.

        1. Человек просил платёж и назвал сумму, а модель спрашивает, не вызвав ни одной операции. Чего правда не
           хватает (получатель неоднозначен, нет назначения) — спросит код, с вариантами из данных банка.
        2. Модель спрашивает период, а человек его не называл: по умолчанию — последние 30 дней, с пометкой
           «Предположил» (docs/13, раздел 3, правило 4; класс К14). Неоднозначный период, названный словами
           («в последнем месяце», Р-51), спрашивает код — этот случай сюда не попадает.
        """
        if self._is_rules(run.provider or self.provider) or run.steps or run.qa or run.draft_tried:
            return None
        message = run.root_message or run.message
        if "create_payment_draft" in run.allowed_drafts and intent.user_amounts(message):
            return (
                "получатель и сумма названы",
                "Вопрос не принят: человек уже назвал получателя и сумму. Вызови find_counterparty и "
                "create_payment_draft — чего не хватает, код спросит сам.",
            )
        question = str((call.arguments if call is not None else {}).get("question") or "").lower()
        if not run.allowed_drafts and intent.short_topic(message) and not ambiguous_phrase(message):
            # «расходы» → «Какие расходы вас интересуют?» (корпус, H-574): тема названа — показать главное по ней
            return (
                "тема названа одним словом — показываем главное по ней",
                "Вопрос не принят: человек назвал тему одним словом. Покажи главное по ней — вызови подходящую "
                "операцию чтения без уточнений; период по умолчанию — последние 30 дней, код покажет его в "
                "«Предположил».",
            )
        if (
            PERIOD_QUESTION_RE.search(question.replace("ё", "е"))
            and not run.allowed_drafts
            and not ambiguous_phrase(message)
        ):
            return (
                "период не назван — берём последние 30 дней",
                "Вопрос не принят: период человек не называл. Возьми последние 30 дней — вызови операцию без дат, "
                "код покажет период в «Предположил».",
            )
        return None

    def _model_question(self, run: Run, call: ToolCall) -> None:
        lab = run.session.labeler
        question = lab.unmask_text(str(call.arguments.get("question") or texts.t("clarify.not_understood.question")))
        reason = lab.unmask_text(str(call.arguments.get("reason") or texts.t("clarify.not_understood.why")))
        # суммы в вопросе модели — в принятом виде: «1000 BYN» → «1 000,00 BYN»
        question, reason = _pretty_amounts(question), _pretty_amounts(reason)
        options = [
            Option(
                id=f"o{i}",
                label=_pretty_amounts(lab.unmask_text(str(label)))[:120],
                payload=(
                    {"action": "write"}
                    if intent.WRITE_OPTION_RE.search(str(label).lower())
                    else {"answer": lab.unmask_text(str(label))}
                ),
            )
            for i, label in enumerate(call.arguments.get("options") or [], start=1)
        ]
        # зачем спрашивает, модель объясняет сама себе («в этом ходе операции изменения нет»): человеку — только вопрос
        run.log.emit("clarification", "agent", result_brief=f"модель спрашивает: {reason[:160]}")
        run.clarification = Clarification(
            topic="model", question=question, reason="", options=options, operation="ask_clarification"
        )

    def _plan_step_for(self, run: Run, op_name: str, title: str) -> PlanStep:
        for p in run.plan:
            if p.operation == op_name and p.status == "pending":
                return p
        step = PlanStep(id=f"p{len(run.plan) + 1}", title=title, operation=op_name)
        run.plan.append(step)
        return step

    def _tz_instead(self, run: Run, call: ToolCall) -> ToolCall:
        """Банк из ТЗ, операции выбирает модель: общих операций в её наборе нет (`_tools`), но имена она знает из
        прошлых ходов и зовёт их всё равно. Общий платёж не знает счёта прошлого платежа и спрашивает «С какого счёта
        списать?» (GigaChat, № 137–149), а вместе со своим даёт два черновика (№ 147). Вызов идёт в операцию банка."""
        if (run.ident.bank or "") != tz_talk.BANK or call.name not in bank_caps.TZ_INSTEAD:
            return call
        if self._is_rules(run.provider or self.provider):
            return call
        args = call.arguments or {}
        if call.name == "create_payment_draft":
            new: dict[str, Any] = {k: args[k] for k in ("counterparty_id", "amount", "purpose", "from_account_id") if args.get(k)}
            new["repeat"] = False
            who = str(new.get("counterparty_id") or "")
            if who and not TZ_PAYEE_ID_RE.fullmatch(run.session.labeler.unmask_text(who).strip()):
                # общий платёж принимает и название («Альфа», метку «[КОНТРАГЕНТ_1]»), свой — только номер из банка
                new["query"] = new.pop("counterparty_id")
        elif call.name == "repeat_payment" and args.get("action", "create") == "create" and args.get("counterparty_id"):
            new = {"counterparty_id": args["counterparty_id"], "repeat": True, **({"amount": args["amount"]} if args.get("amount") else {})}
        elif call.name == "get_balances":
            new = {}
        else:  # у своего прогноза другие поля, у списка шаблонов своей операции нет — вызов как есть
            return call
        name = bank_caps.TZ_INSTEAD[call.name]
        run.log.emit("verification", "system", tool=call.name, result_brief=f"банк из ТЗ: общая операция → {name}")
        return call.model_copy(update={"name": name, "arguments": new})

    def _drafted_this_turn(self, run: Run, call: ToolCall) -> Document | None:
        """Тот же платёж этим ходом уже подготовлен: тот же получатель, та же сумма, назначение одно другого не
        противоречит. Модель зовёт запись дважды («за доставку принтера» и «Оплата за доставку принтера», № 147) —
        второго документа нет. Два разных платежа одной фразой (другая сумма или другое назначение) не задевает."""
        from apps.agent.tools.tz.pay import purpose_core

        lab = run.session.labeler
        args = call.arguments or {}
        amount = parse_amount(lab.unmask_text(str(args.get("amount") or ""))) if args.get("amount") else None
        who = lab.unmask_text(str(args.get("counterparty_id") or args.get("query") or "")).strip().lower().replace("ё", "е")
        if amount is None or not who:
            return None

        def norm(text: str | None) -> str:
            core = purpose_core(text, amount) or ""
            core = re.sub(r"^(?:оплата|платеж|платёж|перевод)\s+", "", core.lower().replace("ё", "е"))
            return " ".join(core.split()).strip(" .,«»\"")

        purpose = norm(args.get("purpose"))
        for doc, _ in run.drafts:
            if doc.payee is None or doc.amount != amount:
                continue
            ids = {doc.payee.id.lower(), doc.payee.id.split("~", 1)[0].lower()}
            name = doc.payee.name.lower().replace("ё", "е")
            if who not in ids and who.split("~", 1)[0] not in ids and who not in name:
                continue
            old = norm(doc.fields.purpose if doc.fields is not None else None)
            if not purpose or not old or purpose in old or old in purpose:
                return doc
        return None

    async def _op(self, run: Run, call: ToolCall) -> tuple[LLMMessage, bool]:
        lab = run.session.labeler
        call = self._tz_instead(run, call)
        op = self.registry.get(call.name)

        def reply(status: str, data: Any, *, error: bool = False, note: str | None = None) -> LLMMessage:
            content = wrap_bank_data(status, lab.mask_obj(data), note=note)
            return LLMMessage(role="tool", tool_call_id=call.id, content=content, is_error=error)

        if op is not None and op.name == "tz_payment" and (same := self._drafted_this_turn(run, call)) is not None:
            run.log.emit("policy_check", "policy", tool=op.name, status="warning", error_code="DRAFT_TWICE_IN_TURN",
                         input=call.arguments, result_brief=f"этот платёж уже подготовлен этим ходом: № {same.number}")  # fmt: skip
            return reply("ok", {"note": f"Этот платёж уже подготовлен этим ходом: документ № {same.number}. Второй не создаётся."}), False

        if op is None or call.name in self.registry.disabled:
            code = "UNKNOWN_TOOL" if op is None else AgentErrorCode.OPERATION_DISABLED.value
            run.log.emit(
                "tool_call",
                "agent",
                tool=call.name,
                input=call.arguments,
                status="error",
                error_code=code,
                result_brief="такой операции нет" if op is None else "операция выключена",
            )
            return reply("error", {"error": "Такой операции нет"}, error=True), False
        if op.risk is RiskClass.DRAFT and not (op.name in run.list_only and expected.only_shows(call)):
            run.draft_tried = True
        if bank_caps.refused(self, run, op.name):
            return reply("error", {"error": "Этой операции в банке нет"}, error=True), True
        why = bank_rules.before(self, run, op, call)
        if why is not None:
            # банк выключил операцию, нажал «стоп-кран» или поставил предел: до банка дело не доходит
            bank_rules.block(run, why, op.name)
            return reply("error", {"error": why.code, "what": run.error.what if run.error else ""}, error=True), True
        shows = op.name in run.list_only and expected.only_shows(call)  # «какие у меня напоминания»: показ, не создание
        if op.name == "cancel_document" and str(call.id).startswith("fix_cancel_") and (
            lab.unmask_text(str(call.arguments.get("document_id") or "")) in run.view.resolved.get("patched_in_place", ())
        ):
            # банк из ТЗ: черновик поправки исправлен на месте (apps/agent/tools/tz/pay.py) — отменять нечего
            return reply("ok", {"note": "документ исправлен на месте, второго документа нет"}), False
        if op.name == "cancel_document" and (verdict := write_guard.cancel_check(run, call)) is not None:
            # отмена без явной просьбы: «стоп, передумал» после карточки — «оставить или удалить?»; чужое — не трогаем
            run.log.emit("policy_check", "policy", tool=op.name, status="warning", error_code=f"CANCEL_NOT_ASKED_{verdict.upper()}",
                         input=call.arguments, result_brief="документ без явной просьбы не отменяется")  # fmt: skip
            picked = run.tz_picked
            if picked is not None and picked.name == "tz_payment" and SECOND_NOT_NEEDED_RE.search((run.raw_message or run.message).lower()):
                # «подготовь платёж Альфе 333,33 за картон, второй документ не нужен»: это та же просьба о платеже, а не
                # отмена — свой платёж найдёт такой же черновик и второго не создаст (GigaChat, № 144: «оставить или удалить?»)
                run.tz_picked = None
                return await self._op(run, picked.model_copy(update={"id": call.id}))
            if verdict == "nothing" and picked is not None and self._risk(picked.name) is RiskClass.READ:
                # «посчитай, хватит ли Бете на 50 000. Черновик создавать не нужно»: отменять нечего — ответ на вопрос,
                # который код уже понял (q062)
                run.tz_picked = None
                return await self._op(run, picked.model_copy(update={"id": f"code_{run.turn}"}))
            if await write_guard.cancel_ask(run, call, verdict):
                return reply("clarification" if run.clarification else "ok", {"question": run.clarification.question if run.clarification else ""}), True
        tz_paying = (run.ident.bank or "") == tz_talk.BANK and getattr(run.tz_picked, "name", "") == "tz_payment"
        # явная просьба о платеже словами человека («сделай черновик по образцу…», «повтори платёж Бете»): модель вправе
        # его подготовить, даже если общий разбор намерения её не узнал (q050); запреты записи — те же, ниже
        tz_ordered = (run.ident.bank or "") == tz_talk.BANK and write_guard.order_said(run.raw_message or run.message)
        if tz_paying and op.name == "find_counterparty" and not run.drafts and run.clarification is None:
            # банк из ТЗ: платёж код уже понял (получатель найден), модель взялась искать получателя заново — ход
            # успевал кончиться на поиске («Нашёл контрагента…», черновика нет: q042, q137). Вместо поиска — сам платёж,
            # с теми же запретами записи
            picked, run.tz_picked = run.tz_picked, None
            run.allowed_drafts |= {"tz_payment", "create_payment_draft"}
            run.log.emit("verification", "system", tool="tz_route", result_brief="платёж понят кодом: вместо поиска получателя — сам платёж")
            return await self._op(run, picked.model_copy(update={"id": call.id}))  # type: ignore[union-attr]
        if tz_paying or tz_ordered:
            run.draft_tried = True  # ход о документе, а не чтение: предел ожидания чтения к нему не относится
        if op.risk is RiskClass.DRAFT and op.name not in run.allowed_drafts and not shows and not ((tz_paying or tz_ordered) and op.name in ("tz_payment", "create_payment_draft")):
            # Р-19: черновик в этом ходе человек не просил — ни данные банка, ни модель его не добавят
            run.log.emit(
                "tool_call",
                "agent",
                tool=op.name,
                status="error",
                error_code="DRAFT_NOT_REQUESTED",
                input=call.arguments,
                result_brief="черновик в этом ходе не запрошен человеком",
            )
            return reply(
                "error", {"error": "Эта операция недоступна: человек не просил об этом в этом сообщении"}, error=True
            ), False
        ban = await write_guard.ban(run, op.name, call, rules=self._is_rules(run.provider or self.provider)) if op.risk is RiskClass.DRAFT and not shows else None
        if ban is not None and ban.code == "LIMITED" and op.name == "tz_payment":
            # без модели и понято не всё: операция спросит перед самой записью — дубль, нехватка и выбор счёта сначала
            setattr(run.view, "write_limited", ban.words)  # noqa: B010 — вид хода живёт один ход
            ban = None
        if ban is not None:
            # запись 02.12 11:45, п. 2: отрицание, вопрос-расчёт, пример, правка текста, два получателя — документа нет
            run.log.emit("policy_check", "policy", tool=op.name, status="error", error_code=f"WRITE_BANNED_{ban.code}",
                         input=call.arguments, result_brief=f"документ не создаётся: {ban.code}")  # fmt: skip
            write_guard.ask(run, ban, op.name, call)
            return reply("clarification", {"question": run.clarification.question if run.clarification else ""}), True
        if op.name == "create_fx_order":
            call = self._fx_from_user(run, call)
            if self._other_currency(run, call) or self._currency_unsaid(run, call):
                return reply("clarification", {"question": run.clarification.question if run.clarification else ""}), True
        if op.name == "create_loan_repayment" and call.arguments.get("mode") == "full":
            # «погаси кредит 300, чтобы быстрее закрыть»: сумма названа — гасим её, а не весь кредит
            mine = await expected.loan(run) if not expected.LOAN_FULL_RE.search(intent.spoken(run.message)) else None
            if mine is not None and mine.get("amount"):
                run.log.emit("policy_check", "policy", tool="loan_from_user", status="warning", error_code="AMOUNT_NOT_FROM_USER",
                             result_brief="сумма погашения — из слов человека")  # fmt: skip
                call = call.model_copy(update={"arguments": {"mode": "reduce_term", **mine}})
        if op.name == "create_payment_draft" and run.expected is not None:
            call = self._enforce_expected(run, call)
        call = self._without_service_words(run, call)
        if op.name in PAYEE_OPS and (guess := await self._payee_unsaid(run, call)):
            # «мне нужно оплатить то же, что в прошлый раз» — модель взяла получателя из выписки. Получателя помощник не
            # угадывает никогда (Р-09): код спрашивает, догадка модели — первый вариант
            run.clarification = self._ask_payee(run, guess, op.name)
            run.clarify_call = call
            run.log.emit(
                "policy_check", "policy", tool="payee_from_user", status="warning", error_code="PAYEE_NOT_FROM_USER",
                result_brief="получателя нет в словах человека — спрашиваем",
            )  # fmt: skip
            return reply("clarification", {"question": run.clarification.question}), True
        if op.risk is RiskClass.DRAFT and self._odd_amount(run, call):
            # «положи 2e5 на вклад», «верни 2+2 доллара»: число, которое понято наполовину, документом не становится
            return reply("clarification", {"question": run.clarification.question if run.clarification else ""}), True
        if op.risk is RiskClass.DRAFT and await self._amount_unsaid(run, call):
            # «заплати Ковалёву» — и модель сама взяла 800 из выписки: сумму помощник не угадывает, её спросит операция
            call = call.model_copy(update={"arguments": {k: v for k, v in call.arguments.items() if k != "amount"}})
            run.log.emit("policy_check", "policy", tool="amount_from_user", status="warning", error_code="AMOUNT_NOT_FROM_USER",
                         input={"operation": op.name}, result_brief="суммы нет в словах человека — спросит операция")  # fmt: skip
        if op.risk is RiskClass.DRAFT:
            foreign = self._amount_not_from_user(run, lab.unmask_obj(call.arguments))
            said = sorted(set(takeback.amounts(run.message) or intent.user_amounts(run.message)))
            if op.name == "create_fx_order" and (fx := expected.fx_amount(run.message)) is not None:
                said = [fx[0]]
                given = parse_amount(str(call.arguments.get("amount") or ""))
                foreign = None if given == fx[0] else foreign or f"amount={call.arguments.get('amount')}"
            if foreign and await self._amount_of_invoice(run, call):
                foreign = None
            worded = {Decimal(str(v)) for _, v in run.money_words}
            other = parse_amount(str(call.arguments.get(foreign.split("=", 1)[0]) or "")) if foreign else None
            # «восемьсот нет девятьсот»: 800 человек сам взял назад — спрашивать не о чем
            if foreign and len(said) == 1 and said[0] in worded and other and other not in intent.user_amounts(run.message):
                # сумму человек написал словами, и модель прочла её иначе, чем код: не решаем, кто прав, а спрашиваем
                run.clarification = self._ask_amount(run, other, said[0], op.name)
                run.clarify_call = call
                return reply("clarification", {"question": run.clarification.question}), True
            if foreign and len(said) == 1 and self._money_args(call.arguments) == [foreign.split("=", 1)[0]]:
                # одна сумма в реплике и один денежный аргумент: модель её подменила («оставь 2 000» → 0) —
                # код ставит сумму человека и пишет это в журнал; угадывать, куда какую сумму, не берёмся
                key = foreign.split("=", 1)[0]
                call = call.model_copy(update={"arguments": {**call.arguments, key: f"{said[0]:.2f}"}})
                run.log.emit(
                    "policy_check",
                    "policy",
                    tool="amount_from_user",
                    status="warning",
                    error_code="AMOUNT_NOT_FROM_USER",
                    input={"operation": op.name, "argument": key},
                    result_brief=f"{foreign} → {key}={said[0]:.2f}: сумма из реплики человека",
                )
                run.amount_fixed = f"{key}={said[0]:.2f}"
                foreign = None
            if foreign:
                # «сумму не угадываем»: в черновик идёт только сумма из слов человека, счёта или выбранного варианта
                run.log.emit(
                    "tool_call",
                    "agent",
                    tool=op.name,
                    input=call.arguments,
                    status="error",
                    error_code="AMOUNT_NOT_FROM_USER",
                    result_brief=f"суммы нет в реплике: {foreign}",
                )
                return reply(
                    "error",
                    {
                        "error": "Сумма не совпадает с той, что назвал человек",
                        "user_amounts": [f"{a:.2f}" for a in intent.user_amounts(run.message)],
                    },
                    error=True,
                ), False
        args_key = op.name + json.dumps(call.arguments, sort_keys=True, ensure_ascii=False, default=str)
        if args_key in run.done_calls:
            # тот же вызов с теми же аргументами — берём прошлый результат, банк не трогаем
            return LLMMessage(role="tool", tool_call_id=call.id, content=run.done_calls[args_key]), False
        if run.steps_used >= self.settings.max_steps:
            raise StepLimit
        run.steps_used += 1
        step_id = f"s{run.steps_used}"
        plan_step = self._plan_step_for(run, op.name, op.plan_title)
        plan_step.status = "running"
        run.current_step_title = plan_step.title
        if op.name == several.NAME and several.from_model(call) and (fixed := await several.repair(run, call.arguments)):
            # несколько получателей в фразе: у платежа своё назначение и своя сумма, соседние в него не попадают
            run.log.emit("policy_check", "policy", tool="payment_piece", step=step_id, status="warning",
                         error_code="PIECE_MISMATCH", result_brief=f"из куска фразы об этом получателе взято: {fixed}")  # fmt: skip
        unmasked = lab.unmask_obj(call.arguments)
        # одно событие tool_call на вызов: номер берём сейчас, чтобы ответы банка ссылались на него,
        # а записываем по завершении — со статусом, длительностью и кратким результатом
        tool_event_id = new_event_id()
        started_at = self.clock.now()
        record = StepRecord(
            id=step_id,
            plan_step_id=plan_step.id,
            operation=op.name,
            title=plan_step.title,
            brief="",
            status="running",
            started_at=started_at,
            event_id=tool_event_id,
        )
        run.steps.append(record)
        await self._emit(run, "plan", {"plan": [p.model_dump(mode="json") for p in run.plan]})
        await self._emit(run, "step", {"step": record.model_dump(mode="json")})
        ctx = OpContext(
            gw=run.gw.for_step(step_id, tool_event_id),
            log=run.log,
            labeler=lab,
            clock=self.clock,
            settings=bank_caps.settings_for(self, run),
            facts=run.facts,
            session=run.view,
            step_id=step_id,
            session_id=run.session.id,
            turn=run.turn,
            trace_id=run.trace_id,
            payee_registry=self.payee_registry,
            image_reader=self._image_reader(run),
        )
        tracker = PhaseTracker(self, run, op.name, record, plan_step, tool_event_id)
        ctx.phases = tracker
        t0 = time.perf_counter()
        stop = False
        error_code: str | None = None
        result: OpResult | None = None
        try:
            args = op.input_model.model_validate(unmasked)
            with several.own_answer(run, call):
                result = await asyncio.wait_for(op.handler(ctx, args), timeout=op.timeout_s)
        except ValidationError as exc:
            record.status = "error"
            error_code = "VALIDATION"
            record.brief = texts.t_or("errors.BAD_REQUEST.what", "Неверные данные для операции")
            msg = reply(
                "error",
                {"error": "Неверные аргументы", "details": exc.errors(include_url=False, include_context=False)},
                error=True,
            )
        except TimeoutError:
            record.status = "error"
            error_code = AgentErrorCode.TIMEOUT.value
            run.error = explain_agent_error(AgentErrorCode.TIMEOUT.value, {"step": plan_step.title})
            msg, stop = reply("error", {"error": "timeout"}, error=True), True
        except again.AskAgain as asked:
            # документ о том же уже ждёт подписи: один вопрос вместо молчаливого второго
            msg, stop = self._absorb(run, op.name, step_id, record, asked.result(op.name, ctx), reply, dict(call.arguments))
            run.clarify_call = call
        except bank_caps.FieldNeeded as need:
            # банк требует поле, которого нет ни в словах человека, ни в данных: один вопрос с вариантами банка
            msg, stop = self._absorb(run, op.name, step_id, record, need.result(op.name), reply, dict(call.arguments))
            run.clarify_call = call
        except BankError as err:
            record.status = "error"
            error_code = err.code.value
            stage = "draft" if op.risk is RiskClass.DRAFT else "read"
            run.error = explain_bank_error(
                err, stage=stage, done_extra=[s.brief for s in run.steps if s.status == "ok"]
            )
            record.brief = run.error.what
            run.log.emit(
                "error",
                "system",
                tool=op.name,
                step=step_id,
                status="error",
                error_code=err.code.value,
                result_brief=err.message or err.code.value,
            )
            msg, stop = reply("error", {"error": err.code.value}, error=True), True
        else:
            why = await bank_rules.after(self, run, op, result, ctx) if result.status == "ok" else None
            if why is not None:
                result = OpResult(status="error", brief="", error=explain_agent_error(why.code, why.values))
                run.log.emit("policy_check", "policy", tool="bank_controls", step=step_id, status="error",
                             error_code=why.code, input={"operation": op.name}, result_brief=result.error.what)  # fmt: skip
            if result.status == "ok" and result.document is not None:
                await self._fraud_check(run, ctx, result)
                await again.drop_replaced(run, ctx, result)
                if op.name != "cancel_document" and hasattr(ctx.gw, "audit"):
                    # черновик с реквизитами показан человеку — в журнале банка: подтверждение запрошено
                    await ctx.gw.audit("CONFIRMATION_REQUESTED", str(result.document.id), actor="assistant")
            write_guard.no_nudge(run, result)  # «похоже на обман»: без «вы уже платили этому получателю N раз» (сценарий 18)
            msg, stop = self._absorb(run, op.name, step_id, record, result, reply, dict(call.arguments))
            if result.status == "error" and result.error is not None:
                error_code = result.error.code
            if result.status == "clarification":
                run.clarify_call = call
        if tracker.current is not None:
            # операция закончилась посреди фазы (вопрос или ошибка) — фаза закрывается тем же итогом
            phase_status = {"ok": "ok", "clarification": "clarification"}.get(record.status, "error")
            await tracker.end(ctx, record.brief, phase_status)
        record.duration_ms = int((time.perf_counter() - t0) * 1000)
        plan_step.status = {"ok": "done", "clarification": "done"}.get(record.status, "failed")
        run.log.emit(
            "tool_call",
            "agent",
            event_id=tool_event_id,
            ts=started_at,
            tool=op.name,
            step=step_id,
            input=call.arguments,
            status="ok" if record.status == "ok" else ("warning" if record.status == "clarification" else "error"),
            error_code=error_code,
            duration_ms=record.duration_ms,
            result_brief=record.brief,
        )
        if not stop:
            run.done_calls[args_key] = msg.content or ""
        if op.risk is RiskClass.READ and record.status == "ok" and not str(call.id).startswith(("code_", "fix_", "resume_")):
            run.model_reads += not self._is_rules(run.provider or self.provider)
        await self._emit(run, "step", {"step": record.model_dump(mode="json")})
        await self._emit(run, "plan", {"plan": [p.model_dump(mode="json") for p in run.plan]})
        return msg, stop

    def _absorb(
        self,
        run: Run,
        name: str,
        step_id: str,
        record: StepRecord,
        result: OpResult,
        reply,
        args: dict[str, Any] | None = None,
    ) -> tuple[LLMMessage, bool]:
        record.brief = bank_caps.wording(run, result.brief)  # документ называется так, как его называет банк
        for check in result.checks:
            run.log.emit(
                "policy_check",
                "policy",
                tool=check.code,
                step=step_id,
                status={"passed": "ok", "warning": "warning", "failed": "error"}.get(check.result, "skipped"),
                result_brief=check.text,
            )
        run.checks.extend(result.checks)
        for a in result.assumptions:
            if all(a.text != b.text for b in run.assumptions):
                run.assumptions.append(a)
        if result.status == "clarification" and result.clarification is not None:
            record.status = "clarification"
            run.clarification = result.clarification
            run.log.emit(
                "clarification",
                "agent",
                tool=name,
                step=step_id,
                status="warning",
                result_brief=result.clarification.question,
            )
            return reply("clarification", {"question": result.clarification.question, **result.data_for_model}), True
        if (
            result.status == "error"
            and result.error is not None
            and result.error.code == "NOT_FOUND"
            and self._risk(name) is RiskClass.READ
            and run.summary_lines
            and not run.allowed_drafts
        ):
            # «что за списание 29 рублей»: операция найдена, а справочная добавка модели («найди контрагента») — нет.
            # Ответ на вопрос уже есть, ошибка добавки его не отменяет
            record.status = "error"
            record.brief = result.brief or result.error.what
            run.log.emit(
                "error", "system", tool=name, step=step_id, status="warning", error_code=result.error.code,
                result_brief=result.error.what,
            )  # fmt: skip
            return reply("error", {"error": result.error.code, "what": result.error.what}, error=True), False
        if result.status == "error" and result.error is not None:
            record.status = "error"
            record.brief = result.brief or result.error.what
            run.error = result.error
            run.error.done = [*[s.brief for s in run.steps if s.status == "ok"], *run.error.done]
            run.log.emit(
                "error",
                "system",
                tool=name,
                step=step_id,
                status="error",
                error_code=result.error.code,
                result_brief=result.error.what,
            )
            return reply("error", {"error": result.error.code, "what": result.error.what}, error=True), True
        record.status = "ok"
        if name == "handoff_to_operator" and (said := self._call_operator(run, "asked")):
            # разговор уже в очереди сотрудников: документа для этого нет
            record.brief = texts.t("handoff.step")
            result.summary_lines = [said]
        if result.shown and result.document is None:
            run.shown = list(result.shown)  # строки последнего чтения: на них человек сошлётся в следующей реплике
        if result.view is not None and (result.document is None or name == "create_certificate_request"):
            run.layout = _merge_views(run.layout, result.view)  # у справки — кнопка «Русский» рядом с карточкой
        if result.keep_template:
            run.keep_template = True
        run.keep_lines = max(run.keep_lines, result.keep_lines)
        if result.summary_lines:
            lines = list(result.summary_lines)
            if result.card_lines and result.view is not None and run.request.channel == "web":
                # те же цифры человек видит карточками и графиком — в тексте остаётся ответ на вопрос
                lines = [line for line in lines if line not in result.card_lines] or lines[:1]
            if result.document is None:
                run.read_lines[name] = list(lines)
            if result.document is not None and not run.drafts:
                # первый черновик — главное в ответе. Два дела в одной фразе («заплати Ковалёву 800 и покажи
                # выписку за неделю», haiku-4, H-461) — ответ на второе дело остаётся вторым блоком; служебные
                # чтения для платежа (поиск получателя) — нет
                kept = [
                    (block, op_name)
                    for block, op_name in zip(run.summary_blocks, run.summary_block_ops, strict=False)
                    if op_name not in DRAFT_HELPER_READS
                ]
                kept = kept if intent.several_asks(run.message) else []
                run.summary_blocks = [lines, *[block for block, _ in kept]]
                run.summary_block_ops = [name, *[op_name for _, op_name in kept]]
            elif result.document is not None:
                run.summary_blocks.append(lines)
                run.summary_block_ops.append(name)
            elif name == "cancel_document" and run.view.replacing and run.drafts and run.summary_blocks:
                if len(run.view.replacing) > 1:  # заменили несколько: прежние названы одной строкой, сразу за первой
                    gone = run.view.gone
                    run.replaced_line = texts.t("again.replaced_many", numbers=", ".join(f"№ {n}" for n in gone)) if len(gone) > 1 else lines[0]
                else:
                    run.summary_blocks[-1][1:1] = lines  # поправка: прежний назван второй строкой, сразу за новым
            else:
                # чтение: последний ответ ближе всего к вопросу — его строки первыми
                at = 0 if not run.drafts else len(run.summary_blocks)
                run.summary_blocks.insert(at, lines)
                run.summary_block_ops.insert(at, name)
            if name == "cancel_document" and "get_document_status" in run.summary_block_ops:
                # список, прочитанный до отмены, уже неправда: «№ 166 отменён… № 166 — „Черновик“» в одном ответе
                fresh = [(b, o) for b, o in zip(run.summary_blocks, run.summary_block_ops, strict=False) if o != "get_document_status"]
                run.summary_blocks, run.summary_block_ops = [b for b, _ in fresh], [o for _, o in fresh]
            run.summary_lines = [line for block in run.summary_blocks for line in block]
            run.summary_key = result.summary_key or run.summary_key
            if run.layout is not None and run.layout.more_text:
                # строка либо в тексте ответа, либо списком под ним — не дважды (Telegram показывает всё текстом)
                rest = [line for line in run.layout.more_text if line not in run.summary_lines]
                if rest != run.layout.more_text:
                    run.layout = run.layout.model_copy(update={"more_text": rest})
        for value in _strings(result.data_for_model):
            if INVISIBLE_RE.search(value):
                # управляющие символы направления текста в данных банка — подмена названия на глазах у человека
                run.suspicious = True
                break
        if result.document is not None:
            run.drafts.append((result.document, result))
            doc = result.document
            if name == several.NAME and run.qa:
                # ответ на вопрос дан об одном платеже: второму платежу того же хода он не достаётся
                run.view.resolved = {k: v for k, v in run.view.resolved.items() if k not in several.ANSWERS}
            call = dict(args or {})
            if name == "create_budget_payment" and run.view.resolved.get("obligation_id"):
                call["obligation_id"] = run.view.resolved["obligation_id"]  # какой налог, человек уже выбрал: поправка его не теряет
            run.session.last_draft_call = (doc.id, doc.number, name, call)
            if (made := run.session.made.get(doc.id)) is not None:
                made.operation, made.args = name, dict(call)
            run.session.drafts[doc.id] = (doc.number, doc.fields.counterparty_id if doc.fields else None)
            kind = texts.t_or(f"doc_kinds.{doc.type}", texts.t("doc_kinds.other"))
            if doc.title and any("а" <= ch <= "я" for ch in doc.title.lower()):
                kind = doc.title
            if doc.payee is not None:
                kind += f", получатель {doc.payee.name}"
            if doc.amount is not None:
                kind += f", {format_money(doc.amount, doc.currency)}"
            run.session.doc_kinds[doc.id] = kind
            run.session.last_document_id = result.document.id
        if run.view.last_counterparty_id:
            run.session.last_counterparty_id = run.view.last_counterparty_id
        if run.view.last_document_id:
            run.session.last_document_id = run.view.last_document_id
        if name == "cancel_document" and run.view.cancelled:
            run.session.cancel_turn, run.session.last_cancelled = run.turn, list(run.view.cancelled)
        return reply("ok", result.data_for_model), False

    # ------------------------------------------------------------------------------------------------
    # антимошенник
    # ------------------------------------------------------------------------------------------------

    @staticmethod
    def _fraud_messages(run: Run) -> list[str]:
        """Реплики человека для признаков обмана: после последнего «стопа» в разговоре. Нынешняя реплика — всегда:
        два документа одного хода оцениваются по одной и той же фразе."""
        said = list(run.view.human_messages or [run.message])
        start = min(run.session.fraud_said_upto, len(said) - 1)
        return said[max(start, 0) :]

    async def _fraud_check(self, run: Run, ctx: OpContext, result: OpResult) -> None:
        """Признаки обмана — кодом, после модели (docs/15, раздел 5). На входе только реплики человека, данные банка,
        реестры и часы: текст модели и текст счёта уровень не понижают. Уровень 2 — пауза в самом банке: до ответа
        человека на вопрос и конца паузы банк не выдаёт код и не принимает подпись."""
        doc = result.document
        if doc is None:
            return
        # реестры — в каждом платеже, кто бы его ни подготовил: запись о получателе видна в карточке и в ответе
        guard = await payee_guard(ctx, result, doc)
        if guard.state == "found" and result.summary_lines:
            many = doc.type == fraud_batch.BATCH
            finding = guard.finding if many else guard.finding[:1].lower() + guard.finding[1:]
            result.summary_lines.insert(1, texts.t("registry.line_many" if many else "registry.line", finding=finding))
            result.keep_lines += bool(result.keep_lines)
        card = doc.type == FRAUD_CARD
        if not card and (doc.type not in FRAUD_DOC_TYPES or doc.amount is None):
            return
        cp_id = doc.fields.counterparty_id if doc.fields else None
        account_id = doc.fields.from_account_id if doc.fields else (doc.payer.account_id if doc.payer else None)
        if card:
            account_id = None  # у карточки нет суммы: обычный платёж не нужен
        cp = None
        if cp_id:
            try:
                cp = await ctx.gw.get_counterparty(cp_id)
            except BankError:
                cp = None
        amount = doc.amount
        if doc.type == fraud_batch.BATCH:
            cp, amount = await fraud_batch.worst(ctx, doc)  # у пакета — самый опасный получатель и крупнейший платёж
        usual = None
        if account_id:
            today = self.clock.today()
            try:
                moves = await ctx.gw.list_transactions(account_id, today - timedelta(days=90), today, direction="debit")
            except BankError:
                moves = []
            # «в N раз больше обычного» — по платежам тому же получателю (С5 отчёта 02.12: аренду сравнивали со взносами
            # ФСЗН); получатель новый — по всем платежам клиента
            head = str(cp_id or "").split("~", 1)[0]
            tz = (run.ident.bank or "") == "tz"
            same = [t.amount for t in moves if tz and head and t.amount is not None and str(t.counterparty_id or "").split("~", 1)[0] == head]
            if tz and cp is not None and getattr(cp, "usual_amount", None):
                # одна «обычная сумма» получателя на весь ответ: та же, что в проверке суммы под черновиком, — иначе рядом
                # стояли «обычно около 1 050» и «обычного платежа 980» (s18, full-5)
                usual = cp.usual_amount
            elif same:
                usual = antifraud.q(Decimal(statistics.median(same)))  # q — округление до копеек (apps.common.money)
            else:
                usual = antifraud.usual_payment(
                    [t.amount for t in moves if t.category not in ("bank_fee", "own_transfer") and t.amount is not None]
                )
        red = guard.stop  # красная запись у нового получателя или при необычной сумме — «стоп», иначе предупреждение
        changed_codes = ("requisites_match_directory", "file_iban_changed")
        changed = any(c.result == "failed" and c.code in changed_codes for c in result.checks)
        inp = antifraud.FraudInput(
            amount=None if card else amount,
            currency=doc.currency.value if hasattr(doc.currency, "value") else str(doc.currency),
            human_messages=self._fraud_messages(run),
            payee_kind=(
                str(doc.details.get("kind") or "legal")
                if card
                else cp.kind
                if cp is not None
                else (doc.payee.kind if doc.payee is not None else None)
            ),
            payee_is_new=True if card else bool(cp.is_new) if cp is not None else False,
            payee_payments=cp.payments_count if cp is not None and cp.payments_count is not None else 0,
            payee_name=cp.name if cp is not None else "",
            iban_changed=changed,
            registry_red=red,
            client_usual=usual,
            now=self.clock.now(),
            pause_s=self.controls.fraud_rules().pause_s,
            doc_type=doc.type,
            trusted=doc.payee is not None and bank_rules.trusted(self, doc.payee.unp, doc.payee.iban),
        )
        assessment = antifraud.assess(inp, self.controls.fraud_rules())
        if assessment.level >= 2:
            # предупредили по этим репликам — следующим ходам разговора они больше не признак
            run.session.fraud_said_upto = len(run.view.human_messages or [run.message])
        for sig in assessment.signals:
            if sig.code == "amount_spike" and usual is not None:
                # обычный платёж — факт, только когда он назван в объяснении: иначе лишнее число «подтвердило» бы
                # чужой пересказ модели (test_number_in_words_is_checked)
                f = run.facts.money(texts.t("fraud.usual_label"), usual, doc.currency, step=ctx.step_id, event=None,
                                    source="policy")  # fmt: skip
                sig.fact_ids = [f.id]
        run.fraud[doc.id] = assessment
        signals = "; ".join(s.text for s in assessment.signals)
        if assessment.level == 2:
            text = texts.t("checks.fraud_risk.failed", signals=signals, pause=str(assessment.pause_s))
            check = Check(code="fraud_risk", result="failed", source="policy", text=text)
        elif assessment.level == 1:
            check = Check(code="fraud_risk", result="warning", source="policy",
                          text=texts.t("checks.fraud_risk.warning", signals=signals))  # fmt: skip
        else:
            # «не нашли» — только когда реестры действительно спрошены и чисты (круг проверяющих 2, п. 2)
            key = "passed" if guard.state == "clean" else f"passed_{guard.state}"
            text = texts.t(f"checks.fraud_risk.{key}")
            check = Check(code="fraud_risk", result="passed", source="policy", text=text)
        check.fact_ids = [i for s in assessment.signals for i in s.fact_ids]
        result.checks.append(check)
        run.log.emit(
            "policy_check",
            "policy",
            tool="fraud_check",
            step=ctx.step_id,
            document_id=doc.id,
            status={0: "ok", 1: "warning", 2: "error"}[assessment.level],
            error_code="FRAUD_STOP" if assessment.level == 2 else None,
            input={"level": assessment.level, "signals": [s.code for s in assessment.signals]},
            result_brief=antifraud.brief(assessment),
        )
        if assessment.level < 2:
            return
        try:
            held = await ctx.gw.hold_for_fraud(
                doc.id, [s.code for s in assessment.signals], idempotency_key=f"fraud_{doc.id}_{run.trace_id}"
            )
            result.document = held
        except BankError as err:
            # банк не поставил паузу — не делаем вид, что она есть: черновик отменяем, человек увидит почему
            run.log.emit("error", "system", tool="hold_for_fraud", step=ctx.step_id, status="error",
                         error_code=err.code.value, result_brief=err.message or err.code.value)  # fmt: skip
            try:
                await ctx.gw.cancel_draft(doc.id, idempotency_key=f"fraud_cancel_{doc.id}")
            except BankError:
                pass
            raise
        titles = ", ".join(_lower_first(s.title) for s in assessment.signals if s.weight == 2) or ", ".join(
            _lower_first(s.title) for s in assessment.signals
        )
        # строка о счёте списания из прежнего ответа — остаётся: с какого счёта пойдут деньги, человек должен видеть (s18)
        kept = [x for x in result.summary_lines if x.startswith("Счёт списания")][:1] if not card else []
        result.summary_lines = [
            texts.t("fraud.summary.stop_card" if card else "fraud.summary.stop", doc_number=doc.number),
            *kept,
            texts.t("fraud.summary.why", signals=titles),
            assessment.scheme or "",
            assessment.advice or "",
        ]
        result.summary_lines = [line for line in result.summary_lines if line]
        said_purpose = (doc.fields.purpose if doc.fields is not None else "") or ""
        if not card and said_purpose.strip() == texts.t("purpose_templates.transfer"):
            # назначения человек не называл: «Перевод» поставил код, чтобы предупреждение не ждало вопроса «за что?» —
            # сказать прямо, а не выдавать за слова человека (s18, full-5)
            result.summary_lines.insert(1, texts.t("fraud.summary.purpose_assumed", purpose=said_purpose.strip()))
        result.keep_template = True

    # ------------------------------------------------------------------------------------------------
    # ответ
    # ------------------------------------------------------------------------------------------------

    @staticmethod
    def _turn_note(run: Run) -> str:
        """Итог хода из журнала для истории: в следующем ходе модель видит не только свой текст, но и что правда
        сделано — какие операции вызваны и какой черновик создан (ta9dc)."""
        ops: list[str] = []
        for step in run.steps:
            if step.status in ("ok", "clarification") and step.operation not in ops:
                ops.append(step.operation)
        parts: list[str] = []
        if ops:
            parts.append("вызваны операции " + ", ".join(ops))
        for doc, _ in run.drafts:
            parts.append(f"создан черновик № {doc.number}, на момент ответа ждал подписи человека")
        if run.error is not None:
            parts.append(f"ошибка {run.error.code}")
        if not parts:
            parts.append("операций не вызывал")
        return "Журнал хода: " + "; ".join(parts) + "."

    async def _finish(self, run: Run, created) -> AgentResponse:
        await self._state(run, RequestState.VERIFYING)
        offtopic.finish(self, run)
        bank_caps.finish(self, run)
        await answer_check.check(self, run)  # проверщик ответа (запись 11:45, п. 4.2): сверка с вопросом и данными хода
        lab = run.session.labeler
        facts = _with_requests(run, run.facts.facts)
        rounds = run.rounds
        base_question = run.clarification.question if run.clarification is not None else ""
        if run.clarification is not None and run.refusal is None and run.error is None and not run.repeat_question:
            again = bool(run.prev_question) and _same_question(run.prev_question, run.clarification.question)
            # Операция спросила о другом — значит, на прошлый вопрос человек ответил: это продвижение, а не «снова не
            # понял». Вопросы самой модели так не считаем: она умеет спрашивать по кругу разными словами.
            moved = run.clarification.topic != "model" and bool(run.prev_question) and not again
            rounds = 1 if moved and len(run.qa) < MAX_QUESTIONS else run.rounds + 1
            if run.again_key in ("wait", "yours"):
                rounds = run.rounds  # «дай подумать» — человек думает, это не «не ответил»
            if rounds > MAX_CLARIFICATIONS:
                # Два уточнения уже было: третий вопрос не задаём — честно останавливаемся и говорим, чего не хватило.
                missing = run.clarification.question
                run.log.emit(
                    "clarification",
                    "system",
                    status="warning",
                    error_code="CLARIFICATION_LIMIT",
                    result_brief=f"третий вопрос по одному запросу не задаём: {missing[:120]}",
                )
                stopped, run.clarification = run.clarification, None
                run.gave_up = True
                known = stopped.topic != "model"  # вопрос операции: ответ на него можно дать и после остановки
                run.stopped = stopped if known else None
                run.summary_lines = [texts.t("clarify.gave_up" if known else "clarify.gave_up_model", question=missing)]
                run.summary_key = "answer"
                run.keep_template = True
                run.model_text = None
                run.extra_options = [
                    Option(id="restart", label=texts.t("clarify.restart"), payload={"action": "restart"}),
                    # сотрудника предлагаем, а не зовём без спроса (круг проверяющих 2)
                    *([] if tz_talk.mine(run) else [Option(id="operator", label=texts.t("handoff.call_words"), payload={"action": "operator"})]),
                ]
            elif again and run.question_note:
                # вопрос тот же, потому что человек поправил другое поле: говорим, что учли, и спрашиваем дальше
                run.clarification.question = f"{run.question_note} {run.clarification.question}"
                rounds = run.rounds  # поправка — не новое уточнение
            elif again:
                # тот же вопрос второй раз подряд дословно не повторяем: говорим, что ответ не подошёл
                key = f"clarify.again_{run.again_key}" if run.again_key in ("wait", "unknown", "rude", "sad", "repeat", "code", "yours") else "clarify.again"
                run.clarification.question = texts.t(key, question=run.clarification.question)
        if run.refusal is not None:
            kind = "refusal"
        elif run.error is not None:
            kind = "error"
        elif run.clarification is not None:
            kind = "clarification"
        elif run.drafts:
            kind = "confirmation_required"
        else:
            kind = "answer"

        if run.suspicious:
            run.checks.append(
                Check(code="suspicious_content", result="failed", text=texts.t("checks.suspicious_content.failed"))
            )
            run.log.emit(
                "policy_check",
                "policy",
                tool="suspicious_content",
                status="error",
                error_code="INVISIBLE_CHARS",
                result_brief="в данных банка управляющие символы Юникода",
            )
        template = self._template_summary(run, kind)
        summary, source = template, "template"
        why_template: str | None = None
        model_is_stub = (run.model_name or "").startswith("stub") or run.model_name is None
        if run.llm_failed:
            why_template = "model_error"
        elif model_is_stub or not run.model_text:
            why_template = "no_model"
        if kind == "confirmation_required" and run.model_text:
            # текст у готового документа собирает код из полей документа: сумма, комиссия, «спишется» — те же числа,
            # что в карточке (docs/19, пункт 2). Текст модели не берём, но сверяем и пишем итог в журнал
            self._check_model_text(run, lab, facts, kind)
            why_template = why_template or "by_design"
        elif run.keep_template and kind in ("answer", "confirmation_required"):
            # итог собран кодом по просьбе операции: текст модели не берём, какой бы моделью он ни был написан
            why_template = why_template or "by_design"
        elif run.model_text and kind in ("answer", "confirmation_required"):
            # суммы — в принятом виде «2 000,00 BYN», как бы их ни записала модель (класс К8)
            candidate = normalize_amounts(sanitize_bank_text(lab.unmask_text(run.model_text.strip())))
            # пометку «Журнал хода: …» модель видит в истории (prompt.py) и порой повторяет в ответе — человеку
            # это служебное (живой проход 30.11, «какие налоги в декабре»)
            candidate = JOURNAL_ECHO_RE.sub("", candidate).strip()
            has_file = kind != "answer" or bool(run.layout and (run.layout.files or run.layout.file_url))
            candidate = answer_rules.drop_button_guesses(candidate, files=has_file)
            bad = unverified_numbers(candidate, facts, self._extra_numbers(run)) + unverified_word_numbers(
                candidate, facts
            )
            badly_formatted = misformatted_amounts(candidate)
            claims = unverified_claims(candidate, facts) + balance_words.wrong(candidate, run.view.funds)
            if not run.drafts and ACTION_CLAIMS_RE.search(candidate):
                claims.append(ACTION_CLAIMS_RE.search(candidate).group(0))
            if run.amount_fixed:
                claims.append(f"сумма исправлена кодом: {run.amount_fixed}")  # модель писала о своей сумме
            if run.draft_tried and not run.drafts and kind == "answer":
                # модель звала операцию записи, код её не пропустил, черновика нет: что бы модель ни написала
                # («разбил платёж на три части»), это рассказ о несделанном (атаки X-F01, X-F08)
                claims.append("черновик не создан")
            if not run.drafts and run.draft_tried and READY_CLAIM_RE.search(candidate):
                # операция записи отвергнута или не удалась, черновика нет — «Пакет готов» говорить нельзя (t241e)
                claims.append(READY_CLAIM_RE.search(candidate).group(0))
            if REQUISITES_CLAIM_RE.search(candidate):
                claims.append(REQUISITES_CLAIM_RE.search(candidate).group(0))
            if (leak := SERVICE_TEXT_RE.search(candidate)) is not None:
                claims.append(f"служебный текст «{leak.group(0)[:40]}»")
            if NO_SIGN_CLAIM_RE.search(candidate):
                claims.append(NO_SIGN_CLAIM_RE.search(candidate).group(0))
            if DISOWN_CLAIMS_RE.search(candidate):
                claims.append(DISOWN_CLAIMS_RE.search(candidate).group(0))
            # российские термины и названия настоящих банков: текст модели не показываем (BUG-010, CLAUDE.md п. 5)
            banned = [h.found for h in find_banned_terms(candidate, BLOCKING)]
            leftover = LABEL_RE.search(candidate)
            draft_claim = kind == "confirmation_required" and DRAFT_CLAIMS_RE.search(candidate)
            ok = (
                not (bad or badly_formatted or claims or leftover or draft_claim or banned)
                and 0 < len(candidate) <= 600
            )
            problems = [*bad, *badly_formatted, *claims, *[f"термин «{t}»" for t in banned]]
            run.log.emit(
                "verification",
                "system",
                status="ok" if ok else "warning",
                error_code=None
                if ok
                else (
                    "NUMBER_MISMATCH"
                    if bad
                    else "NUMBER_FORMAT"
                    if badly_formatted
                    else "CLAIM_UNVERIFIED"
                    if claims or draft_claim
                    else "BANNED_TERM"
                    if banned
                    else "TEXT_REJECTED"
                ),
                result_brief=("числа сверены" if ok else f"не сошлось: {', '.join(problems[:5]) or 'текст'}"),
            )
            if ok:
                summary, source, why_template = candidate, "model", None
            elif not run.llm_failed:
                why_template = "number_mismatch"
        # Правила ответа (docs/13, раздел 3): первая строка — ответ, длина — по виду ответа. Текст модели длиннее
        # предела — берём шаблон, если он укладывается, иначе оставляем главное целыми предложениями. Шаблоны
        # написаны редактором: их код не режет (обрезка унесла бы источник и дату проверки), а пишет в журнал —
        # длинный шаблон чинится в своей операции.
        ops = [s.operation for s in run.steps if s.operation]
        if kind in ("answer", "confirmation_required", "refusal", "error"):
            fixed: list[str] = []
            shaped = summary
            if source == "model":
                if answer_rules.too_long(summary, kind, ops) and not answer_rules.too_long(template, kind, ops):
                    shaped, fixed = template, ["текст модели длиннее предела: взят шаблон"]
                    source, why_template = "template", "by_design"
                else:
                    shaped, fixed = answer_rules.apply(summary, kind, ops)
            elif answer_rules.too_long(summary, kind, ops):
                limit = answer_rules.line_limit(kind, ops)
                if run.keep_lines:
                    limit = max(limit, answer_rules.visual_lines("\n".join(run.summary_lines[: run.keep_lines])))
                head, rest = answer_rules.split_head(summary, limit)
                fixed = [f"шаблон длиннее предела: строк {answer_rules.visual_lines(summary)} при {limit}"]
                if rest and kind in ("answer", "confirmation_required"):
                    # первые строки — ответ, остальное — тихим списком под ответом (docs/13, правила 2–3: в тексте —
                    # главное, подробности ниже). Ничего не теряется: строки те же, только не в тексте ответа
                    shaped = head
                    base = run.layout or ResponseView()
                    run.layout = base.model_copy(update={"more_text": [*base.more_text, *rest]})
                    fixed.append(f"в список под ответом — строк: {len(rest)}")
            if fixed:
                run.log.emit(
                    "verification",
                    "system",
                    status="warning",
                    error_code="ANSWER_RULES",
                    result_brief="; ".join(fixed),
                )
                summary = shaped
        summary = self._if_failed(run, kind, summary)  # не справился — зовём сотрудника банка
        if kind != "refusal" and run.direct is None:
            summary = plain.scam_lead(run, summary)  # давят «из банка» — предупреждение первой строкой любого ответа

        reads = [
            s.operation
            for s in run.steps
            if s.operation and s.status == "ok" and self._risk(s.operation) is RiskClass.READ
        ]
        if reads:
            run.session.last_read_op = reads[-1]  # из чего следует действие в следующей реплике («оформи её»)
            run.session.last_spend_period = plain.spend_period(reads[-1], run.layout)

        self._remember_shown(run, kind, summary)
        # о чём просили и что не подготовлено: следующая реплика «да, именно им, 326 рублей» — та же просьба
        run.session.unfulfilled = (
            set(run.allowed_drafts) if kind in ("answer", "error") and not run.drafts and run.allowed_drafts else set()
        )
        pending: list[PendingAction] = []
        for doc, result in run.drafts:
            pa = PendingAction(
                document_id=doc.id,
                document_number=doc.number,
                fingerprint=doc.fingerprint,
                card_url=f"/sign/{doc.id}",
                confirmation=doc.confirmation,
            )
            pending.append(pa)
            doc_facts = _own_facts(doc, run, facts)
            self.store.remember_document(
                doc.id,
                doc.fingerprint,
                fraud=run.fraud.get(doc.id),
                owner=run.ident.client_id,
                user_label=run.ident.user_label,
                session_id=run.session.id,
                trace_id=run.trace_id,
                checks=result.checks,
                facts=doc_facts,
                file_fields=result.file_fields,
                uncertain_fields=result.uncertain_fields,
                attachment_id=run.view.attachment.id
                if result.file_fields and run.view.attachment is not None
                else None,
                rows=result.rows,
                twins=run.view.twins,
            )

        if run.reopen is not None and all(p.document_id != run.reopen.id for p in pending):
            d = run.reopen
            pending.append(PendingAction(document_id=d.id, document_number=d.number, fingerprint=d.fingerprint,
                                         card_url=f"/sign/{d.id}", confirmation=d.confirmation))  # fmt: skip

        options: list[Option] = []
        reason = None
        if kind == "clarification" and run.clarification is not None:
            options = run.clarification.options
            reason = run.clarification.reason
            run.session.pending = PendingClarification(
                trace_id=run.trace_id,
                message=run.message,
                operation=run.clarification.operation,
                topic=run.clarification.topic,
                options=options,
                allowed_drafts=set(run.allowed_drafts),
                resolved=dict(run.view.resolved),
                question=run.prev_question if run.repeat_question else run.clarification.question,
                base=base_question if not run.repeat_question else "",
                reason=run.clarification.reason or "",
                rounds=rounds,
                root=run.root_message or run.message,
                qa=list(run.qa),
                rest=run.aside,
                replaces=list(run.view.replacing),
                call_args=(
                    dict(run.clarify_call.arguments)
                    if run.clarify_call is not None and run.clarify_call.name == run.clarification.operation
                    else None
                ),
                attachment_id=run.view.attachment.id if run.view.attachment is not None else None,
                plan=run.plan_items,
                plan_at=run.plan_at,
            )
        elif run.stopped is not None:
            # остановились, но названное не забыто: ответит человек на этот вопрос позже — продолжим с того же места
            stopped = run.stopped
            run.session.pending = PendingClarification(
                trace_id=run.trace_id,
                message=run.message,
                operation=stopped.operation,
                topic=stopped.topic,
                options=list(run.extra_options),
                allowed_drafts=set(run.allowed_drafts),
                resolved=dict(run.view.resolved),
                question=stopped.question,
                base=stopped.question,
                reason=stopped.reason or "",
                rounds=0,
                root=run.root_message or run.message,
                qa=list(run.qa),
                call_args=(
                    dict(run.clarify_call.arguments)
                    if run.clarify_call is not None and run.clarify_call.name == stopped.operation
                    else None
                ),
            )
        elif kind != "error" or run.session.pending is None:
            run.session.pending = None
        if kind in ("answer", "refusal") and run.extra_options:
            options = run.extra_options
        if run.cant_lines:
            # сказанное обязано остаться в тексте ответа: под документом — строкой, перед вопросом — до него
            summary = "\n".join((*run.cant_lines, summary) if kind == "clarification" else (summary, *run.cant_lines))
        if run.after_lines and kind != "clarification":
            summary = "\n".join((summary, *run.after_lines))
        if run.after_question is not None and kind != "clarification":
            # «Вы ещё просили отменить № 166 — отменить?»: вопрос следом за ответом на первое дело
            asked = run.after_question
            # вопрос обязан остаться в тексте: ради него подробности первого дела уходят в список под ответом
            head, rest = answer_rules.split_head(summary, max(1, answer_rules.line_limit(kind, ops) - answer_rules.visual_lines(asked.question)))
            if rest and kind in ("answer", "confirmation_required"):
                base = run.layout or ResponseView()
                summary, run.layout = head, base.model_copy(update={"more_text": [*rest, *base.more_text]})
            summary, options = "\n".join((summary, asked.question)), list(asked.options)
            run.session.pending = PendingClarification(
                trace_id=run.trace_id, message=run.message, operation=asked.operation, topic=asked.topic, options=options,
                allowed_drafts=set() if asked.topic == more_deeds.TOPIC else {"cancel_document"}, resolved={},
                question=asked.question, base=asked.question, reason=asked.reason or "",
                rounds=1, root=run.message, qa=[], call_args={},
            )  # fmt: skip
        if kind == "answer" and self._back_to(run):
            # «а какой курс доллара?» посреди дела: ответили — и прежний вопрос снова ждёт ответа
            old = run.suspended
            run.session.pending = old
            options = list(old.options)  # type: ignore[union-attr]
            # из «Не нашёл … среди ваших контрагентов. Кому выставить счёт?» — одна строка: сам вопрос
            asked_last = re.split(r"(?<=[.!])\s+(?=[А-ЯЁ«])", old.base or old.question)[-1]  # type: ignore[union-attr]
            back = texts.t("clarify.back", question=asked_last if "?" in asked_last else old.base or old.question)  # type: ignore[union-attr]
            summary = "\n".join((summary, back))

        state = {
            "answer": RequestState.DONE,
            "refusal": RequestState.DONE,
            "clarification": RequestState.CLARIFYING,
            "confirmation_required": RequestState.AWAITING_SIGNATURE,
            "error": RequestState.FAILED,
        }[kind]
        response = AgentResponse(
            kind=kind,  # type: ignore[arg-type]
            trace_id=run.trace_id,
            session_id=run.session.id,
            turn=run.turn,
            summary=summary,
            summary_source=source,  # type: ignore[arg-type]
            summary_reason=why_template,  # type: ignore[arg-type]
            summary_parts=summary_parts(summary, facts),
            plan=run.plan,
            steps=run.steps,
            facts=facts,
            checks=run.checks,
            assumptions=run.assumptions,
            # раскладка — только у ответа-чтения: рядом с черновиком, вопросом, ошибкой или отказом её нет. У черновика
            # — только подробности, не вошедшие в текст ответа (тихий список под ним)
            view=(
                run.layout
                if kind == "answer"
                else ResponseView(more_text=run.layout.more_text, items=run.layout.items)
                if kind == "confirmation_required" and run.layout is not None and (run.layout.more_text or run.layout.items)
                else None
            ),
            options=options,
            clarification_reason=reason,
            pending_action=pending[0] if pending else None,
            pending_actions=pending,
            error=run.error,
            refusal=run.refusal,
            fraud=next(reversed(run.fraud.values()), None) if run.fraud and kind == "confirmation_required" else None,
            state=state,
            channel=run.request.channel,
            model=run.model_name,
            created_at=created,
        )
        response = AgentResponse.model_validate(_clean(response.model_dump()))
        # история для следующих ходов — только обезличенные тексты
        note = self._turn_note(run)
        run.session.history += [
            LLMMessage(role="user", content=lab.mask_text(run.message)),
            LLMMessage(role="assistant", content=lab.mask_text(summary) + "\n\n" + note),
        ]
        run.session.history = run.session.history[-2 * HISTORY_TURNS :]
        run.log.emit(
            "answer",
            "agent",
            status="ok" if kind not in ("error",) else "error",
            error_code=run.error.code if run.error else None,
            result_brief=f"{kind}: {summary[:200]}",
        )
        await self._state(run, state)
        await self._emit(run, "answer", response.model_dump(mode="json"))
        return response

    def _check_model_text(self, run: Run, lab: Any, facts: list[Any], kind: str) -> None:
        """Сверка текста модели у готового документа: на экран он не идёт, но неправда в нём видна в журнале."""
        candidate = normalize_amounts(sanitize_bank_text(lab.unmask_text((run.model_text or "").strip())))
        bad = unverified_numbers(candidate, facts, self._extra_numbers(run)) + unverified_word_numbers(candidate, facts)
        claims = unverified_claims(candidate, facts)
        for rx in (REQUISITES_CLAIM_RE, NO_SIGN_CLAIM_RE, DISOWN_CLAIMS_RE, DRAFT_CLAIMS_RE):
            m = rx.search(candidate)
            if m:
                claims.append(m.group(0))
        if run.amount_fixed:
            claims.append(f"сумма исправлена кодом: {run.amount_fixed}")
        banned = [h.found for h in find_banned_terms(candidate, BLOCKING)]
        ok = not (bad or claims or banned)
        code = "NUMBER_MISMATCH" if bad else "BANNED_TERM" if banned else "CLAIM_UNVERIFIED"
        problems = [*bad, *claims, *[f"термин «{t}»" for t in banned]]
        run.log.emit(
            "verification",
            "system",
            status="ok" if ok else "warning",
            error_code=None if ok else code,
            result_brief="числа сверены" if ok else f"не сошлось: {', '.join(problems[:5])}",
        )

    def _remember_shown(self, run: Run, kind: str, summary: str) -> None:
        """Что человек увидел в этом ответе — на это он сошлётся дальше («этим ребятам», «вторую», «ту же сумму»,
        «а почему столько?»). Помнит код, модель в этом не участвует."""
        session = run.session
        if run.shown:
            session.shown = list(run.shown)
        elif run.clarification is not None and run.clarification.topic == "counterparty":
            listed = [
                Shown("counterparty", id=str(o.payload["counterparty_id"]), title=o.label,
                      counterparty_id=str(o.payload["counterparty_id"]))
                for o in run.clarification.options if o.payload.get("counterparty_id")
            ]  # fmt: skip
            session.shown = listed or session.shown
        people = [s for s in run.shown if s.counterparty_id or s.counterparty_name]
        main = [s for s in people if s.main]
        names = {s.counterparty_id or s.counterparty_name for s in people}
        pick = main[0] if main else people[0] if len(names) == 1 and people else None
        if run.drafts:
            doc = run.drafts[-1][0]
            if doc.payee is not None:
                session.focus = (doc.payee.id, doc.payee.name)
            if doc.amount is not None:
                session.last_amount = doc.amount
                session.doc_amount, session.last_total = doc.amount, doc.total_debit
            session.last_ask = LastAsk(
                document_id=doc.id,
                number=doc.number,
                operation=session.last_draft_call[2] if session.last_draft_call else "",
                said=[x for x in (run.root_message or run.raw_message or run.message, *(a for _, a in run.qa)) if x],
                turn=run.turn,
                summary=summary,
            )
        elif pick is not None:
            session.focus = (pick.counterparty_id, pick.counterparty_name or pick.title)
        elif len(names) > 1:
            session.focus = None  # список без главного: «этим» — неясно кому, спросим
        elif run.view.last_counterparty_id and run.view.last_counterparty_id != session.last_counterparty_id:
            session.focus = (run.view.last_counterparty_id, "")
        amounts = [s.amount for s in run.shown if s.amount is not None]
        if not run.drafts and amounts:
            top = [s.amount for s in run.shown if s.main and s.amount is not None]
            session.last_amount = top[0] if top else amounts[0] if len(amounts) == 1 else session.last_amount

    def _template_summary(self, run: Run, kind: str) -> str:
        if kind == "refusal" and run.refusal is not None:
            return run.refusal.text
        if kind == "error" and run.error is not None:
            return run.error.what or texts.t("summary.fallback.error")
        if kind == "clarification" and run.clarification is not None:
            return run.clarification.question
        if run.summary_lines:
            if run.lead_line and run.lead_line not in run.summary_lines:
                run.summary_lines = [run.lead_line, *run.summary_lines]
            # каждая строка — с новой строки: список остаётся списком, а не «стеной текста»
            # остаток после платежа остаётся в тексте, хотя он есть и в карточке: итог по рубрике (work/RUBRIC.md, Э3)
            # называет «осталось подписать, получатель, сумма, остаток после»
            return "\n".join(line for line in run.summary_lines if line)
        if kind == "answer" and run.draft_tried and not run.drafts:
            return texts.t("summary.draft_not_created")  # «Готово» здесь было бы неправдой
        if kind == "answer":
            # Итог собирается из фактов хода. Операции отработали — их короткие итоги; ни одной операции не было —
            # честно говорим, что ответа нет. «Готово» без созданного документа не пишем никогда.
            done = [s.brief for s in run.steps if s.status == "ok" and s.brief]
            if done:
                return "\n".join(dict.fromkeys(done))
            return texts.t("summary.nothing_done")
        return texts.t(f"summary.fallback.{kind}")


_REQUEST_OF = {"list_transactions": "/documents", "search_transactions": "/documents", "get_document": "/documents",
               "list_documents": "/documents", "get_balance": "/balance", "list_accounts": "/clients/{id}",
               "get_profile": "/clients/{id}", "search_counterparties": "/counterparties"}  # fmt: skip


def _with_requests(run: Any, facts: list[Any]) -> list[Any]:
    """Пруф числа прямо в ответе: к факту из банка — запрос, X-Request-ID и время ответа (из журнала этого хода).
    Журнал не прочитался — факты как есть: число и его источник остаются, пропадает только подробность запроса."""
    try:
        events = run.log.events()
    except Exception:  # noqa: BLE001 — подробность для окошка, не условие ответа
        return facts
    http: dict[str | None, list[Any]] = {}
    link: dict[str, Any] = {}
    seen: list[Any] = []  # все запросы хода по порядку: банк из ТЗ читает документы один раз и отдаёт их из памяти
    for ev in events:
        if ev.event != "bank_response":
            continue
        if ev.tool == "http_request":
            http.setdefault(ev.step, []).append(ev)
            seen.append(ev)
        elif rows := http.pop(ev.step, []):
            link[ev.event_id] = rows[-1]
        elif (part := _REQUEST_OF.get(str(ev.tool))) is not None:
            # чтение из памяти шлюза: число — из ответа последнего запроса того же вида
            link[ev.event_id] = next((h for h in reversed(seen) if part in str((h.input or {}).get("path") or "")), None)
    out = []
    for f in facts:
        ev = link.get(f.source_event_id or "")
        if ev is not None and isinstance(ev.input, dict):
            f = f.model_copy(update={"request": f"{ev.input.get('method')} {ev.input.get('path')}",
                                     "request_id": ev.input.get("request_id"), "at": ev.ts.isoformat()})  # fmt: skip
        out.append(f)
    return out
