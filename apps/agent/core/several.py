"""Несколько платежей в одной фразе: «заплати савицкому олегу 50 за доставку и стройдреву 100 за доски».

Круг проверяющих 3, А2 (самое тяжёлое): вопрос «кому платим?» был об одном платеже, а выбранный получатель подставился в
оба — деньги ушли бы не тому. Поэтому фразу разбирает код, а не модель: у каждого платежа — свой кусок реплики, из него
получатель, сумма и назначение; у счёта — его номер. Неясен получатель — вопрос только о нём, с суммой и «за что»; ответ
относится только к нему, остальные платежи готовятся по своим словам. Кусок не разобрался — обычный путь через модель, а за
ней стоит сторож (`repair`): назначение платежа берётся из куска о его получателе, чужое назначение в документ не попадёт.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from apps.agent import texts
from apps.agent.core import payees, purposes, takeback
from apps.agent.core.references import spoken
from apps.agent.llm.base import ToolCall
from apps.agent.tools.context import Clarification
from apps.agent.tools.ops.counterparty import option_for
from apps.common.agent_response import Option
from apps.common.bank import BankError, Counterparty
from apps.common.money import format_money

if TYPE_CHECKING:
    from apps.agent.core.orchestrator import Orchestrator, Run
    from apps.agent.core.sessions import PendingClarification

NAME = "create_payment_draft"
ANSWERS = frozenset({"counterparty_id", "amount", "purpose", "invoice_id", "invoice_number"})
BY_CODE = ("part_", "code_", "pair_", "resume_", "fix_", "again_")
LIMIT = 6  # больше платежей одной фразой — пакет или модель
# «аплати щета», «оплоти сщет»: просьба оплатить и слово «счёт» с опечатками
PAY_RE = re.compile(
    r"(?<![а-я])(?:[ао]пл[ао]т\w*|зап?л[ао]т\w*|пл[ао]т(?:и|ите|ить)|[ао]плач\w*|[ао]плац\w*|заплац\w*|погас\w*|провед\w*|проплат\w*|закр(?:ой|ыть)\w*|"
    r"перев[еиё]д\w*|перев[еи]сти|перечисл\w*|отправ\w*|с?кин(?:ь|у|уть)\w*|рассчита\w*|пераказ\w*|перавед\w*)(?![а-я])"
)
INVOICE_RE = re.compile(r"(?<![а-я])(?:сч|щ|сщ|шч|щч)[её]т(?!чик)\w*|(?<![а-я])рахун\w*|(?<![а-я])инвойс\w*")
OWN_ACCOUNT_RE = re.compile(r"(?<![а-я])(?:с|со|на)\s+(?:\S+\s+)?(?:сч[её]та|сч[её]т)(?![а-я])")
FOR_RE = re.compile(r"(?<![а-я])за\s+(?!\d)\S")
WHAT_RE = re.compile(r"(?<![а-я])(?:за|по|на)\s+$")
# внутри «за …» до союза, суммы или запятой: «за отчёт и», «за новый отчёт»
WHAT_WORD_RE = re.compile(r"(?<![а-я])за\s+(?!\d)(?:(?!и\s|а\s)[а-я]+\s+){1,4}$")
JOINED_RE = re.compile(r"(?<![а-я])(?:и|а\s+также|плюс|потом|затем|і)(?![а-я])|[,;]")
EACH_RE = re.compile(r"(?<![а-я])(?:по|каждому|кажнаму)\s+$")
JOIN_RE = re.compile(r"[\s,;.]+(?:и|а|да|плюс|также|а\s+также|и\s+ещ[её]|а\s+ещ[её]|потом|затем|і|яшчэ)?\s*$", re.IGNORECASE)
NOT_NOW_RE = re.compile(r"(?<![а-я])(?:кажд\w+\s+(?:месяц|недел|день|\d)|ежемес\w*|регулярн\w*|напомн\w*|если|кали|завтра|послезавтра|отмен\w*|не\s+(?:плат|перевод|отправ|надо|нужно)\w*|зарплат\w*|налог\w*|взнос\w*|фсзн)(?![а-я])")


# служебные слова и глаголы других дел: целиком, а не по началу — «Хватовка» и «Останкино» остаются именами
SERVICE_RE = re.compile(
    r"скажи(?:те)?|скажы(?:це)?|подскажи(?:те)?|падкажы(?:це)?|покажи(?:те)?|пакажы(?:це)?|напиши(?:те)?|пришли(?:те)?|посмотри(?:те)?|глянь(?:те)?|проверь(?:те)?|"
    r"узнай(?:те)?|узнать|напомни(?:те)?|посчитай(?:те)?|сообщи(?:те)?|объясни(?:те)?|сколько|скока|скок|кольки|когда|кали|зачем|почему|чаму|куда|откуда|какой|какая|какие|каким|"
    r"останется|останутся|осталось|остаток|остатка|астанецца|хватит|хватает|хопиць|потом|после|затем|пасля|потым|будет|будут|буде|было|станет|спишется|спишут|уйдет|выйдет|"
    r"потрачу|потратил[аи]?|сегодняшн\w+|вчера|учора|утром|вечером|побыстрее|быстро|хорошо|ладно|отлично|остальн\w+|вместе|сначала|сперва|отдельно|обоим|обеим|каждому|каждой"
)


@dataclass
class Piece:
    """Один платёж фразы: свой кусок реплики, кого можно понять, сумма и за что."""

    text: str
    cps: tuple[Counterparty, ...]
    said: str
    amount: Decimal | None = None
    purpose: str = ""
    sure: bool = True


def _clean(text: str) -> str:
    out = text
    while (cut := JOIN_RE.sub("", out)) != out:
        out = cut
    return out.strip()


def _bounds(text: str, starts: list[int], ends: list[int]) -> list[str]:
    """Куски реплики: назначение после получателя («Ковалёву 50 за воду») или перед ним («за воду Ковалёву 50»)."""
    head, tail = text[: starts[0]], text[ends[-1] :]
    before = bool(FOR_RE.search(spoken(head))) and not FOR_RE.search(spoken(tail))
    if before:
        edges = [0, *ends[:-1], len(text)]
        return [_clean(text[a:b]) for a, b in zip(edges, edges[1:], strict=False)]
    edges = [*starts, len(text)]
    return [_clean(text[a:b]) for a, b in zip(edges, edges[1:], strict=False)]


async def _by_part(
    run: Run, text: str, rows: list[payees.Mention], book: list[Counterparty], named: list[payees.Mention]
) -> list[payees.Mention]:
    """«20 пчёлке за отчёт»: получатель назван частью имени («Пчёлка-Учёт»). Слово не из «за …», не из имён рядом и не слово
    просьбы ищем в справочнике банка; нашёлся ровно один — это он. Иначе его платёж потерялся бы, а имя стало назначением."""
    from apps.agent.core import expected

    # имя, которое взяли назад («ковалёву, то есть савицкому олегу»), по части второй раз не ищем
    busy = [(m.start, m.end) for m in (*rows, *named)]
    out, looked = list(rows), 0
    for t in payees.tokens(text):
        before = spoken(text[: t.start])
        if len(t.text) < 4 or any(a <= t.start < b for a, b in busy) or expected._NOT_NAME_RE.match(t.text):  # noqa: SLF001
            continue
        if SERVICE_RE.fullmatch(spoken(t.text)):
            continue  # «скажи», «сколько», «останется» — не имена: банк о них не спрашиваем
        if PAY_RE.fullmatch(spoken(t.text)) or INVOICE_RE.search(spoken(t.text)) or WHAT_RE.search(before) or WHAT_WORD_RE.search(before):
            continue
        if looked >= 6:
            break
        looked += 1
        hits = {m.counterparty.id for m in await run.gw.search_counterparties(text[t.start : t.end]) if m.score >= 0.85}
        hits -= {c.id for m in out for c in m.cps}
        cps = tuple(c for c in book if c.id in hits)
        if len(cps) == 1:
            out.append(payees.Mention(cps=cps, start=t.start, end=t.end, level=3))
    return sorted(out, key=lambda m: m.start)


async def pieces(run: Run, text: str) -> list[Piece]:
    """Платежи фразы по порядку. Меньше двух получателей или куски не складываются — пусто."""
    from apps.agent.core import expected

    book = await payees.book(run)
    named = payees.mentions(text, book)
    found = sorted(takeback.names(text, named, book), key=lambda m: m.start)
    rows = []
    for m in found:
        if WHAT_RE.search(spoken(text[: m.start])):
            continue  # «за бинты» — за что платят, а не «БинтСнаб»
        if rows and {c.id for c in rows[-1].cps} == {c.id for c in m.cps}:
            continue  # имя и его уточнение рядом: «стройдреву (ООО „Стройдрев“)»
        rows.append(m)
    if len(rows) < LIMIT and (joined := JOINED_RE.search(spoken(text))) is not None:
        rows = await _by_part(run, text, rows, book, named) if joined else rows
        rows = sorted(takeback.names(text, rows, book), key=lambda m: m.start)  # «пчёлке, точнее савицкому олегу, 350»
    if not 2 <= len(rows) <= LIMIT or len({tuple(sorted(c.id for c in m.cps)) for m in rows}) != len(rows):
        return []
    amounts = expected._amount_spans(text)  # noqa: SLF001 — тот же разбор сумм, что у одного платежа
    marks = sorted([(m.start, "p", m) for m in rows] + [(a, "a", (a, b, v)) for a, b, v in amounts], key=lambda x: x[0])
    kinds = "".join(k for _, k, _ in marks)
    values: list[Decimal | None]
    if re.fullmatch(r"(?:pa)+", kinds):
        starts = [m.start for m in rows]
        ends = [amounts[i][1] for i in range(len(rows))]
        values = [v for _, _, v in amounts]
    elif re.fullmatch(r"(?:ap)+", kinds):
        starts = [a for a, _, _ in amounts]
        ends = [m.end for m in rows]
        values = [v for _, _, v in amounts]
    elif len(amounts) == 1 and EACH_RE.search(spoken(text[: amounts[0][0]])):
        starts, ends = [m.start for m in rows], [m.end for m in rows]
        values = [amounts[0][2]] * len(rows)  # «Ковалёву и Савицкому по 50»
    elif re.fullmatch(r"(?:pa?)+", kinds):
        starts, ends, values, n = [], [], [], 0
        for i, (at, kind, x) in enumerate(marks):
            if kind != "p":
                continue
            after = marks[i + 1] if i + 1 < len(marks) and marks[i + 1][1] == "a" else None
            starts.append(at)
            ends.append(after[2][1] if after else x.end)
            values.append(after[2][2] if after else None)
            n += 1
    else:
        return []
    parts = _bounds(text, starts, ends)
    out = []
    for m, value, part in zip(rows, values, parts, strict=True):
        name = m.one.name if m.one is not None else payees.said_of(text, m)
        out.append(Piece(text=part, cps=tuple(m.cps), said=payees.said_of(text, m), amount=value,
                         purpose=_purpose(part, name), sure=payees.sure(text, m)))  # fmt: skip
    if len(amounts) == 1 and len({p.purpose for p in out}) > 1 and not any(p.purpose for p in out[:-1]):
        for p in out[:-1]:  # «Ковалёву и Савицкому по 50 за доставку»: за что — общее
            p.purpose = out[-1].purpose
            p.text = f"{p.text} за {p.purpose}"
    return out


def _purpose(part: str, payee: str) -> str:
    if not FOR_RE.search(spoken(part)):
        return ""
    words = purposes.from_words([part], payee)
    return _clean(words)


async def _candidates(run: Run, piece: Piece) -> list[Counterparty]:
    """Кого спросить: однофамильцы, двойник названия или имя с опечаткой. Понятен один — пусто."""
    from apps.agent.core import expected

    book = await payees.book(run)
    if len(piece.cps) != 1:
        return list(piece.cps)
    cp = piece.cps[0]
    if cp.id in expected._said_unp(piece.text, book) or payees.exact_said(piece.text, cp):  # noqa: SLF001
        return []
    twins = [c for c in book if c.id != cp.id and payees.twins(cp, [c])]
    if twins:
        return [cp, *twins]
    return [] if piece.sure else [cp]


async def _unpaid(run: Run, cp: Counterparty) -> list[Any]:
    rows = await run.gw.list_invoices("incoming", status="unpaid", counterparty_id=cp.id)
    return sorted((i for i in rows if i.counterparty_id == cp.id and "suspicious_content" not in i.flags), key=lambda i: (i.due_date, i.id))


async def plan(orch: Orchestrator, run: Run) -> bool:
    """Фраза о нескольких платежах разобрана: вызовы или вопрос поставил код. Не такая фраза — False."""
    from apps.agent.core import expected
    from apps.agent.tools.ops.payment import foreign_amount

    text, low = run.message, spoken(run.message)
    if run.qa or run.view.attachment is not None or "?" in text or run.view.unsure_amount is not None:
        return False
    if NOT_NOW_RE.search(low) or expected.COND_RE.search(low) or expected.ABOUT_SUM_RE.search(low):
        return False
    if foreign_amount(text) is not None or len(low) > 400 or run.request.channel == "mcp":
        return False
    try:
        rows = await pieces(run, text)
        if len(rows) < 2:
            return False
        if not PAY_RE.search(low) and not all(p.amount is not None and p.purpose for p in rows):
            return False  # без глагола — только когда у каждого и сумма, и за что: «теплодому 50 за воду и нить-связи 20 за инет»
        by_invoice = bool(INVOICE_RE.search(OWN_ACCOUNT_RE.sub(" ", low))) and all(p.amount is None for p in rows)
        if not by_invoice and all(p.amount is None for p in rows) and not PAY_RE.search(low):
            return False
        items, notes = [], []
        for p in rows:
            who = await _candidates(run, p)
            if by_invoice:
                added = await _invoice_items(run, p, who)
                if not added:
                    notes.append(texts.t("several.no_invoices", counterparty=p.cps[0].name))
                items += added
                continue
            args: dict[str, Any] = {}
            if p.amount is not None:
                args["amount"] = f"{p.amount:.2f}"
            if p.purpose:
                args["purpose"] = expected.purpose_text(p.purpose)
            if not who:
                args["counterparty_id"] = p.cps[0].id
            items.append({"args": args, "who": [c.id for c in who], "what": _what(p), "said": p.said, "text": p.text})
    except BankError:
        return False
    if not items:
        return False
    run.allowed_drafts |= {NAME}
    run.summary_notes = notes
    run.log.emit("verification", "system", result_brief=f"платежей в фразе: {len(items)}; у каждого свой кусок, модель не нужна")
    await go(run, items)
    return True


async def _invoice_items(run: Run, p: Piece, who: list[Counterparty]) -> list[dict[str, Any]]:
    """«Оплати счета Стеклодекора и ЛакКраски»: у каждого — его неоплаченные счета, назначение — по счёту."""
    out = []
    for cp in who or list(p.cps):
        for inv in (await _unpaid(run, cp))[:3]:
            what = texts.t("several.invoice", invoice_number=inv.number, amount=format_money(inv.amount - inv.paid_amount))
            args = {"counterparty_id": cp.id, "invoice_number": inv.number}
            out.append({"args": args, "who": [], "what": what, "said": p.said, "text": p.text, "choice": cp.id if who else ""})
    chosen = {x["choice"] for x in out if x["choice"]}
    if len(chosen) > 1:
        # двойники, и счета есть у обоих: чей оплатить — вопрос
        what = texts.t("several.invoice_of", said=p.said)
        return [{"args": {}, "who": [c.id for c in who], "what": what, "said": p.said, "text": p.text, "invoices": out}]
    return out


def _what(p: Piece) -> str:
    amount = format_money(p.amount) if p.amount is not None else ""
    if amount and p.purpose:
        return texts.t("several.what", amount=amount, purpose=p.purpose)
    return amount or (texts.t("several.what_for", purpose=p.purpose) if p.purpose else p.said)


async def go(run: Run, items: list[dict[str, Any]]) -> None:
    """Поставить вызовы по порядку или задать вопрос о первом неясном получателе — только о нём."""
    at = next((i for i, x in enumerate(items) if x["who"]), None)
    if at is None:
        # без суммы операция спросит сама: такие — последними, чтобы остальные платежи фразы были готовы
        ready = sorted(items, key=lambda x: (not (x["args"].get("amount") or x["args"].get("invoice_number")),
                                             not (x["args"].get("purpose") or x["args"].get("invoice_number"))))  # fmt: skip
        run.code_calls = [ToolCall(id=f"part_{run.turn}_{n}", name=NAME, arguments=dict(x["args"])) for n, x in enumerate(ready)]
        run.part_text = {f"part_{run.turn}_{n}": x.get("text") or "" for n, x in enumerate(ready)}
        run.allowed_drafts |= {NAME}
        return
    item = items[at]
    book = {c.id: c for c in await payees.book(run)}
    cps = [book[i] for i in item["who"] if i in book]
    for c in cps:
        run.session.labeler.register_counterparty(c.name, c.unp, c.iban)
    options = [option_for(c, n) for n, c in enumerate(cps, start=1)]
    options.append(Option(id="other", label=texts.t("clarify.other"), payload={"action": "other"}))
    run.plan_items, run.plan_at = items, at
    run.clarify_call = ToolCall(id=f"part_{run.turn}", name=NAME, arguments=dict(item["args"]))
    if item["args"].get("amount"):
        run.facts.money(texts.label("amount"), Decimal(item["args"]["amount"]), step=None, event=None, source="user")
    run.clarification = Clarification(
        topic="counterparty", question=texts.t("several.who", what=item["what"], said=item["said"]), reason=texts.t("several.why"),
        options=options, operation=NAME,
    )  # fmt: skip


def is_part(call: ToolCall) -> bool:
    return call.id.startswith("part_")


def from_model(call: ToolCall) -> bool:
    return not call.id.startswith(BY_CODE)


def keep_rest(run: Run, asked: ToolCall, rest: list[ToolCall]) -> None:
    """Операция спросила об одном платеже («за что?»): его кусок и остальные платежи фразы ждут ответа и не теряются."""
    run.plan_items = [
        {"args": dict(c.arguments), "who": [], "what": "", "said": "", "text": run.part_text.get(c.id, "")}
        for c in (asked, *rest)
        if is_part(c)
    ]
    run.plan_at = -1
    cp = next((c for c in run.book or [] if c.id == asked.arguments.get("counterparty_id")), None)
    if run.clarification is not None and cp is not None and cp.name not in run.clarification.question:
        # «Что написать в назначении платежа?» — в каком из них: сумма и получатель названы в самом вопросе
        amount = asked.arguments.get("amount")
        who = texts.t("several.payment", amount=format_money(Decimal(str(amount))), counterparty=cp.name) if amount else cp.name
        run.clarification.question = texts.t("several.about", payment=who, question=run.clarification.question)


@contextmanager
def own_answer(run: Run, call: ToolCall) -> Iterator[None]:
    """Пока идёт вызов одного платежа фразы, операция видит только его ответы: выбранный получатель или назначение
    соседнему платежу не достаются."""
    if not is_part(call):
        yield
        return
    view, piece = run.view, run.part_text.get(call.id) or ""
    kept, message, human = view.resolved, view.message, view.human_messages
    view.resolved = dict(run.part_resolved.get(call.id) or {})
    if piece:
        view.message, view.human_messages = piece, piece.split("\n")  # «за что» — только из своего куска фразы
    try:
        yield
    finally:
        view.resolved, view.message, view.human_messages = kept, message, human


async def answered(run: Run, pending: PendingClarification, payload: dict[str, Any]) -> None:
    """Ответ на вопрос об одном платеже фразы: получатель — ему, остальным платежам — ничего чужого."""
    items = deepcopy(pending.plan or [])
    if pending.plan_at < 0:
        run.code_calls = [ToolCall(id=f"part_{run.turn}_{n}", name=NAME, arguments=dict(x["args"])) for n, x in enumerate(items)]
        run.part_resolved = {f"part_{run.turn}_0": dict(run.view.resolved)}
        run.part_text = {f"part_{run.turn}_{n}": x.get("text") or "" for n, x in enumerate(items)}
        if run.qa and run.part_text.get(f"part_{run.turn}_0"):
            run.part_text[f"part_{run.turn}_0"] += "\n" + run.qa[-1][1]  # ответ — слова человека об этом платеже
        run.resume_call = None
        run.allowed_drafts |= {NAME}
        return
    item = items[pending.plan_at]
    chosen = str(payload.get("counterparty_id") or "")
    run.resume_call, run.code_calls = None, []
    for key in ANSWERS:
        run.view.resolved.pop(key, None)
        pending.resolved.pop(key, None)
    if chosen:
        item["who"] = []
        if item.get("invoices"):
            mine = [x for x in item["invoices"] if x["args"]["counterparty_id"] == chosen]
            items[pending.plan_at : pending.plan_at + 1] = mine
        else:
            item["args"]["counterparty_id"] = chosen
            for key in ("amount", "purpose"):
                if payload.get(key):
                    item["args"][key] = str(payload[key])
    await go(run, items)


# --- сторож за моделью ------------------------------------------------------------------------------------------------
async def repair(run: Run, args: dict[str, Any]) -> str:
    """Вызов платежа от модели, когда в фразе несколько получателей: его назначение и сумма — из куска о нём. Возвращает,
    что исправлено (для журнала); пусто — исправлять нечего."""
    text = run.message
    try:
        rows = await pieces(run, text)
        book = await payees.book(run)
    except BankError:
        return ""
    if len(rows) < 2:
        return ""
    raw = str(args.get("counterparty_id") or "")
    known = run.session.known_counterparties.get(raw)
    cp_id = known[0].id if known is not None else run.session.labeler.unmask_text(raw)
    if all(c.id != cp_id for c in book):
        return ""
    mine = [p for p in rows if any(c.id == cp_id for c in p.cps)]
    if len(mine) != 1:
        return ""
    from apps.agent.core import expected

    piece, fixed = mine[0], []
    if piece.amount is not None and args.get("amount") not in (None, "") and str(args["amount"]).replace(" ", "").replace(",", ".") != f"{piece.amount:.2f}":
        if Decimal(re.sub(r"[^\d.]", "", str(args["amount"]).replace(",", ".")) or "0") != piece.amount:
            args["amount"] = f"{piece.amount:.2f}"
            fixed.append("сумма")
    own = expected.purpose_text(piece.purpose) if piece.purpose else ""
    others = {spoken(p.purpose) for p in rows if p is not piece and p.purpose}
    said = spoken(str(args.get("purpose") or ""))
    if own and spoken(piece.purpose) not in said:
        args["purpose"] = own
        fixed.append("назначение")
    elif not own and said and any(o and o in said for o in others):
        args.pop("purpose", None)  # назначение соседнего платежа: свой кусок его не назвал
        fixed.append("чужое назначение")
    return ", ".join(fixed)
