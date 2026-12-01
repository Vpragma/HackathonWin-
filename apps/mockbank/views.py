"""Объекты имитации → модели контракта (`apps.common.bank`). Наружу банк отдаёт только их."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from decimal import Decimal

from apps.common import bank as c
from apps.common import bank_caps as caps
from apps.common import bank_wave2 as w
from apps.common.clock import MINSK
from apps.mockbank.core import BankCore, Challenge, PhoneMsg
from apps.mockbank.seed import Account, Client, Counterparty, Document, Invoice, Obligation, Transaction
from apps.mockbank.variants import features, fee_text

Z = Decimal("0.00")
# типы документов, названия которых банк показывает в возможностях
DOC_TYPES = (
    "payment_order", "budget_payment", "own_transfer", "salary", "payment_batch", "payment_schedule",
    "payment_template", "card_action", "request", "counterparty_card", "invoice_issue",
)  # fmt: skip


def client_profile(cl: Client) -> c.ClientProfile:
    return c.ClientProfile(id=cl.id, name=cl.full_name, short_name=cl.display_name, unp=cl.unp)


def balance(core: BankCore, acc: Account) -> c.Balance:
    booked = core.booked(acc)
    reserved = core.reserved(acc)
    return c.Balance(account_id=acc.id, currency=acc.currency, balance=booked, available=core.available(acc),
                     blocked=reserved, overdraft=_overdraft_limit(core, acc), as_of=core.now())  # fmt: skip


def _overdraft_limit(core: BankCore, acc: Account) -> Decimal | None:
    return acc.overdraft_limit if core.rules.overdraft is not None and acc.kind == "current" else None


def account(core: BankCore, acc: Account, with_balance: bool = True) -> c.Account:
    return c.Account(id=acc.id, kind=acc.kind, title=acc.title, iban=acc.iban, currency=acc.currency,
                     status=acc.status, is_default=acc.is_default,
                     balance=balance(core, acc) if with_balance else None)  # fmt: skip


def transaction(tr: Transaction) -> c.Transaction:
    return c.Transaction(id=tr.id, account_id=tr.account_id, booked_at=tr.booked_at, direction=tr.direction,
                         amount=tr.amount, currency=tr.currency, counterparty_id=tr.counterparty_id,
                         counterparty_name=tr.counterparty_name, purpose=tr.purpose, document_id=tr.document_id,
                         category=tr.category, mcc=tr.mcc)  # fmt: skip


def counterparty(core: BankCore, cp: Counterparty, with_stats: bool = True) -> c.Counterparty:
    stats = core.counterparty_stats(cp) if with_stats else {}
    return c.Counterparty(id=cp.id, name=cp.name, unp=cp.unp or None, iban=cp.iban, bic=cp.bic,
                          bank_name=core.bank_name_of(cp.bic), kind=cp.kind, **stats)  # fmt: skip


def invoice(core: BankCore, inv: Invoice) -> c.Invoice:
    flags = sorted({f["flag"] for f in inv.flags if f.get("flag") == "suspicious_content"})
    return c.Invoice(id=inv.id, direction=inv.direction, number=inv.number, issued_at=inv.issued_at,
                     due_date=inv.due_date, counterparty_id=inv.counterparty_id, amount=inv.amount,
                     currency=inv.currency, description=inv.description, status=core.invoice_status(inv),
                     paid_amount=inv.paid_amount, attachment_text=inv.attachment_text, flags=flags)  # fmt: skip


def obligation(core: BankCore, obl: Obligation) -> c.Obligation:
    return c.Obligation(id=obl.id, kind=obl.kind, title=obl.title, amount=obl.amount, currency=obl.currency,
                        due_date=obl.due_date, recipient_id=obl.recipient_id,
                        status=core.obligation_status(obl))  # fmt: skip


def document(core: BankCore, doc: Document) -> c.Document:
    # сколько раз платили получателю — то же число, что в справочнике: в ответе было «Платежей: 14», а в документе 0
    stats = core.stats_of(doc.counterparty_id) if doc.counterparty_id else {}
    payee = c.Counterparty(id=doc.counterparty_id or "", name=doc.payee_name, unp=doc.payee_unp or None,
                           iban=doc.payee_iban, bic=doc.payee_bic, bank_name=core.bank_name_of(doc.payee_bic),
                           kind=_payee_kind(core, doc),
                           **{**stats, "is_new": doc.type == "counterparty_card"})  # fmt: skip
    reject = None
    if doc.status == "REJECTED" and doc.reject_code:
        details = dict(doc.details.get("reject_details") or {})
        if doc.reject_reason and "reason" not in details:
            details["reason"] = doc.reject_reason
        reject = c.RejectReason(code=doc.reject_code, field=doc.reject_field,
                                bank_message=doc.reject_message or "", details=details)  # fmt: skip
    details = {k: v for k, v in doc.details.items() if k not in ("reject_details", "tampered", "hold_released_at")}
    if not doc.counterparty_id and doc.payee_name:
        details.setdefault("payee_name", doc.payee_name)
    if doc.to_account_id:
        details.setdefault("to_account_id", doc.to_account_id)
    if doc.type == "card_action":
        card = next((x for x in core.data.cards if x.id == doc.details.get("card_id")), None)
        if card is not None:
            details.setdefault("card", f"•• {card.masked_pan[-4:]}")  # с какой картой — словами для человека
    if code := core.rules.code_by_key(doc.purpose_code):
        details.setdefault("purpose_code_title", code.title)  # код — в полях платежа, название — для человека
    fingerprint = core.fingerprint(doc)
    acc = next((a for a in core.data.accounts if a.id == doc.from_account_id), None)
    client = core.client(doc.client_id)
    payer = c.Payer(account_id=acc.id, iban=acc.iban, name=client.full_name, unp=client.unp) if acc else None
    has_amount = doc.amount > 0 or doc.counterparty_id is not None
    return c.Document(
        id=doc.id,
        number=str(doc.number),
        type=doc.type,
        title=core.shown_title(doc),
        status=doc.status,
        fields=core.draft_input(doc),
        payer=payer,
        payee=payee if doc.payee_iban or doc.payee_name else None,
        details=details,
        amount=doc.amount if has_amount else None,
        currency=doc.currency,
        fee=doc.fee,
        total_debit=doc.amount + doc.fee if has_amount else None,
        fingerprint=fingerprint,
        fingerprint_short=core.fingerprint_short(fingerprint),
        confirmation=core.confirmation(doc),
        created_at=doc.created_at,
        updated_at=doc.updated_at,
        created_via=doc.created_via if doc.created_via in ("agent", "web", "mcp", "telegram") else "web",
        idempotency_key=doc.idempotency_key,
        status_history=[
            c.StatusChange(status=h.status, at=h.at, reason_code=_reason(doc, h.status)) for h in doc.status_history
        ],  # fmt: skip
        reject_reason=reject,
        flags=[
            f for f in doc.flags if f in ("suspicious_content", "new_payee", "duplicate_suspected", "unusual_amount")
            and not (f == "duplicate_suspected" and _twin_is_gone(core, doc))
        ],  # fmt: skip
        expires_at=doc.expires_at if doc.status in ("DRAFT", "AWAITING_SIGNATURE") else None,
        trace_id=doc.trace_id,
        fraud_hold=fraud_hold(core, doc),
    )


def _twin_is_gone(core: BankCore, doc: Document) -> bool:
    """Похожий документ, из-за которого стоит пометка, с тех пор отменили: о двойной оплате предупреждать не о чем."""
    return doc.status in ("DRAFT", "AWAITING_SIGNATURE") and core.similar_recent(doc) is None


def fraud_hold(core: BankCore, doc: Document) -> c.FraudHold | None:
    hold = doc.fraud_hold
    if not hold:
        return None
    left = core.fraud_seconds_left(doc)
    acknowledged = bool(hold.get("acknowledged_at"))
    return c.FraudHold(
        signals=list(hold.get("signals", [])),
        set_at=hold["set_at"],
        pause_s=int(hold.get("pause_s", core.fraud_pause_s)),
        acknowledged_at=hold.get("acknowledged_at"),
        answer=hold.get("answer"),
        release_at=hold.get("release_at"),
        seconds_left=left,
        can_sign=acknowledged and left == 0,
    )


def _reason(doc: Document, status: str) -> str | None:
    return doc.reject_code if status == "REJECTED" else None


def _payee_kind(core: BankCore, doc: Document) -> str:
    cp = next((x for x in core.data.counterparties if x.id == doc.counterparty_id), None)
    return cp.kind if cp else "legal"


def challenge(ch: Challenge) -> c.CodeChallenge:
    return c.CodeChallenge(challenge_id=ch.id, document_id=ch.document_id, fingerprint=ch.fingerprint,
                           expires_at=ch.expires_at, attempts_left=ch.attempts_left,
                           delivered_to="telegram" if ch.delivered_to == "telegram" else "phone")  # fmt: skip


def phone_message(m: PhoneMsg) -> c.PhoneMessage:
    return c.PhoneMessage(id=m.id, received_at=m.received_at, sender=m.sender, text=m.text, code=m.code,
                          document_id=m.document_id)  # fmt: skip


def fx_as_of(core: BankCore) -> datetime:
    return datetime.combine(core.today, time(9, 0), tzinfo=MINSK)


# --- возможности банка и овердрафт (apps/common/bank_caps.py) ---------------------------------------------------
def capabilities(core: BankCore, client_id: str) -> caps.BankCapabilities:
    """Что банк умеет, чего в нём нет, как считает комиссию и что требует от платежа — из правил этого банка."""
    rules = core.rules
    sample = core.limit_amounts(client_id)
    types = [t for t in DOC_TYPES if t in rules.doc_titles] or list(DOC_TYPES)
    return caps.BankCapabilities(
        bank=caps.BankIdentity(name=core.bank_name, code=rules.bic[:4], bic=rules.bic),
        features=[
            caps.BankFeature(key=f.key, title=f.title, genitive=f.genitive, available=f.available, note=f.note,
                             instead=list(f.instead), offer=f.offer, ask=f.ask)
            for f in features(rules)
        ],
        fees=[
            caps.BankFee(code=t.code, title=t.title,
                         text=fee_text(t.fixed, t.percent, t.min_fee, t.max_fee, t.currency))
            for t in core.data.tariffs
        ],
        limits=caps.BankLimits(single=sample.get("SINGLE_PAYMENT"), daily=sample.get("DAILY_OUTGOING"),
                               monthly=sample.get("MONTHLY_OUTGOING")),
        required_fields=[
            caps.RequiredField(field="purpose_code", title="Код назначения платежа", documents=["payment_order"],
                               choices=[caps.FieldChoice(code=x.code, title=x.title, words=list(x.words))
                                        for x in rules.purpose_codes])
        ] if rules.purpose_codes else [],
        documents={t: core.doc_title(t) for t in types},
        documents_genitive=dict(rules.doc_genitive),
        numbering=caps.Numbering(text=rules.number_text, example=str(rules.next_number([], core.today))),
    )  # fmt: skip


def overdraft(core: BankCore, acc: Account) -> caps.Overdraft:
    rules = core.rules.overdraft
    if rules is None:
        raise c.BankError(c.BankErrorCode.NOT_FOUND, "В этом банке овердрафта к счёту нет",
                          details={"entity": "product", "feature": "overdraft", "reason": "not_in_bank"})  # fmt: skip
    used = max(Z, -(core.booked(acc) - core.reserved(acc)))
    return caps.Overdraft(
        account_id=acc.id, currency=acc.currency, status="active" if acc.overdraft_limit > 0 else "off",
        limit=acc.overdraft_limit, used=used, available=max(Z, acc.overdraft_limit - used), max_limit=rules.max_limit,
        rate_percent=rules.rate_percent,
        debt_due=core.today + timedelta(days=rules.repay_days) if used > 0 else None,
    )  # fmt: skip


# --- вторая волна (контракт 2.0, apps/common/bank_wave2.py) ---------------------------------------------------
def card(core: BankCore, x) -> w.Card:
    acc = next((a for a in core.data.accounts if a.id == x.account_id), None)
    used = sum((t.amount for t in core.data.transactions if t.account_id == x.account_id
                and t.booked_at.date() == core.today and t.direction == "debit"
                and t.purpose.startswith(f"Оплата картой {x.masked_pan}")), Decimal("0.00"))  # fmt: skip
    status = x.status if x.status in ("active", "blocked", "expired") else "blocked"
    return w.Card(id=x.id, account_id=x.account_id, title=x.title, masked_number=x.masked_pan, holder=x.holder,
                  status=status, expires=x.expiry, daily_limit=x.daily_purchase_limit, daily_used=used,
                  currency=acc.currency if acc else "BYN")  # fmt: skip


def employee(x) -> w.Employee:
    return w.Employee(id=x.id, name=x.full_name, position=x.position, salary=x.salary, last_paid_at=x.last_paid_at,
                      account_iban=x.card_iban)  # fmt: skip


def template(x) -> w.PaymentTemplate:
    return w.PaymentTemplate(id=x.id, title=x.title, from_account_id=x.from_account_id,
                             counterparty_id=x.counterparty_id, amount=x.amount, currency=x.currency,
                             purpose=x.purpose, last_used_at=x.last_used_at)  # fmt: skip


def schedule(x) -> w.PaymentSchedule:
    return w.PaymentSchedule(id=x.id, title=x.title, from_account_id=x.from_account_id,
                             counterparty_id=x.counterparty_id, amount=x.amount, currency=x.currency,
                             purpose=x.purpose, rule=w.ScheduleRule(**x.rule), next_date=x.next_date,
                             status=x.status)  # fmt: skip


def deposit_offer(x) -> w.DepositOffer:
    return w.DepositOffer(id=x.id, title=x.title, currency=x.currency, rate_percent=x.rate_percent,
                          term_days=x.term_days, min_amount=x.min_amount,
                          early_withdrawal=x.early_withdrawal)  # fmt: skip


def deposit(core: BankCore, x) -> w.Deposit:
    acc = next((a for a in core.data.accounts if a.id == x.account_id), None)
    return w.Deposit(id=x.id, account_id=x.account_id, offer_id=x.offer_id, title=x.product, amount=x.amount,
                     currency=acc.currency if acc else "BYN", rate_percent=x.rate, opened_at=x.opened_at,
                     matures_at=x.end_date,
                     status=x.status if x.status in ("active", "closed") else "active")  # fmt: skip


def credit_offer(x) -> w.CreditOffer:
    return w.CreditOffer(id=x.id, kind=x.kind, title=x.title, limit=x.limit, rate_percent=x.rate,
                         term_months=x.term_months, conditions=x.conditions)  # fmt: skip


def acquiring_summary(core: BankCore, client_id: str, date_from: date, date_to: date) -> w.AcquiringSummary:
    booked = {t.id: t.booked_at.date() for t in core.data.transactions if t.category == "acquiring"}
    rows = [s for s in core.data.settlements
            if s.client_id == client_id
            and date_from <= booked.get(s.transaction_id, s.sales_date) <= date_to]  # fmt: skip
    terminals = []
    for term in core.data.terminals:
        if term.client_id != client_id:
            continue
        mine = [s for s in rows if s.terminal_id == term.id]
        terminals.append(w.AcquiringTerminal(id=term.id, title=term.title, total=sum((s.gross for s in mine), Z),
                                             fee=sum((s.fee for s in mine), Z),
                                             count=sum(s.operations_count for s in mine)))  # fmt: skip
    return w.AcquiringSummary(date_from=date_from, date_to=date_to, total=sum((s.gross for s in rows), Z),
                              fee_total=sum((s.fee for s in rows), Z), net_total=sum((s.net for s in rows), Z),
                              count=sum(s.operations_count for s in rows), terminals=terminals)  # fmt: skip


def statement(core: BankCore, acc: Account, date_from: date, date_to: date) -> w.Statement:
    """Остатки на начало и конец периода и обороты считает банк (Р-40)."""
    opening = acc.opening_balance
    debit = credit = Z
    rows = []
    for tr in sorted((t for t in core.data.transactions if t.account_id == acc.id), key=lambda t: (t.booked_at, t.id)):
        day = tr.booked_at.date()
        signed = tr.amount if tr.direction == "credit" else -tr.amount
        if day < date_from:
            opening += signed
        elif day <= date_to:
            rows.append(tr)
            if tr.direction == "debit":
                debit += tr.amount
            else:
                credit += tr.amount
    return w.Statement(account_id=acc.id, currency=acc.currency, date_from=date_from, date_to=date_to,
                       opening_balance=opening, closing_balance=opening - debit + credit, turnover_debit=debit,
                       turnover_credit=credit, transactions=[transaction(t) for t in rows],
                       generated_at=core.now())  # fmt: skip
