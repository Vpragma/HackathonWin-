"""Политики перед платежом (BACKLOG 2.2, Р-13, Р-14, Р-53): чистые функции «поля платежа + данные банка → проверки».

Без модели, без сети, без состояния: всё, что нужно, вызывающий уже прочитал у банка и передал в `PolicyData`.
Каждая проверка даёт `Check` с результатом passed | warning | failed | not_checked. Нет данных — not_checked
с причиной в note, никогда не passed. Деньги — Decimal через `money.q`; числа проверок — факты с источником
policy и формулой.
"""

from __future__ import annotations

import json
import statistics
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any

from apps.agent import texts
from apps.agent.tools.context import FactBook
from apps.common.agent_response import Check
from apps.common.bank import Counterparty, Document, Limits, Precheck, Transaction
from apps.common.bank_wave2 import RULE_STRICTEST
from apps.common.money import format_date, format_money, q

Z = Decimal("0.00")
NEAR_LIMIT = Decimal("0.9")  # «близко к лимиту» — 90 % и больше
TIGHT_BALANCE = Decimal("0.1")  # «впритык» — после платежа остаётся меньше 10 % суммы платежа
REGULAR_MIN = 3  # регулярный платёж — три и больше платежей одной суммы с месячным шагом (Р-14)
REGULAR_WINDOW_DAYS = 3
MONTH_STEP = (25, 35)  # дней между соседними платежами регулярного получателя
PENDING = ("DRAFT", "AWAITING_SIGNATURE")
MOVING = ("SIGNED", "ACCEPTED")  # подписан, но ещё не в выписке
DRAFTS = Path(__file__).with_name("texts_draft.json")


# --- вход ---------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class PaymentIntent:
    """Поля будущего платежа — то, что подпишет человек."""

    amount: Decimal | None
    counterparty_id: str
    from_account_id: str
    currency: str = "BYN"
    payee_iban: str | None = None  # реквизиты из черновика или счёта, если есть
    payee_unp: str | None = None
    document_id: str | None = None  # уже созданный черновик: не дубль сам себе и не складывается в лимит дважды


@dataclass
class PolicyData:
    """Данные банка, уже прочитанные вызывающим. None — банк не ответил или данных нет."""

    today: date
    precheck: Precheck | None = None
    limits: Limits | None = None
    counterparty: Counterparty | None = None
    transactions: list[Transaction] | None = None  # списания со счёта, лучше за 90 дней
    documents: list[Document] | None = None  # документы владельца, включая неподписанные черновики
    unusual_factor: Decimal = Decimal("3")
    duplicate_days: int = 30
    rules: list[dict[str, Any]] | None = None  # details действующих правил assistant_rule
    extra: dict[str, Any] = field(default_factory=dict)


# --- тексты ------------------------------------------------------------------------------------------------------
@lru_cache(maxsize=1)
def _drafts() -> dict[str, Any]:
    return json.loads(DRAFTS.read_text(encoding="utf-8"))


def _t(key: str, **values: Any) -> str:
    if texts.has(key):
        return texts.t(key, **values)
    node: Any = _drafts()
    for part in key.split("."):
        node = node[part]
    return texts.fill(node, **values)


def _label(key: str, **values: Any) -> str:
    return _t(f"fact_labels.{key}", **values)


def money(value: Decimal) -> str:
    return format_money(value)


def _check(code: str, result: str, fact_ids: list[str] | None = None, note: str | None = None,
           variant: str | None = None, **values: Any) -> Check:  # fmt: skip
    key = f"checks.{code}.{variant or result}"
    text = _t(key, **values)
    return Check(code=code, result=result, text=text, note=note, fact_ids=fact_ids or [], source="policy")  # type: ignore[arg-type]


def _not_checked(code: str, note_key: str) -> Check:
    note = _t(f"notes.{note_key}")
    return _check(code, "not_checked", note=note, reason=note)


# --- проверки -----------------------------------------------------------------------------------------------------
def check_amount(intent: PaymentIntent) -> Check:
    if intent.amount is None:
        return _not_checked("amount_positive", "no_amount")
    if intent.amount <= 0:
        return _check("amount_positive", "failed")
    return _check("amount_positive", "passed")


def check_requisites(intent: PaymentIntent, data: PolicyData) -> Check:
    cp = data.counterparty
    if cp is None:
        return _not_checked("requisites_match_directory", "no_counterparty")
    for field_name, value, directory in (("IBAN", intent.payee_iban, cp.iban), ("УНП", intent.payee_unp, cp.unp)):
        if value and directory and value.replace(" ", "").upper() != directory.replace(" ", "").upper():
            return _check("requisites_match_directory", "failed", field=field_name, directory_value=directory,
                          value=value)  # fmt: skip
    return _check("requisites_match_directory", "passed")


def check_balance(intent: PaymentIntent, data: PolicyData, facts: FactBook, step: str | None) -> Check:
    pre = data.precheck
    if pre is None or intent.amount is None:
        return _not_checked("balance_with_fee", "no_precheck")
    f_av = facts.money(_label("policy_available"), pre.available, step=step, event=None, source="policy")
    f_req = facts.money(_label("policy_required"), pre.total_debit, step=step, event=None, source="policy")
    values = {"available": money(pre.available), "required": money(pre.total_debit)}
    if pre.shortfall > 0 or pre.available < pre.total_debit:
        short = q(pre.total_debit - pre.available)
        f_short = facts.money(_label("policy_shortfall"), short, step=step, event=None, source="policy",
                              derived_from=[f_req.id, f_av.id], formula=f"{f_req.id} − {f_av.id}")  # fmt: skip
        return _check("balance_with_fee", "failed", [f_short.id, f_av.id, f_req.id], shortfall=money(short), **values)
    after = q(pre.available - pre.total_debit)
    f_after = facts.money(_label("policy_after"), after, step=step, event=None, source="policy",
                          derived_from=[f_av.id, f_req.id], formula=f"{f_av.id} − {f_req.id}")  # fmt: skip
    if after < q(intent.amount * TIGHT_BALANCE):
        return _check("balance_with_fee", "warning", [f_after.id, f_av.id, f_req.id], balance_after=money(after),
                      **values)  # fmt: skip
    return _check("balance_with_fee", "passed", [f_av.id, f_req.id, f_after.id], **values)


def strictest_rules(rules: list[dict[str, Any]] | None) -> dict[str, Any]:
    """Свести правила клиента: по каждому виду действует самое строгое (RULE_STRICTEST)."""
    out: dict[str, Any] = {}
    for rule in rules or []:
        kind = rule.get("kind")
        how = RULE_STRICTEST.get(kind or "")
        if how is None:
            continue
        if how == "union":
            out.setdefault(kind, set()).add(rule.get("counterparty_id"))
            continue
        value = q(Decimal(str(rule.get("amount"))))
        if kind not in out:
            out[kind] = value
        else:
            out[kind] = max(out[kind], value) if how == "max" else min(out[kind], value)
    return out


def check_client_rules(intent: PaymentIntent, data: PolicyData) -> Check | None:
    if not data.rules:
        return None
    rules = strictest_rules(data.rules)
    amount = intent.amount or Z
    if intent.counterparty_id in rules.get("never_pay_to", set()):
        return _check("client_rules", "failed", rule=_t("rules.never_pay_to"))
    if "max_payment" in rules and amount > rules["max_payment"]:
        return _check("client_rules", "failed", rule=_t("rules.max_payment", limit=money(rules["max_payment"])))
    if "min_balance" in rules:
        if data.precheck is None:
            return _not_checked("client_rules", "no_precheck")
        after = q(data.precheck.available - data.precheck.total_debit)
        if after < rules["min_balance"]:
            return _check("client_rules", "failed", rule=_t("rules.min_balance", limit=money(rules["min_balance"]),
                                                             balance_after=money(after)))  # fmt: skip
    if "ask_above" in rules and amount > rules["ask_above"]:
        return _check("client_rules", "warning", amount=money(amount), limit=money(rules["ask_above"]))
    return _check("client_rules", "passed")


def _pending_amount(intent: PaymentIntent, docs: list[Document], since: date | None = None) -> Decimal:
    """Сумма неподписанных черновиков владельца (кроме этого) — дробление на черновики не обходит лимит."""
    total = Z
    for d in docs:
        if d.id == intent.document_id or d.status.value not in PENDING or d.amount is None:
            continue
        if d.type not in ("payment_order", "budget_payment", "payment_batch", "salary"):
            continue
        if since is not None and d.created_at.date() < since:
            continue
        total += d.amount
    return q(total)


def check_limit_single(intent: PaymentIntent, data: PolicyData, facts: FactBook, step: str | None) -> Check:
    lim = data.limits
    if lim is None or intent.amount is None:
        return _not_checked("limit_single", "no_limits")
    if lim.single_payment_max is None:
        return _check("limit_single", "passed")
    f = facts.money(_label("policy_limit", limit_name=texts.t_or("limit_names.single", "single")),
                    lim.single_payment_max, step=step, event=None, source="policy")  # fmt: skip
    values = {"limit": money(lim.single_payment_max)}
    if intent.amount > lim.single_payment_max:
        return _check("limit_single", "failed", [f.id], **values)
    if intent.amount >= q(lim.single_payment_max * NEAR_LIMIT):
        return _check("limit_single", "warning", [f.id], **values)
    return _check("limit_single", "passed", [f.id], **values)


def _period_limit(code: str, kind: str, limit: Decimal | None, used: Decimal, intent: PaymentIntent,
                  data: PolicyData, facts: FactBook, step: str | None, since: date) -> Check:  # fmt: skip
    if data.documents is None:
        return _not_checked(code, "no_documents")
    if limit is None:
        return _check(code, "passed", limit_left="—")
    name = texts.t_or(f"limit_names.{kind}", kind)
    pending = _pending_amount(intent, data.documents, since)
    f_lim = facts.money(_label("policy_limit", limit_name=name), limit, step=step, event=None, source="policy")
    f_used = facts.money(_label("policy_used", limit_name=name), used, step=step, event=None, source="policy")
    f_pend = facts.money(_label("policy_pending"), pending, step=step, event=None, source="policy")
    total = q(used + pending + (intent.amount or Z))
    left = q(limit - used - pending - (intent.amount or Z))
    f_left = facts.money(_label("policy_left", limit_name=name), left, step=step, event=None, source="policy",
                         derived_from=[f_lim.id, f_used.id, f_pend.id],
                         formula=f"{f_lim.id} − {f_used.id} − {f_pend.id} − сумма платежа")  # fmt: skip
    ids = [f_lim.id, f_used.id, f_pend.id, f_left.id]
    values = {"limit": money(limit), "used": money(q(used + pending)), "limit_left": money(max(left, Z))}
    if total > limit:
        return _check(code, "failed", ids, **values)
    if total >= q(limit * NEAR_LIMIT):
        return _check(code, "warning", ids, **values)
    return _check(code, "passed", ids, **values)


def check_limit_daily(intent: PaymentIntent, data: PolicyData, facts: FactBook, step: str | None) -> Check:
    if data.limits is None or intent.amount is None:
        return _not_checked("limit_daily", "no_limits")
    lim = data.limits
    return _period_limit("limit_daily", "daily", lim.daily_max, lim.daily_used, intent, data, facts, step,
                         since=date.min)  # fmt: skip


def check_limit_monthly(intent: PaymentIntent, data: PolicyData, facts: FactBook, step: str | None) -> Check:
    if data.limits is None or intent.amount is None:
        return _not_checked("limit_monthly", "no_limits")
    lim = data.limits
    return _period_limit("limit_monthly", "monthly", lim.monthly_max, lim.monthly_used, intent, data, facts, step,
                         since=date.min)  # fmt: skip


def _payments_to(intent: PaymentIntent, data: PolicyData) -> list[tuple[date, Decimal, str]]:
    """Прошлые платежи этому получателю: (дата, сумма, номер документа) — из выписки и подписанных документов."""
    out: list[tuple[date, Decimal, str]] = []
    seen_docs: set[str] = set()
    for tr in data.transactions or []:
        if tr.direction == "debit" and tr.counterparty_id == intent.counterparty_id and tr.category != "bank_fee":
            number = ""
            if tr.document_id:
                seen_docs.add(tr.document_id)
                doc = next((d for d in data.documents or [] if d.id == tr.document_id), None)
                number = doc.number if doc else ""
            out.append((tr.booked_at.date(), tr.amount, number))
    for d in data.documents or []:
        if d.id in seen_docs or d.id == intent.document_id or d.status.value not in MOVING or d.amount is None:
            continue
        if d.fields is not None and d.fields.counterparty_id == intent.counterparty_id:
            out.append((d.created_at.date(), d.amount, d.number))
    return sorted(out)


def is_regular(payments: list[tuple[date, Decimal, str]], amount: Decimal) -> bool:
    same = [p for p in payments if p[1] == amount]
    if len(same) < REGULAR_MIN:
        return False
    gaps = [(b[0] - a[0]).days for a, b in zip(same, same[1:], strict=False)]
    monthly = [g for g in gaps if MONTH_STEP[0] <= g <= MONTH_STEP[1]]
    return len(monthly) >= REGULAR_MIN - 1


def check_duplicate(intent: PaymentIntent, data: PolicyData, facts: FactBook, step: str | None) -> Check:
    if data.transactions is None or intent.amount is None:
        return _not_checked("duplicate_30d", "no_transactions")
    payments = _payments_to(intent, data)
    regular = is_regular(payments, intent.amount)
    window = REGULAR_WINDOW_DAYS if regular else data.duplicate_days
    date_from = data.today - timedelta(days=window)
    recent = [p for p in payments if p[1] == intent.amount and date_from <= p[0] <= data.today]
    if recent:
        when, value, number = recent[-1]
        f = facts.money(_label("policy_same_payment", date=format_date(when)), value, step=step, event=None,
                        source="policy")  # fmt: skip
        return _check("duplicate_30d", "warning", [f.id], variant="warning_regular" if regular else "warning",
                      date=format_date(when), amount=money(value), doc_number=number or "—")  # fmt: skip
    this_month = [p for p in payments if p[1] == intent.amount and p[0].replace(day=1) == data.today.replace(day=1)]
    if regular and this_month:
        # аренда раз в месяц окна в три дня не нарушает, но второй раз за тот же месяц — похоже на двойную оплату
        when, value, number = this_month[-1]
        f = facts.money(_label("policy_same_payment", date=format_date(when)), value, step=step, event=None,
                        source="policy")  # fmt: skip
        return _check("duplicate_30d", "warning", [f.id], variant="warning_month",
                      date=format_date(when), amount=money(value), doc_number=number or "—")  # fmt: skip
    return _check("duplicate_30d", "passed", variant="passed_regular" if regular else "passed",
                  date_from=format_date(date_from), amount=money(intent.amount))  # fmt: skip


def check_pending_draft(intent: PaymentIntent, data: PolicyData) -> Check:
    if data.documents is None or intent.amount is None:
        return _not_checked("pending_draft_same", "no_documents")
    for d in data.documents:
        if d.id == intent.document_id or d.status.value not in PENDING or d.fields is None:
            continue
        if d.fields.counterparty_id == intent.counterparty_id and d.amount == intent.amount:
            return _check("pending_draft_same", "warning", doc_number=d.number, amount=money(d.amount))
    return _check("pending_draft_same", "passed")


def check_new_payee(data: PolicyData) -> Check:
    cp = data.counterparty
    if cp is None:
        return _not_checked("new_payee", "no_counterparty")
    if cp.is_new or cp.payments_count == 0:
        return _check("new_payee", "warning")
    return _check("new_payee", "passed", date=format_date(cp.last_payment_at) if cp.last_payment_at else "—")


def check_unusual(intent: PaymentIntent, data: PolicyData, facts: FactBook, step: str | None) -> Check:
    cp = data.counterparty
    if cp is None or intent.amount is None:
        return _not_checked("amount_unusual", "no_counterparty")
    usual = cp.usual_amount
    if usual is None:
        amounts = [p[1] for p in _payments_to(intent, data)] if data.transactions is not None else []
        usual = q(Decimal(statistics.median(amounts))) if amounts else None
    if usual is None or usual <= 0:
        return _not_checked("amount_unusual", "no_history")
    f = facts.money(_label("policy_usual"), usual, step=step, event=None, source="policy")
    values = {"usual": money(usual), "amount": money(intent.amount)}
    if intent.amount > q(usual * data.unusual_factor):
        return _check("amount_unusual", "warning", [f.id], **values)
    return _check("amount_unusual", "passed", [f.id], **values)


# --- точка входа ------------------------------------------------------------------------------------------------
def run_payment_policies(intent: PaymentIntent, data: PolicyData, *, facts: FactBook | None = None,
                         step: str | None = None) -> list[Check]:  # fmt: skip
    """Все проверки платежа в порядке показа. Блокирует черновик любая failed (см. `blocking`)."""
    facts = facts if facts is not None else FactBook()
    checks: list[Check | None] = [
        check_amount(intent),
        check_requisites(intent, data),
        check_balance(intent, data, facts, step),
        check_client_rules(intent, data),
        check_limit_single(intent, data, facts, step),
        check_limit_daily(intent, data, facts, step),
        check_limit_monthly(intent, data, facts, step),
        check_duplicate(intent, data, facts, step),
        check_pending_draft(intent, data),
        check_new_payee(data),
        check_unusual(intent, data, facts, step),
    ]
    return [c for c in checks if c is not None]


def blocking(checks: list[Check]) -> bool:
    """Есть ли проверка, которая не даёт создать черновик."""
    return any(c.result == "failed" for c in checks)


def suspicious(checks: list[Check]) -> bool:
    """Реквизиты не совпали со справочником — документ помечается подозрительным."""
    return any(c.code == "requisites_match_directory" and c.result == "failed" for c in checks)
