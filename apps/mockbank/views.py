"""Объекты имитации → модели контракта (`apps.common.bank`). Наружу банк отдаёт только их."""

from __future__ import annotations

from datetime import datetime, time

from apps.common import bank as c
from apps.common.clock import MINSK
from apps.mockbank.core import BankCore, Challenge, PhoneMsg
from apps.mockbank.seed import Account, Client, Counterparty, Document, Invoice, Obligation, Transaction
from apps.mockbank.texts import doc_type_title


def client_profile(cl: Client) -> c.ClientProfile:
    return c.ClientProfile(id=cl.id, name=cl.full_name, short_name=cl.display_name, unp=cl.unp)


def balance(core: BankCore, acc: Account) -> c.Balance:
    booked = core.booked(acc)
    reserved = core.reserved(acc)
    return c.Balance(account_id=acc.id, currency=acc.currency, balance=booked,
                     available=core.available(acc), blocked=reserved, as_of=core.now())  # fmt: skip


def account(core: BankCore, acc: Account, with_balance: bool = True) -> c.Account:
    return c.Account(id=acc.id, kind=acc.kind, title=acc.title, iban=acc.iban, currency=acc.currency,
                     status=acc.status, is_default=acc.is_default,
                     balance=balance(core, acc) if with_balance else None)  # fmt: skip


def transaction(tr: Transaction) -> c.Transaction:
    return c.Transaction(id=tr.id, account_id=tr.account_id, booked_at=tr.booked_at, direction=tr.direction,
                         amount=tr.amount, currency=tr.currency, counterparty_id=tr.counterparty_id,
                         counterparty_name=tr.counterparty_name, purpose=tr.purpose, document_id=tr.document_id,
                         category=tr.category)  # fmt: skip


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
    payee = c.Counterparty(id=doc.counterparty_id or "", name=doc.payee_name, unp=doc.payee_unp or None,
                           iban=doc.payee_iban, bic=doc.payee_bic, bank_name=core.bank_name_of(doc.payee_bic),
                           kind=_payee_kind(core, doc))  # fmt: skip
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
    fingerprint = core.fingerprint(doc)
    acc = next((a for a in core.data.accounts if a.id == doc.from_account_id), None)
    client = core.client(doc.client_id)
    payer = c.Payer(account_id=acc.id, iban=acc.iban, name=client.full_name, unp=client.unp) if acc else None
    has_amount = doc.amount > 0 or doc.counterparty_id is not None
    return c.Document(
        id=doc.id,
        number=str(doc.number),
        type=doc.type,
        title=doc_type_title(doc.type),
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
        status_history=[c.StatusChange(status=h.status, at=h.at, reason_code=_reason(doc, h.status))
                        for h in doc.status_history],  # fmt: skip
        reject_reason=reject,
        flags=[f for f in doc.flags if f in ("suspicious_content", "new_payee", "duplicate_suspected",
                                             "unusual_amount")],  # fmt: skip
        expires_at=doc.expires_at if doc.status in ("DRAFT", "AWAITING_SIGNATURE") else None,
        trace_id=doc.trace_id,
    )


def _reason(doc: Document, status: str) -> str | None:
    return doc.reject_code if status == "REJECTED" else None


def _payee_kind(core: BankCore, doc: Document) -> str:
    cp = next((x for x in core.data.counterparties if x.id == doc.counterparty_id), None)
    return cp.kind if cp else "legal"


def challenge(ch: Challenge) -> c.CodeChallenge:
    return c.CodeChallenge(challenge_id=ch.id, document_id=ch.document_id, fingerprint=ch.fingerprint,
                           expires_at=ch.expires_at, attempts_left=ch.attempts_left)  # fmt: skip


def phone_message(m: PhoneMsg) -> c.PhoneMessage:
    return c.PhoneMessage(id=m.id, received_at=m.received_at, sender=m.sender, text=m.text, code=m.code,
                          document_id=m.document_id)  # fmt: skip


def fx_as_of(core: BankCore) -> datetime:
    return datetime.combine(core.today, time(9, 0), tzinfo=MINSK)
