"""Общее для операций банка из ТЗ: счета с остатками, поиск контрагента, платежи, вопрос с вариантами."""

# ruff: noqa: E501  — длинные строки: шаблоны ответов с подстановками

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from apps.agent import texts
from apps.agent.gateway.bank_tz import FOREIGN_ACCOUNT_TITLE
from apps.agent.tools.context import Clarification, OpContext, OpResult, Shown
from apps.common.agent_response import Assumption, Option
from apps.common.bank import Account, BankError, BankErrorCode, Counterparty, Transaction
from apps.common.money import format_date, format_money, parse_amount

HISTORY_FROM = date(2000, 1, 1)  # «за всё время»: у банка из ТЗ история короткая, читаем её целиком
Z = Decimal("0.00")


def T(key: str, **values: Any) -> str:  # noqa: N802 — короткое имя шаблона, как `texts.t`
    return texts.t(f"tz.{key}", **values)


def tail(iban: str, size: int = 4) -> str:
    """Как назвать счёт человеку: последние знаки. Четыре — для своих счетов, восемь — для счетов получателя: у них
    хвосты из четырёх знаков совпадают («…0000»)."""
    return f"…{iban[-size:]}"


def payee_tail(iban: str) -> str:
    return tail(iban, 8)


def gap(result: OpResult, key: str, **values: Any) -> None:
    """Чего в данных банка нет — отдельной строкой в «что предположил и чего не знаю»."""
    result.assumptions.append(Assumption(kind="other", text=T(f"gap.{key}", **values)))


def assume(result: OpResult, key: str, **values: Any) -> None:
    result.assumptions.append(Assumption(kind="other", text=T(f"assume.{key}", **values)))


@dataclass
class Purse:
    """Счёт и что о нём известно: остаток (или его нет в данных) и числится ли счёт за клиентом."""

    acc: Account
    balance: Decimal | None
    event: str | None
    listed: bool

    @property
    def name(self) -> str:
        return tail(self.acc.iban)


async def purses(ctx: OpContext) -> list[Purse]:
    accounts, _ = await ctx.gw.tracked("list_accounts")
    found: list[Purse] = []
    for acc in accounts:
        ctx.labeler.label("iban", acc.iban)
        try:
            bal, ev = await ctx.gw.tracked("get_balance", acc.id)
            value: Decimal | None = bal.available
        except BankError as err:
            if err.code is not BankErrorCode.NOT_FOUND:
                raise
            value, ev = None, None  # по этому счёту остатка в данных банка нет — так и говорим
        found.append(Purse(acc, value, ev, acc.title != FOREIGN_ACCOUNT_TITLE))
    return found


async def payee_book(ctx: OpContext) -> list[Counterparty]:
    found, _ = await ctx.gw.tracked("search_counterparties", "", 100)
    return [m.counterparty for m in found]


async def variants_of(ctx: OpContext, cp: Counterparty) -> list[dict[str, Any]]:
    """Все известные счета контрагента. Банк, у которого счёт у контрагента один, отдаёт его карточку как есть."""
    try:
        found, _ = await ctx.gw.tracked("payee_variants", cp.id)
    except AttributeError:
        found = None
    if found:
        return found
    return [{"counterparty_id": cp.id, "iban": cp.iban, "bank_name": cp.bank_name, "bic": cp.bic, "source": "directory",
             "document_ids": [], "last_paid": cp.last_payment_at, "in_directory": True}]  # fmt: skip


def choose(operation: str, key: str, options: list[Option], **values: Any) -> OpResult:
    question = T(f"ask.{key}.question", **values)
    return OpResult(
        status="clarification",
        brief=question,
        clarification=Clarification(
            topic="counterparty", question=question, reason=T(f"ask.{key}.why", **values), options=options,
            operation=operation,
        ),
    )  # fmt: skip


def call_option(n: int, label: str, operation: str, **args: Any) -> Option:
    """Вариант-кнопка: по нажатию код сам вызывает операцию с этими аргументами."""
    clean = {k: v for k, v in args.items() if v is not None and v != ""}
    return Option(id=f"o{n}", label=label, payload={"action": "call", "operation": operation, "args": clean})


async def resolve_payee(ctx: OpContext, operation: str, counterparty_id: str | None, query: str | None,
                        args: dict[str, Any]) -> Counterparty | OpResult:  # fmt: skip
    """Контрагент по номеру или по словам человека. Не назван или нашлось несколько — варианты кнопками;
    не нашёлся — честно «нет» и те, кто у клиента есть."""
    if counterparty_id:
        cp, _ = await ctx.gw.tracked("get_counterparty", counterparty_id)
        return cp
    book = await payee_book(ctx)

    def options() -> list[Option]:
        return [call_option(i, cp.name, operation, **{**args, "counterparty_id": cp.id, "query": None})
                for i, cp in enumerate(book, start=1)]  # fmt: skip

    said = (query or "").strip()
    if not said:
        if not book:
            return OpResult(summary_lines=[T("payee.none_at_all")], summary_key="answer", keep_template=True,
                            brief=T("payee.none_at_all"))  # fmt: skip
        asked = choose(operation, "payee", options())
        amount = parse_amount(str(args["amount"])) if args.get("amount") else None
        if amount is not None and asked.clarification is not None:
            asked.clarification.question = asked.brief = T("plan.payee_amount", amount=format_money(amount))
        return asked
    matches, _ = await ctx.gw.tracked("search_counterparties", said, 5)
    if len(matches) == 1 and said_differs(said, matches[0].counterparty.name):
        # «Эпсилону», а у клиента «ООО Ипсилон»: похожее — не то же самое, получателя не угадываем (q086, Р-09)
        close = matches[0].counterparty
        picked = [call_option(1, close.name, operation, **{**args, "counterparty_id": close.id, "query": None})]
        asked = choose(operation, "payee_unknown", picked, name=said, names=", ".join(c.name for c in book))
        if asked.clarification is not None:
            asked.clarification.question = asked.brief = T("answer.payee_close", said=said, name=close.name)
        return asked
    if len(matches) == 1:
        return matches[0].counterparty
    if len(matches) > 1:
        picked = [call_option(i, m.counterparty.name, operation, **{**args, "counterparty_id": m.counterparty.id,
                                                                    "query": None})
                  for i, m in enumerate(matches, start=1)]  # fmt: skip
        return choose(operation, "payee_many", picked, name=said)
    if not book:
        line = T("payee.unknown_alone", name=said)
        return OpResult(summary_lines=[line], summary_key="answer", keep_template=True, brief=line)
    asked = choose(operation, "payee_unknown", options(), name=said, names=", ".join(cp.name for cp in book))
    if asked.clarification is not None:
        asked.clarification.question = asked.brief = T("plan.unknown", name=said)
    return asked


async def payments_to(ctx: OpContext, cp: Counterparty, date_from: date, date_to: date) -> list[tuple[Transaction, str | None]]:
    """Исполненные платежи контрагенту со всех счетов клиента, новые первыми. Отбора по контрагенту у банка нет —
    отбирает переходник, поэтому источник один: документы клиента."""
    accounts, _ = await ctx.gw.tracked("list_accounts")
    rows: list[tuple[Transaction, str | None]] = []
    for acc in accounts:
        found, ev = await ctx.gw.tracked("list_transactions", acc.id, date_from, date_to, counterparty_id=cp.id,
                                         direction="debit", limit=200)  # fmt: skip
        rows += [(t, ev) for t in found]
    return sorted(rows, key=lambda r: r[0].booked_at, reverse=True)


async def all_payments(ctx: OpContext, date_from: date, date_to: date) -> list[tuple[Transaction, Account, str | None]]:
    accounts, _ = await ctx.gw.tracked("list_accounts")
    rows: list[tuple[Transaction, Account, str | None]] = []
    for acc in accounts:
        found, ev = await ctx.gw.tracked("list_transactions", acc.id, date_from, date_to, direction="debit", limit=500)
        rows += [(t, acc, ev) for t in found]
    return sorted(rows, key=lambda r: r[0].booked_at, reverse=True)


async def incoming(ctx: OpContext, date_from: date, date_to: date) -> list[tuple[Transaction, Account, str | None]]:
    """Поступления на счета клиента за период (в своём наборе данных они есть), новые первыми."""
    accounts, _ = await ctx.gw.tracked("list_accounts")
    rows: list[tuple[Transaction, Account, str | None]] = []
    for acc in accounts:
        found, ev = await ctx.gw.tracked("list_transactions", acc.id, date_from, date_to, direction="credit", limit=500)
        rows += [(t, acc, ev) for t in found]
    return sorted(rows, key=lambda r: r[0].booked_at, reverse=True)


def doc_no(t: Transaction) -> str:
    """Номер документа строки выписки: у поступления его нет в поле документа — он в номере строки."""
    return t.document_id or (t.id[3:] if t.id.startswith("tx_") else t.id)


def own_of(found: list[Purse], tails: list[str] | None, account_id: str | None = None) -> tuple[list[Purse], list[str]]:
    """Счета, о которых спросили: по хвостам («0020») и по номеру счёта. Второе — названные хвосты, которых у клиента нет.
    Ничего не названо — пусто: значит, все счета."""
    picked = [p for p in found if account_id and p.acc.id == account_id]
    missing: list[str] = []
    for said in tails or []:
        tail_ = str(said).strip()[-4:]
        hit = [p for p in found if p.acc.iban.endswith(tail_)]
        if not hit:
            missing.append(tail_)
        picked += [p for p in hit if p not in picked]
    return picked, missing


def no_account_line(found: list[Purse], missing: list[str]) -> str:
    names = ", ".join(p.name for p in found if p.listed) or "—"
    return T("answer.no_account", said=", …".join(missing), names=names)


LEGAL = frozenset("ооо оао зао одо ип уп чуп чтуп куп руп ао пао".split())


def _stem_of(word: str) -> str:
    base = word.lower().replace("ё", "е")
    for _ in range(2):
        if len(base) > 4 and base[-1] in "аяоеиыуюйь":
            base = base[:-1]
    return base


def said_differs(said: str, name: str) -> bool:
    """Человек назвал получателя не так, как он записан у банка («Эпсилону» — «ООО Ипсилон»), а не просто в другом падеже
    («Гамме» — «ООО Гамма»). Тогда в ответе прямо: «Эпсилона среди ваших контрагентов нет — ближе всего Ипсилон»."""
    import re

    from apps.agent.tools.payee_match import role_alias

    if role_alias(said) or re.search(r"налог|имнс|фсзн|взнос|аренд|связ|интернет|бюджет|соцзащ|инспекц", said.lower()):
        return False  # «налоговой», «арендодателю» — роль получателя, а не его название
    words = [w for w in re.findall(r"[а-яёa-z]{3,}", said.lower()) if w not in LEGAL]
    names = {_stem_of(w) for w in re.findall(r"[а-яёa-z]{3,}", name.lower()) if w not in LEGAL}
    if not words or not names:
        return False
    return not all(any(_stem_of(w).startswith(n[: max(3, len(n) - 1)]) or n.startswith(_stem_of(w)) for n in names) for w in words)


def payment_line(t: Transaction) -> str:
    return T("payments.row", number=t.document_id or "", date=format_date(t.booked_at.date()),
             amount=format_money(t.amount, t.currency))  # fmt: skip


def shown_of(t: Transaction) -> Shown:
    return Shown(kind="transaction", id=t.id, title=t.purpose, counterparty_id=t.counterparty_id,
                 counterparty_name=t.counterparty_name, amount=t.amount, number=t.document_id or "")  # fmt: skip
