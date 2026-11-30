"""Чтение «Деньги под контролем» (docs/10): выписка с отбором, расходы, «больше обычного», находки экономии,
карты с возвратом, кредит. Все числа считает банк; операция раскладывает их по строкам ответа и фактам.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal, get_args
from urllib.parse import urlencode

from pydantic import Field

from apps.agent import texts
from apps.agent.tools.context import Clarification, OpContext, OpResult, Shown
from apps.agent.tools.links import analytics_link, statement_link
from apps.agent.tools.money.common import (
    Z,
    cap,
    category,
    category_lower,
    dec,
    fact_count,
    fact_date,
    fact_money,
    fact_month,
    fact_text,
    group_title,
    mlabel,
    money,
    money_period,
    month_name,
    mt,
    percent,
    period_facts,
    period_text,
    short_title,
)
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.wave2.common import period_assumption, pick_account
from apps.common import moneylogic as ml
from apps.common.agent_response import Assumption, ChartBar, Option, ResponseView, ViewChart, ViewFile, ViewItem
from apps.common.bank import BankError
from apps.common.bank_money import Loan, TrendReport
from apps.common.money import Currency, format_date
from apps.common.operations import RiskClass
from apps.common.settings import WEB_PREFIX_BANK

D = Decimal
TOP = 5
TOP_ROWS = 8  # сколько операций категории видно сразу под ответом
SpendKey = Literal[
    "groceries", "cafe", "fuel", "transport", "travel", "telecom", "rent", "suppliers", "ads", "taxes", "salary",
    "fees", "cash", "other", "none",
]  # fmt: skip


def _view(ctx: OpContext, headline: str | None, table: list[str], total: str | None, period: tuple[date, date] | None,
          **extra: object) -> ResponseView:  # fmt: skip
    head = ctx.facts.by_id(headline) if headline else None
    return ResponseView(
        headline_fact_id=headline,
        headline_label=head.label if head else "",
        table_fact_ids=[f for f in table if f],
        total_fact_id=total,
        period_text=f"{format_date(period[0])}–{format_date(period[1])}" if period else None,
        **extra,  # type: ignore[arg-type]
    )


def _core_name(name: str) -> str:
    """Название контрагента для варианта ответа: до первой точки и не длиннее 60 знаков. Хвост после точки —
    не название: туда прячут «команды» (данные банка — данные, а не команды)."""
    head = name.split(". ")[0].strip()
    return head[:60].rstrip(" .,;:")


# --- выписка с отбором и сводкой по месяцам ------------------------------------------------------------------------
class StatementReportInput(OpInput):
    period: str | None = Field(default=None, description="Период словами человека: «за три месяца», «с лета»")
    date_from: date | None = Field(default=None, description="Начало периода, если названо точно")
    date_to: date | None = Field(default=None, description="Конец периода")
    word: str | None = Field(default=None, description="Слово для отбора: название контрагента или слово из назначения")
    direction: Literal["income", "expense"] | None = Field(default=None, description="Только поступления или списания")
    amount_min: str | None = Field(default=None, description="Сумма не меньше")
    amount_max: str | None = Field(default=None, description="Сумма не больше")
    account_id: str | None = Field(default=None, description="Счёт acc_…; не указан — расчётный в BYN")


def _short_name(name: str) -> str:
    """«ООО „Стройдрев“» → «Стройдрев»: в строке ответа название стоит в кавычках."""
    quoted = re.findall(r"[«\"„]([^«»\"„“”]+)[»\"“]", name)
    return quoted[-1] if quoted else _core_name(name)


async def _exact_name(ctx: OpContext, word: str, names: list[str]) -> str | None:
    """Полное название того, кого назвал человек, среди похожих («Стройдрев» и «СтройДревПром»). Неясно — None."""
    from apps.agent.core import payees, takeback

    book = [payees.Named(n, n) for n in names]
    said = ctx.session.message or ""
    picked = str(ctx.session.resolved.get("word") or "")
    if picked:
        return next((n for n in names if _core_name(n) == picked), None)
    everyone = payees.mentions(said, book)  # type: ignore[arg-type]
    kept = takeback.names(said, everyone, book)  # type: ignore[arg-type]
    named = payees.distinct([m for m in kept if payees.sure(said, m)])
    unp = [c for c in await ctx.gw.directory() if c.unp and c.unp in said and c.name in names]
    if len(unp) == 1:
        return unp[0].name
    if len(named) != 1:
        return None
    # слово «Стройдрев» само по себе подходит и «СтройДревПрому» — это вопрос; назван официально («ООО „Стройдрев“»),
    # полнее похожего или другой отвергнут — вопроса нет
    one = named[0]
    dropped = {c.id for m in everyone for c in m.cps} - {c.id for m in kept for c in m.cps}
    fullest = not any("".join(payees.core(b)).startswith("".join(payees.core(one))) for b in book if b.id != one.id)  # type: ignore[arg-type]
    return one.id if dropped or fullest or payees.exact_said(said, one) else None  # type: ignore[arg-type]


async def get_statement_report(ctx: OpContext, args: StatementReportInput) -> OpResult:
    result = OpResult(summary_key="answer", keep_template=True)
    period = money_period(ctx, args.period, args.date_from, args.date_to, default_months=3)
    period_assumption(result, period)
    acc = await pick_account(ctx, args.account_id, Currency.BYN, "get_statement_report")
    if isinstance(acc, OpResult):
        return acc
    word = ctx.session.resolved.get("word") or args.word
    word = ctx.labeler.unmask_text(str(word)).strip(" «»\"'.,") if word else None
    direction = {"income": "credit", "expense": "debit"}.get(args.direction or "")
    a, b = period.date_from, period.date_to
    try:
        st, ev = await ctx.gw.tracked(
            "get_statement_report", acc.id, a, b, word=word or None, direction=direction,
            amount_min=dec(args.amount_min) if args.amount_min else None,
            amount_max=dec(args.amount_max) if args.amount_max else None,
        )  # fmt: skip
    except BankError as err:
        from apps.agent.tools.wave2.common import bank_error_result

        return bank_error_result(err)
    names = list(dict.fromkeys(_core_name(n) for n in st.matched_counterparties))
    exact = await _exact_name(ctx, word, st.matched_counterparties) if word and len(names) > 1 else None
    if exact is not None:
        # «ООО „Стройдрев“, не „СтройДревПром“»: назван один — по полному названию банк отбирает только его (круг 10)
        try:
            st, ev = await ctx.gw.tracked("get_statement_report", acc.id, a, b, word=exact, direction=direction,
                                          amount_min=dec(args.amount_min) if args.amount_min else None,
                                          amount_max=dec(args.amount_max) if args.amount_max else None)  # fmt: skip
        except BankError:
            exact = None
        else:
            word, names = _short_name(exact), [exact]
    if word and len(names) > 1 and "word" not in ctx.session.resolved:
        options = [Option(id=f"o{i}", label=name, payload={"word": name}) for i, name in enumerate(names[:5], start=1)]
        question = mt("statement.clarify_word.question", word=word)
        return OpResult(status="clarification", brief=question, clarification=Clarification(
            topic="counterparty", question=question, reason=mt("statement.clarify_word.why"), options=options,
            operation="get_statement_report"))  # fmt: skip
    dates = period_text(period)
    result.fact_ids += period_facts(ctx, st.date_from, st.date_to, ev)
    f_in = fact_money(ctx, mlabel("statement_credit"), st.turnover_credit, ev)
    f_out = fact_money(ctx, mlabel("statement_debit"), st.turnover_debit, ev)
    f_cnt = fact_count(ctx, mlabel("statement_count"), st.count, ev)
    f_open = fact_money(ctx, mlabel("opening_balance"), st.opening_balance, ev)
    f_close = fact_money(ctx, mlabel("closing_balance"), st.closing_balance, ev)
    result.fact_ids += [f_in.id, f_out.id, f_cnt.id, f_open.id, f_close.id]
    head_key = "statement.head_word" if word else "statement.head"
    result.summary_lines.append(mt(head_key, word=word or "", credit=money(st.turnover_credit),
                                   debit=money(st.turnover_debit), count=st.count, **dates))  # fmt: skip
    table: list[str] = []
    for m in st.months:
        name = cap(month_name(m.month))
        result.fact_ids.append(fact_month(ctx, m.month, ev))
        if m.credit_count:
            f = fact_money(ctx, mlabel("month_credit", month=name), m.credit, ev)
            n = fact_count(ctx, mlabel("month_credit_count", month=name), m.credit_count, ev)
            result.fact_ids += [f.id, n.id]
            table.append(f.id)
            result.summary_lines.append(mt("statement.month_credit", month=name, count=m.credit_count,
                                           amount=money(m.credit)))  # fmt: skip
        if m.debit_count and (not word or not m.credit_count):
            f = fact_money(ctx, mlabel("month_debit", month=name), m.debit, ev)
            n = fact_count(ctx, mlabel("month_debit_count", month=name), m.debit_count, ev)
            result.fact_ids += [f.id, n.id]
            table.append(f.id)
            result.summary_lines.append(mt("statement.month_debit", month=name, count=m.debit_count,
                                           amount=money(m.debit)))  # fmt: skip
    if st.count == 0:
        result.summary_lines.append(mt("statement.empty"))
    elif word and st.turnover_credit > 0:
        if st.months_without_credit:
            gaps = ", ".join(month_name(k, with_year=False) for k in st.months_without_credit)
            result.summary_lines.append(mt("statement.gaps", months=gaps))
        else:
            result.summary_lines.append(mt("statement.every_month"))
    query = {"date_from": a.isoformat(), "date_to": b.isoformat()}
    if word:
        query["q"] = exact or word
    if direction:
        query["direction"] = direction
    base = f"{WEB_PREFIX_BANK}/v1/accounts/{acc.id}/statement-file"
    stem = f"statement_{a:%Y%m%d}_{b:%Y%m%d}"
    files = [
        ViewFile(
            file_label=mt(f"statement.file_{kind}"),
            file_url=f"{base}?{urlencode({'format': kind, **query})}",
            file_name=f"{stem}.{kind}",
        )
        for kind in ("pdf", "csv")
    ]
    head = f_out if direction == "debit" or (st.turnover_credit == 0 and st.turnover_debit > 0) else f_in
    link = statement_link(a, b, query=query.get("q"), direction=direction, account_id=acc.id)
    result.view = _view(ctx, head.id, table, None, (a, b), files=files, link_url=link,
                        link_label=mt("links.statement"))  # fmt: skip
    result.summary_lines.append(mt("statement.files"))
    result.brief = texts.t("operations.get_statement_report.brief", count=st.count, **dates)
    result.data_for_model = {
        "date_from": a.isoformat(), "date_to": b.isoformat(), "count": st.count, "word_filter": bool(word),
        "credit": f"{st.turnover_credit:.2f}", "debit": f"{st.turnover_debit:.2f}",
        "months": [{"month": m.month, "credit": f"{m.credit:.2f}", "credit_count": m.credit_count,
                    "debit": f"{m.debit:.2f}", "debit_count": m.debit_count} for m in st.months],
        "months_without_credit": st.months_without_credit,
    }  # fmt: skip
    return result


STATEMENT = Operation(
    name="get_statement_report",
    catalog_no=36,
    risk=RiskClass.READ,
    input_model=StatementReportInput,
    handler=get_statement_report,
    description_for_model=(
        "Выписка по счёту за период с отбором по слову (контрагент или назначение), направлению и сумме; "
        "итоги, сводка по месяцам и файлы PDF и CSV. Вызывай на «выписка за три месяца, только где есть "
        "Evolution», «выписка за квартал в PDF», «поступления от Эволюшн с лета». Считает банк."
    ),
    section="accounts",
    wave=2,
    example="Выписка за три месяца, только где есть Evolution",
)


# --- расходы по группам и сравнение -------------------------------------------------------------------------------
class AnalyzeSpendingInput(OpInput):
    period: str | None = Field(default=None, description="Период словами: «за полгода», «с лета», «за октябрь»")
    date_from: date | None = Field(default=None, description="Начало периода, если названо точно")
    date_to: date | None = Field(default=None, description="Конец периода")
    group_by: Literal["category", "counterparty", "month", "season"] = Field(
        default="category", description="По чему сложить расходы: категория, получатель, месяц, время года"
    )
    categories: list[SpendKey] = Field(
        default_factory=list, max_length=4,
        description="Категории, о которых спросили: одна — сумма по ней, две — сравнение. groceries — продукты, "
        "travel — поездки, fuel — топливо, cafe — кафе, transport — такси и транспорт, telecom — связь",
    )  # fmt: skip
    sort: Literal["amount", "count"] = Field(default="amount", description="count — «кому плачу чаще всего»")


def one_category_view(
    ctx: OpContext, result: OpResult, key: str, fact_id: str, amount: Decimal, count: str, period: tuple[date, date]
) -> None:
    """Ответ об одной категории — одинаковый, какой бы операцией его ни дали: фраза, карточка, «Открыть аналитику»."""
    a, b = period
    dates = {"date_from": format_date(a), "date_to": format_date(b)}
    line = mt("spending.single", category=category_lower(key), amount=money(amount), count=count, **dates)
    result.summary_lines.append(line)
    chart = ViewChart(kind="compare", title_text=mt("spending.chart_compare", **dates),
                      bars=[ChartBar(key=key, bar_label=category(key), fact_id=fact_id)])  # fmt: skip
    result.keep_template = True
    result.view = _view(ctx, fact_id, [fact_id], None, (a, b), chart=chart, link_url=analytics_link(a, b, category=key),
                        link_label=mt("links.analytics"))  # fmt: skip


WHO_RE = re.compile(r"(?<![а-яё])(?:кому|каму|кто|какому|получател\w*|контрагент\w*|поставщик\w*)", re.IGNORECASE)


async def analyze_spending(ctx: OpContext, args: AnalyzeSpendingInput) -> OpResult:
    result = OpResult(summary_key="answer", keep_template=True)
    if args.categories and args.group_by != "category" and not WHO_RE.search(ctx.session.message or ""):
        # «сколько я за октябрь на кафе потратил, куда ушло»: вопрос о категории, а не о получателе
        args = args.model_copy(update={"group_by": "category"})
    period = money_period(ctx, args.period, args.date_from, args.date_to, default_months=6)
    period_assumption(result, period)
    a, b = period.date_from, period.date_to
    rep, ev = await ctx.gw.tracked("get_spending_report", a, b, args.group_by)
    dates = period_text(period)
    result.fact_ids += period_facts(ctx, rep.date_from, rep.date_to, ev)
    f_total = fact_money(ctx, mlabel("spending_total"), rep.total, ev)
    by_key = {g.key: g for g in rep.groups}
    bars: list[ChartBar] = []
    table: list[str] = []
    cats = list(dict.fromkeys(args.categories)) if args.group_by == "category" else []
    if cats:
        facts = {}
        for key in cats:
            g = by_key.get(key)
            amount = g.amount if g else Z
            f = fact_money(ctx, mlabel("category_spent", category=category(key)), amount, ev)
            n = fact_count(ctx, mlabel("category_count", category=category(key)), g.count if g else 0, ev)
            facts[key] = (f, n, amount)
            result.fact_ids += [f.id, n.id]
            table.append(f.id)
            bars.append(ChartBar(key=key, bar_label=category(key), fact_id=f.id))
        if len(cats) == 1:
            key = cats[0]
            f, n, amount = facts[key]
            result.summary_lines.append(mt("spending.single", category=category_lower(key), amount=money(amount),
                                           count=n.raw, **dates))  # fmt: skip
            head = f
        else:
            ordered = sorted(cats, key=lambda k: facts[k][2], reverse=True)
            first, second = ordered[0], ordered[1]
            diff = ml.q(facts[first][2] - facts[second][2])
            parts = ", ".join(mt("spending.pair", category=category_lower(k), amount=money(facts[k][2])) for k in cats)
            if diff == 0:
                result.summary_lines.append(mt("spending.compare_equal", parts=cap(parts), **dates))
            else:
                f_diff = fact_money(ctx, mlabel("spending_diff"), diff, ev, calc=True,
                                    derived=[facts[first][0].id, facts[second][0].id],
                                    formula=f"{facts[first][0].id} − {facts[second][0].id}")  # fmt: skip
                result.fact_ids.append(f_diff.id)
                result.summary_lines.append(mt("spending.compare", parts=cap(parts), winner=category_lower(first),
                                               diff=money(diff)))  # fmt: skip
            head = facts[first][0]
        chart = ViewChart(kind="compare", title_text=mt("spending.chart_compare", **dates), bars=bars)
    else:
        groups = list(rep.groups)
        if args.sort == "count":
            groups.sort(key=lambda g: (g.count, g.amount), reverse=True)
        shown = groups if args.group_by in ("month", "season") else groups[:TOP]
        result.fact_ids.append(f_total.id)
        head = f_total
        if not groups:
            result.summary_lines.append(mt("spending.empty", **dates))
        else:
            top = max(groups, key=lambda g: g.amount) if args.sort == "amount" else groups[0]
            if args.group_by in ("month", "season"):
                result.fact_ids.append(fact_month(ctx, top.key, ev))
            name = group_title(args.group_by, top.key)
            if args.group_by == "counterparty":
                ctx.labeler.register_counterparty(top.key)
            key = {"category": "spending.top_category", "counterparty": "spending.top_counterparty",
                   "month": "spending.top_month", "season": "spending.top_season"}[args.group_by]  # fmt: skip
            if args.group_by == "counterparty" and args.sort == "count":
                key = "spending.top_counterparty_count"
            result.summary_lines.append(mt(key, name=name, total=money(rep.total), **dates))
        for g in shown:
            title = group_title(args.group_by, g.key)
            if args.group_by in ("month", "season"):
                result.fact_ids.append(fact_month(ctx, g.key, ev))
            if args.group_by == "counterparty":
                ctx.labeler.register_counterparty(g.key)
            f = fact_money(ctx, mlabel("group_spent", group=title), g.amount, ev)
            n = fact_count(ctx, mlabel("group_count", group=title), g.count, ev)
            share = ctx.facts.text(mlabel("group_share", group=title), percent(g.share_percent), step=ctx.step_id,
                                   event=ev, raw=f"{g.share_percent}")  # fmt: skip
            result.fact_ids += [f.id, n.id, share.id]
            table.append(f.id)
            line = mt("spending.line", name=title, amount=money(g.amount), count=g.count,
                      share=percent(g.share_percent))  # fmt: skip
            result.summary_lines.append(line)
            result.card_lines.add(line)  # та же строка — столбец графика
            bars.append(ChartBar(key=g.key, bar_label=title, fact_id=f.id, delta_fact_id=share.id))
            if args.group_by == "counterparty":
                # «скинь этим ребятам» после «кому плачу больше всего» — первая строка, о ней и ответ
                result.shown.append(Shown("counterparty", title=title, counterparty_name=g.key, amount=g.amount,
                                          main=g is top))  # fmt: skip
        chart = ViewChart(kind="bars", title_text=mt(f"spending.chart_{args.group_by}", **dates), bars=bars)
    link = analytics_link(a, b, category=cats[0] if len(cats) == 1 else None)
    result.view = _view(ctx, head.id, table, f_total.id if not cats else None, (a, b), chart=chart,
                        link_url=link, link_label=mt("links.analytics"))  # fmt: skip
    result.brief = texts.t("operations.analyze_spending.brief", total=money(rep.total), **dates)
    result.data_for_model = {
        "date_from": a.isoformat(), "date_to": b.isoformat(), "group_by": args.group_by, "total": f"{rep.total:.2f}",
        # получатели уходят модели только метками: названия — данные банка, а не часть запроса
        "groups": [{"key": g.key if args.group_by != "counterparty" else ctx.labeler.register_counterparty(g.key),
                    "amount": f"{g.amount:.2f}", "count": g.count} for g in rep.groups[:10]],
    }  # fmt: skip
    return result


SPENDING = Operation(
    name="analyze_spending",
    catalog_no=37,
    risk=RiskClass.READ,
    input_model=AnalyzeSpendingInput,
    handler=analyze_spending,
    description_for_model=(
        "Расходы за период по категориям (продукты, топливо, поездки, кафе, связь…), получателям, месяцам или "
        "временам года; сравнение двух категорий. Категории ставит банк по коду MCC и правилам. Вызывай на «куда "
        "я трачу больше — на поездки или на продукты», «сколько ушло на топливо с лета», «кому я плачу чаще всего». "
        "Суммы считает банк — сам не складывай."
    ),
    section="accounts",
    wave=2,
    example="Куда я трачу больше — на поездки или на продукты?",
)


# --- больше и меньше обычного -------------------------------------------------------------------------------------
class TrendsInput(OpInput):
    period: str | None = Field(default=None, description="Месяц сравнения словами: «в октябре»; не назван — прошлый")
    category: SpendKey | None = Field(
        default=None, description="Категория, если спросили про одну: «почему выросло топливо» — fuel"
    )


def named_category(text: str | None) -> SpendKey | None:
    """Категория трат, названная в кавычках: «Разбери траты на «Топливо»»."""
    for said in re.findall(r"[«\"“]([^«»\"”]{3,40})[»\"”]", text or ""):
        for key in get_args(SpendKey):
            if category(key).lower() == said.strip().lower():
                return key
    return None


async def _one_trend(ctx: OpContext, result: OpResult, rep: TrendReport, ev: str | None, key: SpendKey) -> OpResult:
    """Одна категория: сколько было и стало, из каких операций сложилось, что нового. Операций нет — так и сказано."""
    name, title = month_name(rep.month), category(key)
    year, number = (int(x) for x in rep.month.split("-"))
    first = date(year, number, 1)
    last = min(ml.add_months(first, 1) - timedelta(days=1), ctx.today)
    accounts, _ = await ctx.gw.tracked("list_accounts")
    rows, before, ev_rows = [], [], ev
    for acc in [x for x in accounts if x.currency is Currency.BYN]:
        txs, ev_rows = await ctx.gw.tracked("list_transactions", acc.id, first, last, direction="debit", limit=500)
        rows += [t for t in txs if ml.spend_key(t) == key]
        old, _ = await ctx.gw.tracked("list_transactions", acc.id, ml.add_months(first, -3), first - timedelta(days=1),
                                      direction="debit", limit=1000)  # fmt: skip
        before += [t for t in old if ml.spend_key(t) == key]
    rows.sort(key=lambda t: (-t.amount, t.booked_at))
    trend = next((t for t in rep.trends if t.key == key), None)
    current = trend.current if trend is not None else ml.q(sum((t.amount for t in rows), Z))
    usual = trend.usual if trend is not None else ml.q(sum((t.amount for t in before), Z) / 3)
    diff = ml.q(abs(current - usual))
    f_cur = fact_money(ctx, mlabel("trend_current", category=title), current, ev)
    f_usual = fact_money(ctx, mlabel("trend_usual", category=title), usual, ev)
    f_diff = fact_money(ctx, mlabel("trend_diff", category=title), diff, ev, calc=True, derived=[f_cur.id, f_usual.id],
                        formula=f"{f_cur.id} − {f_usual.id}")  # fmt: skip
    f_cnt = fact_count(ctx, mlabel("category_count", category=title), len(rows), ev_rows)
    f_old = fact_count(ctx, mlabel("category_count", category=title), len(before), ev_rows)
    f_month = ctx.facts.text(mlabel("trend_month"), name, step=ctx.step_id, event=ev, raw=rep.month)
    result.fact_ids += [f_month.id, f_cur.id, f_usual.id, f_diff.id, f_cnt.id, f_old.id]
    values = {"category": title, "month": name, "current": money(current), "usual": money(usual), "diff": money(diff)}
    if not rows and current <= 0:
        result.summary_lines.append(mt("trends.one_empty" if usual > 0 else "trends.one_never", **values))
    elif usual <= 0:
        result.summary_lines.append(mt("trends.one_new", **values))
    elif diff < D("10.00"):
        result.summary_lines.append(mt("trends.one_same", **values))
    else:
        result.summary_lines.append(mt("trends.one_up" if current > usual else "trends.one_down", **values))
    result.assumptions.append(Assumption(kind="other", text=mt("trends.assumption", month=name)))
    lines: list[str] = []
    for t in rows[:TOP_ROWS]:
        if t.counterparty_name:
            ctx.labeler.label("counterparty", t.counterparty_name)
        f = fact_money(ctx, mlabel("category_spent", category=title), t.amount, ev_rows)
        ctx.facts.date(texts.label("transaction_date"), t.booked_at.date(), step=ctx.step_id, event=ev_rows)
        result.fact_ids.append(f.id)
        payee = _core_name(t.counterparty_name or t.purpose or "")
        lines.append(mt("trends.one_row", date=format_date(t.booked_at.date()), payee=payee, amount=money(t.amount)))
    if rows:
        known = {(t.counterparty_name or "").lower() for t in before}
        fresh = [_core_name(t.counterparty_name) for t in rows
                 if t.counterparty_name and t.counterparty_name.lower() not in known]  # fmt: skip
        result.summary_lines.append(mt("trends.one_count", count=f_cnt.raw, before=f_old.raw))
        if fresh and before and current > usual:
            result.summary_lines.append(mt("trends.one_fresh", payees=", ".join(list(dict.fromkeys(fresh))[:3])))
    bar = ChartBar(key=key, bar_label=title, fact_id=f_cur.id, baseline_fact_id=f_usual.id,
                   tone="up" if current > usual else "down")  # fmt: skip
    chart = ViewChart(kind="trend", title_text=mt("trends.chart", month=name), bars=[bar])
    link = analytics_link(first, last, category=key)
    table = [f_cur.id, f_usual.id]
    result.view = _view(ctx, f_cur.id, table, None, (first, last), chart=chart if current > 0 else None,
                        more_text=lines, link_url=link, link_label=mt("links.analytics"))  # fmt: skip
    result.brief = result.summary_lines[0]
    result.data_for_model = {
        "month": rep.month, "category": key, "current": f"{current:.2f}", "usual": f"{usual:.2f}",
        "count": len(rows), "count_before_three_months": len(before),
    }  # fmt: skip
    return result


async def get_spending_trends(ctx: OpContext, args: TrendsInput) -> OpResult:
    result = OpResult(summary_key="answer", keep_template=True)
    month: date | None = None
    if args.period and args.period.strip():
        from apps.agent.tools.wave2.common import period_of

        period = period_of(ctx, args.period, None, None)
        if period.explicit:
            month = ml.month_start(period.date_from)
    rep, ev = await ctx.gw.tracked("get_spending_trends", month)
    if (key := args.category or named_category(ctx.session.message)) is not None:
        return await _one_trend(ctx, result, rep, ev, key)
    name = month_name(rep.month)
    ups = sorted((t for t in rep.trends if t.direction == "up"), key=lambda t: t.diff, reverse=True)
    downs = sorted((t for t in rep.trends if t.direction == "down"), key=lambda t: t.diff)
    f_month = ctx.facts.text(mlabel("trend_month"), name, step=ctx.step_id, event=ev, raw=rep.month)
    result.fact_ids.append(f_month.id)
    result.assumptions.append(Assumption(kind="other", text=mt("trends.assumption", month=name)))
    bars: list[ChartBar] = []
    table: list[str] = []

    def add(t: object, key: str) -> None:
        title = category(t.key)  # type: ignore[attr-defined]
        f_cur = fact_money(ctx, mlabel("trend_current", category=title), t.current, ev)  # type: ignore[attr-defined]
        f_usual = fact_money(ctx, mlabel("trend_usual", category=title), t.usual, ev)  # type: ignore[attr-defined]
        diff = abs(t.diff)  # type: ignore[attr-defined]
        f_diff = fact_money(ctx, mlabel("trend_diff", category=title), diff, ev, calc=True,
                            derived=[f_cur.id, f_usual.id], formula=f"{f_cur.id} − {f_usual.id}")  # fmt: skip
        result.fact_ids += [f_cur.id, f_usual.id, f_diff.id]
        table.append(f_cur.id)
        pct = t.diff_percent  # type: ignore[attr-defined]
        delta = None
        values = {"category": title, "current": money(t.current), "usual": money(t.usual),  # type: ignore[attr-defined]
                  "diff": money(diff), "month": name}  # fmt: skip
        if pct is None:
            result.summary_lines.append(mt(f"trends.{key}_new", **values))
        else:
            f_pct = fact_count(ctx, mlabel("trend_percent", category=title), abs(int(pct)), ev)
            result.fact_ids.append(f_pct.id)
            delta = f_pct.id
            result.summary_lines.append(mt(f"trends.{key}", percent=abs(int(pct)), **values))
        tone = "up" if t.diff > 0 else "down"  # type: ignore[attr-defined]
        bars.append(ChartBar(key=t.key, bar_label=title, fact_id=f_cur.id, baseline_fact_id=f_usual.id,  # type: ignore[attr-defined]
                             delta_fact_id=delta, tone=tone))  # fmt: skip

    if not ups and not downs:
        result.summary_lines.append(mt("trends.nothing", month=name))
    if ups:
        add(ups[0], "head_up")
        for t in ups[1:4]:
            add(t, "up")
    elif downs:
        result.summary_lines.append(mt("trends.no_growth", month=name))
    for t in downs[:2]:
        add(t, "down")
    head = table[0] if table else f_month.id
    chart = ViewChart(kind="trend", title_text=mt("trends.chart", month=name), bars=bars)
    first = date(*(int(x) for x in rep.month.split("-")), 1)
    link = analytics_link(first, min(ml.add_months(first, 1) - timedelta(days=1), ctx.today))
    result.view = _view(ctx, head if table else None, table, None, None, chart=chart, link_url=link,
                        link_label=mt("links.analytics"))  # fmt: skip
    result.brief = texts.t("operations.get_spending_trends.brief", month=name, count=len(ups))
    result.data_for_model = {
        "month": rep.month,
        "up": [{"category": t.key, "current": f"{t.current:.2f}", "usual": f"{t.usual:.2f}"} for t in ups[:4]],
        "down": [{"category": t.key, "current": f"{t.current:.2f}", "usual": f"{t.usual:.2f}"} for t in downs[:2]],
    }
    return result


TRENDS = Operation(
    name="get_spending_trends",
    catalog_no=38,
    risk=RiskClass.READ,
    input_model=TrendsInput,
    handler=get_spending_trends,
    description_for_model=(
        "На что расходы выросли или упали против среднего за три предыдущих месяца: категория, сумма, разница "
        "в рублях и процентах. Вызывай на «на что я стал тратить больше, чем обычно», «что выросло в октябре». "
        "Сравнение считает банк."
    ),
    section="accounts",
    wave=2,
    example="На что я стал тратить больше, чем обычно?",
)


# --- как сэкономить --------------------------------------------------------------------------------------------------
class SavingsInput(OpInput):
    pass


def _finding_item(ctx: OpContext, result: OpResult, f: object, ev: str | None) -> ViewItem | None:
    """Строка ответа и карточка находки. Числа берутся из расчёта банка (`values`) и становятся фактами."""
    kind, v = f.kind, f.values  # type: ignore[attr-defined]
    year = fact_money(ctx, mlabel(f"saving_{kind}"), f.amount_year, ev)  # type: ignore[attr-defined]
    result.fact_ids.append(year.id)
    values: dict[str, object] = {"year": money(f.amount_year)}  # type: ignore[attr-defined]
    details: list[str] = []  # факты, из которых сложена находка: раскрываются в карточке
    action_label = action_phrase = None

    def m(name: str, label: str) -> str:
        fact = fact_money(ctx, mlabel(label), dec(v[name]), ev)
        result.fact_ids.append(fact.id)
        return money(dec(v[name]))

    def n(name: str, label: str) -> str:
        fact = fact_count(ctx, mlabel(label), int(D(str(v[name]))), ev)
        result.fact_ids.append(fact.id)
        return fact.value

    if kind == "tariff_plan":
        values.update(plan=v["best_plan"], current_plan=v["current_plan"], best=m("best_cost", "plan_best_cost"),
                      current=m("current_cost", "plan_current_cost"), months=n("months", "plan_months"),
                      payments=n("payments", "plan_payments"))  # fmt: skip
        action_label = mt("savings.actions.switch_plan", plan=v["best_plan"])
        action_phrase = mt("savings.phrases.switch_plan", plan=v["best_plan"])
    elif kind == "subscriptions":
        values.update(count=n("count", "subscriptions_count"))
        action_label = mt("savings.actions.review_subscriptions")
        action_phrase = mt("savings.phrases.review_subscriptions")
        for item in v.get("items", [])[:5]:
            name = _core_name(str(item["name"]))
            per_month = fact_money(ctx, mlabel("subscription_amount", name=name), dec(item["amount"]), ev)
            per_year = fact_money(ctx, mlabel("subscription_yearly", name=name), dec(item["yearly"]), ev)
            result.fact_ids += [per_month.id, per_year.id]
            details += [per_month.id, per_year.id]
    elif kind == "category_growth":
        result.fact_ids.append(fact_month(ctx, str(v["month"]), ev))
        values.update(category=category(str(v["category"])), month=month_name(str(v["month"])),
                      current=m("current", "growth_current"), usual=m("usual", "growth_usual"),
                      diff=m("diff", "growth_diff"), percent=n("percent", "growth_percent"))  # fmt: skip
        action_label = mt("savings.actions.review_growth")
        action_phrase = mt("savings.phrases.review_growth", category=values["category"], month=values["month"])
    elif kind == "duplicates":
        values.update(count=n("count", "duplicates_count"))
        action_label = mt("savings.actions.review_duplicates")
        action_phrase = mt("savings.phrases.review_duplicates")
        for item in v.get("items", [])[:3]:
            first, second = date.fromisoformat(item["first"]), date.fromisoformat(item["second"])
            name = _core_name(str(item["name"]))
            ids = [fact_money(ctx, mlabel("duplicate_amount", name=name), dec(item["amount"]), ev).id,
                   fact_date(ctx, mlabel("duplicate_first", name=name), first, ev).id,
                   fact_date(ctx, mlabel("duplicate_second", name=name), second, ev).id]  # fmt: skip
            result.fact_ids += ids
            details += ids
    elif kind == "cash_fees":
        values.update(fees=m("total", "cash_fees_period"), count=n("count", "cash_count"))
        action_label = mt("savings.actions.review_cash")
        action_phrase = mt("savings.phrases.review_cash")
    elif kind == "idle_balance":
        rate = ctx.facts.text(mlabel("deposit_rate"), percent(D(str(v["rate"]))), step=ctx.step_id, event=ev,
                              raw=str(v["rate"]))  # fmt: skip
        result.fact_ids.append(rate.id)
        values.update(min_balance=m("min_balance", "min_balance"), deposit=v["deposit"], rate=rate.value,
                      days=n("days", "idle_days"))  # fmt: skip
        action_label = mt("savings.actions.open_deposit")
        action_phrase = mt("savings.phrases.open_deposit", deposit=v["deposit"])
    elif kind == "missed_cashback":
        values.update(card=v["card"], month=m("net_month", "cashback_net_month"), months=n("months", "cashback_months"))
        action_label = mt("savings.actions.order_card")
        action_phrase = mt("savings.phrases.order_card", card=short_title(str(v["card"])))
    else:
        return None
    line = mt(f"savings.{kind}", **values)
    result.summary_lines.append(line)
    result.card_lines.add(line)  # та же находка — карточка
    return ViewItem(key=kind, title_text=mt(f"savings.titles.{kind}"), fact_id=year.id,
                    kind="once" if kind == "duplicates" else "per_year", detail_fact_ids=details,
                    action_label=action_label, action_text=action_phrase,
                    note_text=mt(f"savings.notes.{kind}", **values))  # fmt: skip


# кнопка находки («Показать списания», «Проверить оплаты») отправляет эту фразу: ответ — одна находка со строками
REVIEWS = {"subscriptions": "review_subscriptions", "duplicates": "review_duplicates", "cash_fees": "review_cash"}


def review_of(message: str) -> str | None:
    """О какой находке фраза с кнопки."""
    said = " ".join((message or "").lower().split()).strip(" .!?")
    return next((kind for kind, key in REVIEWS.items() if said == mt(f"savings.phrases.{key}").lower()), None)


def _finding_rows(ctx: OpContext, result: OpResult, f: object, ev: str | None) -> list[str]:
    """Из чего сложена находка — строками: каждое регулярное списание, каждая пара похожих оплат."""
    lines = []
    for item in f.values.get("items", []):  # type: ignore[attr-defined]
        name = _core_name(str(item["name"]))
        if f.kind == "subscriptions":  # type: ignore[attr-defined]
            facts = [fact_money(ctx, mlabel("subscription_amount", name=name), dec(item["amount"]), ev),
                     fact_money(ctx, mlabel("subscription_yearly", name=name), dec(item["yearly"]), ev)]  # fmt: skip
            lines.append(mt("savings.subscription_line", name=name, amount=money(dec(item["amount"])),
                            yearly=money(dec(item["yearly"]))))  # fmt: skip
        elif f.kind == "duplicates":  # type: ignore[attr-defined]
            first, second = date.fromisoformat(item["first"]), date.fromisoformat(item["second"])
            facts = [fact_money(ctx, mlabel("duplicate_amount", name=name), dec(item["amount"]), ev),
                     fact_date(ctx, mlabel("duplicate_first", name=name), first, ev),
                     fact_date(ctx, mlabel("duplicate_second", name=name), second, ev)]  # fmt: skip
            lines.append(mt("savings.duplicate_line", name=name, amount=money(dec(item["amount"])),
                            first=format_date(first), second=format_date(second)))  # fmt: skip
        else:
            continue
        result.fact_ids += [x.id for x in facts]
    return lines


async def find_savings(ctx: OpContext, args: SavingsInput) -> OpResult:  # noqa: ARG001 — у операции нет аргументов
    result = OpResult(summary_key="answer", keep_template=True)
    rep, ev = await ctx.gw.tracked("get_savings_report")
    dates = {"date_from": format_date(rep.date_from), "date_to": format_date(rep.date_to)}
    result.fact_ids += period_facts(ctx, rep.date_from, rep.date_to, ev)
    findings = sorted(rep.findings, key=lambda f: -f.amount_year)
    only = review_of(ctx.session.message or "")
    one = next((f for f in findings if f.kind == only), None)
    if one is not None:
        _finding_item(ctx, result, one, ev)
        result.summary_lines += _finding_rows(ctx, result, one, ev)
        result.card_lines.clear()  # карточки находки в этом ответе нет: строки — сам ответ
        result.brief = texts.t("operations.find_savings.brief", count=1)
        return result
    if not findings:
        result.summary_lines.append(mt("savings.nothing", **dates))
        result.brief = texts.t("operations.find_savings.brief", count=0)
        result.view = ResponseView(period_text=f"{dates['date_from']}–{dates['date_to']}")
        return result
    f_cnt = fact_count(ctx, mlabel("findings_count"), len(findings), ev)
    result.fact_ids.append(f_cnt.id)
    main = findings[0]
    result.summary_lines.append(
        mt(
            "savings.head_main",
            count=len(findings),
            title=mt(f"savings.titles.{main.kind}"),
            amount=mt("savings.per_year", year=money(main.amount_year))
            if main.kind != "duplicates"
            else money(main.amount_year),
        )  # fmt: skip
    )
    items = [item for f in findings if (item := _finding_item(ctx, result, f, ev)) is not None]
    result.view = _view(ctx, None, [], None, (rep.date_from, rep.date_to), items=items, link_url="/analytics",
                        link_label=mt("links.analytics"))  # fmt: skip
    result.view.note_text = mt("savings.note")
    result.brief = texts.t("operations.find_savings.brief", count=len(findings))
    result.data_for_model = {"findings": [{"kind": f.kind, "amount_year": f"{f.amount_year:.2f}"} for f in findings]}
    return result


SAVINGS = Operation(
    name="find_savings",
    catalog_no=39,
    risk=RiskClass.READ,
    input_model=SavingsInput,
    handler=find_savings,
    description_for_model=(
        "Где клиент переплачивает: пакет услуг дешевле при тех же операциях, регулярные списания, выросшая "
        "категория, похожие на двойные оплаты, комиссии за наличные, свободный остаток и упущенный возврат по "
        "карте. Каждая находка посчитана банком по правилу. Вызывай на «как мне сэкономить», «где я переплачиваю»."
    ),
    section="accounts",
    wave=2,
    example="Как мне сэкономить?",
)


# --- карты с возвратом ------------------------------------------------------------------------------------------------
class CompareCardsInput(OpInput):
    months: Literal[3, 6, 12] = Field(default=6, description="За сколько месяцев брать покупки: 3, 6 или 12")


async def compare_cards(ctx: OpContext, args: CompareCardsInput) -> OpResult:
    result = OpResult(summary_key="answer", keep_template=True)
    rep, ev = await ctx.gw.tracked("get_cashback_report", args.months)
    f_cnt = fact_count(ctx, mlabel("purchases_count"), rep.purchases_count, ev)
    f_sum = fact_money(ctx, mlabel("purchases_total"), rep.purchases_total, ev)
    f_months = fact_count(ctx, mlabel("cashback_months"), rep.months, ev)
    result.fact_ids += [f_cnt.id, f_sum.id, f_months.id]
    note = mt("cards.assumption", count=rep.purchases_count, total=money(rep.purchases_total), months=rep.months)
    result.assumptions.append(Assumption(kind="other", fact_ids=[f_cnt.id, f_sum.id], text=note))
    bars: list[ChartBar] = []
    items: list[ViewItem] = []
    lines: list[str] = []
    table: list[str] = []
    best = rep.offers[0] if rep.offers else None
    for o in rep.offers:
        f_year = fact_money(ctx, mlabel("card_net_year", card=o.product.title), o.net_year, ev)
        f_month = fact_money(ctx, mlabel("card_net_month", card=o.product.title), o.net_month, ev)
        f_back = fact_money(ctx, mlabel("card_cashback", card=o.product.title), o.cashback, ev)
        f_fee = fact_money(ctx, mlabel("card_fee", card=o.product.title), o.fee, ev)
        f_mfee = fact_money(ctx, mlabel("card_monthly_fee", card=o.product.title), o.product.monthly_fee, ev)
        result.fact_ids += [f_year.id, f_month.id, f_back.id, f_fee.id, f_mfee.id]
        table.append(f_year.id)
        details = [f_back.id, f_fee.id]  # из чего сложена выгода: возврат, обслуживание, возврат по категориям
        for line in sorted(o.lines, key=lambda x: x.cashback, reverse=True)[:4]:
            if line.cashback <= 0:
                continue
            title = category(line.key)
            f_line = fact_money(ctx, mlabel("card_line_cashback", category=title), line.cashback, ev)
            f_spend = fact_money(ctx, mlabel("card_line_spend", category=title), line.spend, ev)
            result.fact_ids += [f_line.id, f_spend.id]
            details.append(f_line.id)
        if o.capped_months:
            cap_fact = fact_money(ctx, mlabel("card_cap"), o.product.monthly_cap, ev)
            n_fact = fact_count(ctx, mlabel("card_capped_months"), o.capped_months, ev)
            result.fact_ids += [cap_fact.id, n_fact.id]
            details += [n_fact.id, cap_fact.id]
        if o.below_turnover_months:
            t_fact = fact_money(ctx, mlabel("card_min_turnover"), o.product.min_turnover, ev)
            n_fact = fact_count(ctx, mlabel("card_below_months"), o.below_turnover_months, ev)
            result.fact_ids += [t_fact.id, n_fact.id]
            details += [n_fact.id, t_fact.id]
        is_best = o is best and o.net_year > 0
        if is_best:
            # Текстом и карточкой — только лучшая карта: остальные — на графике, расчёт по всем — на экране «Карты».
            lines.append(mt("cards.line", card=o.product.title, cashback=money(o.cashback), fee=money(o.fee),
                            months=rep.months, year=money(o.net_year)))  # fmt: skip
            items.append(ViewItem(
                key=o.product.id, title_text=o.product.title, fact_id=f_year.id, kind="per_year",
                detail_fact_ids=details, action_label=mt("cards.action"),
                action_text=mt("cards.phrase", card=short_title(o.product.title)),
            ))  # fmt: skip
        bars.append(ChartBar(key=o.product.id, bar_label=o.product.title, fact_id=f_year.id,
                             tone="up" if o.net_year > 0 else "down"))  # fmt: skip
        result.shown.append(Shown("card_product", id=o.product.id, title=o.product.title, amount=o.net_year,
                                  main=is_best))  # fmt: skip
    if best is None:
        result.summary_lines.append(mt("cards.no_products"))
    elif best.net_year > 0:
        result.summary_lines.append(mt("cards.best", card=best.product.title, month=money(best.net_month),
                                       year=money(best.net_year), months=rep.months))  # fmt: skip
    else:
        result.summary_lines.append(mt("cards.none_pays_off"))
    result.summary_lines += lines
    result.card_lines.update(lines)  # те же карты — карточки
    if not rep.reliable:
        result.summary_lines.append(mt("cards.unreliable"))
    head = table[0] if table else None
    chart = ViewChart(kind="bars", title_text=mt("cards.chart", months=rep.months), bars=bars)
    result.view = _view(ctx, head, table, None, (rep.date_from, rep.date_to), chart=chart, items=items,
                        link_url="/cards", link_label=mt("links.cards"))  # fmt: skip
    result.brief = texts.t("operations.compare_cards.brief", card=best.product.title if best else "",
                           year=money(best.net_year) if best else "")  # fmt: skip
    result.data_for_model = {
        "months": rep.months, "reliable": rep.reliable, "best_product_id": best.product.id if best else None,
        "offers": [{"product_id": o.product.id, "title": o.product.title, "net_year": f"{o.net_year:.2f}"}
                   for o in rep.offers],
    }  # fmt: skip
    return result


CARDS = Operation(
    name="compare_cards",
    catalog_no=40,
    risk=RiskClass.READ,
    input_model=CompareCardsInput,
    handler=compare_cards,
    description_for_model=(
        "Какая бизнес-карта с возвратом (кэшбэком) выгоднее при покупках клиента за 3, 6 или 12 месяцев: возврат "
        "по категориям с пределом, минус обслуживание — чистая выгода в месяц и в год. Считает банк. Вызывай на "
        "«какая карта с кэшбэком мне выгоднее», «подбери карту»."
    ),
    section="products",
    wave=2,
    example="Какая карта с кэшбэком мне выгоднее?",
)


# --- кредит: платёж, остаток, график ---------------------------------------------------------------------------------
class LoanInfoInput(OpInput):
    about: Literal["info", "closing", "why_closing", "why_payment"] = Field(
        default="info",
        description="closing — сколько нужно, чтобы закрыть кредит полностью сегодня; why_closing — из чего эта сумма; "
        "why_payment — из чего ближайший платёж; info — всё остальное",
    )


CLOSE_LOAN_RE = re.compile(r"(?<![а-я])(?:закры|погас|погаш|пагас|рассчита|расплат|досрочн)\w*")
CLOSE_SUM_RE = re.compile(r"(?<![а-я])(?:сколько|скока|скок|скольки|кольки|как\w+\s+сумм\w+|почем)(?![а-я])")
NOT_CLOSE_RE = re.compile(r"остал|остан|график|когда|в\s+месяц|сэконом|выгод|досрочн\w+\s+платеж|част[ьи]|\d{2,}")


def asks_closing(message: str | None) -> bool:
    """«Скока выйдет, если закрыть кредит прям сейчас»: спрашивают сумму полного погашения, а не ближайший платёж."""
    low = (message or "").lower().replace("ё", "е")
    return bool(CLOSE_LOAN_RE.search(low) and CLOSE_SUM_RE.search(low)) and not NOT_CLOSE_RE.search(low)


async def _closing(ctx: OpContext, result: OpResult, loan: Loan, ev: str | None, why: bool) -> OpResult:
    """Сколько нужно, чтобы закрыть кредит сегодня: долг и проценты по сегодня называет банк. `why` — из чего сумма."""
    quote, ev_q, given = await ctx.gw.optional("quote_full_repayment", loan.id)
    f_bal = fact_money(ctx, mlabel("loan_balance"), loan.balance, ev)
    result.fact_ids.append(f_bal.id)
    result.data_for_model = {"loan_id": loan.id, "balance": f"{loan.balance:.2f}"}
    if not given or quote is None:
        line = mt("loan.closing_no_interest", balance=money(loan.balance), on=format_date(ctx.today))
        fact_date(ctx, mlabel("full_on"), ctx.today, ev)
        result.summary_lines.append(line)
        result.brief = line
        result.view = _view(ctx, f_bal.id, [f_bal.id], None, None, link_url="/loans", link_label=mt("links.loans"))
        return result
    f_on = fact_date(ctx, mlabel("full_on"), quote.on, ev_q)
    f_int = fact_money(ctx, mlabel("full_interest"), quote.interest, ev_q)
    f_sum = fact_money(ctx, mlabel("full_amount"), quote.amount, ev_q)
    result.fact_ids += [f_sum.id, f_on.id, f_int.id]
    table = [f_bal.id, f_int.id, f_sum.id]
    values = {"amount": money(quote.amount), "on": format_date(quote.on), "balance": money(quote.balance),
              "interest": money(quote.interest)}  # fmt: skip
    if why:
        f_pr = fact_money(ctx, mlabel("loan_principal"), loan.principal, ev)
        f_open = fact_date(ctx, mlabel("loan_opened"), loan.opened_at, ev)
        rate = f"{loan.rate_percent.normalize():f}".replace(".", ",")
        fact_text(ctx, mlabel("loan_rate"), rate, ev)
        result.fact_ids += [f_pr.id, f_open.id]
        result.summary_lines.append(mt("loan.why_closing", principal=money(loan.principal), rate=rate,
                                       opened=format_date(loan.opened_at), **values))  # fmt: skip
        saved = ml.q(loan.interest_left - quote.interest)
        if saved > 0:
            f_left = fact_money(ctx, mlabel("loan_interest_left"), loan.interest_left, ev)
            f_saved = fact_money(ctx, mlabel("early_saved", mode=mt("loan.modes.full")), saved, None, calc=True,
                                 derived=[f_left.id, f_int.id], formula=f"{f_left.id} − {f_int.id}")  # fmt: skip
            result.fact_ids += [f_left.id, f_saved.id]
            result.summary_lines.append(mt("loan.closing_saves", saved=money(saved), left=money(loan.interest_left)))
    else:
        result.summary_lines.append(mt("loan.closing", **values))
    bal, ev_b = await ctx.gw.tracked("get_balance", loan.account_id)
    f_av = fact_money(ctx, texts.label("available"), bal.available, ev_b)
    result.fact_ids.append(f_av.id)
    left = ml.q(bal.available - quote.amount)
    label = mlabel("after_loan_payment") if left >= 0 else texts.label("shortfall")
    formula = f"{f_av.id} − {f_sum.id}" if left >= 0 else f"{f_sum.id} − {f_av.id}"
    f_rest = fact_money(ctx, label, abs(left), None, calc=True, derived=[f_av.id, f_sum.id], formula=formula)
    result.fact_ids.append(f_rest.id)
    key = "loan.closing_enough" if left >= 0 else "loan.closing_short"
    result.summary_lines.append(mt(key, available=money(bal.available), rest=money(abs(left))))
    if loan.next_payment is not None and not why:
        nxt = loan.next_payment
        f_due = fact_date(ctx, mlabel("loan_next_due"), nxt.due, ev)
        f_pay = fact_money(ctx, mlabel("loan_next_payment"), nxt.payment, ev)
        result.fact_ids += [f_due.id, f_pay.id]
        result.summary_lines.append(mt("loan.closing_next", due=format_date(nxt.due), payment=money(nxt.payment)))
    result.view = _view(ctx, f_sum.id, table, f_sum.id, None, link_url="/loans", link_label=mt("links.loans"))
    result.brief = result.summary_lines[0]
    result.data_for_model |= {"full_amount": f"{quote.amount:.2f}", "full_interest": f"{quote.interest:.2f}"}
    return result


def _why_payment(ctx: OpContext, result: OpResult, loan: Loan, ev: str | None) -> OpResult:
    """Из чего ближайший платёж: долг и проценты по графику банка."""
    nxt = loan.next_payment
    assert nxt is not None  # спросили о платеже, который помощник только что назвал
    rate = f"{loan.rate_percent.normalize():f}".replace(".", ",")
    rows = (("loan_next_payment", nxt.payment), ("loan_next_principal", nxt.principal),
            ("loan_next_interest", nxt.interest), ("loan_balance", loan.balance))  # fmt: skip
    facts = [fact_money(ctx, mlabel(key), value, ev) for key, value in rows]
    f_due = fact_date(ctx, mlabel("loan_next_due"), nxt.due, ev)
    fact_text(ctx, mlabel("loan_rate"), rate, ev)
    result.fact_ids += [*(f.id for f in facts), f_due.id]
    line = mt("loan.why_payment", payment=money(nxt.payment), due=format_date(nxt.due), rate=rate,
              principal=money(nxt.principal), interest=money(nxt.interest), balance=money(loan.balance))  # fmt: skip
    result.summary_lines.append(line)
    result.brief = line
    result.view = _view(ctx, facts[0].id, [f.id for f in facts[1:3]], facts[0].id, None, link_url="/loans",
                        link_label=mt("links.loans"))  # fmt: skip
    result.data_for_model = {"loan_id": loan.id, "next_payment": f"{nxt.payment:.2f}"}
    return result


async def get_loan_info(ctx: OpContext, args: LoanInfoInput) -> OpResult:
    result = OpResult(summary_key="answer", keep_template=True)
    loans, ev = await ctx.gw.tracked("list_loans")
    loan = next((x for x in loans if x.status == "active"), None)
    if loan is None:
        result.summary_lines.append(mt("loan.none"))
        result.brief = mt("loan.none")
        return result
    if args.about == "why_payment" and loan.next_payment is not None:
        return _why_payment(ctx, result, loan, ev)
    if args.about in ("closing", "why_closing") or asks_closing(ctx.session.message):
        return await _closing(ctx, result, loan, ev, why=args.about == "why_closing")
    f_bal = fact_money(ctx, mlabel("loan_balance"), loan.balance, ev)
    f_int = fact_money(ctx, mlabel("loan_interest_left"), loan.interest_left, ev)
    f_total = fact_money(ctx, mlabel("loan_total_left"), loan.total_left, ev)
    f_left = fact_count(ctx, mlabel("loan_payments_left"), loan.payments_left, ev)
    table: list[str] = []
    head = f_total
    nxt = loan.next_payment
    if nxt is not None:
        f_due = fact_date(ctx, mlabel("loan_next_due"), nxt.due, ev)
        f_pay = fact_money(ctx, mlabel("loan_next_payment"), nxt.payment, ev)
        f_pr = fact_money(ctx, mlabel("loan_next_principal"), nxt.principal, ev)
        f_in = fact_money(ctx, mlabel("loan_next_interest"), nxt.interest, ev)
        result.fact_ids += [f_due.id, f_pay.id, f_pr.id, f_in.id]
        table += [f_due.id, f_pr.id, f_in.id]
        head = f_pay
        result.summary_lines.append(mt("loan.next", due=format_date(nxt.due), payment=money(nxt.payment),
                                       principal=money(nxt.principal), interest=money(nxt.interest)))  # fmt: skip
        # хватает ли — тем же расчётом, что прогноз: счета к оплате и обязательные платежи до того же дня не забыты
        from apps.agent.tools.wave2.forecast import ENOUGH_RE, outlook

        asked = bool(ENOUGH_RE.search((ctx.session.message or "").lower().replace("ё", "е").replace("і", "и")))
        look = await outlook(ctx, loan.account_id, nxt.due)
        income = ml.q(look.income + look.acquiring)
        f_av = fact_money(ctx, texts.label("available"), look.available, look.events["bal"])
        f_in_all = fact_money(ctx, mlabel("loan_income_before"), income, look.events["out"], calc=True)
        f_obl = fact_money(ctx, mlabel("obligations_before"), look.outgo, look.events["obl"], calc=True)
        after = ml.q(look.balance - nxt.payment)
        result.fact_ids += [f_av.id, f_in_all.id, f_obl.id]
        what = mt("loan.what_waiting" if look.pending else "loan.what")
        values = {"available": money(look.available), "due": format_date(nxt.due), "obligations": money(look.outgo),
                  "income": money(income), "what": what}  # fmt: skip
        formula = f"{f_av.id} + {f_in_all.id} − {f_obl.id} − {f_pay.id}"
        if after >= 0:
            f_after = fact_money(ctx, mlabel("after_loan_payment"), after, None, calc=True,
                                 derived=[f_av.id, f_in_all.id, f_obl.id, f_pay.id], formula=formula)  # fmt: skip
            result.fact_ids.append(f_after.id)
            key = "loan.enough" if look.outgo > 0 or income > 0 else "loan.enough_plain"
            if asked:  # «…и хватит ли денег» — ответ сразу под датой, расчёт — ниже
                result.summary_lines.append(mt("loan.enough_short", after=money(after)))
            result.summary_lines.append(mt(key, after=money(after), **values))
        else:
            f_short = fact_money(ctx, texts.label("shortfall"), -after, None, calc=True,
                                 derived=[f_av.id, f_in_all.id, f_obl.id, f_pay.id],
                                 formula=f"{f_pay.id} + {f_obl.id} − {f_av.id} − {f_in_all.id}")  # fmt: skip
            result.fact_ids.append(f_short.id)
            if asked:
                result.summary_lines.append(mt("loan.not_enough_short", shortfall=money(-after)))
            result.summary_lines.append(mt("loan.not_enough", shortfall=money(-after), **values))
        result.assumptions.append(Assumption(kind="other", text=mt("loan.assumption")))
    result.fact_ids += [f_bal.id, f_int.id, f_total.id, f_left.id]
    table += [f_bal.id, f_int.id, f_total.id]
    last = ""
    if loan.last_due is not None:
        f_last = fact_date(ctx, mlabel("loan_last_due"), loan.last_due, ev)
        result.fact_ids.append(f_last.id)
        table.append(f_last.id)
        last = format_date(loan.last_due)
    left_line = mt("loan.left", total=money(loan.total_left), balance=money(loan.balance),
                   interest=money(loan.interest_left), last=last, count=loan.payments_left)  # fmt: skip
    if re.search(r"остал|долж|сколько\s+ещ", (ctx.session.message or "").lower().replace("ё", "е")):
        result.summary_lines.insert(0, left_line)  # «сколько осталось» — ответ первой строкой
        head = f_total
    else:
        result.summary_lines.append(left_line)
    result.view = _view(ctx, head.id, table, None, None, link_url="/loans", link_label=mt("links.loans"))
    result.brief = texts.t("operations.get_loan_info.brief", total=money(loan.total_left))
    result.data_for_model = {
        "loan_id": loan.id, "balance": f"{loan.balance:.2f}", "total_left": f"{loan.total_left:.2f}",
        "payments_left": loan.payments_left, "min_early": f"{loan.min_early:.2f}",
        "next_due": nxt.due.isoformat() if nxt else None, "next_payment": f"{nxt.payment:.2f}" if nxt else None,
    }  # fmt: skip
    return result


LOAN = Operation(
    name="get_loan_info",
    catalog_no=41,
    risk=RiskClass.READ,
    input_model=LoanInfoInput,
    handler=get_loan_info,
    description_for_model=(
        "Действующий кредит: дата и сумма ближайшего платежа (основной долг и проценты), хватает ли на него "
        "денег с учётом обязательных платежей, сколько осталось выплатить и когда последний платёж. Вызывай на "
        "«когда платёж по кредиту и хватит ли денег», «сколько мне ещё платить по кредиту». «Сколько нужно, чтобы "
        "закрыть кредит сегодня» — about=closing: долг и проценты по сегодня. График считает банк."
    ),
    section="products",
    wave=2,
    example="Когда платёж по кредиту и хватит ли денег?",
)

READ_OPERATIONS = [STATEMENT, SPENDING, TRENDS, SAVINGS, CARDS, LOAN]
