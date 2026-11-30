"""Банк А, вторая волна (контракт 2.0, `apps/common/bank_wave2.py`, CONTRACTS.md раздел 9).

Две половины:
- `prepare` — разбор черновика любого типа, кроме платежа контрагенту: details проверяются схемой
  (`validate_details`, лишнее поле — отказ), ссылки — только на свои объекты, деньги считает банк
  (курс и вторая сумма конвертации, итог пакета и выплат, комиссия);
- `execute` — что делает банк после подтверждения человеком: переводы, конвертация, выплаты, депозит,
  расписание, шаблон, пакет, карта, новый контрагент, исходящий счёт, заявки.

Ядро (`core.py`) зовёт их под своим замком.
"""

from __future__ import annotations

import re
import secrets
import unicodedata
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError

from apps.common.bank import BankError, BankErrorCode, DocumentDraftInput
from apps.common.bank_wave2 import validate_details
from apps.common.money import q
from apps.common.moneylogic import deposit_income
from apps.mockbank import requisites as rq
from apps.mockbank.seed import (
    Account,
    Counterparty,
    Deposit,
    Document,
    Invoice,
    PaymentSchedule,
    PaymentTemplate,
    StatusChange,
    Transaction,
    add_months,
    next_business_day,
    on_day,
)

if TYPE_CHECKING:
    from apps.mockbank.core import BankCore

D = Decimal
E = BankErrorCode
# Типы, которые двигают деньги: при исполнении банк проверяет остаток с комиссией.
MONEY_TYPES = frozenset({"own_transfer", "deposit_order", "fx_order", "salary", "payment_batch", "loan_repayment"})
# Типы, на которые действуют лимиты платежей.
LIMITED_TYPES = frozenset({"payment_order", "budget_payment", "payment_batch", "salary"})


@dataclass
class Prepared:
    """Что банк насчитал по черновику: суммы, комиссия, получатель и details в каноническом виде."""

    src: Account | None
    dst: Account | None
    amount: Decimal
    currency: str
    fee: Decimal
    details: dict[str, Any]
    payee: tuple[str, str, str, str] = ("", "", "", "")  # имя, УНП, IBAN, БИК
    counterparty_id: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


def bad(field_: str, reason: str, message: str) -> BankError:
    return BankError(E.INVALID_REQUISITES, message, field=field_, details={"reason": reason})


def checked_details(doc_type: str, details: dict[str, Any]) -> dict[str, Any]:
    try:
        return validate_details(doc_type, details)
    except ValidationError as exc:
        first = exc.errors()[0]
        loc = ".".join(str(x) for x in first.get("loc", ()))
        reason = {"extra_forbidden": "unexpected_field", "missing": "required"}.get(first.get("type", ""), "format")
        raise bad(f"details.{loc}" if loc else "details", reason, "Поля документа не по схеме") from exc
    except ValueError as exc:
        raise bad("details", "unexpected_field", str(exc)) from exc


def _need_src(core: BankCore, client_id: str, draft: DocumentDraftInput) -> Account:
    if not draft.from_account_id:
        raise bad("from_account_id", "required", "Не указан счёт списания")
    return core.account(client_id, draft.from_account_id)


def _need_amount(draft: DocumentDraftInput) -> Decimal:
    if draft.amount is None:
        raise bad("amount", "required", "Не указана сумма")
    return q(draft.amount)


def _no_dst(draft: DocumentDraftInput) -> None:
    if draft.to_account_id:
        raise bad("to_account_id", "unexpected_field", "Счёт зачисления для этого документа не указывается")


def _same_currency(draft: DocumentDraftInput, acc: Account) -> None:
    if draft.currency.value != acc.currency:
        raise bad("currency", "currency_mismatch", "Валюта не совпадает с валютой счёта")


def _cp_payee(cp: Counterparty) -> tuple[str, str, str, str]:
    return cp.name, cp.unp, cp.iban, cp.bic


def _own_card(core: BankCore, client_id: str) -> Counterparty:
    client = core.client(client_id)
    for cp in core.data.counterparties:
        if cp.client_id == client_id and cp.kind == "person" and cp.unp == client.unp:
            return cp
    raise BankError(E.NOT_FOUND, "Личная карта не найдена", details={"entity": "counterparty"})


def _own(core: BankCore, kind: str, entity: str, client_id: str, obj_id: str) -> Any:
    for obj in getattr(core.data, kind):
        if obj.id == obj_id and getattr(obj, "client_id", client_id) == client_id:
            return obj
    raise BankError(E.NOT_FOUND, "Объект не найден", details={"entity": entity})


def payment_fee(core: BankCore, cp: Counterparty, amount: Decimal, client_id: str) -> tuple[str, Decimal]:
    client = core.client(client_id)
    personal = cp.kind == "person" and cp.unp == client.unp
    doc_type = "budget_payment" if cp.kind == "budget" else "payment_order"
    return core.fee(client_id, doc_type, cp.bic == core.self_bic(), amount, personal=personal)


# --- разбор черновика -------------------------------------------------------------------------------------
def prepare(core: BankCore, client_id: str, draft: DocumentDraftInput) -> Prepared:
    details = checked_details(draft.type, draft.details)
    handler = PREPARE.get(draft.type)
    if handler is None:  # "other": без details, без денег
        if draft.amount is not None:
            raise bad("amount", "unexpected_field", "У документа этого типа нет суммы")
        return Prepared(None, None, D("0.00"), draft.currency.value, D("0.00"), details)
    return handler(core, client_id, draft, details)


def _own_transfer(core: BankCore, client_id: str, draft: DocumentDraftInput, details: dict) -> Prepared:
    src, amount = _need_src(core, client_id, draft), _need_amount(draft)
    _same_currency(draft, src)
    client = core.client(client_id)
    if details.get("kind") == "personal_income":
        _no_dst(draft)
        card = _own_card(core, client_id)
        _, fee = core.fee(client_id, "own_transfer", True, amount, personal=True)
        return Prepared(src, None, amount, src.currency, fee, details, _cp_payee(card), card.id)
    if not draft.to_account_id:
        raise bad("to_account_id", "required", "Не указан счёт зачисления")
    dst = core.account(client_id, draft.to_account_id)  # чужой счёт — NOT_FOUND
    if dst.id == src.id:
        raise bad("to_account_id", "same_account", "Счёт зачисления совпадает со счётом списания")
    if dst.currency != src.currency:
        raise bad("to_account_id", "currency_mismatch", "Валюта счёта зачисления другая — нужна конвертация")
    return Prepared(src, dst, amount, src.currency, D("0.00"), details,
                    (client.full_name, client.unp, dst.iban, core.self_bic()))  # fmt: skip


def _fx_order(core: BankCore, client_id: str, draft: DocumentDraftInput, details: dict) -> Prepared:
    src, amount = _need_src(core, client_id, draft), _need_amount(draft)
    if not draft.to_account_id:
        raise bad("to_account_id", "required", "Не указан счёт зачисления")
    dst = core.account(client_id, draft.to_account_id)
    if src.currency == dst.currency or "BYN" not in (src.currency, dst.currency):
        raise bad("to_account_id", "currency_pair", "Конвертация — между счётом в BYN и валютным счётом")
    foreign = dst.currency if src.currency == "BYN" else src.currency
    rate_row = next((r for r in core.data.fx_rates if r.currency == foreign), None)
    if rate_row is None:
        raise bad("currency", "currency_unsupported", "Банк не проводит конвертацию в этой валюте")
    side = details.get("amount_side", "buy")
    expected = dst.currency if side == "buy" else src.currency
    if draft.currency.value != expected:
        raise bad("currency", "currency_mismatch", "Валюта суммы не совпадает со стороной сделки")
    client_buys_foreign = src.currency == "BYN"
    rate = rate_row.sell if client_buys_foreign else rate_row.buy  # банк продаёт валюту по sell, покупает по buy
    if client_buys_foreign:
        buy_amt, sell_amt = (amount, q(amount * rate)) if side == "buy" else (q(amount / rate), amount)
    else:
        sell_amt, buy_amt = (amount, q(amount * rate)) if side == "sell" else (q(amount / rate), amount)
    details = {**details, "rate": format(rate, "f"), "rate_kind": "sell" if client_buys_foreign else "buy",
               "sell_amount": f"{sell_amt:.2f}", "sell_currency": src.currency,
               "buy_amount": f"{buy_amt:.2f}", "buy_currency": dst.currency}  # fmt: skip
    client = core.client(client_id)
    return Prepared(src, dst, sell_amt, src.currency, D("0.00"), details,
                    (client.full_name, client.unp, dst.iban, core.self_bic()))  # fmt: skip


def _salary(core: BankCore, client_id: str, draft: DocumentDraftInput, details: dict) -> Prepared:
    src, amount = _need_src(core, client_id, draft), _need_amount(draft)
    _same_currency(draft, src)
    _no_dst(draft)
    total = D("0.00")
    for i, item in enumerate(details["items"]):
        _own(core, "employees", "employee", client_id, item["employee_id"])
        total += D(item["amount"])
        details["items"][i]["amount"] = f"{D(item['amount']):.2f}"
    if q(total) != amount:
        raise bad("amount", "total_mismatch", "Сумма документа не равна сумме выплат по строкам")
    details = {**details, "count": len(details["items"])}
    _, fee = core.fee(client_id, "salary", True, amount)
    return Prepared(src, None, amount, src.currency, fee, details)


def _deposit_order(core: BankCore, client_id: str, draft: DocumentDraftInput, details: dict) -> Prepared:
    src, amount = _need_src(core, client_id, draft), _need_amount(draft)
    _no_dst(draft)
    offer = next((o for o in core.data.deposit_offers if o.id == details["offer_id"]), None)
    if offer is None:
        raise BankError(E.NOT_FOUND, "Нет такого депозитного предложения", details={"entity": "deposit_offer"})
    if offer.currency != src.currency or draft.currency.value != offer.currency:
        raise bad("currency", "currency_mismatch", "Валюта депозита не совпадает с валютой счёта")
    if amount < offer.min_amount:
        raise bad("amount", "below_minimum", "Сумма меньше минимальной для этого депозита")
    # срок и доход считает банк и кладёт в документ: человек подписывает условия, а не только сумму
    details = {**details, "title": offer.title, "rate_percent": format(offer.rate_percent, "f"),
               "term_days": offer.term_days, "end_on": (core.today + timedelta(days=offer.term_days)).isoformat(),
               "income": f"{deposit_income(amount, offer.rate_percent, offer.term_days):.2f}"}  # fmt: skip
    client = core.client(client_id)
    return Prepared(src, None, amount, src.currency, D("0.00"), details,
                    (client.full_name, client.unp, "", core.self_bic()))  # fmt: skip


def _schedule(core: BankCore, client_id: str, draft: DocumentDraftInput, details: dict) -> Prepared:
    _no_dst(draft)
    if details.get("action", "create") == "cancel":
        sid = details.get("schedule_id")
        if not sid:
            raise bad("details.schedule_id", "required", "Не указано, какое расписание отменить")
        sch = _own(core, "schedules", "schedule", client_id, sid)
        if sch.status != "active":
            raise bad("details.schedule_id", "state", "Расписание уже не действует")
        if draft.amount is not None:
            raise bad("amount", "unexpected_field", "У отмены расписания нет суммы")
        return Prepared(None, None, D("0.00"), draft.currency.value, D("0.00"), details,
                        ("", "", "", ""), None, {"schedule_title": sch.title})  # fmt: skip
    src, amount = _need_src(core, client_id, draft), _need_amount(draft)
    _same_currency(draft, src)
    if not details.get("counterparty_id"):
        raise bad("details.counterparty_id", "required", "Не указан получатель")
    if not details.get("rule"):
        raise bad("details.rule", "required", "Не указано, когда платить")
    cp = core.counterparty(client_id, details["counterparty_id"])
    rule = details["rule"]
    if rule["kind"] == "monthly" and not rule.get("day"):
        raise bad("details.rule.day", "required", "Не указан день месяца")
    if rule["kind"] == "once":
        on = date.fromisoformat(rule["on"]) if rule.get("on") else None
        if on is None:
            raise bad("details.rule.on", "required", "Не указана дата платежа")
        if not (core.today < on <= core.today + timedelta(days=366)):
            raise bad("details.rule.on", "date_out_of_range", "Дата платежа — с завтрашнего дня и не дальше года")
    _, fee = payment_fee(core, cp, amount, client_id)
    details = {**details, "fee_per_payment": f"{fee:.2f}"}
    return Prepared(src, None, amount, src.currency, D("0.00"), details, _cp_payee(cp), None)


def _template(core: BankCore, client_id: str, draft: DocumentDraftInput, details: dict) -> Prepared:
    _no_dst(draft)
    if details.get("action", "create") == "delete":
        tid = details.get("template_id")
        if not tid:
            raise bad("details.template_id", "required", "Не указано, какой шаблон удалить")
        _own(core, "templates", "template", client_id, tid)
        return Prepared(None, None, D("0.00"), draft.currency.value, D("0.00"), details)
    src = _need_src(core, client_id, draft)
    _same_currency(draft, src)
    if not details.get("counterparty_id"):
        raise bad("details.counterparty_id", "required", "Не указан получатель")
    cp = core.counterparty(client_id, details["counterparty_id"])
    amount = q(draft.amount) if draft.amount is not None else D("0.00")
    return Prepared(src, None, amount, src.currency, D("0.00"), details, _cp_payee(cp), None)


def _batch(core: BankCore, client_id: str, draft: DocumentDraftInput, details: dict) -> Prepared:
    src, amount = _need_src(core, client_id, draft), _need_amount(draft)
    _same_currency(draft, src)
    _no_dst(draft)
    total, fee_total = D("0.00"), D("0.00")
    payees: dict[str, dict[str, str]] = {}
    for i, item in enumerate(details["items"]):
        cp = core.counterparty(client_id, item["counterparty_id"])
        # получатели строк — в документе и в отпечатке: человек подписывает имена и счета, а не номера из справочника
        payees[cp.id] = {"id": cp.id, "name": cp.name, "unp": cp.unp, "iban": cp.iban, "bic": cp.bic}
        if item.get("invoice_id"):
            inv = core.invoice(client_id, item["invoice_id"])
            if inv.direction != "incoming":
                raise bad(f"details.items.{i}.invoice_id", "format", "Оплатить можно только входящий счёт")
        value = D(item["amount"])
        _, fee = payment_fee(core, cp, value, client_id)
        details["items"][i]["amount"] = f"{value:.2f}"
        total += value
        fee_total += fee
    if q(total) != amount:
        raise bad("amount", "total_mismatch", "Сумма пакета не равна сумме строк")
    details = {**details, "count": len(details["items"]), "fee_total": f"{q(fee_total):.2f}",
               "payees": list(payees.values())}  # fmt: skip
    return Prepared(src, None, amount, src.currency, q(fee_total), details)


def _card_action(core: BankCore, client_id: str, draft: DocumentDraftInput, details: dict) -> Prepared:
    _no_dst(draft)
    if draft.amount is not None:
        raise bad("amount", "unexpected_field", "У действия с картой нет суммы")
    card = _own(core, "cards", "card", client_id, details["card_id"])
    action = details["action"]
    if action == "block" and card.status == "blocked":
        raise bad("details.action", "state", "Карта уже заблокирована")
    if action == "unblock" and card.status != "blocked":
        raise bad("details.action", "state", "Карта не заблокирована")
    if action == "set_limit" and not details.get("new_limit"):
        raise bad("details.new_limit", "required", "Не указан новый лимит")
    # Блокировка с лишним полем (например, с новым лимитом) не запрещена, но подтверждается кодом, а не кнопкой:
    # это решает confirmation_for (Р-36). Исполняется ровно то, что человек подписал.
    return Prepared(None, None, D("0.00"), card_currency(core, card), D("0.00"), details,
                    ("", "", "", ""), None, {"card": card.masked_pan})  # fmt: skip


def card_currency(core: BankCore, card: Any) -> str:
    acc = next((a for a in core.data.accounts if a.id == card.account_id), None)
    return acc.currency if acc else "BYN"


CERTIFICATES = ("certificate_balance", "certificate_account", "certificate_turnover", "certificate_no_debt")
PAID_CERTIFICATES = ("certificate_balance", "certificate_account")


def _request(core: BankCore, client_id: str, draft: DocumentDraftInput, details: dict) -> Prepared:
    _no_dst(draft)
    if draft.amount is not None:
        raise bad("amount", "unexpected_field", "У заявки нет суммы")
    kind = details["kind"]
    if details.get("account_id"):
        core.account(client_id, details["account_id"])
    if kind in ("overdraft", "credit"):
        offer_id = details.get("offer_id")
        if offer_id:
            offer = _own(core, "credit_offers", "credit_offer", client_id, offer_id)
            if offer.kind != kind:
                raise bad("details.offer_id", "format", "Предложение другого вида")
    if kind == "invoice_reminder":
        if not details.get("invoice_ids"):
            raise bad("details.invoice_ids", "required", "Не указаны счета для напоминания")
        for i, inv_id in enumerate(details["invoice_ids"]):
            inv = core.invoice(client_id, inv_id)
            if inv.direction != "outgoing" or inv.status == "paid":
                raise bad(f"details.invoice_ids.{i}", "state", "Напомнить можно только по неоплаченному счёту клиенту")
    if details.get("date_from") and details.get("date_to") and details["date_from"] > details["date_to"]:
        raise bad("details.date_from", "format", "Начало периода позже конца")
    if kind == "card_order":
        product = next((p for p in core.data.card_products if p.id == details.get("product_id")), None)
        if product is None:
            raise BankError(E.NOT_FOUND, "Нет такой карты в каталоге", details={"entity": "card_product"})
        details = {**details, "title": product.title, "monthly_fee": f"{product.monthly_fee:.2f}"}
    if kind == "tariff_change":
        plan = next((p for p in core.data.tariff_plans if p.id == details.get("plan_id")), None)
        if plan is None:
            raise BankError(E.NOT_FOUND, "Нет такого пакета услуг", details={"entity": "tariff_plan"})
        if plan.title == core.client(client_id).tariff_plan:
            raise bad("details.plan_id", "state", "Этот пакет услуг уже подключён")
        details = {**details, "title": plan.title, "monthly_fee": f"{plan.monthly_fee:.2f}"}
    if kind == "overdraft_change":
        return _overdraft_change(core, client_id, draft, details)
    if kind in CERTIFICATES:
        # Справка об остатке и о счёте платная по тарифам банка: плата списывается при исполнении заявки, поэтому
        # подтверждение — кодом. Счёт, период, язык и плата — в самом документе: человек подписывает их (круг 2, п. 33).
        from apps.mockbank import money as money_

        acc = core.account(client_id, details.get("account_id") or money_.main_account(core, client_id).id)
        tariff = next((t for t in core.data.tariffs if t.code == "CERTIFICATE"), None)
        fee = tariff.fixed if tariff and kind in PAID_CERTIFICATES else D("0.00")
        details = {**details, "account_id": acc.id, "account_iban": acc.iban, "fee": f"{fee:.2f}",
                   "language": details.get("language") or "ru"}  # fmt: skip
        if kind == "certificate_turnover":
            if not details.get("date_from") or not details.get("date_to"):
                raise bad("details.date_from", "required", "Не указан период справки об оборотах")
            if details["date_to"] > core.today.isoformat():
                raise bad("details.date_to", "date_out_of_range", "Конец периода — не позже сегодняшнего дня")
        else:
            details["as_of"] = details.get("as_of") or core.today.isoformat()
        return Prepared(acc if fee > 0 else None, None, D("0.00"), acc.currency, fee, details)
    return Prepared(None, None, D("0.00"), draft.currency.value, D("0.00"), details)


def _overdraft_change(core: BankCore, client_id: str, draft: DocumentDraftInput, details: dict) -> Prepared:
    """Новый лимит овердрафта: в пределах правил банка и не меньше того, что уже использовано. 0 — отключить."""
    from apps.mockbank import money as money_

    rules = core.rules.overdraft
    acc = core.account(client_id, details.get("account_id") or money_.main_account(core, client_id).id)
    raw = details.get("new_limit")
    if rules is None or raw is None:
        raise bad("details.new_limit", "required", "Не указан новый лимит овердрафта")
    limit = q(D(str(raw)))
    if limit < 0 or limit > rules.max_limit:
        raise BankError(E.LIMIT_EXCEEDED, "Лимит овердрафта больше, чем даёт банк", field="details.new_limit",
                        details={"limit_kind": "overdraft", "limit": f"{rules.max_limit:.2f}",
                                 "used": f"{limit:.2f}"})  # fmt: skip
    used = max(D("0.00"), -(core.booked(acc) - core.reserved(acc)))
    if limit < used:
        raise bad("details.new_limit", "below_used", "Лимит меньше уже использованной суммы овердрафта")
    if limit == acc.overdraft_limit:
        raise bad("details.new_limit", "state", "Такой лимит овердрафта уже действует")
    details = {**details, "account_id": acc.id, "new_limit": f"{limit:.2f}", "old_limit": f"{acc.overdraft_limit:.2f}",
               "rate_percent": format(rules.rate_percent, "f")}  # fmt: skip
    return Prepared(acc, None, D("0.00"), acc.currency, D("0.00"), details)


def _loan_repayment(core: BankCore, client_id: str, draft: DocumentDraftInput, details: dict) -> Prepared:
    """Досрочное погашение: банк сам проверяет сумму по договору и считает, что станет с графиком."""
    from apps.common import money_reports
    from apps.mockbank import money as money_

    loan = money_.own_loan(core, client_id, details["loan_id"])
    if draft.from_account_id is None:
        draft = draft.model_copy(update={"from_account_id": loan.account_id})
    src = _need_src(core, client_id, draft)
    _no_dst(draft)
    _same_currency(draft, src)
    state = money_.loan_state(loan)
    mode = details["mode"]
    if mode == "full":
        quote = money_reports.full_quote(state, core.today)
        if draft.amount is not None and q(draft.amount) != quote.amount:
            raise BankError(E.INVALID_REQUISITES, "Сумма полного погашения другая", field="amount",
                            details={"reason": "full_amount", "amount": f"{quote.amount:.2f}"})  # fmt: skip
        amount = quote.amount
        details = {**details, "contract": loan.contract, "balance": f"{quote.balance:.2f}",
                   "interest": f"{quote.interest:.2f}"}  # fmt: skip
    else:
        amount = _need_amount(draft)
        preview = money_reports.early_preview(state, amount, mode)
        details = {**details, "contract": loan.contract, "saved": f"{preview.saved:.2f}",
                   "payment_before": f"{preview.payment_before:.2f}", "payment_after": f"{preview.payment_after:.2f}",
                   "last_due_before": preview.last_due_before.isoformat(),
                   "last_due_after": preview.last_due_after.isoformat(),
                   "balance_after": f"{preview.balance_after:.2f}"}  # fmt: skip
    return Prepared(src, None, amount, src.currency, D("0.00"), details,
                    (core.bank_name, "", "", core.self_bic()))  # fmt: skip


def _counterparty_card(core: BankCore, client_id: str, draft: DocumentDraftInput, details: dict) -> Prepared:
    _no_dst(draft)
    if draft.amount is not None:
        raise bad("amount", "unexpected_field", "У карточки контрагента нет суммы")
    iban, bic = rq.compact(details["iban"]), rq.compact(details["bic"])
    problem = rq.validate_iban(iban, "details.iban") or rq.validate_bic(bic, "details.bic")
    if problem is None and core.bank_by_bic(bic) is None:
        problem = rq.Problem("details.bic", "unknown_bic", "Банк получателя не найден в справочнике")
    if problem is None:
        problem = rq.validate_iban_matches_bic(iban, bic, "details.iban")
    if problem is None and details.get("unp"):
        problem = rq.validate_unp(details["unp"], "details.unp")
    if problem is not None:
        raise bad(problem.field, problem.reason, problem.message)
    if any(c.client_id == client_id and c.iban == iban for c in core.data.counterparties):
        raise bad("details.iban", "duplicate", "Контрагент с таким счётом уже есть в справочнике")
    warnings = lookalike(core, client_id, details["name"], details.get("unp"), iban)
    details = {**details, "iban": iban, "bic": bic}
    extra: dict[str, Any] = {}
    if warnings:
        # Двойник известного контрагента с другим счётом: помечаем и требуем код вместо кнопки (CONTRACTS §9).
        details["warnings"] = warnings
        extra["flags"] = ["suspicious_content"]
    return Prepared(None, None, D("0.00"), draft.currency.value, D("0.00"), details,
                    (details["name"], details.get("unp", ""), iban, bic), None, extra)  # fmt: skip


_LEGAL = re.compile(r"\b(ооо|одо|оао|зао|чуп|чтуп|чуо|уп|ип)\b")
# Латинские буквы, неотличимые на глаз от кириллических (в обе стороны сравниваем в кириллице).
_LATIN_TO_CYR = str.maketrans("aceopxykmthbABCEHKMOPTXY", "асеорхукмтнвАВСЕНКМОРТХУ")


def canon_name(name: str) -> str:
    """Имя для сравнения: NFKC, латинские двойники → кириллица, ё → е, без регистра, форм и знаков."""
    text = unicodedata.normalize("NFKC", name or "").translate(_LATIN_TO_CYR).lower().replace("ё", "е")
    text = _LEGAL.sub(" ", text)
    return re.sub(r"[^0-9a-zа-я]+", "", text)


def mixed_script(name: str) -> bool:
    """В одном слове и кириллица, и латиница — типичный приём подделки названия."""
    for word in re.findall(r"\w+", unicodedata.normalize("NFKC", name or "")):
        has_cyr = any("а" <= ch.lower() <= "я" or ch.lower() == "ё" for ch in word)
        has_lat = any("a" <= ch.lower() <= "z" for ch in word)
        if has_cyr and has_lat:
            return True
    return False


def lookalike(core: BankCore, client_id: str, name: str, unp: str | None, iban: str) -> list[str]:
    reasons: list[str] = []
    mine = [c for c in core.data.counterparties if c.client_id == client_id]
    if unp and any(c.unp == unp and c.iban != iban for c in mine):
        reasons.append("same_unp_other_iban")
    key = canon_name(name)
    if key and any(canon_name(c.name) == key for c in mine):
        reasons.append("same_name_other_iban")
    if mixed_script(name):
        reasons.append("mixed_script")
    return reasons


def _invoice_issue(core: BankCore, client_id: str, draft: DocumentDraftInput, details: dict) -> Prepared:
    _no_dst(draft)
    amount = _need_amount(draft)
    cp = core.counterparty(client_id, details["counterparty_id"])
    due = date.fromisoformat(details["due_date"])
    if not (core.today <= due <= core.today + timedelta(days=366)):
        raise bad("details.due_date", "date_out_of_range", "Срок оплаты — от сегодня и не дальше года")
    return Prepared(None, None, amount, draft.currency.value, D("0.00"), details, _cp_payee(cp), None)


def _created_entry(core: BankCore, client_id: str, doc_type: str, entry_id: str, entity: str) -> Document:
    """Правило или напоминание — это исполненный документ «создать»; его номер (rule_id, reminder_id) = id документа."""
    for doc in core.data.documents:
        if (doc.id == entry_id and doc.client_id == client_id and doc.type == doc_type and doc.status == "EXECUTED"
                and doc.details.get("action", "create") == "create" and not doc.details.get("deleted_at")):  # fmt: skip
            return doc
    raise BankError(E.NOT_FOUND, "Не найдено", details={"entity": entity})


def _assistant_rule(core: BankCore, client_id: str, draft: DocumentDraftInput, details: dict) -> Prepared:
    _no_dst(draft)
    if draft.amount is not None:
        raise bad("amount", "unexpected_field", "Сумма правила указывается в details.amount")
    if details["action"] == "delete":
        _created_entry(core, client_id, "assistant_rule", details["rule_id"], "assistant_rule")
    else:
        if details.get("account_id"):
            core.account(client_id, details["account_id"])
        if details.get("counterparty_id"):
            core.counterparty(client_id, details["counterparty_id"])
    return Prepared(None, None, D("0.00"), draft.currency.value, D("0.00"), details)


def _assistant_reminder(core: BankCore, client_id: str, draft: DocumentDraftInput, details: dict) -> Prepared:
    _no_dst(draft)
    if draft.amount is not None:
        raise bad("amount", "unexpected_field", "У напоминания нет суммы")
    if details.get("action", "create") == "delete":
        if not details.get("reminder_id"):
            raise bad("details.reminder_id", "required", "Не указано, какое напоминание удалить")
        _created_entry(core, client_id, "assistant_reminder", details["reminder_id"], "assistant_reminder")
        return Prepared(None, None, D("0.00"), draft.currency.value, D("0.00"), details)
    if details.get("reminder_id"):
        raise bad("details.reminder_id", "unexpected_field", "У нового напоминания не может быть номера")
    if not details.get("text") and not details.get("obligation_id") and not details.get("invoice_id"):
        raise bad("details.text", "required", "Не указано, о чём напомнить")
    if details.get("obligation_id"):
        core.obligation(client_id, details["obligation_id"])
    if details.get("invoice_id"):
        core.invoice(client_id, details["invoice_id"])
    if details.get("remind_on"):
        if date.fromisoformat(details["remind_on"]) < core.today:
            raise bad("details.remind_on", "date_out_of_range", "Дата напоминания уже прошла")
    elif details.get("days_before") is None or not (details.get("obligation_id") or details.get("invoice_id")):
        raise bad("details.remind_on", "required", "Не указано, когда напомнить")
    return Prepared(None, None, D("0.00"), draft.currency.value, D("0.00"), details)


PREPARE = {
    "own_transfer": _own_transfer,
    "fx_order": _fx_order,
    "salary": _salary,
    "deposit_order": _deposit_order,
    "payment_schedule": _schedule,
    "payment_template": _template,
    "payment_batch": _batch,
    "card_action": _card_action,
    "request": _request,
    "loan_repayment": _loan_repayment,
    "counterparty_card": _counterparty_card,
    "invoice_issue": _invoice_issue,
    "assistant_rule": _assistant_rule,
    "assistant_reminder": _assistant_reminder,
}


# --- исполнение после подтверждения ---------------------------------------------------------------------------
def _tx(core: BankCore, acc: Account, direction: str, amount: Decimal, purpose: str, category: str, doc: Document,
        name: str = "", cp: Counterparty | None = None) -> Transaction:  # fmt: skip
    tx = Transaction(id="tx_" + secrets.token_hex(8), account_id=acc.id, booked_at=core.now(), direction=direction,
                     amount=q(amount), currency=acc.currency, purpose=purpose, category=category,
                     counterparty_id=cp.id if cp else None, counterparty_name=cp.name if cp else name,
                     counterparty_unp=cp.unp if cp else None, counterparty_iban=cp.iban if cp else None,
                     counterparty_bic=cp.bic if cp else None, document_id=doc.id)  # fmt: skip
    core.add("transactions", tx)
    return tx


def _fee_tx(core: BankCore, acc: Account, fee: Decimal, doc: Document, number: str | None = None) -> None:
    if fee > 0:
        _tx(core, acc, "debit", fee, core.rules.fee_line.format(number=number or doc.number), "bank_fee", doc,
            core.bank_name)  # fmt: skip


def _done(core: BankCore, doc: Document) -> None:
    doc.executed_at, doc.next_step_at = core.now(), None
    core._set_status(doc, "EXECUTED", "bank")


def execute(core: BankCore, doc: Document, acc: Account | None) -> None:
    """ACCEPTED → EXECUTED для документов второй волны. Деньги — только после проверки остатка с комиссией."""
    if doc.type in MONEY_TYPES:
        assert acc is not None
        total = q(doc.amount + doc.fee)
        available = core.available(acc, exclude=doc.id)
        if available < total:
            core._reject(
                doc,
                "INSUFFICIENT_FUNDS",
                "Недостаточно средств на счёте с учётом комиссии",
                "amount",
                {"available": f"{available:.2f}", "required": f"{total:.2f}", "fee": f"{doc.fee:.2f}"},
            )
            return
    EXECUTE.get(doc.type, _register)(core, doc, acc)
    if doc.status != "EXECUTED":
        _done(core, doc)


def _exec_own_transfer(core: BankCore, doc: Document, acc: Account | None) -> None:
    assert acc is not None
    core._execute(doc, acc)  # платёж себе: списание, комиссия и зачисление, если счёт в нашем банке


def _exec_fx(core: BankCore, doc: Document, acc: Account | None) -> None:
    assert acc is not None
    dst = next(a for a in core.data.accounts if a.id == doc.to_account_id)
    d = doc.details
    _tx(core, acc, "debit", D(d["sell_amount"]), doc.purpose or f"Конвертация по курсу {d['rate']}", "fx", doc,
        core.bank_name)  # fmt: skip
    _tx(core, dst, "credit", D(d["buy_amount"]), doc.purpose or f"Конвертация по курсу {d['rate']}", "fx", doc,
        core.bank_name)  # fmt: skip


def _exec_salary(core: BankCore, doc: Document, acc: Account | None) -> None:
    assert acc is not None
    period = doc.details["period"]
    for item in doc.details["items"]:
        emp = next(e for e in core.data.employees if e.id == item["employee_id"])
        _tx(core, acc, "debit", D(item["amount"]), doc.purpose or f"Заработная плата за {period}", "salary", doc,
            emp.full_name)  # fmt: skip
        emp.last_paid_at, emp.salary = core.today, D(item["amount"])
        core.touch("employees", emp)
    _fee_tx(core, acc, doc.fee, doc)


def _exec_deposit(core: BankCore, doc: Document, acc: Account | None) -> None:
    assert acc is not None
    offer = next(o for o in core.data.deposit_offers if o.id == doc.details["offer_id"])
    number = f"{secrets.randbelow(10**12):012d}".rjust(16, "0")
    iban = rq.make_iban(core.self_bic()[:4], "3323", number)
    profile = core.client(doc.client_id).profile
    new_acc = Account(id=f"acc_{profile}_dep_{secrets.token_hex(4)}", client_id=doc.client_id,
                      iban=iban, currency=offer.currency, kind="deposit", title=f"Депозит «{offer.title}»",
                      opened_at=core.today)  # fmt: skip
    core.add("accounts", new_acc)
    _tx(core, acc, "debit", doc.amount, doc.purpose or f"Размещение депозита «{offer.title}»", "deposit", doc,
        core.client(doc.client_id).full_name)  # fmt: skip
    _tx(core, new_acc, "credit", doc.amount, doc.purpose or f"Размещение депозита «{offer.title}»", "deposit", doc,
        core.client(doc.client_id).full_name)  # fmt: skip
    dep = Deposit(id=f"dep_{secrets.token_hex(6)}", client_id=doc.client_id, account_id=new_acc.id,
                  product=offer.title, amount=doc.amount, rate=offer.rate_percent, opened_at=core.today,
                  end_date=core.today + timedelta(days=offer.term_days), capitalization=False,
                  early_withdrawal=offer.early_withdrawal, offer_id=offer.id)  # fmt: skip
    core.add("deposits", dep)
    doc.details = {**doc.details, "deposit_id": dep.id, "deposit_account_id": new_acc.id}
    doc.payee_iban = iban


def _exec_schedule(core: BankCore, doc: Document, acc: Account | None) -> None:
    d = doc.details
    if d.get("action", "create") == "cancel":
        sch = next(s for s in core.data.schedules if s.id == d["schedule_id"])
        sch.status = "cancelled"
        core.touch("schedules", sch)
        return
    rule = d["rule"]
    sch = PaymentSchedule(id=f"sch_{secrets.token_hex(6)}", client_id=doc.client_id,
                          title=d.get("title") or doc.payee_name, from_account_id=doc.from_account_id,
                          counterparty_id=d["counterparty_id"], amount=doc.amount, currency=doc.currency,
                          purpose=doc.purpose, rule=rule, next_date=first_run(core.today, rule),
                          created_at=core.today, document_id=doc.id)  # fmt: skip
    core.add("schedules", sch)
    doc.details = {**d, "schedule_id": sch.id}


def first_run(today: date, rule: dict[str, Any]) -> date:
    """Первый платёж по расписанию — строго после дня создания: деньги не уходят в момент подписи."""
    if rule["kind"] == "once":
        return date.fromisoformat(rule["on"])
    day = int(rule["day"])
    for shift in range(0, 3):
        base = add_months(date(today.year, today.month, 1), shift)
        when = next_business_day(on_day(base.year, base.month, day))
        if when > today:
            return when
    raise AssertionError("не нашли дату")


def _exec_template(core: BankCore, doc: Document, acc: Account | None) -> None:
    d = doc.details
    if d.get("action", "create") == "delete":
        tpl = next(t for t in core.data.templates if t.id == d["template_id"])
        core.remove("templates", tpl)
        return
    tpl = PaymentTemplate(id=f"tpl_{secrets.token_hex(6)}", client_id=doc.client_id,
                          title=d.get("title") or doc.payee_name, from_account_id=doc.from_account_id,
                          counterparty_id=d["counterparty_id"], amount=doc.amount if doc.amount > 0 else None,
                          currency=doc.currency, purpose=doc.purpose)  # fmt: skip
    core.add("templates", tpl)
    doc.details = {**d, "template_id": tpl.id}


def _exec_batch(core: BankCore, doc: Document, acc: Account | None) -> None:
    assert acc is not None
    for n, item in enumerate(doc.details["items"], start=1):
        cp = next(c for c in core.data.counterparties if c.id == item["counterparty_id"])
        value = D(item["amount"])
        category = "rent" if "аренда" in cp.tags else ("tax" if cp.kind == "budget" else "supplier")
        _tx(core, acc, "debit", value, item["purpose"], category, doc, cp=cp)
        _, fee = payment_fee(core, cp, value, doc.client_id)
        _fee_tx(core, acc, fee, doc, f"{doc.number}/{n}")
        if item.get("invoice_id"):
            inv = next(i for i in core.data.invoices if i.id == item["invoice_id"])
            inv.paid_amount = q(inv.paid_amount + value)
            inv.status = "paid" if inv.paid_amount >= inv.amount else "partially_paid"
            inv.payment_document_ids.append(doc.id)
            core.touch("invoices", inv)


def _exec_card(core: BankCore, doc: Document, acc: Account | None) -> None:
    d = doc.details
    card = next(c for c in core.data.cards if c.id == d["card_id"])
    if d["action"] == "block":
        card.status = "blocked"
    elif d["action"] == "unblock":
        card.status = "active"
    if d.get("new_limit"):
        card.daily_purchase_limit = q(D(d["new_limit"]))
    core.touch("cards", card)


def _exec_counterparty(core: BankCore, doc: Document, acc: Account | None) -> None:
    d = doc.details
    cp = Counterparty(id=f"cp_{secrets.token_hex(6)}", client_id=doc.client_id, kind=d.get("kind", "legal"),
                      name=d["name"], short_name=d["name"], unp=d.get("unp", ""), iban=d["iban"], bic=d["bic"],
                      tags=["новый"], created_at=core.today)  # fmt: skip
    core.add("counterparties", cp)
    doc.details = {**d, "counterparty_id": cp.id}


def _exec_invoice(core: BankCore, doc: Document, acc: Account | None) -> None:
    d = doc.details
    own = next(a for a in core.data.accounts if a.client_id == doc.client_id and a.is_default)
    count = sum(1 for i in core.data.invoices if i.client_id == doc.client_id and i.direction == "outgoing")
    inv = Invoice(id=f"inv_{core.client(doc.client_id).profile}_out_{secrets.token_hex(4)}", client_id=doc.client_id,
                  direction="outgoing", number=f"{core.today.year}-{count + 1:03d}", issued_at=core.today,
                  due_date=date.fromisoformat(d["due_date"]), counterparty_id=d["counterparty_id"],
                  amount=doc.amount, currency=doc.currency, description=d["description"], payee_iban=own.iban,
                  payee_bic=core.self_bic())  # fmt: skip
    core.add("invoices", inv)
    doc.details = {**d, "invoice_id": inv.id, "invoice_number": inv.number}


def _register(core: BankCore, doc: Document, acc: Account | None) -> None:
    """Заявки и прочее: банк регистрирует документ; напоминание помечает счета, оператор — очередь."""
    d = doc.details
    if doc.type == "request" and d.get("kind") == "invoice_reminder":
        for inv_id in d.get("invoice_ids", []):
            inv = next(i for i in core.data.invoices if i.id == inv_id)
            inv.flags.append({"flag": "reminder_sent", "set_at": core.now().isoformat(), "document_id": doc.id})
            core.touch("invoices", inv)
    if doc.type == "request" and d.get("kind") == "tariff_change":
        client = core.client(doc.client_id)
        client.tariff_plan = str(d.get("title") or client.tariff_plan)
        core.touch("clients", client)
    if doc.type == "request" and d.get("kind") == "overdraft_change" and acc is not None:
        acc.overdraft_limit = q(D(str(d["new_limit"])))
        core.touch("accounts", acc)
    if doc.type == "request" and d.get("kind") in CERTIFICATES:
        # Платная справка: плата по тарифам списывается сейчас; денег не хватает — заявка отклоняется.
        if doc.fee > 0 and acc is not None:
            if core.available(acc, exclude=doc.id) < doc.fee:
                core._reject(doc, "INSUFFICIENT_FUNDS", "Недостаточно средств для платы за справку", "amount",
                             {"available": f"{core.available(acc, exclude=doc.id):.2f}", "required": f"{doc.fee:.2f}",
                              "fee": f"{doc.fee:.2f}"})  # fmt: skip
                return
            _tx(core, acc, "debit", doc.fee, f"Плата за справку по заявке № {doc.number}", "bank_fee", doc,
                core.bank_name)  # fmt: skip
        d = {**d, "certificate_number": f"С-{core.today:%Y%m%d}-{doc.number}"}
    doc.details = {**d, "registered_at": core.now().isoformat()}


def _exec_loan_repayment(core: BankCore, doc: Document, acc: Account | None) -> None:
    """Списать досрочный платёж и записать событие в кредит: график пересчитается из условий и событий."""
    assert acc is not None
    d = doc.details
    loan = next(x for x in core.data.loans if x.id == d["loan_id"])
    purpose = doc.purpose or f"Досрочное погашение кредита по договору № {loan.contract}"
    _tx(core, acc, "debit", doc.amount, purpose, "loan", doc, core.bank_name)
    loan.early = [*loan.early, {"on": core.today.isoformat(), "amount": f"{doc.amount:.2f}", "mode": d["mode"],
                                "after_paid": loan.paid, "document_id": doc.id}]  # fmt: skip
    if d["mode"] == "full":
        loan.status = "closed"
    core.touch("loans", loan)


def _exec_assistant_entry(core: BankCore, doc: Document, acc: Account | None) -> None:
    """Создать — запись получает номер (= id документа). Удалить — запись помечается удалённой этим документом."""
    d = doc.details
    key = "rule_id" if doc.type == "assistant_rule" else "reminder_id"
    if d.get("action", "create") == "delete":
        target = next(x for x in core.data.documents if x.id == d[key])
        target.details = {**target.details, "active": False, "deleted_at": core.now().isoformat(), "deleted_by": doc.id}
        core.touch("documents", target)
        return
    doc.details = {**d, key: doc.id, "active": True}


EXECUTE = {
    "own_transfer": _exec_own_transfer,
    "fx_order": _exec_fx,
    "salary": _exec_salary,
    "deposit_order": _exec_deposit,
    "payment_schedule": _exec_schedule,
    "payment_template": _exec_template,
    "payment_batch": _exec_batch,
    "card_action": _exec_card,
    "loan_repayment": _exec_loan_repayment,
    "counterparty_card": _exec_counterparty,
    "invoice_issue": _exec_invoice,
    "assistant_rule": _exec_assistant_entry,
    "assistant_reminder": _exec_assistant_entry,
}


# --- расписания: банк сам создаёт платёж в назначенный день ------------------------------------------------------
def run_schedules(core: BankCore) -> None:
    today = core.today
    for sch in core.data.schedules:
        guard = 0
        while sch.status == "active" and sch.next_date is not None and sch.next_date <= today and guard < 3:
            guard += 1
            _run_once(core, sch)


def _run_once(core: BankCore, sch: PaymentSchedule) -> None:
    acc = next((a for a in core.data.accounts if a.id == sch.from_account_id), None)
    cp = next((c for c in core.data.counterparties if c.id == sch.counterparty_id), None)
    if acc is None or cp is None:
        sch.status = "finished"
        core.touch("schedules", sch)
        return
    _, fee = payment_fee(core, cp, sch.amount, sch.client_id)
    now = core.now()
    doc_type = "budget_payment" if cp.kind == "budget" else "payment_order"
    doc = Document(id=f"doc_{secrets.token_hex(8)}", client_id=sch.client_id, number=core.next_number(sch.client_id),
                   type=doc_type, status="ACCEPTED", purpose_code=core.purpose_code(
                       doc_type, core.rules.guess_code(sch.purpose)),
                   from_account_id=acc.id, counterparty_id=cp.id, payee_name=cp.name, payee_unp=cp.unp,
                   payee_iban=cp.iban, payee_bic=cp.bic, amount=sch.amount, currency=sch.currency, fee=fee,
                   purpose=sch.purpose, created_at=now, created_via="web",
                   idempotency_key=f"schedule-{sch.id}-{now:%Y%m%d}",
                   expires_at=now, signed_at=now,
                   status_history=[StatusChange("ACCEPTED", now, "bank", f"По расписанию {sch.id}")],
                   details={"schedule_id": sch.id})  # fmt: skip
    core.add("documents", doc)
    total = q(doc.amount + doc.fee)
    available = core.available(acc, exclude=doc.id)
    if acc.status != "active":
        core._reject(doc, "ACCOUNT_BLOCKED", "Операции по счёту приостановлены", None,
                     {"account_id": acc.id, "reason": "bank_block"})  # fmt: skip
    elif available < total:
        core._reject(
            doc,
            "INSUFFICIENT_FUNDS",
            "Недостаточно средств на счёте с учётом комиссии",
            "amount",
            {"available": f"{available:.2f}", "required": f"{total:.2f}", "fee": f"{doc.fee:.2f}"},
        )
    else:
        core._execute(doc, acc)
    sch.last_run_at = sch.next_date
    if sch.rule.get("kind") == "monthly" and sch.next_date is not None:
        sch.next_date = first_run(sch.next_date, sch.rule)
    else:
        sch.status, sch.next_date = "finished", None
    core.touch("schedules", sch)


__all__ = ["LIMITED_TYPES", "MONEY_TYPES", "Prepared", "execute", "prepare", "run_schedules"]
