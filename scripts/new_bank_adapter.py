"""Заготовка переходника к банку по его описанию API (файл OpenAPI или Swagger). Простыми словами — docs/18-tz-day.md.

    py scripts/new_bank_adapter.py show   --file their-api.json               # что в их API есть и чего не хватает
    py scripts/new_bank_adapter.py create --file their-api.json --name tz     # файлы переходника и его проверки
    py scripts/new_bank_adapter.py check  --name tz                           # договорный набор на этом переходнике
    py scripts/new_bank_adapter.py remove --name tz
    py scripts/new_bank_adapter.py demo                                       # всё вместе на описании банка Б

Скрипт читает точки и модели банка, находит, какая точка отвечает какому методу `BankGateway`, переводит имена полей,
деньги, статусы и коды ошибок — и честно пишет списком, чего не хватает. Точки подписи в переходник не попадают
никогда: они перечислены отдельно, для модуля подтверждения. Последняя строка вывода — ADAPTER=OK или ADAPTER=FAIL.
"""

from __future__ import annotations

import argparse
import difflib
import importlib.util
import inspect
import json
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import typing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import hwcommon as hw  # noqa: E402

ROOT = hw.ROOT
MARK = "Заготовка scripts/new_bank_adapter.py"
GATEWAY_DIR = "apps/agent/gateway"
TEST_DIR = f"{GATEWAY_DIR}/tests"
VERBS = ("get", "post", "put", "patch", "delete")
API, FALLBACK, ABSENT = "банк", "замена", "нет в API"
ACCEPT = 3.0  # ниже — «не уверен»: точка не берётся, метод попадает в список «чего не хватает»
# Служебное и вход: в переходник не идёт, человек входит в самом банке.
SERVICE = {"auth", "login", "logout", "token", "oauth", "health", "metric", "doc", "service", "admin", "ping",
           "callback", "webhook", "session", "password", "register"}  # fmt: skip
# Подпись и исполнение: такой точки у помощника быть не может (неприкосновенное № 1).
SIGN = {"sign", "signature", "confirm", "confirmation", "approve", "approval", "authorize", "authorise", "execute",
        "submit", "otp", "acknowledge", "endorse", "endorsement", "authorization", "authorisation", "signoff",
        "подпис", "подтвержд", "исполн"}  # fmt: skip
# Одноразовый код под любым именем: его просят и вводят только на пути подписи.
CODE_WORDS = {"code", "otp", "sms", "pin", "tan", "totp", "passcode"}


class SpecError(ValueError):
    pass


# --- слова: как одно и то же называют в разных банках ---------------------------------------------------------------
CLIENT = {"client", "customer", "profile", "me", "user", "entrepreneur", "owner", "company", "organization", "whoami",
          "self"}  # fmt: skip
ACCOUNT = {"account", "ledger", "wallet", "acc"}
BALANCE = {"balance", "rest", "remainder", "saldo", "remain", "fund"}
MOVES = {"transaction", "movement", "operation", "entry", "history", "turnover", "posting", "activity", "journal"}
PARTY = {"counterparty", "contractor", "beneficiary", "partner", "payee", "recipient", "correspondent", "supplier"}
BILL = {"invoice", "bill"}
DUTY = {"obligation", "duty", "due", "tax", "liability", "calendar"}
TARIFF = {"tariff", "fee", "price", "commission"}
LIMIT = {"limit"}
FX = {"fx", "rate", "exchange", "forex", "quote"}
DOC = {"document", "order", "payment", "instruction", "transfer"}
CHECK = {"precheck", "dry", "check", "validate", "preview", "estimate", "calculate", "calculation", "simulate"}
PREPARED = {"draft", "prepared", "application", "request", "petition"}
CANCEL = {"cancel", "revoke", "withdraw", "recall", "annul", "discard", "cancellation", "withdrawal", "revocation",
          "annulment", "rollback"}  # fmt: skip


@dataclass(frozen=True)
class Rule:
    """Как узнать точку метода: глагол HTTP, слова последнего сегмента и строение адреса."""

    name: str
    http: tuple[str, ...]
    nouns: frozenset[str]
    shape: str = "list"  # list | one | any
    where: str = "collection"  # collection — /accounts, item — /accounts/{id}, child — /accounts/{id}/balance
    holder: frozenset[str] = frozenset()  # слово раньше в адресе: у остатка — счёт
    also: frozenset[str] = frozenset()  # ещё одно слово в сегменте: deposit + offer
    never: frozenset[str] = frozenset()
    text: tuple[str, ...] = ()  # корни слов в описании точки


def _rule(name: str, http: str, nouns: set[str], shape: str = "list", where: str = "collection", *,
          holder: set[str] | None = None, also: set[str] | None = None, never: set[str] | None = None,
          text: tuple[str, ...] = ()) -> Rule:  # fmt: skip
    return Rule(name, tuple(http.split("|")), frozenset(nouns), shape, where, frozenset(holder or ()),
                frozenset(also or ()), frozenset(never or ()), text)  # fmt: skip


OFFER = {"offer", "product", "proposal"}
RULES: tuple[Rule, ...] = (
    _rule("get_profile", "get", CLIENT, "one", text=("клиент", "профил")),
    _rule("list_accounts", "get", ACCOUNT, text=("счета", "счетов")),
    _rule("get_balance", "get", BALANCE, "one", "child", holder=ACCOUNT, text=("остат", "баланс")),
    _rule("list_transactions", "get", MOVES, "list", "child", holder=ACCOUNT, text=("операци", "выписк", "движен")),
    _rule("search_counterparties", "get", PARTY, text=("контрагент", "получател")),
    _rule("get_counterparty", "get", PARTY, "one", "item", text=("контрагент", "получател")),
    _rule("list_invoices", "get", BILL, text=("счета на оплату", "счёт на оплату")),
    _rule("list_obligations", "get", DUTY, text=("налог", "обязательн")),
    _rule("get_tariffs", "get", TARIFF, never={"plan", "package"}, text=("тариф", "комисси")),
    _rule("get_limits", "get", LIMIT, "one", text=("лимит",)),
    _rule("get_fx_rates", "get", FX, text=("курс",)),
    _rule("precheck_payment", "post", CHECK, "one", text=("предпровер", "рассчит")),
    _rule("get_document", "get", DOC, "one", "item", text=("документ", "платёж")),
    _rule("list_documents", "get", DOC, text=("документ", "платеж")),
    _rule("create_payment_draft", "post", DOC, "one", never=PREPARED | CHECK, text=("создать", "платёж", "поручен")),
    _rule("create_document", "post", PREPARED, "one", text=("черновик", "заявк")),
    _rule("update_draft", "patch|put", DOC, "one", "item", text=("измен", "правк")),
    _rule("cancel_draft", "post|delete", CANCEL, "any", "child", holder=DOC, text=("отмен", "отзыв")),
    _rule("flag_invoice", "post", {"flag", "mark"}, "any", "child", holder=BILL),
    _rule("hold_for_fraud", "post", {"fraud", "antifraud", "hold"}, "any", "child", holder=DOC),
    _rule("link_phone", "post", {"telegram", "phone"}, "any"),
    _rule("void_codes", "post", {"void"}, "any"),
    _rule("list_cards", "get", {"card"}, never=OFFER, text=("карт",)),
    _rule("list_employees", "get", {"employee", "staff", "worker"}, text=("сотрудник",)),
    _rule("list_templates", "get", {"template", "sample"}, text=("шаблон",)),
    _rule("list_schedules", "get", {"schedule", "recurring", "standing"}, text=("расписан", "регулярн")),
    _rule("list_deposit_offers", "get", {"deposit"}, also=OFFER, text=("депозит",)),
    _rule("list_deposits", "get", {"deposit"}, never=OFFER, text=("депозит", "вклад")),
    _rule("list_credit_offers", "get", {"credit", "loan", "overdraft"}, also=OFFER, text=("кредит",)),
    _rule("get_acquiring_summary", "get", {"acquiring", "terminal", "pos"}, "one", text=("эквайринг",)),
    _rule("get_statement", "get", {"statement", "extract"}, "one", "child", holder=ACCOUNT,
          never={"report", "file"}, text=("выписк",)),
    _rule("get_statement_report", "get", {"statement", "extract"}, "one", "child", holder=ACCOUNT, also={"report"}),
    _rule("get_spending_report", "get", {"spending", "expense"}, "one"),
    _rule("get_spending_trends", "get", {"trend"}, "one"),
    _rule("get_monthly_flows", "get", {"monthly"}, "one"),
    _rule("list_loans", "get", {"loan", "credit"}, never=OFFER, text=("кредит",)),
    _rule("preview_early_repayment", "get", {"early", "prepayment"}, "one", "child", holder={"loan", "credit"}),
    _rule("quote_full_repayment", "get", {"full", "closing"}, "one", "child", holder={"loan", "credit"}),
    _rule("list_card_products", "get", {"card"}, also=OFFER, text=("карт",)),
    _rule("get_cashback_report", "get", {"cashback"}, "one"),
    _rule("get_savings_report", "get", {"saving", "economy"}, "one"),
    _rule("list_tariff_plans", "get", {"tariff", "plan"}, also={"plan", "package"}, text=("пакет",)),
    _rule("get_capabilities", "get", {"capability", "ability", "feature"}, "one"),
    _rule("get_overdraft", "get", {"overdraft"}, "one", never=OFFER, text=("овердрафт",)),
    _rule("get_overdraft", "get", {"credit"}, "one", also={"line"}, never=OFFER),
)  # fmt: skip
SIGN_RULES: tuple[tuple[str, frozenset[str]], ...] = (
    ("request_signature_code", frozenset(CODE_WORDS)),
    ("acknowledge_fraud_hold", frozenset({"acknowledge"})),
    ("sign_document", frozenset({"sign", "confirm", "confirmation", "approve", "approval", "signature", "authorize",
                                 "authorization", "submit", "endorse", "endorsement", "signoff"})),
)

# Наше поле → как его называют. Порядок — от самого точного слова к запасному.
SYN: dict[str, tuple[str, ...]] = {
    "id": ("id", "uid", "guid", "uuid", "ref", "externalId", "key"),
    "title": ("title", "name", "caption", "label", "displayName", "productName", "description"),
    "name": ("name", "fullName", "title", "legalName", "companyName", "organizationName", "displayName"),
    "short_name": ("shortName", "displayName", "firstName", "alias", "name", "fullName"),
    "unp": ("unp", "taxId", "payerId", "taxNumber", "taxpayerId", "tin", "registrationNumber", "payerNumber"),
    "iban": ("iban", "accountNo", "accountNumber", "accountIban", "accNumber", "account", "number"),
    "bic": ("bic", "swift", "bankBic", "swiftCode", "bankCode"),
    "bank_name": ("bankName", "bankTitle", "bank"),
    "currency": ("currency", "ccy", "curr", "currencyCode", "cur"),
    "amount": ("amount", "sum", "value", "paymentAmount", "total", "money"),
    "balance": ("balance", "rest", "saldo", "remainder", "currentBalance", "bookBalance"),
    "available": ("available", "freeRest", "availableBalance", "availableAmount", "freeBalance", "free"),
    "blocked": ("blocked", "held", "reserved", "onHold", "lockedAmount"),
    "as_of": ("asOf", "actualAt", "updatedAt", "timestamp", "date", "moment"),
    "account_id": ("accountId", "ledgerId", "walletId", "accId", "account", "ledger", "wallet"),
    "from_account_id": ("fromAccountId", "debitLedgerId", "debitAccountId", "sourceAccountId", "payerAccountId",
                        "fromWalletId", "sourceWalletId", "debitWalletId", "payerWalletId", "fromLedgerId",
                        "accountId", "ledgerId", "walletId", "fromAccount", "fromWallet", "sourceAccount",
                        "sourceWallet", "debitAccount", "debitWallet", "payerAccount", "fromLedger", "sourceLedger"),
    "to_account_id": ("toAccountId", "creditLedgerId", "creditAccountId", "targetAccountId", "toAccount"),
    "booked_at": ("bookedAt", "postedAt", "operationDate", "executedAt", "date", "time", "timestamp", "createdAt",
                  "valueDate", "moment", "dateTime", "bookingDateTime", "operationTime", "happenedAt", "occurredAt"),
    "direction": ("direction", "side", "flow", "type", "debitCredit", "sign"),
    "counterparty_id": ("counterpartyId", "beneficiaryId", "contractorId", "partnerId", "payeeId", "recipientId",
                        "supplierId"),
    "counterparty_name": ("counterpartyName", "beneficiaryName", "contractorName", "partnerName", "payeeName",
                          "recipientName", "counterparty", "beneficiary"),
    "counterparty": ("counterparty", "beneficiary", "contractor", "partner", "payee", "recipient"),
    "purpose": ("purpose", "payDetails", "paymentPurpose", "details", "description", "narrative", "remittanceInfo",
                "comment", "text"),
    "purpose_code": ("purposeCode", "payCode", "detailsCode"),
    "document_id": ("documentId", "orderId", "paymentId", "docId"),
    "invoice_id": ("invoiceId", "billId"),
    "obligation_id": ("obligationId", "dutyId"),
    "status": ("status", "state", "stage"),
    "number": ("number", "regNo", "no", "docNumber", "documentNumber", "orderNumber", "num", "orderNo", "docNo",
               "paymentNo", "paymentNumber"),
    "fingerprint": ("fingerprint", "hash", "checksum", "etag", "digest", "version", "revision"),
    "expected_fingerprint": ("expectedFingerprint", "fingerprint", "expectedHash", "ifMatch", "etag", "expectedVersion",
                             "version"),
    "created_at": ("createdAt", "created", "creationDate", "date", "timestamp", "createdMoment", "createdOn",
                   "createdTime", "creationDateTime"),
    "updated_at": ("updatedAt", "modifiedAt", "changedAt", "changedMoment", "updatedMoment", "modifiedOn"),
    "fee": ("fee", "commission", "charge", "feeAmount"),
    "fee_total": ("feeTotal", "fee", "commission", "totalFee"),
    "total_debit": ("totalDebit", "debitTotal", "totalAmount", "toDebit", "total"),
    "available_after": ("availableAfter", "restAfter", "balanceAfter", "freeRestAfter"),
    "shortfall": ("shortfall", "lack", "missing", "deficit"),
    "due_date": ("dueDate", "payUntil", "deadline", "due", "payBefore"),
    "issued_at": ("issuedAt", "issueDate", "issued", "date", "createdAt"),
    "paid_amount": ("paidAmount", "paid", "paidSum"),
    "description": ("description", "comment", "text", "note", "subject"),
    "recipient_id": ("recipientId", "payeeId", "beneficiaryId", "counterpartyId"),
    "execute_on": ("executeOn", "executionDate", "payDate", "valueDate", "plannedDate"),
    "urgent": ("urgent", "isUrgent", "express"),
    "single_payment_max": ("singlePaymentMax", "perPayment", "single", "maxPayment", "onePaymentLimit"),
    "daily_max": ("dailyMax", "perDay", "daily", "dayLimit"),
    "daily_used": ("dailyUsed", "usedToday", "dayUsed"),
    "monthly_max": ("monthlyMax", "perMonth", "monthly", "monthLimit"),
    "monthly_used": ("monthlyUsed", "usedThisMonth", "monthUsed"),
    "buy": ("buy", "bid", "purchase", "buyRate"),
    "sell": ("sell", "ask", "sale", "sellRate"),
    "code": ("code", "kind", "id", "type"),
    "fixed": ("fixed", "fixedAmount", "flat", "amount", "sum"),
    "percent": ("percent", "rate", "percentage"),
    "min_fee": ("minFee", "min", "minAmount", "minCommission"),
    "max_fee": ("maxFee", "max", "maxAmount", "maxCommission"),
    "kind": ("kind", "type", "category", "class"),
    "type": ("type", "kind", "docType", "documentType", "orderType"),
    "is_default": ("isDefault", "default", "primary", "main", "isMain"),
    "is_new": ("isNew", "new", "firstTime"),
    "payments_count": ("paymentsCount", "payCount", "operationsCount"),
    "last_payment_at": ("lastPaymentAt", "lastPayment", "lastPaidAt"),
    "usual_amount": ("usualAmount", "usualSum", "averageAmount", "median"),
    "score": ("score", "similarity", "relevance", "match"),
    "matched_by": ("matchedBy", "matchBy", "foundBy"),
    "payer": ("payer", "debtor", "sender"),
    "payee": ("payee", "beneficiary", "recipient", "creditor", "counterparty", "receiver", "contractor", "partner"),
    "fields": ("fields", "payment", "data", "body", "content"),
    "reason_code": ("reasonCode", "reason", "code"),
    "bank_message": ("bankMessage", "message", "text"),
    "at": ("at", "date", "timestamp", "changedAt", "time"),
    "account_status": ("accountStatus", "ledgerStatus", "accountState"),
    "tariff_code": ("tariffCode", "feeCode"),
    "duplicate_of": ("duplicateOf", "twinOf", "duplicate"),
    "confirmation": ("confirmation", "confirmBy", "signMethod", "confirmationMethod"),
    "holder": ("holder", "owner", "cardholder", "holderName"),
    "masked_number": ("maskedNumber", "mask", "maskedPan", "pan", "number"),
    "expires": ("expires", "expiry", "expireDate", "validThru"),
    "date_from": ("dateFrom", "since", "from", "startDate", "start", "begin", "fromDate"),
    "date_to": ("dateTo", "until", "to", "endDate", "end", "finish", "toDate"),
    "expires_at": ("expiresAt", "validUntil", "expireAt", "validTill", "expiresMoment"),
    "idempotency_key": ("idempotencyKey", "clientRequestId", "externalId", "requestId", "uniqueKey"),
    "flag": ("flag", "mark", "label", "kind"),
    "signals": ("signals", "reasons", "signs"),
    "chat_id": ("chatId", "telegramId", "chat"),
    "rate_percent": ("ratePercent", "rate", "interest", "percent"),
    "conditions": ("conditions", "terms", "note"),
    "details": ("details", "info", "extra", "data", "params"),
}
# Параметры строки запроса: наш аргумент → как его называют.
ARGS: dict[str, tuple[str, ...]] = {
    "date_from": ("date_from", "since", "from", "startDate", "start", "dateFrom", "begin", "fromDate", "fromMoment",
                  "sinceMoment", "startMoment", "dateTimeFrom", "fromDateTime", "fromTime", "startTime", "periodStart",
                  "fromTimestamp", "createdFrom", "createdAfter"),
    "date_to": ("date_to", "until", "to", "endDate", "end", "dateTo", "finish", "toDate", "till", "toMoment",
                "tillMoment", "untilMoment", "endMoment", "dateTimeTo", "toDateTime", "toTime", "endTime", "periodEnd",
                "toTimestamp", "createdTo", "createdBefore"),
    "query": ("q", "query", "search", "text", "word", "filter", "term", "name", "find", "contains"),
    "word": ("q", "query", "search", "word", "text", "filter", "find"),
    "direction": ("direction", "side", "flow", "type"),
    "counterparty_id": ("counterparty_id", "beneficiaryId", "contractorId", "partnerId", "payeeId", "recipientId"),
    "amount_min": ("amount_min", "sumMin", "minAmount", "amountFrom", "sumFrom", "min"),
    "amount_max": ("amount_max", "sumMax", "maxAmount", "amountTo", "sumTo", "max"),
    "limit": ("limit", "size", "pageSize", "per_page", "count", "top", "perPage", "page_size", "pageLimit", "rows",
              "maxResults", "rowsPerPage", "take", "max"),
    "status": ("status", "state", "stage"),
    "due_before": ("due_before", "dueBefore", "dueTo", "deadline", "payBefore"),
    "account_id": ("account_id", "ledgerId", "accountId", "account", "ledger", "walletId", "wallet"),
    "idempotency_key": ("idempotency_key", "uniqueKey", "clientRequestId", "externalId", "idempotencyKey"),
    "number": ("number", "regNo", "docNumber", "no", "orderNo", "docNo", "orderNumber"),
    "category": ("category",),
    "group_by": ("group_by", "groupBy", "group"),
    "month": ("month",),
    "months": ("months", "period"),
    "mode": ("mode", "kind"),
    "amount": ("amount", "sum"),
    "doc_type": ("type", "docType", "documentType", "kind"),
    "cursor": ("cursor", "pageToken", "page_token", "after", "next", "continuation"),
    "page": ("page", "pageNumber", "page_number", "p", "pageNo", "page_no", "pageNum", "pageIndex", "page_index",
             "currentPage", "pg"),
    "offset": ("offset", "skip", "startIndex", "firstResult", "start_index", "from_index"),
}
# Значения перечислений: наше → как это называют. Общая приставка («DOC_», «E_») отбрасывается.
VALUES: dict[str, dict[str, tuple[str, ...]]] = {
    "status.document": {
        "DRAFT": ("draft", "new", "created", "prepared", "initial"),
        "AWAITING_SIGNATURE": ("awaiting_signature", "to_sign", "for_sign", "pending_signature", "unsigned", "on_sign",
                               "waiting_signature", "wait_sign", "awaiting_confirmation", "to_confirm", "unconfirmed",
                               "pending_confirmation", "awaiting_approval", "pending_approval"),
        "SIGNED": ("signed", "confirmed", "authorized", "endorsed"),
        "ACCEPTED": ("accepted", "in_work", "processing", "in_progress", "in_process", "pending", "queued", "sent"),
        "EXECUTED": ("executed", "done", "completed", "paid", "processed", "success", "finished", "settled", "posted"),
        "REJECTED": ("rejected", "refused", "declined", "failed", "denied"),
        "CANCELLED": ("cancelled", "canceled", "revoked", "withdrawn", "annulled", "deleted"),
        "EXPIRED": ("expired", "outdated", "timeout"),
    },
    "direction": {
        "debit": ("debit", "d", "dr", "out", "outgoing", "expense", "withdrawal", "minus", "payment"),
        "credit": ("credit", "c", "cr", "in", "incoming", "income", "deposit", "plus", "receipt"),
        "incoming": ("incoming", "in", "received", "payable", "from_supplier"),
        "outgoing": ("outgoing", "out", "issued", "sent", "receivable", "to_customer"),
    },
    "status.invoice": {
        "unpaid": ("unpaid", "open", "new", "pending", "active", "issued"),
        "partially_paid": ("partially_paid", "partial", "partly"),
        "paid": ("paid", "closed", "settled", "done"),
        "overdue": ("overdue", "late", "expired"),
        "cancelled": ("cancelled", "canceled", "void"),
    },
    "status.account": {
        "active": ("active", "open", "opened", "ok", "working"),
        "blocked": ("blocked", "locked", "arrested", "frozen", "suspended"),
        "closed": ("closed", "deleted"),
    },
    "status.obligation": {
        "upcoming": ("upcoming", "planned", "pending", "new", "open"),
        "paid": ("paid", "done", "closed"),
        "overdue": ("overdue", "late"),
    },
    "kind.account": {
        "current": ("current", "settlement", "main", "checking", "business"),
        "currency": ("currency", "foreign", "fx"),
        "card": ("card",),
        "deposit": ("deposit", "saving", "savings"),
    },
    "kind.counterparty": {
        "legal": ("legal", "company", "organization", "corporate", "juridical"),
        "individual_entrepreneur": ("individual_entrepreneur", "entrepreneur", "sole", "ie"),
        "person": ("person", "individual", "private", "physical"),
        "budget": ("budget", "state", "government", "tax"),
    },
    "kind.obligation": {
        "tax": ("tax",),
        "fszn": ("fszn", "social", "pension", "insurance"),
        "other": ("other", "misc"),
    },
    "error": {
        "INSUFFICIENT_FUNDS": ("insufficient_funds", "no_funds", "not_enough_money", "low_balance", "funds"),
        "INVALID_REQUISITES": ("invalid_requisites", "bad_details", "invalid", "validation", "validation_error",
                               "bad_request", "wrong_details", "invalid_data"),
        "ACCOUNT_BLOCKED": ("account_blocked", "ledger_locked", "account_locked", "blocked", "locked", "frozen"),
        "LIMIT_EXCEEDED": ("limit_exceeded", "over_limit", "limit"),
        "NOT_FOUND": ("not_found", "no_such", "missing", "unknown_object", "does_not_exist"),
        "AMBIGUOUS": ("ambiguous", "several", "multiple"),
        "DUPLICATE_SUSPECTED": ("duplicate_suspected", "twin", "duplicate", "repeated"),
        "COMPLIANCE_HOLD": ("compliance_hold", "on_review", "compliance", "manual_review", "hold"),
        "BANK_UNAVAILABLE": ("bank_unavailable", "down", "unavailable", "maintenance", "internal", "internal_error"),
        "STATUS_UNKNOWN": ("status_unknown", "unsure", "unknown", "timeout"),
        "ALREADY_PROCESSED": ("already_processed", "done_before", "conflict", "idempotency", "already_done"),
        "ACCESS_DENIED": ("access_denied", "forbidden", "unauthorized", "denied", "no_access", "bad_token"),
        "SIGNATURE_INVALID": ("signature_invalid", "bad_confirm", "wrong_code", "invalid_signature", "bad_code"),
    },
}
LIST_KEYS = ("items", "rows", "list", "data", "results", "result", "records", "elements", "content", "values",
             "entries")  # fmt: skip
TOTAL_KEYS = ("totalPages", "total_pages", "pages", "pageCount", "pagesTotal", "page_count", "lastPage")
# По этим словам видно, что список отдаётся страницами, даже если как их листать, узнать не удалось.
PAGED_WORDS = {"page", "offset", "cursor", "pages", "next", "skip", "perpage", "total", "hasmore", "hasnext"}
NEXT_KEYS = ("next_cursor", "nextPage", "nextCursor", "next", "cursor", "pageToken", "continuation", "nextPageToken")
PAGE_WORDS = {"nextcursor", "nextpage", "next", "cursor", "pagetoken", "total", "count", "page", "size", "limit",
              "offset", "hasmore", "hasnext", "pages", "totalcount", "totalpages"}  # fmt: skip
GENERIC_TAIL = {"summary", "report", "total", "info", "list", "all", "search"}
ENVELOPE_KEYS = ("data", "result", "payload", "response", "body", "content")
OK_KEYS = ("ok", "success", "isSuccess", "successful")
ERROR_KEYS = {
    "root": ("error", "fault", "problem", "failure", "err"),
    "code": ("code", "kind", "errorCode", "type", "key", "error"),
    "text": ("message", "text", "title", "detail", "description", "msg"),
    "at": ("field", "at", "path", "param", "property", "pointer"),
    "info": ("details", "info", "context", "meta", "extra", "data"),
}
KEY_HEADER_WORDS = ("idempot", "unique", "dedup", "request-key")
TRACE_HEADER_WORDS = ("trace", "chain", "correlation", "request-id")
CHANNEL_HEADER_WORDS = ("channel", "source", "origin", "client-app")


# --- разбор описания ------------------------------------------------------------------------------------------------
def tokens(name: str) -> list[str]:
    """«beneficiaryId» → [beneficiary, id]; «fx-rates» → [fx, rate]: слова без множественного числа."""
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", name)
    out = []
    for word in re.findall(r"[a-zа-яё0-9]+", spaced.lower()):
        if word.endswith("ies") and len(word) > 4:
            word = word[:-3] + "y"
        elif word.endswith(("xes", "ches", "shes", "sses")):
            word = word[:-2]
        elif word.endswith("s") and not word.endswith(("ss", "us", "is")) and len(word) > 3:
            word = word[:-1]
        out.append(word)
    return out


def flat(name: str) -> str:
    return "".join(re.findall(r"[a-z0-9]+", re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).lower()))


@dataclass
class Param:
    name: str
    where: str  # path | query | header
    required: bool = False
    schema: dict[str, Any] = field(default_factory=dict)


@dataclass
class Point:
    """Точка API: глагол, адрес, параметры, тело и ответ."""

    verb: str
    path: str
    params: list[Param]
    body: dict[str, Any] | None
    reply: dict[str, Any] | None  # схема данных, уже без конверта
    items: str = ""  # путь к списку внутри данных; «.» — данные и есть список; пусто — не список
    following: str = ""  # где в ответе ссылка на продолжение списка
    total: str = ""  # где в ответе число страниц
    paged: bool = False  # ответ похож на страницу: есть «всего», «страница», «дальше»
    text: str = ""

    @property
    def segments(self) -> list[str]:
        return [s for s in self.path.strip("/").split("/") if s]

    @property
    def words(self) -> list[str]:
        """Слова последнего постоянного сегмента."""
        fixed = [s for s in self.segments if not s.startswith("{")]
        return tokens(fixed[-1]) if fixed else []

    @property
    def before(self) -> set[str]:
        """Слова всех сегментов раньше последнего постоянного."""
        fixed = [s for s in self.segments if not s.startswith("{")]
        return {w for s in fixed[:-1] for w in tokens(s)}

    @property
    def holes(self) -> list[str]:
        return [s[1:-1] for s in self.segments if s.startswith("{")]

    @property
    def where(self) -> str:
        if not self.segments:
            return "collection"
        if self.segments[-1].startswith("{"):
            return "item"
        return "child" if self.holes else "collection"

    @property
    def is_list(self) -> bool:
        return bool(self.items)

    def query(self, name: str) -> str | None:
        """Как этот параметр называется у банка; нет такого — None."""
        have = {flat(p.name): p.name for p in self.params if p.where == "query"}
        for word in ARGS.get(name, (name,)):
            if flat(word) in have:
                return have[flat(word)]
        return None

    def __str__(self) -> str:
        return f"{self.verb.upper()} {self.path}"


class Description:
    """Описание API: OpenAPI 3.0/3.1 или Swagger 2.0, JSON или YAML."""

    def __init__(self, raw: dict[str, Any]) -> None:
        if not isinstance(raw, dict) or "paths" not in raw:
            raise SpecError("это не описание API: в файле нет раздела paths")
        self.raw = upgrade(raw) if str(raw.get("swagger", "")).startswith("2") else raw
        self.title = str((self.raw.get("info") or {}).get("title") or "API банка")
        self.notes: list[str] = []
        self.envelope, self.ok_flag = "", ""
        self.service: list[str] = []
        self.signing: list[Point] = []
        self.prefix = self._prefix()
        self.points = self._points()

    @classmethod
    def load(cls, path: Path) -> Description:
        text = path.read_text(encoding="utf-8-sig")
        if path.suffix.lower() in (".yaml", ".yml"):
            import yaml

            return cls(yaml.safe_load(text))
        try:
            return cls(json.loads(text))
        except ValueError:
            import yaml

            return cls(yaml.safe_load(text))

    # схемы
    def schema(self, node: Any, depth: int = 0) -> dict[str, Any]:
        """Схема без ссылок, «allOf» — слитая, из «anyOf» с null — непустой вариант."""
        if not isinstance(node, dict) or depth > 12:
            return {}
        if "$ref" in node:
            cur: Any = self.raw
            for part in str(node["$ref"]).lstrip("#/").split("/"):
                cur = cur.get(part.replace("~1", "/").replace("~0", "~"), {}) if isinstance(cur, dict) else {}
            return self.schema(cur, depth + 1)
        if "allOf" in node:
            out: dict[str, Any] = {k: v for k, v in node.items() if k != "allOf"}
            for part in node["allOf"]:
                part = self.schema(part, depth + 1)
                out = {**part, **out, "properties": {**part.get("properties", {}), **out.get("properties", {})},
                       "required": [*part.get("required", []), *out.get("required", [])]}  # fmt: skip
            return out
        for key in ("anyOf", "oneOf"):
            if key in node:
                variants = [self.schema(v, depth + 1) for v in node[key]]
                real = [v for v in variants if v.get("type") != "null"]
                if real:
                    return {**{k: v for k, v in node.items() if k != key}, **real[0]}
        kind = node.get("type")
        if isinstance(kind, list):
            node = {**node, "type": next((k for k in kind if k != "null"), "string")}
        if "properties" in node and "type" not in node:
            node = {**node, "type": "object"}
        return node

    def props(self, node: Any) -> dict[str, dict[str, Any]]:
        schema = self.schema(node)
        return {n: self.schema(s) for n, s in (schema.get("properties") or {}).items()}

    # точки
    def _prefix(self) -> str:
        servers = self.raw.get("servers") or []
        base = str(servers[0].get("url") or "") if servers and isinstance(servers[0], dict) else ""
        path = re.sub(r"^[a-z]+://[^/]+", "", base).rstrip("/")
        paths = [p for p in self.raw["paths"] if not set(tokens(p)) & SERVICE]
        heads = [re.match(r"^((?:/(?:api|v\d+|open-api|openapi|rest|bank|business))+)(?=/)", p) for p in paths]
        found = {m.group(1) if m else "" for m in heads}
        self.inner = found.pop() if len(found) == 1 else ""
        return path + self.inner

    def _points(self) -> list[Point]:
        out = []
        for raw_path, item in self.raw["paths"].items():
            path = raw_path[len(self.inner) :] if self.inner and raw_path.startswith(self.inner) else raw_path
            shared = item.get("parameters") or []
            for verb in VERBS:
                op = item.get(verb)
                if not isinstance(op, dict):
                    continue
                point = self._point(verb, path, op, shared)
                words = set(tokens(path))
                if words & SERVICE:
                    self.service.append(str(point))
                elif self._signs(point, op):
                    self.signing.append(point)
                else:
                    out.append(point)
        return out

    def _signs(self, point: Point, op: dict[str, Any]) -> bool:
        """Точка подписи или исполнения: записывает и называется словом подписи. Чтение журналов подписи — не она."""
        if point.verb == "get":
            return False
        tail = {w for s in point.segments if not s.startswith("{") for w in tokens(s)}
        named = set(tokens(str(op.get("operationId") or "")))
        if tail & CODE_WORDS and not tail & {"void", "revoke", "cancel"}:
            return True  # запрос или ввод одноразового кода — это путь подписи
        if bool((tail | named) & SIGN):
            return True
        # слово другое, а пропуск — подписи: точка пускает не тем пропуском, которым читают и готовят
        own = {name for item in op.get("security") or [] for name in item}
        return bool(own and all(re.search(r"sign|подпис|confirm|otp|pin\b", self._scheme(n), re.I) for n in own))

    def _scheme(self, name: str) -> str:
        """Имя и описание способа входа одной строкой: «SignerToken X-Signer-Token пропуск подписи»."""
        item = self.schema(((self.raw.get("components") or {}).get("securitySchemes") or {}).get(name) or {})
        return " ".join(str(x) for x in (name, item.get("name"), item.get("description")) if x)

    def _point(self, verb: str, path: str, op: dict[str, Any], shared: list[Any]) -> Point:
        params = []
        for p in [*shared, *(op.get("parameters") or [])]:
            p = self.schema(p) if "$ref" in p else p
            if p.get("in") in ("path", "query", "header"):
                params.append(Param(p["name"], p["in"], bool(p.get("required")), self.schema(p.get("schema"))))
        body = None
        content = (self.schema(op.get("requestBody")) or {}).get("content") or {}
        for mime, part in content.items():
            if "json" in mime or mime == "*/*":
                body = self.schema(part.get("schema"))
        reply = self._reply(op)
        text = " ".join(str(op.get(k) or "") for k in ("operationId", "summary", "description")).lower()
        point = Point(verb, path, params, body, reply, text=text)
        if reply is not None:
            self._open(point)
        return point

    def _reply(self, op: dict[str, Any]) -> dict[str, Any] | None:
        for code in ("200", "201", "202", "default"):
            answer = self.schema((op.get("responses") or {}).get(code))
            for mime, part in (answer.get("content") or {}).items():
                if ("json" in mime or mime == "*/*") and part.get("schema") is not None:
                    return self.schema(part["schema"])
        return None

    def _open(self, point: Point) -> None:
        """Снять конверт и найти список: {ok, data: {rows: […]}} → данные, путь к строкам, продолжение."""
        schema = point.reply or {}
        props = self.props(schema)
        flags = [k for k in OK_KEYS if k in props]
        wrap = next((k for k in ENVELOPE_KEYS if k in props), "")
        meta = set(props) - {wrap}
        if wrap and (flags or meta <= {"meta", "error", "errors", "message", "code", "status", "traceId", "timestamp"}):
            inner = props[wrap]
            if flags or inner.get("type") in ("object", "array"):
                self.envelope, self.ok_flag = wrap, flags[0] if flags else self.ok_flag
                schema = inner
        if schema.get("type") == "array":
            point.items, point.reply = ".", self.schema(schema.get("items"))
            return
        props = self.props(schema)
        arrays = [k for k, v in props.items() if v.get("type") == "array"]
        rows = next((k for k in LIST_KEYS if k in arrays), "")
        if not rows and len(arrays) == 1 and {flat(k) for k in props if k != arrays[0]} <= PAGE_WORDS:
            rows = arrays[0]
        if rows:
            point.items, point.reply = rows, self.schema(props[rows].get("items"))
            point.following = next((k for k in NEXT_KEYS if k in props and k != rows), "")
            point.total = next((k for k in TOTAL_KEYS if k in props), "")
            point.paged = bool({w for k in props for w in tokens(k)} & PAGED_WORDS)
        else:
            point.reply = schema

    def auth(self) -> tuple[str, str, str]:
        """(заголовок пропуска, приставка, пояснение для списка «чего не хватает»)."""
        for item in ((self.raw.get("components") or {}).get("securitySchemes") or {}).values():
            item = self.schema(item)
            if item.get("type") == "apiKey" and item.get("in") == "header":
                return str(item["name"]), "", ""
            if item.get("type") == "http" and str(item.get("scheme", "")).lower() == "bearer":
                return "Authorization", "Bearer ", ""
            if item.get("type") in ("oauth2", "openIdConnect"):
                return "Authorization", "Bearer ", ""
        return "Authorization", "Bearer ", "в описании не сказано, как передаётся пропуск: взят «Authorization: Bearer»"

    def header(self, marks: tuple[str, ...]) -> str:
        for point in self.points:
            for p in point.params:
                if p.where == "header" and any(m in p.name.lower() for m in marks):
                    return p.name
        return ""

    def errors(self) -> tuple[dict[str, str], list[str]]:
        """Как устроено тело ошибки: где код, текст, поле и подробности; и все коды банка."""
        for item in self.raw["paths"].values():
            for verb in VERBS:
                for code, answer in ((item.get(verb) or {}).get("responses") or {}).items():
                    if str(code)[:1] not in "45" and str(code) != "default":
                        continue
                    for mime, part in (self.schema(answer).get("content") or {}).items():
                        if "json" in mime or mime == "*/*":
                            found = self._error_shape(self.schema(part.get("schema")))
                            if found:
                                return found
        return {}, []

    @staticmethod
    def _kop(name: str, prop: dict[str, Any]) -> bool:
        text = f"{name} {prop.get('description', '')}".lower()
        return prop.get("type") == "integer" and bool(re.search(r"cent|minor|kop|коп", text))

    def _error_shape(self, schema: dict[str, Any]) -> tuple[dict[str, str], list[str]] | None:
        props = self.props(schema)
        root = next((k for k in ERROR_KEYS["root"] if props.get(k, {}).get("type") == "object"), "")
        inner = self.props(props[root]) if root else props
        shape = {"root": root}
        for part in ("code", "text", "at", "info"):
            shape[part] = next((k for k in ERROR_KEYS[part] if k in inner and k not in shape.values()), "")
        if not shape["code"] or "loc" in inner:
            return None
        shape["about"] = str(inner[shape["code"]].get("description") or "")
        plain = set(inner) - set(shape.values()) - {"type", "title", "status", "detail", "instance"}
        if not shape["info"] and plain:
            shape["info"] = "."  # подробности лежат рядом с кодом, а не отдельным объектом (problem+json)
            shape["minor"] = ",".join(sorted(k for k in plain if self._kop(k, inner[k])))
        return shape, [str(v) for v in inner[shape["code"]].get("enum") or []]


# Коды «P-1007», «E42» сами ничего не говорят, но их часто объясняют в описании: «P-1007 не хватает денег».
CODE_TEXT: tuple[tuple[str, str], ...] = (
    (r"не\s*хват|недостат|insufficient|not enough", "INSUFFICIENT_FUNDS"),
    (r"заморож|заблокир|арест|frozen|blocked", "ACCOUNT_BLOCKED"),
    (r"предел|лимит|limit", "LIMIT_EXCEEDED"),
    (r"пин|одноразов|код\w* подпис|подпис\w* не|otp|wrong code|signature", "SIGNATURE_INVALID"),
    (r"ключ\w* (?:повтор|идемпот)|idempot", "ALREADY_PROCESSED"),
    (r"уже есть|двойн|дубл|duplicate", "DUPLICATE_SUSPECTED"),
    (r"состояни|статус\w* не|уже (?:подпис|исполн|отмен)|state|already", "ALREADY_PROCESSED"),
    (r"не найден|нет такого|not found|no such", "NOT_FOUND"),
    (r"пропуск|токен|доступ\w* (?:нет|запрещ)|авториз|unauthor|forbidden|token", "ACCESS_DENIED"),
    (r"недоступ|перегруз|техническ|unavailable|maintenance", "BANK_UNAVAILABLE"),
    (r"пол(?:е|я|ях)\b|реквизит|неверн|некоррект|формат|invalid|validation", "INVALID_REQUISITES"),
)


def codes_by_text(about: str, lost: list[str]) -> dict[str, str]:
    """Перевод кодов по словам описания: «P-1007 не хватает денег; P-1010 превышен предел»."""
    out: dict[str, str] = {}
    for code in lost:
        m = re.search(rf"(?<![\w-]){re.escape(code)}(?![\w-])[\s:—–=-]*([^;\n.]{{3,90}})", about)
        low = m.group(1).lower() if m else ""
        ours = next((name for rx, name in CODE_TEXT if re.search(rx, low)), None) if low else None
        if ours:
            out[code] = ours
    return out


def upgrade(raw: dict[str, Any]) -> dict[str, Any]:
    """Swagger 2.0 → то же в строении OpenAPI 3: тела, ответы, схемы и вход."""
    out = json.loads(json.dumps(raw).replace("#/definitions/", "#/components/schemas/"))
    out["components"] = {"schemas": out.pop("definitions", {}), "securitySchemes": {}}
    for name, item in (out.pop("securityDefinitions", None) or {}).items():
        if item.get("type") == "basic":
            item = {"type": "http", "scheme": "basic"}
        out["components"]["securitySchemes"][name] = item
    out["servers"] = [{"url": out.pop("basePath", "") or ""}]
    for item in out["paths"].values():
        for verb in VERBS:
            op = item.get(verb)
            if not isinstance(op, dict):
                continue
            keep = []
            for p in op.get("parameters") or []:
                if p.get("in") == "body":
                    op["requestBody"] = {"content": {"application/json": {"schema": p.get("schema") or {}}}}
                elif p.get("in") in ("path", "query", "header"):
                    schema = {k: v for k, v in p.items() if k in ("type", "format", "enum", "items")}
                    keep.append({**{k: v for k, v in p.items() if k in ("name", "in", "required")}, "schema": schema})
            op["parameters"] = keep
            for answer in (op.get("responses") or {}).values():
                if "schema" in answer:
                    answer["content"] = {"application/json": {"schema": answer.pop("schema")}}
    return out


# --- соответствие полей ---------------------------------------------------------------------------------------------
@dataclass
class Mapped:
    """Поле нашей модели нашлось у банка: путь, вид, значения, вложенные поля."""

    path: str
    kind: str
    values: dict[str, str] = field(default_factory=dict)
    nested: dict[str, Mapped] = field(default_factory=dict)


def field_kind(model: Any, name: str) -> tuple[str, Any, list[str]]:
    """Вид нашего поля: деньги, ставка, дата, вложенная модель…; вложенная модель; значения перечисления."""
    from decimal import Decimal
    from enum import EnumMeta

    from pydantic import BaseModel

    info = model.model_fields[name]
    note = info.annotation
    args = [a for a in typing.get_args(note) if a is not type(None)]
    origin = typing.get_origin(note)
    if origin is not None and len(args) == 1 and origin not in (list, dict, frozenset, set):
        note, origin = args[0], typing.get_origin(args[0])
    prop = (model.model_json_schema(mode="serialization").get("properties") or {}).get(name, {})
    for v in [prop, *prop.get("anyOf", [])]:
        if v.get("pattern") == r"^-?\d+\.\d{2}$":
            return "money", None, []
        if v.get("pattern") == r"^-?\d+(\.\d+)?$":
            return "rate", None, []
        if v.get("format") == "date-time":
            return "time", None, []
        if v.get("format") == "date":
            return "date", None, []
    if origin is list:
        inner = typing.get_args(note)[0]
        if isinstance(inner, type) and issubclass(inner, BaseModel):
            return "many", inner, []
        return "any", None, []
    if origin is dict:
        extra = prop.get("additionalProperties")
        return ("numbers" if isinstance(extra, dict) and extra.get("pattern") else "deep"), None, []
    if isinstance(note, EnumMeta):
        return "text", None, [str(x.value) for x in note]
    if origin is typing.Literal:
        return "text", None, [str(x) for x in typing.get_args(note)]
    if isinstance(note, type) and issubclass(note, BaseModel):
        return "one", note, []
    plain = {bool: "bool", int: "int", float: "real", str: "text", Decimal: "rate"}
    return plain.get(note, "any"), None, []


def fits(kind: str, schema: dict[str, Any]) -> bool:
    """Может ли поле банка такого типа быть нашим полем этого вида."""
    theirs = schema.get("type")
    if theirs is None:
        return kind not in ("one", "many")
    if kind in ("money", "rate", "real"):
        if theirs == "object":
            return bool(set(schema.get("properties") or {}) & {"units", "value", "amount", "sum"})
        return theirs in ("string", "number", "integer") and not schema.get("enum") and schema.get("format") not in (
            "date", "date-time")  # fmt: skip
    if kind in ("date", "time"):
        return theirs in ("string", "integer") and not schema.get("enum")
    if kind == "bool":
        return theirs in ("boolean",)
    if kind == "int":
        return theirs in ("integer", "number", "string")
    if kind == "one":
        return theirs == "object"
    if kind == "many":
        return theirs == "array"
    if kind in ("numbers", "deep"):
        return theirs == "object"  # «details» строкой — это назначение, а не подробности документа
    if kind == "text":
        return theirs in ("string", "integer")
    return True


UNITS = {"cent", "minor", "kop", "kopeck", "unit", "byn", "value"}


def likeness(want: str, words: tuple[str, ...], name: str) -> float:
    """Насколько имя поля банка похоже на наше: точное слово, слово внутри имени, опечатка."""
    have = flat(name)
    for i, word in enumerate((want, *words)):
        if flat(word) == have:
            return 1.0 - 0.03 * i
    mine, theirs = set(tokens(want)), set(tokens(name))
    bare = theirs - UNITS or theirs - (UNITS - {"value"})  # «amountCents» — это «amount», «valueKop» — «value»
    if bare != theirs and any(set(tokens(w)) == bare for w in (want, *words)):
        return 0.9
    for i, word in enumerate(words):
        ws = set(tokens(word))
        if len(ws) > 1 and ws <= theirs:
            return 0.8 - 0.02 * i
    if len(mine) > 1 and mine <= theirs:
        return 0.78
    ratio = difflib.SequenceMatcher(None, flat(want), have).ratio()
    return 0.7 if ratio >= 0.86 else 0.0


# «Код отправлен», «ждём ПИН», «запрошено подтверждение» — человек ещё не подписал, что бы ни значило слово «sent».
WAIT_WORDS = {"sent", "requested", "pending", "wait", "waiting", "await", "awaiting", "required", "needed", "issued",
              "asked", "expected"}  # fmt: skip
CONFIRM_WORDS = CODE_WORDS | {"signature", "sign", "confirmation", "confirm", "approval", "authorization"}


def words_of(raw: str) -> list[str]:
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", raw).lower().replace("-", "_").split("_")


def waits_for_human(raw: str) -> bool:
    """PIN_SENT, OTP_REQUIRED, WAITING_CONFIRMATION — подписи ещё нет."""
    words = set(words_of(raw))
    return bool(words & CONFIRM_WORDS) and (bool(words & WAIT_WORDS) or words <= CODE_WORDS)


def exact_value(key: str, raw: str, mine: str) -> bool:
    word = "_".join(words_of(raw))
    return word == mine.lower() or word in (VALUES.get(key) or {}).get(mine, ()) or waits_for_human(raw)


def value_map(key: str, ours: list[str], theirs: list[str]) -> tuple[dict[str, str], list[str]]:
    """Значения перечисления банка → наши; вторым — что перевести не удалось."""
    parts = [re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", t).lower().replace("-", "_").split("_") for t in theirs]
    while len(parts) > 1 and all(len(p) > 1 for p in parts) and len({p[0] for p in parts}) == 1:
        parts = [p[1:] for p in parts]
    table = VALUES.get(key) or {}
    out: dict[str, str] = {}
    for raw, part in zip(theirs, parts, strict=True):
        word = "_".join(part)
        best, rating = "", 0.0
        if key == "status.document" and "AWAITING_SIGNATURE" in ours and waits_for_human(word):
            out[raw] = "AWAITING_SIGNATURE"
            continue
        for mine in ours:
            names = (mine.lower(), *table.get(mine, ()))
            for i, n in enumerate(names):
                if key == "status.document":
                    # по кускам слов, а не по буквам: «unpaid» — не «paid», «not_sent» — не «sent»
                    inside = set(n.split("_")) <= set(part) and not {"not", "un", "non", "no"} & set(part)
                    near = len(n) > 3 and (inside or (len(word) > 3 and n.startswith(word)))
                else:
                    near = len(n) > 3 and (n in word or word in n)
                rate = 1.0 - 0.02 * i if n == word else 0.6 if near else 0.0
                if rate > rating:
                    best, rating = mine, rate
        if best:
            out[raw] = best
    return out, [t for t in theirs if t not in out]


ENTITY = {"Account": "account", "Document": "document", "Invoice": "invoice", "Transaction": "account",
          "Counterparty": "counterparty", "Obligation": "obligation", "ClientProfile": "client"}  # fmt: skip


def values_key(model: Any, name: str) -> str:
    owner = model.__name__
    if name == "direction":
        return "direction"
    groups = {"Document": "document", "StatusChange": "document", "Invoice": "invoice", "Account": "account",
              "Precheck": "account", "Obligation": "obligation", "Counterparty": "counterparty"}  # fmt: skip
    group = groups.get(owner, "")
    base = "status" if name in ("status", "account_status") else name
    return f"{base}.{group}"


class Mapper:
    """Имена банка ↔ наши имена для одной схемы ответа или тела запроса."""

    def __init__(self, api: Description) -> None:
        self.api = api
        self.notes: list[str] = []
        self.pairs: dict[str, str] = {}  # имя поля банка → наше: для путей к полю в ошибках

    def candidates(self, schema: dict[str, Any], prefix: str = "", deep: bool = True) -> list[tuple[str, str, dict]]:
        """(имя для сравнения, путь, схема): свойства и свойства вложенных объектов одним уровнем глубже."""
        out = []
        for name, prop in self.api.props(schema).items():
            path = f"{prefix}{name}"
            out.append((name, path, prop))
            if deep and prop.get("type") == "object" and not self._is_number(prop):
                for sub, inner in self.api.props(prop).items():
                    out.append((f"{name}{sub[:1].upper()}{sub[1:]}", f"{path}.{sub}", inner))
        return out

    @staticmethod
    def _whole(name: str) -> bool:
        """«totalKop», «grossAmount» — сумма вместе с комиссией, а не сколько получит получатель."""
        return bool(set(tokens(name)) & {"total", "gross", "debit", "charged"})

    def _is_number(self, prop: dict[str, Any]) -> bool:
        return {"units", "scale"} <= set(prop.get("properties") or {})

    def model(self, schema: dict[str, Any] | None, model: Any, depth: int = 0) -> dict[str, Mapped]:
        if not schema or depth > 3:
            return {}
        found = self.candidates(schema)
        rated: list[tuple[float, str, str, dict, str, Any, list[str]]] = []
        for name in model.model_fields:
            kind, inner, options = field_kind(model, name)
            words = SYN.get(name, ())
            if name == "id":
                owner = ENTITY.get(model.__name__, model.__name__.lower())
                words = (*words, f"{owner}Id", f"{owner}Code", f"{owner}Ref", f"{owner}No")
            for shown, path, prop in found:
                if not fits(kind, prop):
                    continue
                rate = likeness(name, words, shown)
                if "." in path and kind in ("money", "rate", "date", "time", "int"):
                    rate = max(rate, likeness(name, words, path.rsplit(".", 1)[-1]) * 0.55)
                if name == "amount" and self._whole(shown):
                    rate = min(rate, 0.55)  # «всего» — обычно с комиссией: берём, только если другой суммы нет
                if rate >= 0.5:
                    rated.append((rate, name, path, prop, kind, inner, options))
        rated.sort(key=lambda r: -r[0])
        out: dict[str, Mapped] = {}
        used: set[str] = set()
        for _rate, name, path, prop, kind, inner, options in rated:
            if name in out or (path in used and name not in ("short_name", "title", "name")):
                continue
            mapped = self._field(model, name, path, prop, kind, inner, options, depth)
            if mapped is None:
                continue
            out[name] = mapped
            used.add(path)
            self.pairs.setdefault(path.rsplit(".", 1)[-1], name)
            if name == "amount" and self._whole(path.rsplit(".", 1)[-1]):
                self.notes.append(f"{model.__name__}.amount ← {path}: похоже на сумму с комиссией — сверьте")
        if "amount" in model.model_fields and "amount" not in out and "total_debit" in out:
            # другой суммы у банка нет: берём эту, но вслух — иначе документ остался бы без суммы
            out["amount"] = out["total_debit"]
            path = out["amount"].path
            self.notes.append(f"{model.__name__}.amount ← {path}: похоже на сумму с комиссией — сверьте")
        self._flat_fields(schema, model, out, depth)
        return {n: out[n] for n in model.model_fields if n in out}

    def _field(self, model: Any, name: str, path: str, prop: dict, kind: str, inner: Any, options: list[str],
               depth: int) -> Mapped | None:  # fmt: skip
        if kind in ("one", "many"):
            schema = prop if kind == "one" else self.api.schema(prop.get("items"))
            nested = self.model(schema, inner, depth + 1)
            need = [n for n, f in inner.model_fields.items() if f.is_required() and n not in nested]
            return None if need else Mapped(path, kind, nested=nested)
        if kind == "money" and prop.get("type") == "integer" and self._kopecks(path, prop):
            return Mapped(path, "minor")
        values: dict[str, str] = {}
        theirs = [str(v) for v in prop.get("enum") or [] if v is not None]
        if options and theirs and set(theirs) - set(options):
            values, lost = value_map(values_key(model, name), options, theirs)
            if not values:
                return None
            if lost:
                self.notes.append(f"{model.__name__}.{name}: не знаю, что значит {', '.join(lost)} — допишите перевод")
            if values_key(model, name) == "status.document":
                key = "status.document"
                guess = [f"{raw} → {mine}" for raw, mine in values.items() if not exact_value(key, raw, mine)]
                if guess:
                    self.notes.append(f"{model.__name__}.{name}: понято по части слова, сверьте: {', '.join(guess)}")
        return Mapped(path, kind, values)

    @staticmethod
    def _kopecks(path: str, prop: dict[str, Any]) -> bool:
        text = f"{path} {prop.get('description', '')}".lower()
        return bool(re.search(r"cent|minor|kop|коп", text))

    def _flat_fields(self, schema: dict, model: Any, out: dict[str, Mapped], depth: int) -> None:
        """Остаток лежит прямо в счёте, поля платежа — прямо в документе: собираем вложенный объект из самого ответа."""
        if model.__name__ == "Account" and "balance" not in out:
            inner = field_kind(model, "balance")[1]
            nested = self.model(schema, inner, depth + 2)
            nested["account_id"] = Mapped(out["id"].path if "id" in out else "id", "text")
            if "balance" in nested or "available" in nested:
                nested.setdefault("balance", nested.get("available") or nested["balance"])
                nested.setdefault("available", nested["balance"])
                nested["as_of"] = Mapped("-", "now")
                out["balance"] = Mapped("", "one", nested=nested)
        if "fields" not in model.model_fields or "fields" in out or depth > 2:
            return
        inner = field_kind(model, "fields")[1]
        nested = self.model(schema, inner, depth + 2)
        if all(n in nested for n, f in inner.model_fields.items() if f.is_required()):
            out["fields"] = Mapped("", "one", nested=nested)

    def body(self, schema: dict[str, Any] | None, model_fields: dict[str, tuple[str, list[str]]],
             required_notes: str) -> dict[str, tuple[str, str, dict[str, str]]]:  # fmt: skip
        """Тело запроса банка: путь у банка → (наше поле, вид, перевод значений)."""
        out: dict[str, tuple[str, str, dict[str, str]]] = {}
        if not schema:
            return out
        found = self.candidates(schema)
        rated = []
        for name, (kind, options) in model_fields.items():
            for shown, path, prop in found:
                if kind != "any" and not fits(kind, prop):
                    continue
                rate = likeness(name, SYN.get(name, ()), shown)
                if "." in path:
                    rate = max(rate, likeness(name, SYN.get(name, ()), path.rsplit(".", 1)[-1]) * 0.55)
                if rate >= 0.5:
                    rated.append((rate, name, path, prop, kind, options))
        rated.sort(key=lambda r: -r[0])
        taken: set[str] = set()
        for _rate, name, path, prop, kind, options in rated:
            if name in taken or path in out or any(p.startswith(f"{path}.") or path.startswith(f"{p}.") for p in out):
                continue
            how = kind
            if kind == "money":
                how = "fixed" if self._is_number(prop) else self._money_out(path, prop)
            values: dict[str, str] = {}
            theirs = [str(v) for v in prop.get("enum") or [] if v is not None]
            if options and theirs and set(theirs) - set(options):
                values, _ = value_map("", options, theirs)
            out[path] = (name, how, values)
            taken.add(name)
            self.pairs.setdefault(path.rsplit(".", 1)[-1], name)
        must = [n for n in self.api.schema(schema).get("required") or []]
        for name in must:
            if not any(p == name or p.startswith(f"{name}.") for p in out):
                self.notes.append(f"{required_notes}: обязательное поле «{name}» заполнить нечем")
        return out

    def _money_out(self, path: str, prop: dict[str, Any]) -> str:
        if prop.get("type") == "integer" and self._kopecks(path, prop):
            return "minor"
        return "number" if prop.get("type") in ("number", "integer") else "text"


# --- какая точка отвечает какому методу -----------------------------------------------------------------------------
def rate_point(rule: Rule, point: Point) -> float:
    """Насколько точка похожа на метод: слова, строение адреса, вид ответа, слова описания. Ниже ACCEPT — не берём."""
    if point.verb not in rule.http:
        return 0.0
    words = set(point.words)
    if words <= GENERIC_TAIL:
        words |= point.before  # «/acquiring/summary», «/counterparties/search»: суть — в слове раньше
    if rule.never & words or (rule.also and not rule.also & words):
        return 0.0
    hit = bool(rule.nouns & words)
    if rule.name == "cancel_draft" and point.verb == "delete" and point.where == "item":
        return 3.5 if rule.holder & words else 0.0
    said = sum(1 for root in rule.text if root in point.text)
    if not hit and not said:
        return 0.0
    rate = 2.0 if hit else 0.0
    where = point.where
    if rule.where == where:
        rate += 1.0
    elif rule.where == "child" and where == "collection" and point.query("account_id"):
        rate += 0.6  # /transactions?account_id=… вместо /accounts/{id}/transactions
    else:
        return 0.0
    if rule.holder and rule.where == "child" and where == "child":
        rate += 0.5 if rule.holder & point.before else -1.0
    if rule.shape == "list":
        rate += 0.8 if point.is_list else -2.0
    elif rule.shape == "one":
        rate += 0.5 if point.reply is not None and not point.is_list else -1.5
    if rule.also and rule.also & words:
        rate += 0.3
    exact = words <= rule.nouns | rule.also
    return rate + (0.4 if exact else 0.0) + min(0.6, 0.3 * said)


def match_points(api: Description) -> dict[str, tuple[Point, float]]:
    pairs = [(rate_point(rule, point), rule.name, point) for rule in RULES for point in api.points]
    pairs = sorted((p for p in pairs if p[0] >= ACCEPT - 0.001), key=lambda p: (-p[0], len(p[2].path)))
    out: dict[str, tuple[Point, float]] = {}
    used: set[str] = set()
    for rate, name, point in pairs:
        if name in out or str(point) in used:
            continue
        out[name] = (point, rate)
        used.add(str(point))
    return out


# --- план переходника -----------------------------------------------------------------------------------------------
@dataclass
class Plan:
    """Всё, что известно о переходнике: точки, поля, замены и чего не хватает."""

    name: str
    api: Description
    points: dict[str, tuple[Point, float]] = field(default_factory=dict)
    maps: dict[str, dict[str, Mapped]] = field(default_factory=dict)  # имя таблицы → поля
    bodies: dict[str, dict[str, tuple[str, str, dict[str, str]]]] = field(default_factory=dict)
    coverage: dict[str, str] = field(default_factory=dict)
    gaps: list[str] = field(default_factory=list)
    gap_codes: set[str] = field(default_factory=set)
    methods: dict[str, str] = field(default_factory=dict)  # имя метода → код
    extras: dict[str, list[str]] = field(default_factory=dict)  # таблица → чего не хватает и чем заменено
    auth: tuple[str, str] = ("Authorization", "Bearer ")
    headers: dict[str, str] = field(default_factory=dict)
    error: dict[str, str] = field(default_factory=dict)
    codes: dict[str, str] = field(default_factory=dict)
    pairs: dict[str, str] = field(default_factory=dict)

    @property
    def cls(self) -> str:
        return "Bank" + "".join(p.capitalize() for p in self.name.split("_")) + "Gateway"


def contract() -> dict[str, Any]:
    """Методы чтения и черновиков общего контракта: имя → функция протокола."""
    from apps.common.bank import DRAFT_METHODS, READ_METHODS, BankGateway
    from apps.common.bank_caps import CAPS_READ_METHODS, BankGatewayCaps
    from apps.common.bank_money import MONEY_READ_METHODS, BankGatewayMoney
    from apps.common.bank_wave2 import WAVE2_READ_METHODS, BankGatewayWave2

    out: dict[str, Any] = {}
    for proto, names in ((BankGateway, READ_METHODS | DRAFT_METHODS), (BankGatewayWave2, WAVE2_READ_METHODS),
                         (BankGatewayMoney, MONEY_READ_METHODS), (BankGatewayCaps, CAPS_READ_METHODS)):  # fmt: skip
        own = {n for n, f in vars(proto).items() if not n.startswith("_") and inspect.iscoroutinefunction(f)}
        for name in sorted(names | own):
            if hasattr(proto, name):
                out[name] = getattr(proto, name)
    return out


def reply_model(fn: Any) -> tuple[Any, bool]:
    """Что возвращает метод: модель и список ли это."""
    note = typing.get_type_hints(fn).get("return")
    if typing.get_origin(note) is list:
        return typing.get_args(note)[0], True
    return note, False


# Обязательное поле, которого у банка может не быть, а прочитать ответ всё равно можно: чем заменить.
DEFAULTS: dict[str, dict[str, str]] = {
    "ClientProfile": {"short_name": "", "unp": "000000000"},
    "Account": {"kind": "current", "title": "Счёт", "currency": "BYN"},
    "Balance": {"available": "@balance", "currency": "BYN"},
    "Counterparty": {"bic": "", "bank_name": "", "iban": ""},
    "CounterpartyMatch": {"score": "1.0"},
    "Invoice": {"number": "@id", "counterparty_id": "", "issued_at": "@due_date"},
    "Obligation": {"kind": "other", "recipient_id": ""},
    "Tariff": {"code": "@title"},
    "Document": {"number": "@id", "fingerprint": "@own"},
    "Precheck": {"available_after": "@own", "total_debit": "@own", "fee": "0.00"},
}
DYNAMIC = {"Balance": {"account_id", "as_of"}, "Transaction": {"account_id"}, "FxRate": {"as_of"},
           "Limits": {"account_id"}, "Precheck": {"account_id"}, "Document": {"created_at"}}  # fmt: skip


def table_name(model: Any) -> str:
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", model.__name__).upper()


def make_plan(api: Description, name: str) -> Plan:
    plan = Plan(name, api, points=match_points(api))
    mapper = Mapper(api)
    header, prefix, note = api.auth()
    plan.auth = (header, prefix)
    if note:
        plan.gaps.append(note)
    plan.headers = {"KEY_HEADER": api.header(KEY_HEADER_WORDS), "TRACE_HEADER": api.header(TRACE_HEADER_WORDS),
                    "CHANNEL_HEADER": api.header(CHANNEL_HEADER_WORDS)}  # fmt: skip
    plan.error, codes = api.errors()
    if not plan.error:
        plan.gaps.append("тело ошибки не описано: код берётся по статусу HTTP — сверьте с настоящими ответами")
        plan.error = {"root": "", "code": "code", "text": "message", "at": "field", "info": "details"}
    from apps.common.bank import BankErrorCode

    ours = [c.value for c in BankErrorCode]
    plan.codes, lost = value_map("error", ours, codes)
    told = codes_by_text(plan.error.pop("about", ""), lost)
    if told:
        plan.codes.update(told)
        lost = [c for c in lost if c not in told]
        pairs = ", ".join(f"{k} → {v}" for k, v in told.items())
        plan.gaps.append(f"коды ошибок поняты по словам описания, сверьте: {pairs}")
    if lost:
        plan.gaps.append(f"коды ошибок без перевода (решает статус HTTP): {', '.join(lost)}")
    missing_field = map_models(plan, mapper)
    map_bodies(plan, mapper)
    for method, (point, _rate) in plan.points.items():
        if point.is_list and not paging_known(point) and (point.paged or any(
            set(tokens(p.name)) & PAGED_WORDS for p in point.params if p.where == "query"
        )):
            plan.gaps.append(f"ГЛАВНОЕ: {method}: постраничность {point} не узнана — читается только первая страница, "
                             "итоги будут неверны; допишите page=, first= и total= в вызове self.pages")  # fmt: skip
    write_methods(plan, missing_field)
    plan.gaps += mapper.notes
    plan.pairs = mapper.pairs
    sent = {v[0] for v in plan.bodies.get("PAYMENT", {}).values()}
    if not plan.headers["KEY_HEADER"] and "idempotency_key" not in sent:
        plan.gap_codes |= {"idempotency", "find_by_key"}
        plan.gaps.append(
            "ключа идемпотентности в API нет: повтор после обрыва связи может дать второй черновик — "
            "спросите организаторов"
        )
    return plan


def map_models(plan: Plan, mapper: Mapper) -> dict[str, list[str]]:
    """Таблицы полей для ответов. Возвращает: метод → каких обязательных полей нет и заменить нечем."""
    bad: dict[str, list[str]] = {}
    fns = contract()
    for method, (point, _) in plan.points.items():
        fn = fns.get(method)
        if fn is None or point.reply is None:
            continue
        model, _many = reply_model(fn)
        if not hasattr(model, "model_fields"):
            continue
        if method == "search_counterparties":
            from apps.common.bank import Counterparty

            found = mapper.model(point.reply, model)
            if "counterparty" not in found:
                model = Counterparty
        found = mapper.model(point.reply, model)
        table = table_name(model)
        if table in plan.maps and len(plan.maps[table]) >= len(found):
            found = plan.maps[table]
        plan.maps[table] = found
        need = [n for n, f in model.model_fields.items() if f.is_required() and n not in found]
        swap = DEFAULTS.get(model.__name__, {})
        late = DYNAMIC.get(model.__name__, set())
        hopeless = [n for n in need if n not in swap and n not in late]
        notes = plan.extras.setdefault(table, [])
        for n in need:
            if n in swap and n not in notes:
                notes.append(n)
                if not (model.__name__ == "Precheck" and n in ("available_after", "total_debit")):
                    plan.gaps.append(f"{point}: нет поля {model.__name__}.{n} — подставлено запасное значение, сверьте")
        if hopeless:
            bad[method] = hopeless
    return bad


PAYMENT_FIELDS: dict[str, tuple[str, list[str]]] = {
    "from_account_id": ("text", []), "counterparty_id": ("text", []), "amount": ("money", []),
    "currency": ("text", []), "purpose": ("text", []), "purpose_code": ("text", []), "invoice_id": ("text", []),
    "obligation_id": ("text", []), "execute_on": ("date", []), "urgent": ("bool", []),
    "idempotency_key": ("text", []),
}  # fmt: skip
PAYEE_FIELDS: dict[str, tuple[str, list[str]]] = {
    "payee.iban": ("text", []), "payee.name": ("text", []), "payee.unp": ("text", []), "payee.bic": ("text", []),
}  # fmt: skip
PAYEE_WORDS = {"payee.iban": ("payeeIban", "beneficiaryIban", "recipientIban", "payeeAccount", "recipientAccount",
                              "beneficiaryAccount", "creditorIban", "toIban", "iban"),
               "payee.name": ("payeeName", "beneficiaryName", "recipientName", "creditorName", "counterpartyName"),
               "payee.unp": ("payeeUnp", "payeeTaxId", "beneficiaryTaxId", "recipientUnp", "recipientTaxId"),
               "payee.bic": ("payeeBic", "beneficiaryBic", "recipientBic", "bankBic", "bic")}  # fmt: skip


def map_bodies(plan: Plan, mapper: Mapper) -> None:
    from apps.common.bank import DocumentDraftInput

    for word, names in PAYEE_WORDS.items():
        SYN.setdefault(word, names)
    simple = {
        "flag_invoice": ("FLAG", {"flag": ("text", [])}),
        "hold_for_fraud": ("FRAUD", {"signals": ("any", [])}),
        "link_phone": ("PHONE", {"chat_id": ("int", [])}),
    }
    if "create_payment_draft" in plan.points:
        point = plan.points["create_payment_draft"][0]
        fields = dict(PAYMENT_FIELDS)
        trial = mapper.body(point.body, fields, str(point)) if point.body else {}
        if not any(v[0] == "counterparty_id" for v in trial.values()):
            mapper.notes = [n for n in mapper.notes if not n.startswith(str(point))]
            trial = mapper.body(point.body, {**fields, **PAYEE_FIELDS}, str(point))
            if any(v[0].startswith("payee.") for v in trial.values()):
                plan.gaps.append(f"{point}: получатель — реквизитами, а не номером: переходник берёт их из справочника")
        plan.bodies["PAYMENT"] = trial
    if "precheck_payment" in plan.points:
        point = plan.points["precheck_payment"][0]
        plan.bodies["PRECHECK"] = mapper.body(point.body, dict(PAYMENT_FIELDS), str(point))
    if "update_draft" in plan.points:
        point = plan.points["update_draft"][0]
        fields = {**PAYMENT_FIELDS, "expected_fingerprint": ("text", [])}
        fields.pop("idempotency_key")
        plan.bodies["PATCH"] = mapper.body(point.body, fields, str(point))
        if not any(v[0] == "expected_fingerprint" for v in plan.bodies["PATCH"].values()):
            plan.gap_codes.add("stale_edit")
            plan.gaps.append(f"{point}: отпечаток в правку не передаётся — правку поверх чужой правки банк не заметит")
    if "create_document" in plan.points:
        point = plan.points["create_document"][0]
        fields = {}
        for name in DocumentDraftInput.model_fields:
            kind, _, options = field_kind(DocumentDraftInput, name)
            fields[name] = (kind, options)
        plan.bodies["DOCUMENT_DRAFT"] = mapper.body(point.body, fields, str(point))
        if not any(v[0] == "type" for v in plan.bodies["DOCUMENT_DRAFT"].values()):
            plan.points.pop("create_document")
            plan.gaps.append(f"{point}: не сказать, какой это документ (нет поля «вид») — заявки и переводы не создать")
    for method, (table, fields) in simple.items():
        if method in plan.points and plan.points[method][0].body:
            plan.bodies[table] = mapper.body(plan.points[method][0].body, fields, str(plan.points[method][0]))


# --- код методов ----------------------------------------------------------------------------------------------------
def address(point: Point, names: list[str]) -> str:
    """Адрес строкой Python: дырки заполняются нашими аргументами по порядку."""
    out, i = point.path, 0
    for hole in point.holes:
        if i < len(names):
            out = out.replace("{" + hole + "}", "{seg(" + names[i] + ")}", 1)
        i += 1
    return f'f"{out}"' if names and point.holes else f'"{out}"'


# Где день в запросе можно не называть: у остальных методов он обязателен.
OPTIONAL_DATES = {"documents": ("date_from", "date_to"), "invoices": ("date_from", "date_to")}


def params_code(
    point: Point, args: list[str], plan: Plan, values: dict[str, str] | None = None, where: str = ""
) -> tuple[str, set[str]]:
    """Параметры строки запроса кодом и какие из них банк понимает."""
    rows, known = [], set()
    for arg in args:
        theirs = point.query(arg)
        if theirs is None:
            continue
        known.add(arg)
        table = (values or {}).get(arg)
        value = f"outgoing({arg}, " + chr(34) + "text" + chr(34) + f", {table})" if table else arg
        schema = next((p.schema for p in point.params if p.name == theirs), {})
        if arg in ("date_from", "date_to") and schema.get("format") == "date-time":
            # банку нужно время, а не день: без пояса он запрос не примет
            value = f"{'day_start' if arg == 'date_from' else 'day_end'}({arg})"
            if arg in OPTIONAL_DATES.get(where, ()):
                value = f"None if {arg} is None else {value}"
        rows.append(f'"{theirs}": {value}')
    return ("{" + ", ".join(rows) + "}" if rows else ""), known


def call_code(point: Point, names: list[str], **kw: str) -> str:
    parts = [f'"{point.verb.upper()}"', address(point, names)]
    parts += [f"{k}={v}" for k, v in kw.items() if v]
    return f"await self.call({', '.join(parts)})"


def page_size(point: Point) -> int | None:
    """Самая большая страница, которую разрешает банк; предел не назван — None."""
    size = point.query("limit")
    top = next((p.schema.get("maximum") for p in point.params if p.name == size), None)
    return top if isinstance(top, int) and top > 0 else None


def with_size(point: Point, parts: list[str], size: int | None = None) -> list[str]:
    """Просить страницу побольше: список из тысячи строк — не пятьдесят запросов."""
    theirs, size = point.query("limit"), size or page_size(point)
    if not theirs or not size or any(f'"{theirs}"' in p for p in parts):
        return parts
    at = next((i for i, p in enumerate(parts) if p.startswith("params=")), None)
    if at is None:
        return [*parts[:2], f'params={{"{theirs}": {size}}}', *parts[2:]]
    inner = parts[at].removeprefix("params={").removesuffix("}")
    return [*parts[:at], f'params={{{inner}, "{theirs}": {size}}}', *parts[at + 1 :]]


def paging_known(point: Point) -> bool:
    return bool((point.following and point.query("cursor")) or point.query("page") or point.query("offset"))


def pages_code(point: Point, model: str, table: str, names: list[str], params: str, limit: str = "",
               extra: str = "") -> str:  # fmt: skip
    parts = [model, address(point, names)]
    if params:
        parts.append(f"params={params}")
    items = "" if point.items == "." else point.items
    parts += [f'items="{items}"', f"fields={table}"]
    cursor = point.query("cursor")
    if point.following and cursor:
        parts += [f'following="{point.following}"', f'cursor="{cursor}"']
    elif page := point.query("page"):
        schema = next((p.schema for p in point.params if p.name == page), {})
        first = next((v for v in (schema.get("default"), schema.get("minimum")) if isinstance(v, int)), None)
        first = first if first is not None else 0 if point.items == "content" else 1
        parts += [f'page="{page}"', f"first={first}", f'total="{point.total}"']
        parts = with_size(point, parts)
    elif offset := point.query("offset"):
        step = page_size(point) or 50
        parts += [f'page="{offset}"', "first=0", f"step={step}"]
        parts = with_size(point, parts, step)
    if limit:
        parts.append(f"limit={limit}")
    if extra:
        parts.append(extra)
    return f"await self.pages({', '.join(parts)})"


def signature(name: str) -> str:
    """Заголовок метода ровно как в общем контракте."""
    fn = contract()[name]
    parts, star = ["self"], False
    for p in list(inspect.signature(fn).parameters.values())[1:]:
        if p.kind is p.KEYWORD_ONLY and not star:
            parts.append("*")
            star = True
        note = p.annotation if isinstance(p.annotation, str) else getattr(p.annotation, "__name__", "Any")
        note = re.sub(r"\bInvoiceDirection\b|\bDirection\b|\bInvoiceStatus\b", "str", note)
        note = re.sub(r"Literal\[[^\]]*\]", "str", note)
        parts.append(f"{p.name}: {note}" + ("" if p.default is p.empty else f" = {p.default!r}"))
    back = inspect.signature(fn).return_annotation
    back = back if isinstance(back, str) else getattr(back, "__name__", "Any")
    line = f"    async def {name}({', '.join(parts)}) -> {back}:"
    if len(line) <= 118:
        return line
    body = "".join(f"        {p},\n" for p in parts)
    return f"    async def {name}(\n{body}    ) -> {back}:"


def write_methods(plan: Plan, bad: dict[str, list[str]]) -> None:
    """Код каждого метода контракта: точка банка, замена из соседних точек или честный отказ."""
    rest: list[str] = []
    for name in contract():
        point = plan.points.get(name, (None, 0.0))[0]
        if point is not None and name in bad:
            lack = ", ".join(bad[name])
            plan.gaps.append(f"{name}: у точки {point} нет обязательных полей ({lack}) — допишите соответствие руками")
            point = None
        code = None
        if point is not None:
            code = direct(plan, name, point)
        if code is not None:
            plan.coverage[name] = API
            plan.methods[name] = f"    # {point} · уверенность {plan.points[name][1]:.1f}\n{signature(name)}\n{code}"  # type: ignore[index]
            continue
        spare = replacement(plan, name)
        if spare is not None:
            plan.coverage[name] = FALLBACK
            if spare:
                plan.methods[name] = f"    # замена: точки в API нет\n{signature(name)}\n{spare}"
            continue
        plan.coverage[name] = ABSENT
        if name in PLAIN:
            plan.gaps.append(f"{name}: {PLAIN[name]}")
        else:
            rest.append(name)
        plan.methods[name] = f'{signature(name)}\n        raise not_in_api("{name}")'
    if rest:
        plan.gaps.append("необязательного в API нет (операции с этим выключите в пульте): " + ", ".join(rest))


# Что значит для человека, если метода в API нет.
PLAIN = {
    "list_invoices": "счетов на оплату в API нет — помощник про них ответить не сможет",
    "list_obligations": "календаря налогов и взносов в API нет",
    "get_fx_rates": "курсов валют в API нет",
    "get_tariffs": "тарифов в API нет — комиссию помощник назовёт только из предпроверки",
    "create_payment_draft": "ГЛАВНОЕ: создать черновик платежа нечем — спросите точку создания документа",
    "create_document": "заявки, переводы между счетами, выплаты и депозит создать нечем — выключите их в пульте",
    "update_draft": "поправить черновик нельзя: помощник отменит и создаст заново, если есть отмена",
    "cancel_draft": "отменить черновик нечем",
    "flag_invoice": "пометить подозрительный счёт нечем: пометка останется только у помощника",
    "hold_for_fraud": "паузу антимошенника банк не поставит: «стоп» остаётся на стороне помощника",
    "link_phone": "кодов подписи в Telegram у этого банка нет",
    "void_codes": "погасить код, названный не там, банк не умеет",
    "list_documents": "ГЛАВНОЕ: списка документов в API нет — статусы и повторы не проверить",
    "list_transactions": "ГЛАВНОЕ: операций по счёту в API нет — выписки и расходов не будет",
    "search_counterparties": "ГЛАВНОЕ: справочника контрагентов в API нет — платёж готовить некому",
    "get_profile": "ГЛАВНОЕ: профиля клиента в API нет — помощник не узнает, кто вошёл",
    "list_accounts": "ГЛАВНОЕ: счетов в API нет",
}


def direct(plan: Plan, name: str, point: Point) -> str | None:
    """Код метода, для которого точка нашлась."""
    model, many = reply_model(contract()[name])
    special = SPECIAL.get(name)
    if special is not None:
        return special(plan, point)
    if not hasattr(model, "model_fields"):
        return None
    table = table_name(model)
    if not plan.maps.get(table):
        return None
    args = list(inspect.signature(contract()[name]).parameters)[1:]
    holes = args[: len(point.holes)]
    params, known = params_code(point, args[len(holes) :], plan)
    lost = [a for a in args[len(holes) :] if a not in known and a not in ("limit",)]
    if lost and name not in ("list_schedules",):
        plan.gaps.append(f"{name}: банк не понимает отбор {', '.join(lost)} — переходник отбирает сам или не отбирает")
    if many:
        return f"        return {pages_code(point, model.__name__, table, holes, params)}"
    call = call_code(point, holes, params=params)
    return f"        return self.one({model.__name__}, {call}, {table}{dynamic(model, args)})"


def dynamic(model: Any, args: list[str]) -> str:
    """Поля, которых банк не прислал, но переходник знает: номер счёта из запроса, время ответа."""
    late = DYNAMIC.get(model.__name__, set())
    out = ""
    if "account_id" in late and "account_id" in args:
        out += ", account_id=account_id"
    if "as_of" in late:
        out += ", as_of=self.clock.now()"
    return out


def p_profile(plan: Plan, point: Point) -> str:
    return f"        return self.one(ClientProfile, {call_code(point, [])}, CLIENT_PROFILE)"


def p_accounts(plan: Plan, point: Point) -> str:
    lines = [f"        rows = {pages_code(point, 'Account', 'ACCOUNT', [], '')}"]
    if "is_default" not in plan.maps["ACCOUNT"]:
        plan.gaps.append(f"{point}: не сказано, какой счёт основной — основным считается первый расчётный в BYN")
        lines += [
            "        main = next((a for a in rows if a.currency.value == \"BYN\" and a.kind == \"current\"), None)",
            "        return [a.model_copy(update={\"is_default\": a is main}) for a in rows]",
        ]
        return "\n".join(lines)
    return "\n".join([*lines, "        return rows"])


def p_balance(plan: Plan, point: Point) -> str:
    back = "return self.one(Balance, payload, BALANCE, account_id=account_id, as_of=self.clock.now())"
    return f"        payload = {call_code(point, ['account_id'])}\n        {back}"


def p_transactions(plan: Plan, point: Point) -> str:
    holes = ["account_id"] if point.holes else []
    args = ["date_from", "date_to", "query", "direction", "counterparty_id", "amount_min", "amount_max", "limit"]
    values = {"direction": "DIRECTIONS"} if "DIRECTIONS" in enum_tables(plan) else None
    asked = ([] if holes else ["account_id"]) + args
    if any(point.query(a) is None for a in args[:7]) or point.query("page") or point.query("offset"):
        asked.remove("limit")  # отбираем сами: предел строк до отбора потерял бы подходящие
    params, known = params_code(point, asked, plan, values)
    found = pages_code(point, "Transaction", "TRANSACTION", holes, params, extra="account_id=account_id")
    lines = [f"        rows = {found}"]
    if {"date_from", "date_to"} - known:
        lines.append("        rows = same_day(rows, date_from, date_to)")
    own = [a for a in args[2:7] if a not in known]
    if own:
        lines.append(f"        rows = pick_transactions(rows, {', '.join(f'{a}={a}' for a in own)})")
    return "\n".join([*lines, "        return rows[:limit]"])


def p_counterparties(plan: Plan, point: Point) -> str:
    theirs = point.query("query")
    need = next((p for p in point.params if p.name == theirs and p.required), None)
    said = "query" if need else "query or None"
    size = point.query("limit")
    top = page_size(point)
    amount = f"min(limit, {top})" if top else "limit"  # больше своего предела банк не даст: откажет
    if theirs is None or point.query("page") or point.query("offset"):
        size = None  # справочник читаем целиком, отбирает переходник
    params = "{" + ", ".join([f'"{theirs}": {said}'] * bool(theirs) + [f'"{size}": {amount}'] * bool(size)) + "}"
    params = "" if params == "{}" else params
    if "COUNTERPARTY_MATCH" in plan.maps:
        return f"        return {pages_code(point, 'CounterpartyMatch', 'COUNTERPARTY_MATCH', [], params, 'limit')}"
    if not theirs:
        plan.gaps.append(f"{point}: поиска по имени нет — похожие имена ищет переходник")
    lines = [f"        found = {pages_code(point, 'Counterparty', 'COUNTERPARTY', [], params)}",
             "        return rank(query, found, limit)"]  # fmt: skip
    return "\n".join(lines)


def p_counterparty(plan: Plan, point: Point) -> str:
    table = counterparty_table(plan)
    return f"        return self.one(Counterparty, {call_code(point, ['counterparty_id'])}, {table})"


def counterparty_table(plan: Plan) -> str:
    return "COUNTERPARTY" if plan.maps.get("COUNTERPARTY") else 'COUNTERPARTY_MATCH["counterparty"].fields'


def p_invoices(plan: Plan, point: Point) -> str:
    args = ["direction", "status", "due_before", "counterparty_id"]
    tables = enum_tables(plan)
    values = {a: t for a, t in (("direction", "INVOICE_DIRECTIONS"), ("status", "INVOICE_STATUSES")) if t in tables}
    params, known = params_code(point, args, plan, values)
    lines = [f"        rows = {pages_code(point, 'Invoice', 'INVOICE', [], params)}",
             "        rows = [i for i in rows if i.direction == direction]"]  # fmt: skip
    if "status" not in known:
        lines.append('        kinds = ("unpaid", "overdue") if status == "unpaid" else (status,)')
        lines.append("        rows = [i for i in rows if status is None or i.status in kinds]")
    if "due_before" not in known:
        lines.append("        rows = [i for i in rows if due_before is None or i.due_date <= due_before]")
    if "counterparty_id" not in known:
        lines.append("        rows = [i for i in rows if counterparty_id in (None, i.counterparty_id)]")
    return "\n".join([*lines, "        return rows"])


def p_obligations(plan: Plan, point: Point) -> str:
    params, _ = params_code(point, ["date_from", "date_to"], plan)
    return (f"        rows = {pages_code(point, 'Obligation', 'OBLIGATION', [], params)}\n"
            "        return [o for o in rows if date_from <= o.due_date <= date_to]")  # fmt: skip


def p_limits(plan: Plan, point: Point) -> str:
    holes = ["account_id"] if point.holes else []
    params, _ = params_code(point, [] if holes else ["account_id"], plan)
    return f"        return self.one(Limits, {call_code(point, holes, params=params)}, LIMITS, account_id=account_id)"


def p_fx(plan: Plan, point: Point) -> str:
    return f"        return {pages_code(point, 'FxRate', 'FX_RATE', [], '', extra='as_of=self.clock.now()')}"


def p_precheck(plan: Plan, point: Point) -> str | None:
    if not plan.bodies.get("PRECHECK"):
        return None
    call = call_code(point, [], body="self.fill(PRECHECK_BODY, body_of(draft))", read="True")
    return "\n".join([
        f"        payload = {call}",
        "        if not isinstance(payload, dict) or not (found := build(payload, PRECHECK)):",
        "            raise bad_body()",
        "        return self.valid(Precheck, self.precheck(draft, found))",
    ])  # fmt: skip


def p_document(plan: Plan, point: Point) -> str:
    return f"        return self.document({call_code(point, ['document_id'])})"


def p_documents(plan: Plan, point: Point) -> str:
    args = ["status", "date_from", "date_to", "idempotency_key", "number"]
    values = {"status": "STATUSES"} if "STATUSES" in enum_tables(plan) else None
    whole = all(point.query(a) is not None for a in args)
    whole = whole and not point.query("page") and not point.query("offset")  # страницы листаются целиком
    params, known = params_code(point, [*args, "limit"] if whole else args, plan, values, "documents")
    if "idempotency_key" not in known:
        plan.gap_codes.add("find_by_key")
        plan.gaps.append(f"{point}: найти документ по ключу нельзя — после обрыва связи статус останется неизвестен")
    found = pages_code(point, "dict", "ANY", [], params)
    found = found.replace("self.pages(dict, ", "self.rows(").replace(", fields=ANY", "")
    lines = [f"        found = {found}", "        rows = [self.document(x) for x in found]"]
    if "status" not in known:
        lines.append("        rows = [d for d in rows if status is None or d.status is status]")
    if "date_from" not in known:
        lines.append("        rows = [d for d in rows if date_from is None or d.created_at.date() >= date_from]")
    if "date_to" not in known:
        lines.append("        rows = [d for d in rows if date_to is None or d.created_at.date() <= date_to]")
    if "number" not in known:
        lines.append("        rows = [d for d in rows if number is None or d.number == number]")
    if "idempotency_key" not in known:
        lines.append("        rows = [d for d in rows if idempotency_key in (None, d.idempotency_key)]")
    return "\n".join([*lines, "        return rows[:limit]"])


def p_create(plan: Plan, point: Point) -> str | None:
    body = plan.bodies.get("PAYMENT") or {}
    sources = {v[0] for v in body.values()}
    if "amount" not in sources or not sources & {"counterparty_id", "payee.iban"}:
        plan.gaps.append(f"create_payment_draft: в теле {point} не нашлись сумма и получатель — допишите PAYMENT_BODY")
        return None
    lines = ["        values = {**body_of(draft), \"idempotency_key\": idempotency_key}"]
    if any(s.startswith("payee.") for s in sources):
        lines.append("        values[\"payee\"] = body_of(await self.get_counterparty(draft.counterparty_id))")
    call = call_code(point, [], body="self.fill(PAYMENT_BODY, values)", key="idempotency_key")
    return "\n".join([*lines, f"        return self.document({call}, draft)"])


def p_create_document(plan: Plan, point: Point) -> str | None:
    if not plan.bodies.get("DOCUMENT_DRAFT"):
        return None
    call = call_code(point, [], body="self.fill(DOCUMENT_DRAFT_BODY, body_of(draft))", key="idempotency_key")
    return f"        return self.document({call})"


def p_update(plan: Plan, point: Point) -> str | None:
    if not plan.bodies.get("PATCH"):
        return None
    call = call_code(point, ["document_id"], body="self.fill(PATCH_BODY, values)", key="idempotency_key")
    return "\n".join([
        "        self.only(patch, PATCH_BODY)",
        "        values = {**patch, \"expected_fingerprint\": expected_fingerprint}",
        f"        return self.document({call})",
    ])  # fmt: skip


def p_cancel(plan: Plan, point: Point) -> str:
    call = call_code(point, ["document_id"], key="idempotency_key")
    if point.reply is None or not plan.maps.get("DOCUMENT"):
        return f"        {call}\n        return await self.get_document(document_id)"
    return f"        return self.document({call})"


def p_flag(plan: Plan, point: Point) -> str | None:
    if not plan.maps.get("INVOICE"):
        return None
    body = 'self.fill(FLAG_BODY, {"flag": flag})' if plan.bodies.get("FLAG") else ""
    call = call_code(point, ["invoice_id"], body=body, key="idempotency_key")
    return f"        return self.one(Invoice, {call}, INVOICE)"


def p_fraud(plan: Plan, point: Point) -> str | None:
    if not plan.bodies.get("FRAUD"):
        return None
    body = 'self.fill(FRAUD_BODY, {"signals": list(signals)})'
    return f"        return self.document({call_code(point, ['document_id'], body=body, key='idempotency_key')})"


def p_phone(plan: Plan, point: Point) -> str | None:
    if not plan.bodies.get("PHONE"):
        return None
    body = 'self.fill(PHONE_BODY, {"chat_id": int(chat_id)})'
    back = 'return isinstance(payload, dict) and bool(payload.get("linked") or payload.get("ok"))'
    return f"        payload = {call_code(point, [], body=body, key='idempotency_key')}\n        {back}"


def p_void(plan: Plan, point: Point) -> str:
    return (f"        payload = {call_code(point, [], key='idempotency_key')}\n"
            '        return int(payload.get("revoked") or 0) if isinstance(payload, dict) else 0')  # fmt: skip


SPECIAL = {
    "get_profile": p_profile, "list_accounts": p_accounts, "get_balance": p_balance,
    "list_transactions": p_transactions, "search_counterparties": p_counterparties, "get_counterparty": p_counterparty,
    "list_invoices": p_invoices, "list_obligations": p_obligations, "get_limits": p_limits, "get_fx_rates": p_fx,
    "precheck_payment": p_precheck, "get_document": p_document, "list_documents": p_documents,
    "create_payment_draft": p_create, "create_document": p_create_document, "update_draft": p_update,
    "cancel_draft": p_cancel, "flag_invoice": p_flag, "hold_for_fraud": p_fraud, "link_phone": p_phone,
    "void_codes": p_void,
}  # fmt: skip
LOCAL = ("get_statement", "list_transactions_by_category", "list_documents_by_type", "get_statement_report",
         "get_spending_report", "get_spending_trends", "get_monthly_flows")  # fmt: skip


def replacement(plan: Plan, name: str) -> str | None:
    """Замена из соседних точек. Пустая строка — метод уже есть в общем коде; None — заменить нечем."""
    have = plan.points
    if name in LOCAL:
        needs = "list_documents" if name == "list_documents_by_type" else "list_transactions"
        if needs in have:
            plan.gaps.append(f"{name}: банк не считает — считает общий код по строкам банка")
            return ""
        return None
    if name == "get_balance" and "list_accounts" in have and "balance" in plan.maps.get("ACCOUNT", {}):
        plan.gaps.append("get_balance: отдельной точки нет — остаток берётся из списка счетов")
        return "        return await self.balance_from_accounts(account_id)"
    if name == "get_counterparty" and "search_counterparties" in have:
        plan.gaps.append("get_counterparty: отдельной точки нет — карточка ищется в справочнике")
        return "        return await self.counterparty_from_list(counterparty_id)"
    if name == "get_document" and "list_documents" in have:
        plan.gaps.append("get_document: отдельной точки нет — документ ищется в списке")
        return "        return await self.document_from_list(document_id)"
    if name == "get_limits" and "list_accounts" in have:
        plan.gaps.append("get_limits: лимитов в API нет — помощник о них молчит, превышение скажет сам банк")
        return "        return await self.limits_unknown(account_id)"
    if name == "precheck_payment" and {"list_accounts", "search_counterparties"} <= set(have):
        plan.gaps.append("precheck_payment: предпроверки нет — остаток проверяется, а комиссию помощник назовёт из "
                         "созданного документа (до него скажет «комиссию назовёт банк»)")  # fmt: skip
        return "        return await self.precheck_locally(draft)"
    if name == "get_tariffs":
        plan.gaps.append("get_tariffs: тарифов в API нет — помощник о комиссиях молчит")
        return "        return []"
    return None


# --- сборка файлов --------------------------------------------------------------------------------------------------
def enum_tables(plan: Plan) -> dict[str, dict[str, str]]:
    """Переводы значений, нужные в параметрах запроса: статус документа, направление, статус счёта."""
    out: dict[str, dict[str, str]] = {}
    for table, column, name in (
        ("DOCUMENT", "status", "STATUSES"),
        ("TRANSACTION", "direction", "DIRECTIONS"),
        ("INVOICE", "direction", "INVOICE_DIRECTIONS"),
        ("INVOICE", "status", "INVOICE_STATUSES"),
    ):
        mapped = plan.maps.get(table, {}).get(column)
        if mapped is not None and mapped.values:
            out[name] = mapped.values
    return out


def lit(text: Any) -> str:
    return json.dumps(text, ensure_ascii=False)


def field_code(m: Mapped, pad: str, names: dict[str, str]) -> str:
    """Одно поле таблицы: F("rest", "money")."""
    parts = [lit(m.path)]
    if m.kind != "text":
        parts.append(lit(m.kind))
    if m.values:
        named = next((n for n, v in names.items() if v == m.values), None)
        parts.append(f"values={named or lit(m.values)}")
    if m.nested:
        inner = "".join(f"{pad}    {lit(n)}: {field_code(x, pad + '    ', names)},\n" for n, x in m.nested.items())
        parts.append("fields={\n" + inner + pad + "}")
    return f"F({', '.join(parts)})"


def wrap(text: str, width: int, indent: str) -> str:
    lines = textwrap.wrap(text, width, break_long_words=False)
    return "\n".join(f"{indent}{line}" for line in lines)


def default_fields(plan: Plan, table: str, model: str) -> list[str]:
    """Запасные значения обязательных полей, которых у банка нет: строки таблицы с пометкой."""
    rows = []
    for name in plan.extras.get(table, []):
        value = DEFAULTS[model][name]
        if value == "@own":
            continue
        if value.startswith("@"):
            source = plan.maps[table].get(value[1:])
            if source is not None:
                rows.append(f"    {lit(name)}: F({lit(source.path)}, {lit(source.kind)}),  # запасное: своего поля нет")
            continue
        rows.append(f'    {lit(name)}: F("-", default={lit(value)}),  # запасное: у банка такого поля нет')
    return rows


MODELS_BY_TABLE: dict[str, str] = {}

ADAPTER = '''"""Переходник к банку по описанию «@@TITLE@@».

@@SUMMARY@@

Откуда взялось: py scripts/new_bank_adapter.py create --file … --name @@NAME@@. Таблицы ниже — «наше поле: где оно у
банка»; их и правят руками. Чего не хватает — в GAPS в конце файла. Подписи здесь нет и быть не может.
"""

# @@MARK@@: adapter=@@NAME@@

from __future__ import annotations

@@IMPORTS@@

@@TABLES@@


class @@CLASS@@(@@BASES@@):
    """`BankGateway` этого банка: чтение и черновики по пропуску человека."""

    name = "@@NAME@@"
    PREFIX = @@PREFIX@@
    AUTH_HEADER, AUTH_PREFIX = @@AUTH@@
    TRACE_HEADER = @@TRACE@@
    KEY_HEADER = @@KEY@@
    CHANNEL_HEADER = @@CHANNEL@@
    ENVELOPE = @@ENVELOPE@@
    OK_FLAG = @@OK@@
    ERROR = ERRORS
    DOCUMENT = DOCUMENT
    COVERAGE = COVERAGE
    GAP_CODES = GAP_CODES

    # --- методы контракта -------------------------------------------------------------------------------------------
@@METHODS@@


# Чего не хватает и что сверить с организаторами. Список пишет заготовка; дописали — уберите строку.
GAPS: tuple[str, ...] = (
@@GAPS@@
)
'''

TEST = '''"""Договорный набор на переходнике «@@NAME@@» (@@TITLE@@).

Без сети: ответы даёт банк-образец, собранный по описанию API (`@@SPEC@@`). На живом API организаторов —
задайте адрес и пропуск и запустите тот же файл:

    set HW_ADAPTER_URL=http://адрес:порт
    set HW_ADAPTER_TOKEN=пропуск
    .venv\\\\Scripts\\\\python.exe -m pytest @@TEST@@
"""

# @@MARK@@: adapter=@@NAME@@

from __future__ import annotations

from pathlib import Path

import pytest

from apps.agent.gateway import bank_@@NAME@@ as adapter
from apps.agent.gateway.tests.contract_kit import AdapterCase, AdapterContract
from apps.agent.gateway.tests.sample_bank import live_case, sample_case

SPEC = Path(__file__).with_name("@@NAME@@.openapi.json")


class Test@@CLASS@@(AdapterContract):
    @pytest.fixture
    def case(self) -> AdapterCase:
        return live_case("@@NAME@@", adapter.@@CLASS@@) or sample_case("@@NAME@@", adapter, adapter.@@CLASS@@, SPEC)
'''

KNOWN_IMPORTS: dict[str, tuple[str, ...]] = {
    "datetime": ("date",),
    "decimal": ("Decimal",),
    "typing": ("Any",),
    "apps.agent.gateway.adapter_kit": (
        "ErrorMap", "F", "Fallbacks", "LocalReports", "Map", "MappedHttpBank", "Out", "bad_body", "body_of",
        "build", "day_end", "day_start", "not_in_api", "outgoing", "own_fingerprint", "pick_transactions", "rank",
        "same_day", "seg",
    ),
    "apps.common.bank": (
        "Account", "Balance", "BankError", "ClientProfile", "Counterparty", "CounterpartyMatch", "DocStatus",
        "Document", "DocumentDraftInput", "FxRate", "Invoice", "Limits", "Obligation", "PaymentDraftInput", "Precheck",
        "Tariff", "Transaction",
    ),
    "apps.common.bank_caps": ("BankCapabilities", "Overdraft"),
    "apps.common.bank_money": (
        "CardProduct", "CashbackReport", "EarlyRepaymentPreview", "FullRepaymentQuote", "Loan", "MonthlyReport",
        "SavingsReport", "SpendingReport", "StatementReport", "TariffPlanInfo", "TrendReport",
    ),
    "apps.common.bank_wave2": (
        "AcquiringSummary", "Card", "CreditOffer", "Deposit", "DepositOffer", "Employee", "PaymentSchedule",
        "PaymentTemplate", "Statement",
    ),
}  # fmt: skip


def imports_for(code: str) -> str:
    out, groups = [], (("datetime", "decimal", "typing"), tuple(k for k in KNOWN_IMPORTS if k.startswith("apps.")))
    for group in groups:
        lines = []
        for module in sorted(group):
            names = [n for n in KNOWN_IMPORTS[module] if re.search(rf"(?<![\w.\"]){n}(?![\w\"])", code)]
            names = sorted(names, key=lambda n: (not n.isupper(), not n[0].isupper(), n))
            if not names:
                continue
            line = f"from {module} import {', '.join(names)}"
            if len(line) > 118:
                line = f"from {module} import (\n" + "".join(f"    {n},\n" for n in names) + ")"
            lines.append(line)
        if lines:
            out.append("\n".join(lines))
    return "\n\n".join(out)


def render(plan: Plan) -> str:
    names = enum_tables(plan)
    replies = {reply_model(f)[0] for f in contract().values()}
    models = {table_name(m): m.__name__ for m in replies if hasattr(m, "model_fields")}
    models["COUNTERPARTY"] = "Counterparty"
    code = "\n".join(plan.methods.values())
    tables: list[str] = []
    for name, values in names.items():
        rows = "".join(f"    {lit(k)}: {lit(v)},\n" for k, v in values.items())
        tables.append(f"# Значения банка → наши\n{name}: dict[str, str] = {{\n{rows}}}")
    for table, fields in plan.maps.items():
        if not fields or not re.search(rf"(?<!\w){table}(?!\w)", code) and table != "DOCUMENT":
            continue
        rows = "".join(f"    {lit(n)}: {field_code(m, '    ', names)},\n" for n, m in fields.items())
        rows += "".join(r + "\n" for r in default_fields(plan, table, models.get(table, "")))
        tables.append(f"{table}: Map = {{\n{rows}}}")
    if "DOCUMENT" not in plan.maps:
        tables.append("DOCUMENT: Map = {}")
    for table, body in plan.bodies.items():
        if f"{table}_BODY" not in code:
            continue
        rows = "".join(
            f"    {lit(path)}: Out({lit(source)}" + (f", {lit(kind)}" if kind not in ("text", "any") else "")
            + (f", values={lit(values)}" if values else "") + "),\n"
            for path, (source, kind, values) in body.items()
        )  # fmt: skip
        tables.append(f"{table}_BODY: dict[str, Out] = {{\n{rows}}}")
    tables.append(error_code(plan))
    cover = "".join(f"    {lit(n)}: {lit(v)},\n" for n, v in plan.coverage.items())
    tables.append(
        "# Откуда метод берёт данные: точка банка, замена из соседних точек или честный отказ.\n"
        f"COVERAGE: dict[str, str] = {{\n{cover}}}"
    )
    codes = ", ".join(lit(c) for c in sorted(plan.gap_codes))
    tables.append(f"GAP_CODES: tuple[str, ...] = ({codes}{',' if len(plan.gap_codes) == 1 else ''})")
    gaps = "\n".join(gap_line(g) for g in dict.fromkeys(plan.gaps))
    count = {k: sum(1 for v in plan.coverage.values() if v == k) for k in (API, FALLBACK, ABSENT)}
    summary = (
        f"Методов контракта: {len(plan.coverage)}. Отвечает сам банк — {count[API]}, собрано из соседних точек — "
        f"{count[FALLBACK]}, в API нет (честный отказ) — {count[ABSENT]}."
    )
    body = ADAPTER
    values = {
        "TITLE": plan.api.title.replace('"', "'"), "SUMMARY": wrap(summary, 110, ""), "NAME": plan.name, "MARK": MARK,
        "TABLES": "\n\n".join(tables), "CLASS": plan.cls, "BASES": "LocalReports, Fallbacks, MappedHttpBank",
        "PREFIX": lit(plan.api.prefix), "AUTH": f"{lit(plan.auth[0])}, {lit(plan.auth[1])}",
        "TRACE": lit(plan.headers["TRACE_HEADER"]), "KEY": lit(plan.headers["KEY_HEADER"]),
        "CHANNEL": lit(plan.headers["CHANNEL_HEADER"]), "ENVELOPE": lit(plan.api.envelope),
        "OK": lit(plan.api.ok_flag), "METHODS": "\n\n".join(m for m in plan.methods.values()),
        "GAPS": gaps or '    "всё нашлось",',
    }  # fmt: skip
    for key, value in values.items():
        body = body.replace(f"@@{key}@@", value)
    return pretty(body.replace("@@IMPORTS@@", imports_for(body)))


def gap_line(text: str) -> str:
    parts = textwrap.wrap(text, 100, break_long_words=False, drop_whitespace=False) or [""]
    if len(parts) == 1:
        return f"    {lit(parts[0])},"
    inner = "\n".join(f"        {lit(p)}" for p in parts)
    return f"    (\n{inner}\n    ),"


def error_code(plan: Plan) -> str:
    codes = "".join(f"        {lit(k)}: {lit(v)},\n" for k, v in plan.codes.items())
    pairs = {k: v for k, v in plan.pairs.items() if k != v and "." not in v}
    fields = "".join(f"        {lit(k)}: {lit(v)},\n" for k, v in sorted(pairs.items()))
    e = plan.error
    minor = [k for k in e.get("minor", "").split(",") if k]
    detail = {"available": "available", "required": "required", "fee": "fee", "limit": "limit", "used": "used",
              "shortfall": "shortfall", "remaining": "remaining"}  # fmt: skip
    for k in minor:  # «availableKop» → «available»: теми именами, по которым помощник объясняет отказ
        word = "_".join(w for w in tokens(k) if w not in UNITS)
        fields += f"        {lit(k)}: {lit(detail[word])},\n" if word in detail else ""
    return (
        "# Тело ошибки банка: где код, текст, поле и подробности; коды и имена полей — в наши.\n"
        f"ERRORS = ErrorMap(\n    root={lit(e['root'])},\n    code={lit(e['code'])},\n    text={lit(e['text'])},\n"
        f"    at={lit(e['at'])},\n    info={lit(e['info'])},\n"
        f"    codes={{\n{codes}    }},\n    fields={{\n{fields}    }},\n"
        + (f"    minor=({''.join(lit(k) + ', ' for k in minor)}),\n" if minor else "")
        + ")"
    )


def pretty(code: str) -> str:
    """Код ровно по правилам проекта: порядок импортов и переносы строк — ruff."""
    import subprocess

    name = ["--stdin-filename", f"{GATEWAY_DIR}/bank_new.py", "-"]
    for args in (["check", "--fix", "--quiet", "--select", "I,F401", *name], ["format", "--line-length", "118", *name]):
        try:
            done = subprocess.run([sys.executable, "-m", "ruff", *args], input=code.encode("utf-8"), cwd=ROOT,
                                  capture_output=True, timeout=60, check=False)  # fmt: skip
        except (OSError, subprocess.SubprocessError):
            return code
        out = done.stdout.decode("utf-8")
        code = out if out.strip() and done.returncode in (0, 1) else code
    return code.replace("\r\n", "\n")


def report(plan: Plan) -> str:
    """Разбор описания словами: точки, соответствие, чего не хватает, какие операции останутся без данных."""
    api = plan.api
    lines = [f"Описание: {api.title}. Точек: {len(api.points)}, адрес начинается с «{api.prefix or '/'}»."]
    wire = [f"пропуск — {plan.auth[0]}"]
    wire += [f"{what} — {plan.headers[k]}" for k, what in (("KEY_HEADER", "ключ идемпотентности"),
             ("TRACE_HEADER", "сквозной номер"), ("CHANNEL_HEADER", "канал")) if plan.headers[k]]  # fmt: skip
    if api.envelope:
        wire.append(f"данные в конверте «{api.envelope}»")
    if plan.codes:
        wire.append(f"кодов ошибок переведено — {len(plan.codes)}")
    lines.append("Провод: " + "; ".join(wire) + ".")
    lines += ["", "Метод контракта                 Откуда данные"]
    for name, how in plan.coverage.items():
        point = plan.points.get(name, (None, 0))[0] if how == API else None
        what = str(point) if point else {FALLBACK: "замена: из соседних точек"}.get(how, "— нет в API")
        lines.append(f"  {name:30}{what}")
    lines += ["", "Модели (наше поле ← поле банка):"]
    for table, fields in plan.maps.items():
        pairs = ", ".join(f"{n} ← {m.path or 'сам документ'}" for n, m in fields.items() if m.path != n)
        lines.append(f"  {table}: {pairs or 'имена совпадают'}")
    if api.signing:
        lines += ["", "Подпись и исполнение — в переходник НЕ входят, только для модуля подтверждения:"]
        lines += [f"  {p}{sign_hint(p)}" for p in api.signing]
    left = [p for p in api.points if str(p) not in {str(v[0]) for v in plan.points.values()}]
    if left:
        lines += ["", "Точки, которым у нас нет пары (возможно, новые операции):", *(f"  {p}" for p in left)]
    if api.service:
        lines += ["", "Служебное и вход (не берём): " + ", ".join(api.service[:8])]
    lines += ["", f"Чего не хватает и что сверить ({len(dict.fromkeys(plan.gaps))}):"]
    lines += [f"  {i}. {g}" for i, g in enumerate(dict.fromkeys(plan.gaps), start=1)]
    blind = blind_operations(plan)
    if blind:
        lines += ["", "Операции без данных этого банка — выключите в пульте (/admin → Операции):"]
        lines.append("  " + ", ".join(blind))
    return "\n".join(lines)


def sign_hint(point: Point) -> str:
    words = {w for s in point.segments if not s.startswith("{") for w in tokens(s)}
    if "execute" in words:
        return "  → исполнение: не подключается никуда, исполняет банк после подписи человека"
    for name, marks in SIGN_RULES:
        if marks & words:
            return f"  → SigningGateway.{name}"
    return ""


def blind_operations(plan: Plan) -> list[str]:
    """Операции реестра, которым нужны методы, которых в API нет."""
    absent = {n for n, how in plan.coverage.items() if how == ABSENT}
    from apps.agent.tools.registry import build_registry

    out = []
    for op in build_registry().operations.values():
        try:
            source = inspect.getsource(sys.modules[op.handler.__module__])
            body = inspect.getsource(op.handler)
        except (OSError, KeyError, TypeError):
            continue
        used = set(re.findall(r"gw\.tracked\(\s*\"(\w+)\"|gw\.(\w+)\(", body))
        flat_used = {x for pair in used for x in pair if x}
        if "create_document_once" in body and "create_document_once" in source:
            flat_used.add("create_document")
        if "create_payment_once" in body:
            flat_used.add("create_payment_draft")
        if flat_used & absent:
            out.append(op.name)
    return out


# --- файлы ----------------------------------------------------------------------------------------------------------
NAME_RE = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)*$")


def files_of(name: str) -> dict[str, str]:
    return {"adapter": f"{GATEWAY_DIR}/bank_{name}.py", "test": f"{TEST_DIR}/test_bank_{name}.py",
            "spec": f"{TEST_DIR}/{name}.openapi.json"}  # fmt: skip


def create(name: str, api: Description, root: Path) -> tuple[Plan, list[str]]:
    if not NAME_RE.match(name):
        raise SpecError("имя переходника — латиницей: tz, hackathon_bank")
    files = files_of(name)
    for rel in files.values():
        if (root / rel).exists():
            raise SpecError(f"{rel} уже есть: другое имя или сначала remove")
    plan = make_plan(api, name)
    code = render(plan)
    test = TEST
    for key, value in {"NAME": name, "TITLE": api.title.replace('"', "'"), "CLASS": plan.cls, "MARK": MARK,
                       "SPEC": files["spec"].rsplit("/", 1)[-1], "TEST": files["test"]}.items():  # fmt: skip
        test = test.replace(f"@@{key}@@", value)
    spec = json.dumps(api.raw, ensure_ascii=False, indent=1) + "\n"
    for rel, text in ((files["adapter"], code), (files["test"], pretty(test)), (files["spec"], spec)):
        (root / rel).write_text(text, encoding="utf-8", newline="\n")
    return plan, list(files.values())


def remove(name: str, root: Path) -> list[str]:
    files = files_of(name)
    path = root / files["adapter"]
    if not path.is_file() or MARK not in path.read_text(encoding="utf-8"):
        raise SpecError(f"переходника {name}, сделанного заготовкой, нет")
    gone = []
    for rel in files.values():
        if (root / rel).is_file():
            (root / rel).unlink()
            gone.append(rel)
    return gone


def check(name: str, root: Path) -> bool:
    files = files_of(name)
    if not (root / files["adapter"]).is_file():
        print(f"Переходника {name} нет.")
        return False
    python = sys.executable
    env = hw.base_env({"HW_TESTING": "1", "AGENT_LLM_PROVIDER": "stub", "PYTHONPATH": str(root)})
    ok = True
    for title, args, timeout in (
        ("линтер", [python, "-m", "ruff", "check", files["adapter"], files["test"]], 120),
        ("договорный набор", [python, "-m", "pytest", "--no-header", files["test"]], 900),
    ):
        res = hw.run_capture(args, cwd=root, env=env, timeout=timeout)
        lines = [x for x in res.output.strip().splitlines() if x.strip()]
        if res.code == 0:
            good = [x for x in lines if re.search(r"passed|All checks", x)] or lines[-1:]
            print(f"[ OK ] {title}: {good[-1].strip() if good else ''}")
        else:
            ok = False
            print(f"[FAIL] {title}")
            print(textwrap.indent(hw.tail(res.output, 50), "       "))
    return ok


# --- описание банка Б: настоящее, но без наших имён -----------------------------------------------------------------
def bank_b_description() -> dict[str, Any]:
    """Описание API банка Б, каким его дал бы банк: адреса, имена полей, деньги и коды — его собственные.

    Собирается из живой имитации (`apps/mockbank_b`) и её словаря (`apps/common/bank_b_wire.py`). Имена операций,
    подписи и названия схем убраны: по ним соответствие не угадать — только по самому API.
    """
    from apps.common import bank_b_wire as wire
    from apps.common.bank import BankErrorCode
    from apps.common.settings import load_settings
    from apps.mockbank_b.app import CLOSED_SECTIONS, create_app

    inner = create_app(load_settings(), None, db_path=":memory:", service_key="k", processing_delay_ms=0)
    source = inner.openapi()
    names = {n: f"Type{i:02d}" for i, n in enumerate(sorted(source["components"]["schemas"]), start=1)}

    def schema(node: Any, prop: str = "") -> Any:
        if isinstance(node, list):
            return [schema(x, prop) for x in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            return {"$ref": "#/components/schemas/" + names[node["$ref"].rsplit("/", 1)[-1]]}
        if node.get("pattern") in (r"^-?\d+\.\d{2}$", r"^-?\d+(\.\d+)?$"):
            return {"$ref": "#/components/schemas/FixedPoint"}
        out: dict[str, Any] = {}
        for key, value in node.items():
            if key in ("title", "description", "examples", "default"):
                continue
            if key == "properties":
                out[key] = {wire.key_to_b(n): schema(s, n) for n, s in value.items()}
            elif key == "required":
                out[key] = [wire.key_to_b(n) for n in value]
            elif key == "enum":
                out[key] = [wire.DOC_STATES.get(v, v) if isinstance(v, str) else v for v in value]
            else:
                out[key] = schema(value, prop)
        return out

    schemas = {names[n]: schema(s) for n, s in source["components"]["schemas"].items()}
    states = list(wire.DOC_STATES.values())
    schemas[names["DocStatus"]] = {"type": "string", "enum": states}
    schemas["FixedPoint"] = {"type": "object", "required": ["units", "scale"],
                             "properties": {"units": {"type": "integer"}, "scale": {"type": "integer"}}}  # fmt: skip
    fault = {"type": "object", "properties": {
        "kind": {"type": "string", "enum": [wire.FAULTS[c.value] for c in BankErrorCode if c.value in wire.FAULTS]},
        "text": {"type": "string"}, "at": {"type": "string"}, "info": {"type": "object"}}}  # fmt: skip
    schemas["Fault"] = {"type": "object", "properties": {"ok": {"type": "boolean"}, "fault": fault}}
    failure = {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Fault"}}}}
    paths: dict[str, Any] = {}
    for path, item in source["paths"].items():
        if not path.startswith("/v1/") or path[3:].startswith(CLOSED_SECTIONS):
            continue
        holes = re.findall(r"{(\w+)}", path)
        theirs = wire.path_to_b(path[3:])
        for hole in holes:
            theirs = theirs.replace("{" + hole + "}", "{" + wire.key_to_b(hole) + "}")
        for verb, op in item.items():
            new: dict[str, Any] = {"parameters": [], "responses": {"4XX": failure}}
            for p in op.get("parameters") or []:
                new["parameters"].append({"name": wire.key_to_b(p["name"]), "in": p["in"],
                                          "required": p.get("required", False),
                                          "schema": schema(p.get("schema") or {})})  # fmt: skip
            heads = [wire.B_HEADER_TRACE, wire.B_HEADER_CHANNEL]
            heads += [wire.B_HEADER_IDEMPOTENCY] * (verb != "get")
            new["parameters"] += [{"name": h, "in": "header", "schema": {"type": "string"}} for h in heads]
            for mime, part in (op.get("requestBody") or {}).get("content", {}).items():
                new["requestBody"] = {"content": {mime: {"schema": schema(part["schema"])}}}
            for code in ("200", "201"):
                part = op["responses"].get(code, {}).get("content", {}).get("application/json")
                if part and part.get("schema"):
                    wrapped = {"type": "object", "required": ["ok", "data"],
                               "properties": {"ok": {"type": "boolean"}, "data": schema(part["schema"])}}  # fmt: skip
                    new["responses"][code] = {"content": {"application/json": {"schema": wrapped}}}
            paths.setdefault(theirs, {})[verb] = new
    return {
        "openapi": "3.1.0",
        "info": {"title": "Банк Б — API для партнёров", "version": "2"},
        "paths": paths,
        "components": {
            "schemas": schemas,
            "securitySchemes": {"session": {"type": "apiKey", "in": "header", "name": wire.B_HEADER_SESSION}},
        },
    }


DEMO_TEST = '''"""Переходник, сделанный заготовкой по описанию банка Б, — против настоящей имитации банка Б."""

import httpx
import pytest
from fastapi.testclient import TestClient

from apps.agent.gateway import bank_demo_b as adapter
from apps.agent.gateway.tests.contract_kit import AdapterCase, AdapterContract
from apps.common.clock import FixedClock
from apps.common.settings import load_settings
from apps.mockbank_b.app import create_app

APP = create_app(load_settings(), FixedClock("2026-11-25T10:00:00+03:00"), db_path=":memory:", service_key="k",
                 processing_delay_ms=0)
BANK = TestClient(APP)
MAIN = BANK.post("/v1/auth/demo-login", json={"profile": "main"}).json()
SECOND = BANK.post("/v1/auth/demo-login", json={"profile": "second"}).json()


class TestGenerated(AdapterContract):
    @pytest.fixture
    def case(self) -> AdapterCase:
        return AdapterCase(
            "demo_b", make=adapter.BankDemoBGateway, transport=lambda: httpx.ASGITransport(app=APP),
            token=MAIN["access_token"], other_token=SECOND["access_token"], sign_token=MAIN["sign_token"],
        )
'''
COPY = ("apps/__init__.py", "apps/agent", "apps/common", "apps/mockbank", "apps/mockbank_b", "apps/registry", "texts",
        "scripts", "demo", "docs/03-concept.md", "conftest.py", "pyproject.toml")  # fmt: skip


def demo() -> bool:
    """Описание банка Б → разбор → переходник → договорный набор на образце и на настоящем банке Б → убрать."""
    skip = shutil.ignore_patterns("node_modules", "__pycache__", "dist", "*.pyc", ".pytest_cache")
    with tempfile.TemporaryDirectory(prefix="adapter-", dir=hw.cache_dir("newop"), ignore_cleanup_errors=True) as raw:
        root = Path(raw)
        for rel in COPY:
            src, dst = ROOT / rel, root / rel
            if src.is_dir():
                shutil.copytree(src, dst, ignore=skip)
            elif src.is_file():
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
        spec = root / "bank-b.openapi.json"
        spec.write_text(json.dumps(bank_b_description(), ensure_ascii=False), encoding="utf-8")
        before = {p.relative_to(root).as_posix(): p.read_bytes() for p in (root / GATEWAY_DIR).rglob("*.py")}
        plan, files = create("demo_b", Description.load(spec), root)
        print(report(plan))
        print("\nСоздано: " + ", ".join(files))
        ok = check("demo_b", root)
        live = root / TEST_DIR / "test_bank_demo_b_live.py"
        live.write_text(DEMO_TEST, encoding="utf-8", newline="\n")
        env = hw.base_env({"HW_TESTING": "1", "AGENT_LLM_PROVIDER": "stub", "PYTHONPATH": str(root)})
        res = hw.run_capture([sys.executable, "-m", "pytest", "--no-header", f"{TEST_DIR}/{live.name}"], cwd=root,
                             env=env, timeout=900)  # fmt: skip
        if res.code == 0:
            print(f"[ OK ] договорный набор на настоящем банке Б: {res.output.strip().splitlines()[-1]}")
        else:
            ok = False
            print("[FAIL] договорный набор на настоящем банке Б")
            print(textwrap.indent(hw.tail(res.output, 60), "       "))
        live.unlink()
        remove("demo_b", root)
        after = {p.relative_to(root).as_posix(): p.read_bytes() for p in (root / GATEWAY_DIR).rglob("*.py")}
        if before != after:
            ok = False
            print("След остался: " + ", ".join(sorted(set(before) ^ set(after))[:5]))
    print("Заготовка переходника по описанию банка Б: " + ("создана → проверена → убрана" if ok else "НЕ ВЫШЛО"))
    return ok


# --- команды --------------------------------------------------------------------------------------------------------
def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Заготовка переходника к банку по описанию API")
    sub = p.add_subparsers(dest="command", required=True)
    for name, text in (("show", "разобрать описание, ничего не создавая"), ("create", "создать переходник")):
        s = sub.add_parser(name, help=text)
        s.add_argument("--file", type=Path, required=True, help="описание API: OpenAPI или Swagger, .json или .yaml")
        s.add_argument("--name", default="tz", help="короткое имя латиницей (по умолчанию tz)")
    for name, text in (("check", "договорный набор на переходнике"), ("remove", "убрать переходник")):
        s = sub.add_parser(name, help=text)
        s.add_argument("--name", required=True)
    sub.add_parser("demo", help="всё вместе на описании банка Б, в копии проекта")
    return p


def ensure_venv(argv: list[str]) -> int | None:
    if importlib.util.find_spec("pydantic") is not None:
        return None
    python, found = hw.tools_python()
    if not found:
        print("Нет .venv с библиотеками проекта: сначала py scripts\\setup.py")
        return 1
    # вывод идёт сразу на экран: проверка длится минуту, человек видит, что она не зависла
    again = [python, "-u", str(Path(__file__).resolve()), *argv]
    return subprocess.run(again, env=hw.base_env(), check=False, timeout=3600).returncode


def main(argv: list[str] | None = None) -> int:
    hw.setup_console()
    argv = sys.argv[1:] if argv is None else argv
    code = ensure_venv(argv)
    if code is not None:
        return code
    sys.path.insert(0, str(ROOT))
    import os

    os.environ.setdefault("HW_TESTING", "1")
    args = parser().parse_args(argv)
    ok = True
    try:
        if args.command == "show":
            print(report(make_plan(Description.load(args.file), args.name)))
        elif args.command == "create":
            plan, files = create(args.name, Description.load(args.file), ROOT)
            print(report(plan))
            print("\nСоздано:")
            print("\n".join(f"  + {f}" for f in files))
            print("Дальше: 1) прочитать GAPS в конце файла переходника и дописать соответствие;")
            print(f"        2) py scripts/new_bank_adapter.py check --name {args.name};")
            print(f"        3) подключить {plan.cls} в apps/agent/gateway/factory.py (docs/18-tz-day.md, раздел 3).")
        elif args.command == "check":
            ok = check(args.name, ROOT)
        elif args.command == "remove":
            print("\n".join(f"  - {f}" for f in remove(args.name, ROOT)))
        else:
            ok = demo()
    except (SpecError, OSError, ValueError) as exc:
        print(f"Не вышло: {exc}")
        ok = False
    print("ADAPTER=OK" if ok else "ADAPTER=FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
