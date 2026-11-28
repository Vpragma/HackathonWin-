"""Банк в памяти: вариант `BankGateway` и `SigningGateway` для тестов и демо без сети.

Ведёт себя по тем же правилам, что имитации банка (контрактные тесты одни на все адаптеры):
- пропуски с правами: `access_token` — чтение и черновики, `sign_token` — подпись, `phone_token` — «телефон»;
- документ ходит по статусам из `DOC_TRANSITIONS`; любая правка черновика меняет отпечаток и гасит коды;
- одноразовый код — для пары «черновик + отпечаток», три попытки, пять минут, в ответ не входит;
- повтор записи с тем же ключом идемпотентности возвращает тот же документ; другое тело — отказ;
- чужие объекты — `NOT_FOUND`, как будто их нет;
- пульт сбоев: любой метод может один раз или постоянно ответить нужной ошибкой до или после фиксации.

Нехватку денег и лимиты банк при создании черновика не запрещает: окончательно проверяет при обработке
подписанного документа (как настоящий банк). Заранее их считает политика помощника.
"""

from __future__ import annotations

import copy
import hashlib
import hmac
import itertools
import secrets
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal

from apps.common.bank import (
    DOC_TRANSITIONS,
    EDITABLE_STATUSES,
    Account,
    Balance,
    BankError,
    BankErrorCode,
    ClientProfile,
    CodeChallenge,
    Counterparty,
    CounterpartyMatch,
    Direction,
    DocStatus,
    Document,
    FxRate,
    Invoice,
    InvoiceDirection,
    InvoiceStatus,
    Limits,
    LimitState,
    LoginResult,
    Obligation,
    PaymentDraftInput,
    PhoneMessage,
    Precheck,
    RejectReason,
    StatusChange,
    Tariff,
    Transaction,
    canonical_json,
    fingerprint_of,
)
from apps.common.clock import Clock, SystemClock
from apps.common.money import format_money, q

BANK_BIC = "XUCBBY2X"  # вымышленный код банка
OTHER_BIC = "XOTHBY2X"
CODE_TTL = timedelta(minutes=5)
CODE_ATTEMPTS = 3
DRAFT_TTL = timedelta(days=3)
EDITABLE_FIELDS = frozenset(
    {"amount", "purpose", "purpose_code", "execute_on", "urgent", "from_account_id", "invoice_id"}
)

Scope = Literal["access", "sign", "phone"]
Phase = Literal["before", "after"]


# --------------------------------------------------------------------------------------------------
# Реквизиты
# --------------------------------------------------------------------------------------------------


def _iban_check(country: str, bban: str) -> str:
    numeric = "".join(str(int(ch, 36)) for ch in (bban + country + "00"))
    return f"{98 - int(numeric) % 97:02d}"


def make_iban(bank_code: str, balance_account: str, account: str) -> str:
    """IBAN BY с верной контрольной суммой: BY + 2 цифры + 4 буквы банка + 4 цифры + 16 знаков."""
    bban = f"{bank_code}{balance_account}{account}".upper()
    if len(bban) != 24:
        raise ValueError("BBAN должен быть 24 знака")
    return f"BY{_iban_check('BY', bban)}{bban}"


def iban_valid(iban: str) -> bool:
    iban = iban.replace(" ", "").upper()
    if len(iban) != 28 or not iban.startswith("BY") or not iban[2:4].isdigit():
        return False
    rearranged = iban[4:] + iban[:4]
    try:
        numeric = "".join(str(int(ch, 36)) for ch in rearranged)
    except ValueError:
        return False
    return int(numeric) % 97 == 1


# --------------------------------------------------------------------------------------------------
# Пульт сбоев
# --------------------------------------------------------------------------------------------------


@dataclass
class Fault:
    method: str
    code: BankErrorCode
    mode: Literal["once", "always"] = "once"
    phase: Phase = "before"
    details: dict[str, Any] = field(default_factory=dict)
    fired: int = 0


@dataclass
class _Challenge:
    id: str
    document_id: str
    fingerprint: str
    code_hash: str
    expires_at: datetime
    attempts_left: int = CODE_ATTEMPTS
    used: bool = False
    revoked: bool = False


@dataclass
class _Idem:
    body_hash: str
    document_id: str


@dataclass
class ClientData:
    profile: ClientProfile
    accounts: dict[str, Account] = field(default_factory=dict)
    balances: dict[str, Balance] = field(default_factory=dict)
    transactions: list[Transaction] = field(default_factory=list)
    counterparties: dict[str, Counterparty] = field(default_factory=dict)
    invoices: dict[str, Invoice] = field(default_factory=dict)
    obligations: dict[str, Obligation] = field(default_factory=dict)
    limits: dict[str, Limits] = field(default_factory=dict)
    documents: dict[str, Document] = field(default_factory=dict)
    phone: list[PhoneMessage] = field(default_factory=list)


class MemoryBank:
    """Состояние банка. Адаптеры `MemoryGateway` и `MemorySigningGateway` смотрят в него через пропуск."""

    def __init__(self, clock: Clock | None = None, name: str = "Учебный банк") -> None:
        self.clock = clock or SystemClock()
        self.name = name
        self.clients: dict[str, ClientData] = {}
        self.tariffs: list[Tariff] = []
        self.fx: list[FxRate] = []
        self.faults: list[Fault] = []
        self.calls: list[tuple[str, str]] = []  # (метод, клиент) — для проверки цепочек в тестах
        self._tokens: dict[str, tuple[str, Scope]] = {}
        self._idem: dict[tuple[str, str, str], _Idem] = {}
        self._challenges: dict[str, _Challenge] = {}
        self._doc_seq = itertools.count(57)
        self._id_seq = itertools.count(1)

    # --- служебное ----------------------------------------------------------------------------------

    def next_id(self, prefix: str) -> str:
        return f"{prefix}_{next(self._id_seq):04d}"

    def add_client(self, profile: ClientProfile) -> ClientData:
        data = ClientData(profile=profile)
        self.clients[profile.id] = data
        return data

    def login(self, client_id: str) -> LoginResult:
        if client_id not in self.clients:
            raise BankError(BankErrorCode.ACCESS_DENIED, "Нет такого клиента")
        tokens = {scope: f"{scope}_{secrets.token_hex(12)}" for scope in ("access", "sign", "phone")}
        for scope, token in tokens.items():
            self._tokens[token] = (client_id, scope)  # type: ignore[assignment]
        return LoginResult(
            access_token=tokens["access"],
            sign_token=tokens["sign"],
            phone_token=tokens["phone"],
            expires_at=self.clock.now() + timedelta(hours=8),
            client=self.clients[client_id].profile,
        )

    def client_for(self, token: str, scope: Scope) -> ClientData:
        found = self._tokens.get(token)
        if found is None or found[1] != scope:
            raise BankError(BankErrorCode.ACCESS_DENIED, "Пропуск не даёт этих прав")
        return self.clients[found[0]]

    def inject(
        self,
        method: str,
        code: BankErrorCode | str,
        mode: Literal["once", "always"] = "once",
        phase: Phase = "before",
        **details: Any,
    ) -> Fault:
        fault = Fault(method=method, code=BankErrorCode(code), mode=mode, phase=phase, details=details)
        self.faults.append(fault)
        return fault

    def clear_faults(self) -> None:
        self.faults.clear()

    def _fault(self, method: str, phase: Phase) -> None:
        for fault in self.faults:
            if fault.method == method and fault.phase == phase:
                if fault.mode == "once" and fault.fired:
                    continue
                fault.fired += 1
                raise BankError(fault.code, f"Сбой по пульту: {method}", details=dict(fault.details))

    def tariff_for(self, payee: Counterparty, draft: PaymentDraftInput) -> Tariff:
        if payee.kind == "budget":
            code = "PAY_BUDGET"
        elif draft.urgent:
            code = "PAY_URGENT"
        elif payee.bic == BANK_BIC:
            code = "PAY_SAME_BANK"
        else:
            code = "PAY_OTHER_BANK"
        for tariff in self.tariffs:
            if tariff.code == code:
                return tariff
        return Tariff(code=code, title=code)

    @staticmethod
    def fee_by(tariff: Tariff, amount: Decimal) -> Decimal:
        fee = q(tariff.fixed + amount * tariff.percent / Decimal(100))
        if tariff.min_fee is not None and fee < tariff.min_fee:
            fee = tariff.min_fee
        if tariff.max_fee is not None and fee > tariff.max_fee:
            fee = tariff.max_fee
        return q(fee)

    # --- документы ----------------------------------------------------------------------------------

    def _fingerprint(self, client: ClientData, doc: Document) -> str:
        assert doc.fields is not None and doc.payee is not None
        account = client.accounts.get(doc.fields.from_account_id)
        payload = {
            "v": 1,
            "document_id": doc.id,
            "type": doc.type,
            "payer_iban": account.iban if account else None,
            "fields": doc.fields.model_dump(mode="json"),
            "fee": f"{doc.fee:.2f}",
            "payee": {"name": doc.payee.name, "unp": doc.payee.unp, "iban": doc.payee.iban, "bic": doc.payee.bic},
        }
        return "sha256:" + fingerprint_of(payload)

    def _set_status(self, doc: Document, status: DocStatus, reason: str | None = None) -> None:
        if status != doc.status and status not in DOC_TRANSITIONS[doc.status]:
            raise BankError(
                BankErrorCode.ALREADY_PROCESSED,
                "Переход статуса запрещён",
                details={"document_id": doc.id, "status": doc.status.value},
            )
        now = self.clock.now()
        doc.status = status
        doc.updated_at = now
        doc.status_history.append(StatusChange(status=status, at=now, reason_code=reason))

    def _refresh(self, client: ClientData, doc: Document) -> Document:
        """Документ «доезжает» до своего статуса при чтении: истечение и обработка подписанного."""
        now = self.clock.now()
        if doc.status in EDITABLE_STATUSES and doc.expires_at and now >= doc.expires_at:
            self._revoke(doc.id)
            self._set_status(doc, DocStatus.EXPIRED)
        elif doc.status is DocStatus.SIGNED:
            self._process(client, doc, until=DocStatus.ACCEPTED)
        elif doc.status is DocStatus.ACCEPTED:
            self._process(client, doc, until=DocStatus.EXECUTED)
        return doc

    def process_all(self) -> None:
        """Прогнать обработку всех подписанных документов до конца (для тестов)."""
        for client in self.clients.values():
            for doc in client.documents.values():
                while doc.status in (DocStatus.SIGNED, DocStatus.ACCEPTED):
                    self._refresh(client, doc)

    def _reject(self, doc: Document, code: BankErrorCode, message: str, **details: Any) -> None:
        doc.reject_reason = RejectReason(code=code, bank_message=message, details=details)
        self._set_status(doc, DocStatus.REJECTED, reason=code.value)

    def _process(self, client: ClientData, doc: Document, until: DocStatus) -> None:
        assert doc.fields is not None
        account = client.accounts[doc.fields.from_account_id]
        total = q(doc.fields.amount + doc.fee)
        if until is DocStatus.ACCEPTED:
            if account.status != "active":
                self._reject(doc, BankErrorCode.ACCOUNT_BLOCKED, "Счёт заблокирован", account_id=account.id)
                return
            limits = client.limits.get(account.id)
            if limits and limits.single_payment_max is not None and doc.fields.amount > limits.single_payment_max:
                self._reject(
                    doc,
                    BankErrorCode.LIMIT_EXCEEDED,
                    "Превышен лимит на один платёж",
                    limit_kind="single",
                    limit=str(limits.single_payment_max),
                    used="0.00",
                )
                return
            if limits and limits.daily_max is not None and limits.daily_used + doc.fields.amount > limits.daily_max:
                self._reject(
                    doc,
                    BankErrorCode.LIMIT_EXCEEDED,
                    "Превышен дневной лимит",
                    limit_kind="daily",
                    limit=str(limits.daily_max),
                    used=str(limits.daily_used),
                )
                return
            self._set_status(doc, DocStatus.ACCEPTED)
            return
        balance = client.balances[account.id]
        if balance.available < total:
            self._reject(
                doc,
                BankErrorCode.INSUFFICIENT_FUNDS,
                "Недостаточно средств с учётом комиссии",
                available=str(balance.available),
                required=str(total),
                fee=str(doc.fee),
            )
            return
        now = self.clock.now()
        balance.balance = q(balance.balance - total)
        balance.available = q(balance.available - total)
        balance.as_of = now
        limits = client.limits.get(account.id)
        if limits:
            limits.daily_used = q(limits.daily_used + doc.fields.amount)
            limits.monthly_used = q(limits.monthly_used + doc.fields.amount)
        payee = doc.payee
        client.transactions.append(
            Transaction(
                id=self.next_id("tx"),
                account_id=account.id,
                booked_at=now,
                direction="debit",
                amount=doc.fields.amount,
                currency=doc.fields.currency,
                counterparty_id=doc.fields.counterparty_id,
                counterparty_name=payee.name if payee else "",
                purpose=doc.fields.purpose,
                document_id=doc.id,
            )
        )
        if doc.fee > 0:
            client.transactions.append(
                Transaction(
                    id=self.next_id("tx"),
                    account_id=account.id,
                    booked_at=now,
                    direction="debit",
                    amount=doc.fee,
                    currency=doc.fields.currency,
                    counterparty_name=self.name,
                    purpose=f"Комиссия за платёж № {doc.number}",
                    document_id=doc.id,
                    category="fee",
                )
            )
        if doc.fields.invoice_id and doc.fields.invoice_id in client.invoices:
            inv = client.invoices[doc.fields.invoice_id]
            inv.paid_amount = q(inv.paid_amount + doc.fields.amount)
            inv.status = "paid" if inv.paid_amount >= inv.amount else "partially_paid"
        if payee:
            cp = client.counterparties.get(payee.id)
            if cp:
                cp.payments_count += 1
                cp.last_payment_at = now.date()
                cp.is_new = False
        self._set_status(doc, DocStatus.EXECUTED)

    def _revoke(self, document_id: str) -> None:
        for ch in self._challenges.values():
            if ch.document_id == document_id:
                ch.revoked = True


def _hash_code(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


def _body_hash(payload: Any) -> str:
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------------------------------
# Адаптеры
# --------------------------------------------------------------------------------------------------


class MemoryGateway:
    """`BankGateway` банка в памяти: чтение и черновики по пропуску «access»."""

    name = "memory"

    def __init__(self, bank: MemoryBank, access_token: str) -> None:
        self.bank = bank
        self.token = access_token

    def _client(self, method: str) -> ClientData:
        client = self.bank.client_for(self.token, "access")
        self.bank.calls.append((method, client.profile.id))
        self.bank._fault(method, "before")
        return client

    @staticmethod
    def _copy(obj: Any) -> Any:
        return copy.deepcopy(obj)

    # --- чтение ---------------------------------------------------------------------------------------

    async def get_profile(self) -> ClientProfile:
        return self._copy(self._client("get_profile").profile)

    async def list_accounts(self) -> list[Account]:
        return self._copy(list(self._client("list_accounts").accounts.values()))

    async def get_balance(self, account_id: str) -> Balance:
        client = self._client("get_balance")
        if account_id not in client.balances:
            raise BankError(BankErrorCode.NOT_FOUND, "Счёт не найден", details={"entity": "account"})
        return self._copy(client.balances[account_id])

    async def list_transactions(
        self,
        account_id: str,
        date_from: date,
        date_to: date,
        *,
        query: str | None = None,
        direction: Direction | None = None,
        counterparty_id: str | None = None,
        amount_min: Decimal | None = None,
        amount_max: Decimal | None = None,
        limit: int = 200,
    ) -> list[Transaction]:
        client = self._client("list_transactions")
        if account_id not in client.accounts:
            raise BankError(BankErrorCode.NOT_FOUND, "Счёт не найден", details={"entity": "account"})
        out = []
        needle = query.lower() if query else None
        for tx in client.transactions:
            day = tx.booked_at.date()
            if tx.account_id != account_id or not (date_from <= day <= date_to):
                continue
            if direction and tx.direction != direction:
                continue
            if counterparty_id and tx.counterparty_id != counterparty_id:
                continue
            if amount_min is not None and tx.amount < amount_min:
                continue
            if amount_max is not None and tx.amount > amount_max:
                continue
            if needle and needle not in (tx.purpose + " " + tx.counterparty_name).lower():
                continue
            out.append(tx)
        out.sort(key=lambda t: t.booked_at, reverse=True)
        return self._copy(out[:limit])

    async def search_counterparties(self, query: str, limit: int = 5) -> list[CounterpartyMatch]:
        from apps.agent.privacy.labeler import normalize

        client = self._client("search_counterparties")
        needle = normalize(query).strip(' «»"')
        matches: list[CounterpartyMatch] = []
        for cp in client.counterparties.values():
            name = normalize(cp.name)
            if cp.unp and needle == cp.unp:
                matches.append(CounterpartyMatch(counterparty=cp, score=1.0, matched_by="unp"))
                continue
            if needle and needle.replace(" ", "") == cp.iban.lower():
                matches.append(CounterpartyMatch(counterparty=cp, score=1.0, matched_by="iban"))
                continue
            score = _name_score(needle, name)
            if score >= 0.6:
                matches.append(CounterpartyMatch(counterparty=cp, score=score, matched_by="name"))
        matches.sort(key=lambda m: m.score, reverse=True)
        return self._copy(matches[:limit])

    async def get_counterparty(self, counterparty_id: str) -> Counterparty:
        client = self._client("get_counterparty")
        if counterparty_id not in client.counterparties:
            raise BankError(BankErrorCode.NOT_FOUND, "Контрагент не найден", details={"entity": "counterparty"})
        return self._copy(client.counterparties[counterparty_id])

    async def list_invoices(
        self,
        direction: InvoiceDirection,
        *,
        status: InvoiceStatus | None = None,
        due_before: date | None = None,
        counterparty_id: str | None = None,
    ) -> list[Invoice]:
        client = self._client("list_invoices")
        out = [
            inv
            for inv in client.invoices.values()
            if inv.direction == direction
            and (status is None or inv.status == status)
            and (due_before is None or inv.due_date <= due_before)
            and (counterparty_id is None or inv.counterparty_id == counterparty_id)
        ]
        return self._copy(sorted(out, key=lambda i: i.due_date))

    async def list_obligations(self, date_from: date, date_to: date) -> list[Obligation]:
        client = self._client("list_obligations")
        out = [o for o in client.obligations.values() if date_from <= o.due_date <= date_to]
        return self._copy(sorted(out, key=lambda o: o.due_date))

    async def get_tariffs(self) -> list[Tariff]:
        self._client("get_tariffs")
        return self._copy(self.bank.tariffs)

    async def get_limits(self, account_id: str) -> Limits:
        client = self._client("get_limits")
        if account_id not in client.accounts:
            raise BankError(BankErrorCode.NOT_FOUND, "Счёт не найден", details={"entity": "account"})
        return self._copy(client.limits.get(account_id) or Limits(account_id=account_id))

    async def get_fx_rates(self) -> list[FxRate]:
        self._client("get_fx_rates")
        return self._copy(self.bank.fx)

    async def precheck_payment(self, draft: PaymentDraftInput) -> Precheck:
        """Предпроверка: комиссия, остаток после платежа, нехватка, лимиты. Ничего не создаёт."""
        client = self._client("precheck_payment")
        account, payee = self._validate(client, draft)
        tariff = self.bank.tariff_for(payee, draft)
        fee = self.bank.fee_by(tariff, draft.amount)
        total = q(draft.amount + fee)
        balance = client.balances[account.id]
        after = q(balance.available - total)
        limits_state: list[LimitState] = []
        lim = client.limits.get(account.id)
        if lim is not None:
            for kind, limit, used in (
                ("single", lim.single_payment_max, Decimal("0.00")),
                ("daily", lim.daily_max, lim.daily_used),
                ("monthly", lim.monthly_max, lim.monthly_used),
            ):
                if limit is None:
                    continue
                remaining = q(limit - used)
                limits_state.append(
                    LimitState(
                        kind=kind,  # type: ignore[arg-type]
                        limit=limit,
                        used=used,
                        remaining=remaining,
                        ok=draft.amount <= remaining,
                    )
                )
        return Precheck(
            fee=fee,
            total_debit=total,
            account_id=account.id,
            account_status=account.status,
            available=balance.available,
            available_after=after,
            shortfall=q(-after) if after < 0 else Decimal("0.00"),
            limits=limits_state,
            tariff_code=tariff.code,
        )

    async def flag_invoice(self, invoice_id: str, flag: str, *, idempotency_key: str) -> Invoice:
        client = self._client("flag_invoice")
        inv = client.invoices.get(invoice_id)
        if inv is None:
            raise BankError(BankErrorCode.NOT_FOUND, "Счёт на оплату не найден", details={"entity": "invoice"})
        if flag != "suspicious_content":
            raise BankError(
                BankErrorCode.INVALID_REQUISITES, "Неизвестная пометка", field="flag", details={"reason": "format"}
            )
        if flag not in inv.flags:
            inv.flags.append("suspicious_content")
        return self._copy(inv)

    async def get_document(self, document_id: str) -> Document:
        client = self._client("get_document")
        doc = client.documents.get(document_id)
        if doc is None:
            raise BankError(BankErrorCode.NOT_FOUND, "Документ не найден", details={"entity": "document"})
        self.bank._refresh(client, doc)
        self.bank._fault("get_document", "after")
        return self._copy(doc)

    async def list_documents(
        self,
        *,
        status: DocStatus | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        idempotency_key: str | None = None,
        number: str | None = None,
        limit: int = 50,
    ) -> list[Document]:
        client = self._client("list_documents")
        out = []
        for doc in client.documents.values():
            self.bank._refresh(client, doc)
            day = doc.created_at.date()
            if status is not None and doc.status is not status:
                continue
            if date_from and day < date_from or date_to and day > date_to:
                continue
            if idempotency_key is not None and doc.idempotency_key != idempotency_key:
                continue
            if number is not None and doc.number != str(number):
                continue
            out.append(doc)
        out.sort(key=lambda d: d.created_at, reverse=True)
        return self._copy(out[:limit])

    # --- черновики ------------------------------------------------------------------------------------

    def _idem_check(self, client: ClientData, method: str, key: str, body: Any) -> Document | None:
        if not key:
            raise BankError(BankErrorCode.INVALID_REQUISITES, "Нужен ключ идемпотентности", field="idempotency_key")
        found = self.bank._idem.get((client.profile.id, method, key))
        if found is None:
            return None
        if found.body_hash != _body_hash(body):
            raise BankError(
                BankErrorCode.ALREADY_PROCESSED,
                "Ключ уже использован с другими данными",
                details={"document_id": found.document_id, "reason": "idempotency_conflict", "status": ""},
            )
        return client.documents[found.document_id]

    def _validate(self, client: ClientData, draft: PaymentDraftInput) -> tuple[Account, Counterparty]:
        account = client.accounts.get(draft.from_account_id)
        if account is None:
            raise BankError(BankErrorCode.NOT_FOUND, "Счёт списания не найден", details={"entity": "account"})
        if account.status != "active":
            raise BankError(
                BankErrorCode.ACCOUNT_BLOCKED,
                "Счёт списания заблокирован",
                details={"account_id": account.id, "reason": "bank_block"},
            )
        payee = client.counterparties.get(draft.counterparty_id)
        if payee is None:
            raise BankError(BankErrorCode.NOT_FOUND, "Получатель не найден", details={"entity": "counterparty"})
        if not iban_valid(payee.iban):
            raise BankError(
                BankErrorCode.INVALID_REQUISITES,
                "Не сходится контрольная сумма IBAN получателя",
                field="payee.iban",
                details={"reason": "checksum"},
            )
        if payee.iban == account.iban:
            raise BankError(
                BankErrorCode.INVALID_REQUISITES,
                "Получатель совпадает с плательщиком",
                field="payee.iban",
                details={"reason": "format"},
            )
        if draft.currency != account.currency:
            raise BankError(
                BankErrorCode.INVALID_REQUISITES,
                "Валюта не совпадает с валютой счёта",
                field="currency",
                details={"reason": "format"},
            )
        if draft.amount > Decimal("9999999.99"):
            raise BankError(
                BankErrorCode.INVALID_REQUISITES, "Слишком большая сумма", field="amount", details={"reason": "format"}
            )
        if len(draft.purpose.strip()) < 3:
            raise BankError(
                BankErrorCode.INVALID_REQUISITES,
                "Назначение слишком короткое",
                field="purpose",
                details={"reason": "format"},
            )
        return account, payee

    async def create_payment_draft(self, draft: PaymentDraftInput, *, idempotency_key: str) -> Document:
        client = self._client("create_payment_draft")
        body = draft.model_dump(mode="json")
        existing = self._idem_check(client, "create_payment_draft", idempotency_key, body)
        if existing is not None:
            return self._copy(self.bank._refresh(client, existing))
        _, payee = self._validate(client, draft)
        now = self.bank.clock.now()
        fee = self.bank.fee_by(self.bank.tariff_for(payee, draft), draft.amount)
        doc = Document(
            id=self.bank.next_id("doc"),
            number=str(next(self.bank._doc_seq)),
            type="budget_payment" if payee.kind == "budget" else "payment_order",
            title="Платёжное поручение",
            status=DocStatus.DRAFT,
            fields=draft,
            payee=copy.deepcopy(payee),
            amount=draft.amount,
            currency=draft.currency,
            fee=fee,
            fingerprint="",
            created_at=now,
            updated_at=now,
            created_via="agent",
            idempotency_key=idempotency_key,
            status_history=[StatusChange(status=DocStatus.DRAFT, at=now)],
            expires_at=now + DRAFT_TTL,
        )
        if payee.is_new:
            doc.flags.append("new_payee")
        doc.fingerprint = self.bank._fingerprint(client, doc)
        client.documents[doc.id] = doc
        self.bank._idem[(client.profile.id, "create_payment_draft", idempotency_key)] = _Idem(_body_hash(body), doc.id)
        self.bank._fault("create_payment_draft", "after")
        return self._copy(doc)

    async def update_draft(
        self,
        document_id: str,
        patch: dict[str, Any],
        *,
        idempotency_key: str,
        expected_fingerprint: str,
    ) -> Document:
        client = self._client("update_draft")
        body = {"document_id": document_id, "patch": patch, "expected": expected_fingerprint}
        existing = self._idem_check(client, "update_draft", idempotency_key, body)
        if existing is not None:
            return self._copy(existing)
        doc = client.documents.get(document_id)
        if doc is None:
            raise BankError(BankErrorCode.NOT_FOUND, "Документ не найден", details={"entity": "document"})
        self.bank._refresh(client, doc)
        if doc.status not in EDITABLE_STATUSES:
            raise BankError(
                BankErrorCode.ALREADY_PROCESSED,
                "Документ уже нельзя изменить",
                details={"document_id": doc.id, "status": doc.status.value},
            )
        if doc.fingerprint != expected_fingerprint:
            raise BankError(
                BankErrorCode.ALREADY_PROCESSED,
                "Черновик изменился",
                details={"document_id": doc.id, "status": doc.status.value, "reason": "fingerprint_changed"},
            )
        extra = set(patch) - EDITABLE_FIELDS
        if extra:
            raise BankError(
                BankErrorCode.INVALID_REQUISITES,
                "Эти поля менять нельзя",
                field=sorted(extra)[0],
                details={"reason": "format", "fields": sorted(extra)},
            )
        assert doc.fields is not None
        new_fields = PaymentDraftInput.model_validate({**doc.fields.model_dump(), **patch})
        _, payee = self._validate(client, new_fields)
        doc.fields = new_fields
        doc.amount = new_fields.amount
        doc.fee = self.bank.fee_by(self.bank.tariff_for(payee, new_fields), new_fields.amount)
        self.bank._revoke(doc.id)
        if doc.status is DocStatus.AWAITING_SIGNATURE:
            self.bank._set_status(doc, DocStatus.DRAFT, reason="edited")
        doc.fingerprint = self.bank._fingerprint(client, doc)
        doc.updated_at = self.bank.clock.now()
        self.bank._idem[(client.profile.id, "update_draft", idempotency_key)] = _Idem(_body_hash(body), doc.id)
        return self._copy(doc)

    async def cancel_draft(self, document_id: str, *, idempotency_key: str) -> Document:
        client = self._client("cancel_draft")
        body = {"document_id": document_id}
        existing = self._idem_check(client, "cancel_draft", idempotency_key, body)
        if existing is not None:
            return self._copy(existing)
        doc = client.documents.get(document_id)
        if doc is None:
            raise BankError(BankErrorCode.NOT_FOUND, "Документ не найден", details={"entity": "document"})
        self.bank._refresh(client, doc)
        if doc.status not in EDITABLE_STATUSES:
            raise BankError(
                BankErrorCode.ALREADY_PROCESSED,
                "Документ уже нельзя отменить",
                details={"document_id": doc.id, "status": doc.status.value},
            )
        self.bank._revoke(doc.id)
        self.bank._set_status(doc, DocStatus.CANCELLED)
        self.bank._idem[(client.profile.id, "cancel_draft", idempotency_key)] = _Idem(_body_hash(body), doc.id)
        return self._copy(doc)


class MemorySigningGateway:
    """`SigningGateway` банка в памяти: подпись по пропуску «sign»."""

    name = "memory"

    def __init__(self, bank: MemoryBank, sign_token: str) -> None:
        self.bank = bank
        self.token = sign_token

    def _client(self, method: str) -> ClientData:
        client = self.bank.client_for(self.token, "sign")
        self.bank.calls.append((method, client.profile.id))
        self.bank._fault(method, "before")
        return client

    def _doc(self, client: ClientData, document_id: str) -> Document:
        doc = client.documents.get(document_id)
        if doc is None:
            raise BankError(BankErrorCode.NOT_FOUND, "Документ не найден", details={"entity": "document"})
        return self.bank._refresh(client, doc)

    async def request_signature_code(self, document_id: str, fingerprint: str) -> CodeChallenge:
        client = self._client("request_signature_code")
        doc = self._doc(client, document_id)
        if doc.confirmation == "button":
            raise BankError(
                BankErrorCode.SIGNATURE_INVALID,
                "Этот документ подтверждается кнопкой",
                details={"reason": "other_document"},
            )
        if doc.status not in EDITABLE_STATUSES:
            raise BankError(
                BankErrorCode.ALREADY_PROCESSED,
                "Документ уже нельзя подписать",
                details={"document_id": doc.id, "status": doc.status.value},
            )
        if doc.fingerprint != fingerprint:
            raise BankError(
                BankErrorCode.SIGNATURE_INVALID, "Черновик изменился", details={"reason": "fingerprint_changed"}
            )
        self.bank._revoke(doc.id)
        code = f"{secrets.randbelow(1_000_000):06d}"
        now = self.bank.clock.now()
        challenge = _Challenge(
            id=self.bank.next_id("ch"),
            document_id=doc.id,
            fingerprint=fingerprint,
            code_hash=_hash_code(code),
            expires_at=now + CODE_TTL,
        )
        self.bank._challenges[challenge.id] = challenge
        if doc.status is DocStatus.DRAFT:
            self.bank._set_status(doc, DocStatus.AWAITING_SIGNATURE)
        assert doc.fields is not None and doc.payee is not None
        client.phone.append(
            PhoneMessage(
                id=self.bank.next_id("sms"),
                received_at=now,
                sender=self.bank.name,
                text=(
                    f"Код {code}. Подпись ПП № {doc.number}: {format_money(doc.fields.amount, doc.fields.currency)}, "
                    f"{doc.payee.name}, отпечаток {fingerprint.split(':')[-1][:8].upper()}. Никому не сообщайте код."
                ),
                code=code,
                document_id=doc.id,
            )
        )
        return CodeChallenge(
            challenge_id=challenge.id,
            document_id=doc.id,
            fingerprint=fingerprint,
            expires_at=challenge.expires_at,
            attempts_left=challenge.attempts_left,
        )

    async def sign_document(
        self, document_id: str, fingerprint: str, challenge_id: str | None, code: str | None
    ) -> Document:
        client = self._client("sign_document")
        doc = self._doc(client, document_id)
        if doc.confirmation == "button":
            return self._confirm_button(doc, fingerprint)
        if challenge_id is None or code is None:
            raise BankError(BankErrorCode.SIGNATURE_INVALID, "Нужен одноразовый код", details={"reason": "code_wrong"})
        if doc.status is not DocStatus.AWAITING_SIGNATURE:
            raise BankError(
                BankErrorCode.ALREADY_PROCESSED,
                "Документ не ждёт подписи",
                details={"document_id": doc.id, "status": doc.status.value},
            )
        ch = self.bank._challenges.get(challenge_id)
        if ch is None or ch.document_id != doc.id:
            raise BankError(
                BankErrorCode.SIGNATURE_INVALID, "Код от другого документа", details={"reason": "other_document"}
            )
        if ch.used:
            raise BankError(BankErrorCode.SIGNATURE_INVALID, "Код уже использован", details={"reason": "code_used"})
        if ch.revoked or doc.fingerprint != fingerprint or ch.fingerprint != fingerprint:
            raise BankError(
                BankErrorCode.SIGNATURE_INVALID, "Черновик изменился", details={"reason": "fingerprint_changed"}
            )
        if self.bank.clock.now() >= ch.expires_at:
            raise BankError(BankErrorCode.SIGNATURE_INVALID, "Код истёк", details={"reason": "code_expired"})
        if ch.attempts_left <= 0:
            raise BankError(
                BankErrorCode.SIGNATURE_INVALID, "Попытки закончились", details={"reason": "attempts_exceeded"}
            )
        if not hmac.compare_digest(ch.code_hash, _hash_code(code)):
            ch.attempts_left -= 1
            reason = "attempts_exceeded" if ch.attempts_left <= 0 else "code_wrong"
            raise BankError(
                BankErrorCode.SIGNATURE_INVALID,
                "Неверный код",
                details={"reason": reason, "attempts_left": ch.attempts_left},
            )
        ch.used = True
        self.bank._set_status(doc, DocStatus.SIGNED)
        return copy.deepcopy(doc)

    def _confirm_button(self, doc: Document, fingerprint: str) -> Document:
        """Документ, который не платёж, подтверждается кнопкой: без кода, но по тому же отпечатку."""
        if doc.status not in EDITABLE_STATUSES:
            raise BankError(
                BankErrorCode.ALREADY_PROCESSED,
                "Документ уже обработан",
                details={"document_id": doc.id, "status": doc.status.value},
            )
        if doc.fingerprint != fingerprint:
            raise BankError(
                BankErrorCode.SIGNATURE_INVALID, "Черновик изменился", details={"reason": "fingerprint_changed"}
            )
        if doc.status is DocStatus.DRAFT:
            self.bank._set_status(doc, DocStatus.AWAITING_SIGNATURE)
        self.bank._set_status(doc, DocStatus.SIGNED)
        return copy.deepcopy(doc)

    async def get_document(self, document_id: str) -> Document:
        client = self._client("get_document")
        return copy.deepcopy(self._doc(client, document_id))


def _name_score(needle: str, name: str) -> float:
    """Сходство запроса и названия: точное вхождение — высоко, общий корень слова — ниже."""
    if not needle:
        return 0.0
    if needle == name:
        return 1.0
    words = [w for w in _words(name) if w not in {"ооо", "оао", "зао", "ип", "чуп", "уп", "одо"}]
    needles = [w for w in _words(needle) if len(w) >= 3]
    if not needles:
        return 0.0
    best = 0.0
    for nw in needles:
        stem = nw[:-2] if len(nw) > 6 else nw[:-1] if len(nw) > 4 else nw
        for w in words:
            if w == nw:
                best = max(best, 0.95)
            elif w.startswith(stem) or nw.startswith(w[: max(4, len(w) - 2)]):
                best = max(best, 0.85)
    return best


def _words(text: str) -> list[str]:
    import re

    return re.findall(r"[a-zа-я0-9]+", text)


def phone_messages(bank: MemoryBank, phone_token: str) -> list[PhoneMessage]:
    """Окно «телефон»: только по пропуску «phone»."""
    return copy.deepcopy(bank.client_for(phone_token, "phone").phone)
