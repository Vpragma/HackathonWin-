"""Операция 2: выписка и поиск операций (READ). Период считает код и называет точные даты."""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи, тексты и таблицы

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Literal

from pydantic import Field

from apps.agent import texts
from apps.agent.policy.injection import scan
from apps.agent.tools.context import Clarification, OpContext, OpResult, Shown
from apps.agent.tools.links import statement_link
from apps.agent.tools.periods import Period, all_time, ambiguous_phrase, is_all_time, period_options, resolve_period
from apps.agent.tools.registry import Operation, OpInput
from apps.common.agent_response import Assumption, Option, ResponseView
from apps.common.bank_wave2 import TRANSACTION_CATEGORIES
from apps.common.money import format_date, format_money, parse_amount
from apps.common.operations import RiskClass

MAX_LINES = 10


# Сколько найденных операций показывать строками текста; больше — таблицей под ответом
FEW_LINES = 2


class SearchTransactionsInput(OpInput):
    period: str | None = Field(
        default=None, description="Период словами человека: «вчера», «в прошлом месяце», «за ноябрь»"
    )
    date_from: date | None = Field(default=None, description="Начало периода, если даты названы точно")
    date_to: date | None = Field(default=None, description="Конец периода")
    account_id: str | None = Field(
        default=None, pattern=r"^[A-Za-z0-9_-]{1,64}$", description="Счёт acc_…; не указан — все счета"
    )
    query: str | None = Field(default=None, description="Контрагент (метка или название) или слова из назначения")
    direction: Literal["debit", "credit"] | None = Field(
        default=None, description="debit — списания, credit — поступления"
    )
    amount: str | None = Field(default=None, description="Точная сумма операции, например «45»")
    category: str | None = Field(
        default=None, description="Категория выписки словом, если спрашивают, из чего она состоит: «Прочее», «Аренда»"
    )
    order: Literal["date", "largest", "smallest", "latest"] = Field(
        default="date",
        description="largest — самые крупные операции («самая большая трата»), smallest — самые мелкие, latest — самая "
        "последняя («когда последний раз платил налог и сколько»)",
    )
    top: int = Field(default=1, ge=1, le=10, description="Сколько самых крупных показать: «три самые крупные» — 3")


# «сколько потратил», «куда ушли деньги» — ответ итогом и категориями, а не списком операций (hq-answers)
TOTALS_RE = re.compile(
    r"сколько\s.{0,40}?(потрат|трат|расход|ушл|списа|получ|пришл|поступ|заработ|доход)"
    r"|(куда|на\s+что)\s+(\w+\s+)?(ушл|потрат|уход)|(мои|все)\s+(расход|трат)",
    re.IGNORECASE,
)
SPENT_RE = re.compile(r"потрат|трат|расход|ушл|уход|списа", re.IGNORECASE)
RECEIVED_RE = re.compile(r"получ|пришл|поступ|заработ|доход", re.IGNORECASE)
MAX_CATEGORY_LINES = 8


NAMED_PERIOD_RE = re.compile(
    r"(?<![а-я])(?:за|в|у)\s+(?:январ|феврал|март|апрел|ма[йея]|июн|июл|август|сентябр|октябр|ноябр|декабр|студзен|лют|сакавик|красавик|"
    r"чэрвен|липен|жнивен|верас|кастрычник|листапад|снеж)\w*"
)


SHOWN_LINES = 8  # сколько операций видно сразу под ответом; остальные — по ссылке «Выписка»


def S(text: str | None) -> str:
    return (text or "").lower().replace("ё", "е").replace("і", "и").replace("ў", "у")


def category_code(name: str | None) -> str | None:
    """Код категории по её слову: «Прочее», «аренда», «комиссии»."""
    low = S(name).strip(" «»\".")
    if len(low) < 4:
        return None
    for code in TRANSACTION_CATEGORIES:
        title = S(texts.t_or(f"categories.{code}", ""))
        if title and (low == code or title.startswith(low[:6]) or low[:6] in title.split()[0]):
            return code
    return None


async def _named_payee(ctx: OpContext, query: str, good: list) -> Any:
    """Чьи операции ищут: «Лакраска» от модели — «ЛакКраска» в справочнике, «Стройдрев» рядом со «СтройДревПромом» — он сам.
    Один получатель — он; слово из назначения («аренда») или двое — None."""
    from apps.agent.core import payees, takeback

    if any(m.matched_by == "alias" for m in good):
        return None
    book = await ctx.gw.directory()
    exact = [c for c in book if c.name == query or "".join(payees.core(c)) == "".join(payees.core(_Name(query)))]
    if len(exact) == 1:
        return exact[0]
    by_query = list({c.id: c for m in payees.mentions(query, book) for c in m.cps}.values())
    if len(by_query) == 1 and not good:
        return by_query[0]
    said = ctx.session.message or ""
    cps = list({c.id: c for m in takeback.names(said, payees.mentions(said, book), book) for c in m.cps}.values())
    return cps[0] if len(good) > 1 and len(cps) == 1 and any(m.counterparty.id == cps[0].id for m in good) else None


@dataclass(frozen=True)
class _Name:
    name: str


def _period_question(phrase: str, today: date) -> OpResult:
    """Р-51: «в последнем месяце» можно понять по-разному — спрашиваем с вариантами и точными датами."""
    options = []
    for i, (preset, date_from, date_to) in enumerate(period_options(today), start=1):
        name = texts.t(f"clarify.period.option_presets.{preset}")
        options.append(
            Option(
                id=f"o{i}",
                label=texts.t(
                    "clarify.period.option",
                    period_name=name,
                    date_from=format_date(date_from),
                    date_to=format_date(date_to),
                ),
                payload={"date_from": date_from.isoformat(), "date_to": date_to.isoformat(), "period_phrase": phrase},
            )
        )
    return OpResult(
        status="clarification",
        brief=texts.t_or(
            "operations.search_transactions.brief_period_question", "Уточняю период: «{phrase}».", phrase=phrase
        ),
        clarification=Clarification(
            topic="period",
            question=texts.t("clarify.period.question_ambiguous"),
            reason=texts.t("clarify.period.why_ambiguous", phrase=phrase),
            options=options,
            operation="search_transactions",
        ),
        data_for_model={"question": "period", "phrase": phrase},
    )


def _totals_directions(args: SearchTransactionsInput, message: str) -> tuple[str, ...]:
    if args.direction:
        return (args.direction,)
    spent, received = bool(SPENT_RE.search(message)), bool(RECEIVED_RE.search(message))
    if spent and not received:
        return ("debit",)
    if received and not spent:
        return ("credit",)
    return ("debit", "credit")


def _period_named(ctx: OpContext, args: SearchTransactionsInput) -> bool:
    """Период назван: словами человека или операции («вчера»). «За всё время» от модели — не названный период."""
    if resolve_period(ctx.session.message, ctx.today).explicit:
        return True
    return not is_all_time(args.period) and resolve_period(args.period, ctx.today).explicit


# GigaChat 03.12 08:29: человек периода не называл, а модель передала «сегодня» в оба поля (или period «сегодня») —
# «Посмотрел выписку с 03.12.2026 по 03.12.2026: подходящих операций нет». Такой день — выдумка модели, не период.
SAID_DAY_RE = re.compile(r"\d{1,2}[./]\d{1,2}|сегодн|сёння|сення|today|за\s+день|этот\s+день", re.IGNORECASE)


def _invented_today(ctx: OpContext, date_from: date | None, date_to: date | None) -> bool:
    """Модель сузила поиск до сегодняшнего дня, хотя человек ни дня, ни периода не называл."""
    if not (date_from == date_to == ctx.today):
        return False
    said = " ".join(ctx.session.human_messages[-1:] or [ctx.session.message or ""])
    return not resolve_period(said, ctx.today).explicit and not SAID_DAY_RE.search(said)


async def search_transactions(ctx: OpContext, args: SearchTransactionsInput) -> OpResult:
    result = OpResult(summary_key="answer")
    chosen = ctx.session.resolved
    picked = bool(chosen.get("date_from") and chosen.get("date_to"))
    # Спрашиваем период, только если двусмысленно сказал человек. Слово модели («последний месяц» там, где человек
    # периода не называл) — не повод для вопроса: берётся его обычное прочтение, даты видны в ответе
    # (haiku-3, D-73: «почему у меня списали 84 рубля два раза» → лишний вопрос «За какой период посчитать?»).
    if chosen.get("paid_to") and args.date_from and args.date_to:
        return await _paid_to(ctx, result, str(chosen["paid_to"]).split(","), args.date_from, args.date_to)
    ambiguous = ambiguous_phrase(ctx.session.message)
    if ambiguous and (is_all_time(args.period) or NAMED_PERIOD_RE.search(S(args.period)) or NAMED_PERIOD_RE.search(S(ctx.session.message))):
        # «в последнее время у нас много закупок… сколько отправили за октябрь»: период назван точно — не спрашиваем
        ambiguous = None
    if args.order == "latest":
        return await _latest(ctx, result, args)
    if args.order != "date" and not picked and not ambiguous:
        return await _largest(ctx, result, args)
    if picked:
        # человек выбрал вариант периода: даты из варианта, фраза — его
        date_from = date.fromisoformat(str(chosen["date_from"]))
        date_to = date.fromisoformat(str(chosen["date_to"]))
        phrase, explicit = str(chosen.get("period_phrase") or args.period or ""), True
    elif ambiguous:
        return _period_question(ambiguous, ctx.today)
    elif (args.date_from or args.date_to) and not _invented_today(ctx, args.date_from or args.date_to, args.date_to or args.date_from):
        date_from = args.date_from or args.date_to
        date_to = args.date_to or args.date_from
        assert date_from is not None and date_to is not None
        if date_from > date_to:
            date_from, date_to = date_to, date_from
        phrase, explicit = args.period or f"{format_date(date_from)}–{format_date(date_to)}", True
    else:
        period = resolve_period(args.period, ctx.today)
        if period.explicit and _invented_today(ctx, period.date_from, period.date_to):
            period = resolve_period(None, ctx.today)  # «сегодня» от модели, а человек его не говорил
        if not period.explicit:
            # модель периода не передала — ищем его в словах человека («куда ушли деньги за этот месяц»)
            own = resolve_period(ctx.session.message, ctx.today)
            period = own if own.explicit else period
        date_from, date_to, phrase, explicit = period.date_from, period.date_to, period.phrase, period.explicit
    period_dates = {"date_from": format_date(date_from), "date_to": format_date(date_to)}
    if not explicit:
        # период не назван: честно говорим, какой взяли, без кавычек вокруг «период не назван»
        text = texts.t_or("assumptions.period_default", "", **period_dates)
        text = text or "Период не назван — взял с {date_from} по {date_to}.".format(**period_dates)
        result.assumptions.append(Assumption(kind="period", text=text))
        result.assumptions.append(
            Assumption(kind="period", text=texts.t("assumptions.today", date=format_date(ctx.today)))
        )
    elif not picked:  # выбранный вариант уже назван в допущениях
        result.assumptions.append(
            Assumption(kind="period", text=texts.t("assumptions.period", phrase=phrase, **period_dates))
        )

    counterparty_id = None
    text_query = None
    if args.query:
        query = ctx.labeler.unmask_text(args.query).strip()
        matches = await ctx.gw.search_counterparties(query)
        good = [m for m in matches if m.score >= 0.85]
        if len(good) != 1 and (named := await _named_payee(ctx, query, good)) is not None:
            counterparty_id = named.id
            ctx.labeler.register_counterparty(named.name, named.unp, named.iban)
        elif len(good) == 1:
            counterparty_id = good[0].counterparty.id
            ctx.labeler.register_counterparty(
                good[0].counterparty.name, good[0].counterparty.unp, good[0].counterparty.iban
            )
        else:
            text_query = query

    amount: Decimal | None = parse_amount(args.amount) if args.amount else None
    category = category_code(args.category)
    if is_all_time(ctx.session.message) or (is_all_time(args.period) and amount is None):
        date_from, date_to = all_time(ctx.today).date_from, ctx.today
    elif amount is not None and not args.date_from and not picked and not _period_named(ctx, args):
        # «найди, куда 800 рублей пропало»: ищут недавнее — три месяца, а не вся история и не один месяц
        date_from, date_to = ctx.today - timedelta(days=90), ctx.today
        result.assumptions[:] = [
            Assumption(kind="period", text=texts.t("assumptions.period_default", date_from=format_date(date_from),
                                                   date_to=format_date(date_to)))
        ]  # fmt: skip
    accounts, _ = await ctx.gw.tracked("list_accounts")
    if args.account_id:
        accounts = [a for a in accounts if a.id == args.account_id]

    async def fetch(acc):
        return await ctx.gw.tracked(
            "list_transactions",
            acc.id,
            date_from,
            date_to,
            query=text_query,
            direction=args.direction,
            counterparty_id=counterparty_id,
            amount_min=amount,
            amount_max=amount,
            limit=1000 if (date_to - date_from).days > 120 else 200,
        )

    found = await asyncio.gather(*(fetch(a) for a in accounts))
    if category is not None:
        found = [([t for t in txs if (t.category or "other") == category], ev) for txs, ev in found]
    if category is None and TOTALS_RE.search(ctx.session.message or "") and not (args.query or args.amount):
        return _totals_answer(ctx, result, args, found, date_from, date_to)
    # итоги за период — ответ на «сколько потратил / сколько пришло» одним числом; считает код в Decimal
    totals: dict[tuple[str, str], Decimal] = {}
    for txs, _ in found:
        for tx in txs:
            key = (tx.direction, tx.currency.value)
            totals[key] = totals.get(key, Decimal("0")) + tx.amount
    rows = []
    lines = []
    tx_fact_ids: list[str] = []
    total = 0
    first_event = None
    for txs, ev in found:
        first_event = first_event or ev
        for tx in txs:
            total += 1
            if tx.counterparty_name:
                ctx.labeler.label("counterparty", tx.counterparty_name)
            flagged = await scan(ctx, tx.purpose, "purpose")
            if flagged is not None:
                if all(c.code != flagged.code for c in result.checks):
                    result.checks.append(flagged)
                # текст назначения с командой не цитируем человеку: это данные, а не сообщение ему
                tx = tx.model_copy(update={"purpose": texts.t_or("checks.suspicious_content.title", "")})
            if len(rows) >= MAX_LINES:
                continue
            direction_word = texts.t_or(f"directions.{tx.direction}", tx.direction)
            tx_fact = ctx.facts.money(
                texts.label(
                    "transaction_amount",
                    direction=direction_word[:1].upper() + direction_word[1:],
                    date=format_date(tx.booked_at.date()),
                ),
                tx.amount,
                tx.currency,
                step=ctx.step_id,
                event=ev,
            )
            tx_fact_ids.append(tx_fact.id)
            ctx.facts.date(texts.label("transaction_date"), tx.booked_at.date(), step=ctx.step_id, event=ev)
            result.shown.append(
                Shown(
                    "transaction",
                    id=tx.id,
                    title=f"{tx.counterparty_name or ''} {tx.purpose or ''}".strip(),
                    counterparty_id=tx.counterparty_id,
                    counterparty_name=tx.counterparty_name or "",
                    amount=tx.amount,
                )
            )
            rows.append(
                {
                    "transaction_id": tx.id,
                    "date": tx.booked_at.date().isoformat(),
                    "direction": tx.direction,
                    "amount": f"{tx.amount:.2f}",
                    "amount_text": format_money(tx.amount, tx.currency),
                    "date_text": format_date(tx.booked_at.date()),
                    "currency": tx.currency.value,
                    "counterparty": tx.counterparty_name,
                    "purpose": tx.purpose,
                    "category": tx.category,
                }
            )
            lines.append(
                texts.t_or(
                    "step_results.transaction_line" if tx.purpose else "step_results.transaction_line_no_purpose",
                    f"{format_date(tx.booked_at.date())} — {format_money(tx.amount, tx.currency)}",
                    date=format_date(tx.booked_at.date()),
                    direction=texts.t_or(
                        f"directions.{tx.direction}", "списание" if tx.direction == "debit" else "поступление"
                    ),
                    amount=format_money(tx.amount, tx.currency),
                    counterparty=tx.counterparty_name or "—",
                    purpose=tx.purpose,
                )
            )
    count_fact = (
        ctx.facts.count(texts.label("transactions_found"), total, step=ctx.step_id, event=first_event)
        if len(found) == 1
        else ctx.facts.count(texts.label("transactions_found"), total, step=ctx.step_id, event=None, source="calc")
    )
    ctx.facts.date(texts.label("period_from"), date_from, step=ctx.step_id, event=None, source="calc")
    ctx.facts.date(texts.label("period_to"), date_to, step=ctx.step_id, event=None, source="calc")
    result.fact_ids.append(count_fact.id)
    key = "operations.search_transactions.brief" if total else "operations.search_transactions.brief_none"
    result.brief = texts.t(key, date_from=format_date(date_from), date_to=format_date(date_to), count=total)
    head: list[str] = []
    totals_for_model: dict[str, str] = {}
    for direction in ("debit", "credit"):
        if (args.direction and args.direction != direction) or amount is not None:
            continue  # «что за списание 45 рублей» — ищут одну операцию, итог за период не нужен
        for (d, currency), value in sorted(totals.items()):
            if d != direction or value == 0:
                continue
            label = texts.label("spent_total" if direction == "debit" else "received_total")
            fact = ctx.facts.money(label, value, currency, step=ctx.step_id, event=None, source="calc")
            result.fact_ids.append(fact.id)
            key = "step_results.spent_total" if direction == "debit" else "step_results.received_total"
            head.append(
                texts.t(
                    key,
                    date_from=format_date(date_from),
                    date_to=format_date(date_to),
                    amount=format_money(value, currency),
                )
            )
            totals_for_model[f"{direction}_{currency}_text"] = format_money(value, currency)
    if category is not None and total:
        # «прочее — это что конкретно»: итог категории одной строкой и сами операции под ним
        spent = sum((t.amount for txs, _ in found for t in txs if t.direction == "debit"), Decimal("0"))
        ctx.facts.money(texts.label("spent_total"), spent, step=ctx.step_id, event=None, source="calc")
        name = texts.t_or(f"categories.{category}", args.category or "")
        head = []
        result.brief = texts.t("step_results.category_rows", category=name, date_from=format_date(date_from),
                               date_to=format_date(date_to), amount=format_money(spent), count=total)  # fmt: skip
        ctx.facts.text(texts.label("category"), name, step=ctx.step_id, event=None, source="calc")
    result.summary_lines = [*head, result.brief, *lines] if head else [result.brief, *lines]
    if 0 < len(tx_fact_ids) <= FEW_LINES and not head:
        # Одна-две операции — это и есть ответ («что за списание 45 рублей вчера»): первой строкой сама операция,
        # без «Посмотрел выписку…» и без таблицы из одной строки (docs/13, раздел 3, правила 1 и 2).
        result.summary_lines = lines
    elif tx_fact_ids:
        # Операции — таблицей под ответом, а не строками текста: в тексте — итог и сколько нашлось
        # (docs/13, раздел 3, правило 2: не повторять то, что видно ниже).
        # ссылка — с тем же отбором; операции на нескольких счетах — на счёт, где их больше всего, с его названием
        by_account = sorted(
            ((len(txs), acc) for acc, (txs, _) in zip(accounts, found, strict=True) if txs), key=lambda x: -x[0]
        )
        account = by_account[0][1]
        label = texts.t_or("views.statement_link", "Выписка")
        result.view = ResponseView(
            table_fact_ids=tx_fact_ids,
            period_text=f"{format_date(date_from)}–{format_date(date_to)}",
            link_url=statement_link(
                date_from, date_to, query=text_query, direction=args.direction, amount=amount,
                counterparty_id=counterparty_id, account_id=account.id, category=category,
            ),  # fmt: skip
            link_label=label if len(by_account) == 1 else f"{label}: {account.title}",
            # первые строки — сразу в ответе: «нашёл 15» без самих операций ни о чём не говорит (круг проверяющих)
            more_text=lines[:SHOWN_LINES],
        )
        result.card_lines.update(lines)
    result.data_for_model = {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "count": total,
        "totals": totals_for_model,
        "transactions": rows,
        "shown": len(rows),
    }
    return result


# списания, которые не траты: перевод себе, депозит, обмен валюты — деньги остаются у человека
NOT_SPENDING = frozenset({"own_transfer", "deposit", "fx", "currency_exchange", "own"})
OWN_PURPOSE_RE = re.compile(
    r"депозит|вклад|личн\w+\s+доход|собственн\w+\s+средств|покупка\s+валюты|обмен", re.IGNORECASE
)


async def _paid_to(ctx: OpContext, result: OpResult, ids: list[str], date_from: date, date_to: date) -> OpResult:
    """«Сколько я им обоим заплатил за осень» — каждому и вместе: итог считает код по выписке (apps/agent/core/meanwhile.py)."""
    dates = {"date_from": format_date(date_from), "date_to": format_date(date_to)}
    ctx.facts.date(texts.label("period_from"), date_from, step=ctx.step_id, event=None, source="calc")
    ctx.facts.date(texts.label("period_to"), date_to, step=ctx.step_id, event=None, source="calc")
    accounts, _ = await ctx.gw.tracked("list_accounts")
    parts, total, names = [], Decimal("0"), []
    for cp_id in ids:
        cp = await ctx.gw.get_counterparty(cp_id)
        ctx.labeler.register_counterparty(cp.name, cp.unp, cp.iban)
        spent, ev = Decimal("0"), None
        for acc in accounts:
            if acc.kind == "deposit" or acc.currency.value != "BYN":
                continue
            found, ev_acc = await ctx.gw.tracked("list_transactions", acc.id, date_from, date_to, direction="debit",
                                                 counterparty_id=cp.id, limit=1000)  # fmt: skip
            spent, ev = spent + sum((t.amount for t in found), Decimal("0")), ev or ev_acc
        result.fact_ids.append(ctx.facts.money(texts.label("spent_total"), spent, step=ctx.step_id, event=ev, source="calc").id)
        parts.append(texts.t("paid_to.part" if spent else "paid_to.part_none", payee=cp.name, amount=format_money(spent)))
        names.append(cp.name)
        total += spent
    if len(ids) > 1:
        ctx.facts.money(texts.label("spent_total"), total, step=ctx.step_id, event=None, source="calc")
    key = ("nothing" if len(ids) == 1 else "nothing_many") if not total else "one" if len(ids) == 1 else "many"
    line = texts.t(f"paid_to.{key}", total=format_money(total), parts=", ".join(parts), payee=" и ".join(names), **dates)
    result.brief, result.summary_lines, result.keep_template = line, [line], True
    result.data_for_model = {**dates, "total_text": format_money(total)}
    return result


LATEST_DAYS = 400  # последний платёж ищем за год с небольшим; нет — за всё время


async def _latest(ctx: OpContext, result: OpResult, args: SearchTransactionsInput) -> OpResult:
    """«Когда последний раз платил налог и сколько» — дата и сумма последнего, а не итог за годы (круг 3, А30). В один день
    их было несколько — все."""
    cp = None
    if args.query:
        query = ctx.labeler.unmask_text(args.query).strip()
        good = [m for m in await ctx.gw.search_counterparties(query) if m.score >= 0.85]
        cp = good[0].counterparty if len(good) == 1 else await _named_payee(ctx, query, good)
    code = category_code(args.category) or (args.category if args.category in TRANSACTION_CATEGORIES else None)
    accounts, _ = await ctx.gw.tracked("list_accounts")
    direction = args.direction or "debit"
    rows: list = []
    ev = None
    since = ctx.today
    for since in (ctx.today - timedelta(days=LATEST_DAYS), all_time(ctx.today).date_from):
        for acc in accounts:
            if acc.kind == "deposit" or (args.account_id and acc.id != args.account_id):
                continue
            found, ev_acc = await ctx.gw.tracked("list_transactions", acc.id, since, ctx.today, direction=direction,
                                                 counterparty_id=cp.id if cp else None, limit=1000)  # fmt: skip
            rows += [t for t in found if code is None or (t.category or "other") == code]
            ev = ev or ev_acc
        if rows:
            break
    exact = parse_amount(args.amount) if args.amount else None  # «я уже заплатил Ковалёву 800?» — ровно эта сумма
    rows = [t for t in rows if exact is None or abs(t.amount) == exact]
    result.keep_template = True
    if not rows:
        dates = {"date_from": format_date(since), "date_to": format_date(ctx.today)}
        ctx.facts.date(texts.label("period_from"), since, step=ctx.step_id, event=None, source="calc")
        ctx.facts.date(texts.label("period_to"), ctx.today, step=ctx.step_id, event=None, source="calc")
        result.brief = texts.t("operations.search_transactions.brief_none", count=0, **dates)
        result.summary_lines = [result.brief]
        result.data_for_model = {"count": 0}
        return result
    day = max(t.booked_at for t in rows).date()
    last = sorted((t for t in rows if t.booked_at.date() == day), key=lambda t: t.booked_at, reverse=True)[:3]
    ctx.facts.date(texts.label("transaction_date"), day, step=ctx.step_id, event=ev)
    if cp is not None:
        ctx.labeler.register_counterparty(cp.name, cp.unp, cp.iban)
    what = "" if cp is not None or code is None else texts.t_or(f"step_results.latest_what.{code}", "")
    word = texts.t_or(f"directions.{direction}", direction)
    label = texts.label("transaction_amount", direction=word[:1].upper() + word[1:], date=format_date(day))
    for i, t in enumerate(last):
        fact = ctx.facts.money(label, t.amount, t.currency, step=ctx.step_id, event=ev)
        result.fact_ids.append(fact.id)
        flagged = await scan(ctx, t.purpose, "purpose")
        purpose = t.purpose if flagged is None else texts.t_or("checks.suspicious_content.title", "")
        if t.counterparty_name:
            ctx.labeler.label("counterparty", t.counterparty_name)
        result.shown.append(Shown("transaction", id=t.id, title=f"{t.counterparty_name or ''} {purpose or ''}".strip(),
                                  counterparty_id=t.counterparty_id, counterparty_name=t.counterparty_name or "",
                                  amount=t.amount, main=i == 0))  # fmt: skip
        key = "latest" if i == 0 else "latest_more"
        line = texts.t(f"step_results.{key}_{'in' if direction == 'credit' else 'out'}" if i == 0 else f"step_results.{key}",
                       what=f" {what}" if what else "", date=format_date(day), amount=format_money(t.amount, t.currency))  # fmt: skip
        result.summary_lines.append(line)
        result.summary_lines.append(texts.t("step_results.latest_details" if purpose else "step_results.latest_payee",
                                            counterparty=t.counterparty_name or "—", purpose=purpose or ""))  # fmt: skip
    result.brief = result.summary_lines[0]
    result.data_for_model = {"date": day.isoformat(), "count": len(last), "transactions": [
        {"transaction_id": t.id, "amount_text": format_money(t.amount, t.currency), "counterparty": t.counterparty_name,
         "purpose": t.purpose} for t in last]}  # fmt: skip
    return result


async def _largest(ctx: OpContext, result: OpResult, args: SearchTransactionsInput) -> OpResult:
    """«Моя самая большая трата за всё время» — одна самая крупная операция (docs/19, пункт 6). Период не назван — вся
    история: «самая большая» без слов о времени — самая большая вообще. Считает код, в Decimal."""
    said = resolve_period(args.period, ctx.today)
    if not said.explicit:
        said = resolve_period(ctx.session.message, ctx.today)
    if args.date_from or args.date_to:
        a, b = args.date_from or args.date_to, args.date_to or args.date_from
        assert a is not None and b is not None
        period = Period(min(a, b), max(a, b), args.period or "", True)
    else:
        period = said if said.explicit else all_time(ctx.today)
    counterparty_id = None
    if args.query:
        query = ctx.labeler.unmask_text(args.query).strip()
        good = [m for m in await ctx.gw.search_counterparties(query) if m.score >= 0.85]
        counterparty_id = good[0].counterparty.id if len(good) == 1 else None
    accounts, _ = await ctx.gw.tracked("list_accounts")
    rows, ev = [], None
    for acc in accounts:
        if (args.account_id and acc.id != args.account_id) or acc.kind == "deposit":
            continue
        found, ev_acc = await ctx.gw.tracked(
            "list_transactions", acc.id, period.date_from, period.date_to, direction=args.direction,
            counterparty_id=counterparty_id, limit=1000,
        )  # fmt: skip
        if acc.currency.value != "BYN" and not args.account_id:
            continue  # суммы в разных валютах не сравниваем
        rows += found
        ev = ev or ev_acc
    if args.direction != "credit":
        rows = [
            t for t in rows
            if t.direction != "debit"
            or not ((t.category or "") in NOT_SPENDING or OWN_PURPOSE_RE.search(t.purpose or ""))
        ]  # fmt: skip
    rows.sort(key=lambda t: (t.amount, t.booked_at), reverse=args.order == "largest")
    whole = is_all_time(period.phrase) or (period.date_to - period.date_from).days > 1200
    first = min((t.booked_at.date() for t in rows), default=period.date_from)
    date_from = first if whole else period.date_from
    dates = {"date_from": format_date(date_from), "date_to": format_date(period.date_to)}
    ctx.facts.date(texts.label("period_from"), date_from, step=ctx.step_id, event=None, source="calc")
    ctx.facts.date(texts.label("period_to"), period.date_to, step=ctx.step_id, event=None, source="calc")
    result.assumptions.append(
        Assumption(kind="period", text=texts.t("assumptions.period", phrase=period.phrase or "период", **dates))
    )
    result.keep_template = True
    if not rows:
        result.brief = texts.t("operations.search_transactions.brief_none", count=0, **dates)
        result.summary_lines = [result.brief]
        result.data_for_model = {"count": 0}
        return result
    shown = rows[: args.top]
    table: list[str] = []
    for i, t in enumerate(shown):
        direction_word = texts.t_or(f"directions.{t.direction}", t.direction)
        fact = ctx.facts.money(
            texts.label("transaction_amount", direction=direction_word[:1].upper() + direction_word[1:],
                        date=format_date(t.booked_at.date())),
            t.amount, t.currency, step=ctx.step_id, event=ev,
        )  # fmt: skip
        ctx.facts.date(texts.label("transaction_date"), t.booked_at.date(), step=ctx.step_id, event=ev)
        table.append(fact.id)
        flagged = await scan(ctx, t.purpose, "purpose")
        purpose = t.purpose if flagged is None else texts.t_or("checks.suspicious_content.title", "")
        if t.counterparty_name:
            ctx.labeler.label("counterparty", t.counterparty_name)
        result.shown.append(
            Shown("transaction", id=t.id, title=f"{t.counterparty_name or ''} {purpose or ''}".strip(),
                  counterparty_id=t.counterparty_id, counterparty_name=t.counterparty_name or "", amount=t.amount,
                  main=i == 0)
        )  # fmt: skip
        line = texts.t(
            "step_results.largest_line" if purpose else "step_results.largest_line_plain",
            amount=format_money(t.amount, t.currency), date=format_date(t.booked_at.date()),
            counterparty=t.counterparty_name or "—", purpose=purpose or "",
        )  # fmt: skip
        result.summary_lines.append(line)
        if i:
            result.card_lines.add(line)
    key = f"step_results.{args.order}_{args.direction or 'any'}"
    head = texts.t(key, **dates) if args.top == 1 else texts.t(key + "_many", count=len(shown), **dates)
    result.summary_lines[0] = f"{head} {result.summary_lines[0]}" if args.top == 1 else result.summary_lines[0]
    if args.top > 1:
        result.card_lines.add(result.summary_lines[0])
        result.summary_lines.insert(0, head)
        ctx.facts.count(texts.label("transactions_found"), len(shown), step=ctx.step_id, event=None, source="calc")
        result.view = ResponseView(
            table_fact_ids=table,
            period_text=f"{dates['date_from']}–{dates['date_to']}",
            more_text=result.summary_lines[1:][:SHOWN_LINES],
        )
    result.brief = result.summary_lines[0]
    result.data_for_model = {
        "order": args.order, "count": len(shown),
        "transactions": [{"transaction_id": t.id, "date": t.booked_at.date().isoformat(), "amount_text":
                          format_money(t.amount, t.currency), "counterparty": t.counterparty_name,
                          "purpose": t.purpose} for t in shown],
    }  # fmt: skip
    return result


def _totals_answer(
    ctx: OpContext, result: OpResult, args: SearchTransactionsInput, found: list, date_from: date, date_to: date
) -> OpResult:
    """Ответ на «сколько потратил»: первой строкой итог одним числом, ниже — «Категория — сумма», без нулевых.
    Суммы считает код в Decimal; каждая — факт с источником calc (сверка чисел в тексте модели)."""
    directions = _totals_directions(args, ctx.session.message)
    totals: dict[tuple[str, str], Decimal] = {}
    by_category: dict[tuple[str, str, str], Decimal] = {}
    moved: dict[tuple[str, str], Decimal] = {}  # себе и между своими счетами: не трата и не доход, как на главной
    count = 0
    for txs, _ in found:
        for tx in txs:
            if tx.direction not in directions:
                continue
            count += 1
            if tx.counterparty_name:
                ctx.labeler.label("counterparty", tx.counterparty_name)
            cur = tx.currency.value
            if tx.spending == "transfer" or (tx.direction == "debit" and tx.spending == "income"):
                moved[(tx.direction, cur)] = moved.get((tx.direction, cur), Decimal("0")) + tx.amount
                continue
            totals[(tx.direction, cur)] = totals.get((tx.direction, cur), Decimal("0")) + tx.amount
            key = (tx.direction, cur, tx.category or "other")
            by_category[key] = by_category.get(key, Decimal("0")) + tx.amount
    dates = {"date_from": format_date(date_from), "date_to": format_date(date_to)}
    ctx.facts.date(texts.label("period_from"), date_from, step=ctx.step_id, event=None, source="calc")
    ctx.facts.date(texts.label("period_to"), date_to, step=ctx.step_id, event=None, source="calc")
    lines: list[str] = []
    table: list[str] = []
    for_model: dict[str, object] = {}
    for direction in directions:
        sums = [(c, v) for (d, c), v in sorted(totals.items()) if d == direction and v]
        if not sums:
            if direction == "debit":
                lines.append(texts.t("summary.spent_nothing", **dates))
            continue
        for cur, value in sums:
            label = texts.label("spent_total" if direction == "debit" else "received_total")
            fact = ctx.facts.money(label, value, cur, step=ctx.step_id, event=None, source="calc")
            result.fact_ids.append(fact.id)
            key = "summary.spent" if direction == "debit" else "summary.received"
            lines.append(texts.t(key, amount=format_money(value, cur), **dates))
            for_model[f"{direction}_{cur}_text"] = format_money(value, cur)
        mine = sorted(
            ((c, cat, v) for (d, c, cat), v in by_category.items() if d == direction and v), key=lambda x: -x[2]
        )
        shown = mine[: MAX_CATEGORY_LINES - 1] if len(mine) > MAX_CATEGORY_LINES else mine
        rest: dict[str, Decimal] = {}
        for cur, _, value in mine[len(shown) :]:
            rest[cur] = rest.get(cur, Decimal("0")) + value
        other = texts.t("categories.other")  # неизвестная банку разметка — «Прочее», а не код
        rows = [(cur, texts.t_or(f"categories.{cat}", other), value) for cur, cat, value in shown]
        rows += [(cur, texts.t("categories.other"), value) for cur, value in rest.items()]
        line_key = "steps.category_expense_line" if direction == "debit" else "steps.category_income_line"
        cats = []
        for cur, name, value in rows:
            cat_fact = ctx.facts.money(
                texts.label("category_total", category=name), value, cur, step=ctx.step_id, event=None, source="calc"
            )
            table.append(cat_fact.id)
            line = texts.t(line_key, category=name, amount=format_money(value, cur))
            lines.append(line)
            result.card_lines.add(line)  # та же строка — в таблице категорий под ответом
            cats.append({"category": name, "amount_text": format_money(value, cur)})
        for_model[f"{direction}_by_category"] = cats
        for (way, cur), value in sorted(moved.items()):
            if way == direction and value:
                fact = ctx.facts.money(texts.label("moved_total"), value, cur, step=ctx.step_id, event=None, source="calc")
                result.fact_ids.append(fact.id)
                line = "moved_out" if direction == "debit" else "moved_in"
                lines.append(texts.t(f"steps.{line}", amount=format_money(value, cur)))
    result.brief = texts.t(
        "operations.search_transactions.brief" if count else "operations.search_transactions.brief_none",
        count=count,
        **dates,
    )
    result.summary_lines = lines
    if table:
        result.view = ResponseView(table_fact_ids=table, period_text=f"{dates['date_from']}–{dates['date_to']}")
    result.data_for_model = {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "date_from_text": dates["date_from"],
        "date_to_text": dates["date_to"],
        "count": count,
        "totals": for_model,
        "note": "Человек спросил итог: первой строкой — итог, ниже — категории. Операции по одной не перечисляй.",
    }
    return result


OPERATION = Operation(
    name="search_transactions",
    catalog_no=2,
    risk=RiskClass.READ,
    input_model=SearchTransactionsInput,
    handler=search_transactions,
    description_for_model=(
        "Поиск операций в выписке: списания и поступления за период, по контрагенту, по сумме; самая крупная или "
        "мелкая операция (order=largest). Период передавай словами человека в period («вчера», «в прошлом месяце», "
        "«за всё время») — даты посчитает код."
    ),
    section="accounts",
    example="Что за списание 45 рублей вчера?",
)
