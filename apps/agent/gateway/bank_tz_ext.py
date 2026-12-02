"""Продукты «Вежи» в банке из ТЗ (запись человека 02.12 12:10, п. 5): чтение по своим точкам имитации
`GET /api/v1/clients/{id}/ext/{что}` (apps/mockbank_tz/ext.py).

Банк отдаёт данные: карты, кредит, каталоги карт, депозитов и пакетов услуг, курсы, тарифы, выставленные счета,
календарь обязательных платежей, покупки по бизнес-карте. Отчёты — экономия, возврат по картам, график кредита и
досрочное погашение — считает общий код проекта (`apps/common/money_reports.py`), тот же, что у «Вежи». Каждый запрос
идёт через `call`: он в журнале действий с X-Request-ID, как семь запросов ТЗ.
"""

from __future__ import annotations

from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

from pydantic import ValidationError

from apps.common import money_reports
from apps.common import moneylogic as ml
from apps.common.bank import (
    BankError,
    BankErrorCode,
    DocStatus,
    Document,
    DocumentDraftInput,
    FxRate,
    Invoice,
    Obligation,
    StatusChange,
    Tariff,
    Transaction,
    confirmation_for,
)
from apps.common.bank_money import (
    CardProduct,
    CashbackReport,
    EarlyRepaymentPreview,
    FullRepaymentQuote,
    Loan,
    SavingsReport,
    TariffPlanInfo,
)
from apps.common.bank_wave2 import AcquiringSummary, Card, CreditOffer, Deposit, DepositOffer, validate_details
from apps.common.clock import MINSK
from apps.common.money import Currency

D = Decimal
Z = Decimal("0.00")


def _acc(iban: str) -> str:
    from apps.agent.gateway.bank_tz import account_id

    return account_id(iban)


class TzProducts:
    """Примесь к `BankTzGateway`: методы продуктов, которых в семи запросах ТЗ нет."""

    client_id: str
    clock: Any

    async def _ext(self, what: str) -> Any:
        return await self.call("GET", f"/clients/{self.client_id}/ext/{what}")  # type: ignore[attr-defined]

    # --- карты, каталоги, курсы, тарифы -----------------------------------------------------------------------------
    async def list_cards(self) -> list[Card]:
        return [Card(**{**{k: v for k, v in r.items() if k != "account_iban"}, "account_id": _acc(r["account_iban"])})
                for r in await self._ext("cards")]  # fmt: skip

    async def list_card_products(self) -> list[CardProduct]:
        return [CardProduct(**r) for r in await self._ext("card-products")]

    async def _plans(self) -> list[TariffPlanInfo]:
        raw = await self._ext("tariff-plans")
        return [TariffPlanInfo(**p, current=p["id"] == raw.get("current")) for p in raw.get("plans") or []]

    async def list_tariff_plans(self) -> list[TariffPlanInfo]:
        return await self._plans()

    async def list_deposit_offers(self) -> list[DepositOffer]:
        return [DepositOffer(**r) for r in await self._ext("deposit-offers")]

    async def list_deposits(self) -> list[Deposit]:
        return [Deposit(**{**r, "account_id": _acc(r.pop("account_iban"))}) for r in await self._ext("deposits")]

    async def list_credit_offers(self) -> list[CreditOffer]:
        return [CreditOffer(**r) for r in await self._ext("credit-offers")]

    async def get_fx_rates(self) -> list[FxRate]:
        return [FxRate(**r) for r in await self._ext("fx-rates")]

    async def get_tariffs(self) -> list[Tariff]:
        return [Tariff(**{k: v for k, v in r.items() if v is not None}) for r in await self._ext("tariffs")]

    # --- кто должен, календарь ----------------------------------------------------------------------------------
    async def _payee_by_unp(self, unp: str, name: str) -> str:
        """Номер получателя в справочнике помощника по УНП: тот же, что у платежей ему."""
        payees = await self._payees()  # type: ignore[attr-defined]
        found = next((p for p in payees.values() if unp and p.unp == unp), None)
        found = found or next((p for p in payees.values() if p.name == name), None)
        return found.id if found is not None else f"unp_{unp or name}"

    async def list_invoices(self, direction: Any, *, status: Any = None, due_before: date | None = None,
                            counterparty_id: str | None = None) -> list[Invoice]:  # fmt: skip
        out: list[Invoice] = []
        for r in await self._ext("invoices"):
            if r["direction"] != direction:
                continue
            cp = await self._payee_by_unp(r.get("counterparty_unp", ""), r.get("counterparty_name", ""))
            inv = Invoice(id=r["id"], direction=r["direction"], number=r["number"], issued_at=r["issued_at"], due_date=r["due_date"],
                          counterparty_id=cp, amount=D(r["amount"]), currency=r.get("currency", "BYN"), description=r.get("description", ""),
                          status=r["status"], paid_amount=D(r.get("paid_amount") or "0"))  # fmt: skip
            if status is not None and inv.status != status:
                continue
            if due_before is not None and inv.due_date > due_before:
                continue
            if counterparty_id is not None and inv.counterparty_id.split("~", 1)[0] != counterparty_id.split("~", 1)[0]:
                continue
            out.append(inv)
        return out

    async def list_obligations(self, date_from: date, date_to: date) -> list[Obligation]:
        out: list[Obligation] = []
        for r in await self._ext("obligations"):
            due = date.fromisoformat(r["due_date"])
            if not date_from <= due <= date_to:
                continue
            recipient = await self._payee_by_unp(r.get("recipient_unp", ""), "")
            out.append(Obligation(id=r["id"], kind=r["kind"], title=r["title"], amount=D(r["amount"]), currency=r.get("currency", "BYN"),
                                  due_date=due, recipient_id=recipient, status=r.get("status", "upcoming")))  # fmt: skip
        return out

    async def list_schedules(self, *, status: str | None = None) -> list[Any]:  # noqa: ARG002
        """Регулярных поручений (банк платит сам по расписанию) в банке из ТЗ нет: список пуст, а не сбой —
        кредит и сводка дня спрашивают его, чтобы не учесть платёж дважды."""
        return []

    async def get_acquiring_summary(self, date_from: date, date_to: date) -> AcquiringSummary:
        """Эквайринга у клиентов банка из ТЗ нет: продаж по терминалам — ноль, а не сбой. Прогноз и кредит его читают."""
        return AcquiringSummary(date_from=date_from, date_to=date_to, total=Z, fee_total=Z, net_total=Z, count=0, terminals=[])

    # --- кредит -------------------------------------------------------------------------------------------------
    async def _loan_states(self) -> list[money_reports.LoanState]:
        today = self.clock.today()
        out = []
        for r in await self._ext("loans"):
            state = money_reports.LoanState(
                id=r["id"], title=r["title"], contract=r["contract"], account_id=_acc(r["account_iban"]), principal=D(r["principal"]),
                rate=D(r["rate"]), term_months=int(r["term_months"]), opened_at=date.fromisoformat(r["opened_at"]),
                first_due=date.fromisoformat(r["first_due"]), min_early=D(r["min_early"]), paid=0, early=[], status="active", overdue=False,
            )  # fmt: skip
            state.paid = sum(1 for row in money_reports.loan_rows(state) if row.due <= today)
            out.append(state)
        return out

    async def _loan(self, loan_id: str) -> money_reports.LoanState:
        found = next((x for x in await self._loan_states() if x.id == loan_id), None)
        if found is None:
            raise BankError(BankErrorCode.NOT_FOUND, "Кредит не найден", details={"entity": "loan"})
        return found

    async def list_loans(self) -> list[Loan]:
        return [money_reports.loan_view(x) for x in await self._loan_states()]

    async def preview_early_repayment(self, loan_id: str, amount: Decimal, mode: str) -> EarlyRepaymentPreview:
        return money_reports.early_preview(await self._loan(loan_id), ml.q(amount), mode)

    async def quote_full_repayment(self, loan_id: str) -> FullRepaymentQuote:
        return money_reports.full_quote(await self._loan(loan_id), self.clock.today())

    # --- возврат по картам и экономия ----------------------------------------------------------------------------
    async def _card_rows(self) -> list[Transaction]:
        rows = []
        for r in await self._ext("card-operations"):
            when = datetime.combine(date.fromisoformat(r["date"]), time(12, 0), tzinfo=MINSK)
            rows.append(Transaction(id=r["id"], account_id=_acc(r["account_iban"]), booked_at=when, direction="debit", amount=D(r["amount"]),
                                    currency=Currency.BYN, counterparty_name=r["merchant"],
                                    purpose=f"Оплата картой {r.get('card', '')}. {r['merchant']}", category="other", mcc=r["mcc"]))  # fmt: skip
        return rows

    async def get_cashback_report(self, months: int = 6) -> CashbackReport:
        return money_reports.cashback_report(await self._card_rows(), await self.list_card_products(), self.clock.today(), months)

    async def get_savings_report(self) -> SavingsReport:
        today = self.clock.today()
        from apps.agent.gateway.bank_tz import FOREIGN_ACCOUNT_TITLE

        accounts = [a for a in await self.list_accounts() if a.title != FOREIGN_ACCOUNT_TITLE]  # type: ignore[attr-defined]
        if not accounts:
            raise BankError(BankErrorCode.NOT_FOUND, "Нет расчётного счёта", details={"entity": "account"})
        main = accounts[0]
        start = ml.add_months(ml.month_start(today), -6)
        own = await self.list_transactions(main.id, start, today, limit=500)  # type: ignore[attr-defined]
        rows = sorted([*own, *(t for t in await self._card_rows() if t.account_id == main.id)], key=lambda t: t.booked_at)
        offers = [o for o in await self.list_deposit_offers() if o.currency == Currency.BYN]
        best = max(offers, key=lambda o: o.rate_percent, default=None)
        balance = (await self.get_balance(main.id)).balance  # type: ignore[attr-defined]
        return money_reports.savings_report(
            rows=rows, today=today, plans=await self._plans(), products=await self.list_card_products(), balance_now=balance,
            deposit_rate=best.rate_percent if best else None, deposit_title=best.title if best else "",
            deposit_id=best.id if best else None, deposit_min=best.min_amount if best else Z,
        )  # fmt: skip


    # --- заявки: свои документы банка (депозит, погашение, справка, карта, валюта, пакет, напоминание) ---------------
    @staticmethod
    def is_ext(document_id: str) -> bool:
        return str(document_id).startswith("Z")

    def _ext_doc(self, raw: dict[str, Any]) -> Document:
        from apps.agent.gateway.adapter_kit import own_fingerprint

        details = {**(raw.get("details") or {})}
        for field in ("from_iban", "to_iban"):
            if raw.get(field):
                details[field.replace("_iban", "_account_id")] = _acc(raw[field])
        if raw.get("purpose"):
            details.setdefault("purpose", raw["purpose"])
        kind = raw["type"]
        history = [StatusChange(status=DocStatus(h["status"]), at=h["at"]) for h in raw.get("history") or []]
        fee = D(str(details.get("fee"))) if details.get("fee") else Z
        return Document(
            id=raw["id"], number=raw["number"], type=kind, title=raw.get("title") or "", status=DocStatus(raw["status"]),
            details=details, amount=D(str(raw["amount"])) if raw.get("amount") not in (None, "") else None,
            currency=raw.get("currency") or "BYN", fee=fee,
            fingerprint=own_fingerprint({k: raw.get(k) for k in ("id", "type", "details", "amount", "currency", "from_iban", "to_iban", "purpose")}),
            confirmation=confirmation_for(kind, details), created_at=raw["created_at"], updated_at=raw.get("updated_at"),
            created_via="agent", status_history=history,
        )  # fmt: skip

    async def _prepare(self, draft: DocumentDraftInput) -> tuple[DocumentDraftInput, dict[str, Any], str]:
        """Числа банка для заявки — как у «Вежи»: досрочное погашение — новый график и экономия, справка — плата,
        карта и пакет — название из каталога. Денег не хватает — банк отказывает сразу."""
        details, title = dict(draft.details), ""
        if draft.type == "loan_repayment":
            loan = await self._loan(str(details.get("loan_id", "")))
            mode = details.get("mode")
            if mode == "full":
                quote = money_reports.full_quote(loan, self.clock.today())
                if draft.amount is not None and ml.q(draft.amount) != quote.amount:
                    raise BankError(BankErrorCode.INVALID_REQUISITES, "Сумма полного погашения другая", field="amount",
                                    details={"reason": "full_amount", "amount": f"{quote.amount:.2f}"})  # fmt: skip
                amount = quote.amount
                details |= {"contract": loan.contract, "balance": f"{quote.balance:.2f}", "interest": f"{quote.interest:.2f}"}
            else:
                if draft.amount is None:
                    raise BankError(BankErrorCode.INVALID_REQUISITES, "Не указана сумма", field="amount", details={"reason": "format"})
                amount = ml.q(draft.amount)
                pv = money_reports.early_preview(loan, amount, str(mode))
                details |= {"contract": loan.contract, "saved": f"{pv.saved:.2f}", "payment_before": f"{pv.payment_before:.2f}",
                            "payment_after": f"{pv.payment_after:.2f}", "last_due_before": pv.last_due_before.isoformat(),
                            "last_due_after": pv.last_due_after.isoformat(), "balance_after": f"{pv.balance_after:.2f}"}  # fmt: skip
            account = draft.from_account_id or loan.account_id
            available = (await self.get_balance(account)).available  # type: ignore[attr-defined]
            if available < amount:
                lack = {"available": f"{available:.2f}", "required": f"{amount:.2f}", "fee": "0.00"}
                raise BankError(BankErrorCode.INSUFFICIENT_FUNDS, "Недостаточно средств", details=lack)
            draft = draft.model_copy(update={"amount": amount, "from_account_id": account})
        elif draft.type == "request":
            kind = details.get("kind")
            if kind == "card_order":
                product = next((p for p in await self.list_card_products() if p.id == details.get("product_id")), None)
                if product is None:
                    raise BankError(BankErrorCode.NOT_FOUND, "Нет такой карты в каталоге", details={"entity": "card_product"})
                details["title"] = title = product.title
            elif kind == "tariff_change":
                plan = next((p for p in await self._plans() if p.id == details.get("plan_id")), None)
                if plan is None:
                    raise BankError(BankErrorCode.NOT_FOUND, "Нет такого пакета услуг", details={"entity": "tariff_plan"})
                if plan.current:
                    raise BankError(BankErrorCode.INVALID_REQUISITES, "Этот пакет услуг уже подключён", field="details.plan_id",
                                    details={"reason": "state"})  # fmt: skip
                details |= {"title": plan.title, "monthly_fee": f"{plan.monthly_fee:.2f}"}
            elif kind in ("credit", "overdraft"):
                offer = next((o for o in await self.list_credit_offers() if o.id == details.get("offer_id")), None)
                if offer is not None:
                    title = f"Заявка на {offer.title[:1].lower()}{offer.title[1:]}"  # «Заявка на кредит «Оборот»» — так в «Документах»
            elif kind in ("certificate_balance", "certificate_account"):
                details |= {"language": details.get("language") or "ru", "as_of": details.get("as_of") or self.clock.today().isoformat(),
                            "fee": "5.00"}  # fmt: skip
        return draft, details, title

    async def create_document(self, draft: DocumentDraftInput, *, idempotency_key: str) -> Document:
        if draft.type in ("payment_order", "budget_payment"):
            from apps.agent.gateway.adapter_kit import not_in_api

            raise not_in_api("create_document")  # платёж — через create_payment_draft, по точкам организаторов
        try:
            validate_details(draft.type, draft.details)
        except (ValueError, ValidationError) as exc:
            raise BankError(BankErrorCode.INVALID_REQUISITES, "Поля документа не по схеме", field="details",
                            details={"reason": "unexpected_field"}) from exc  # fmt: skip
        draft, details, title = await self._prepare(draft)
        ibans = {a.id: a.iban for a in await self.list_accounts()}  # type: ignore[attr-defined]
        for acc in (draft.from_account_id, draft.to_account_id):
            if acc is not None and acc not in ibans:
                raise BankError(BankErrorCode.NOT_FOUND, "Счёт не найден", details={"entity": "account"})
        body = {"type": draft.type, "title": title, "details": details, "currency": draft.currency.value,
                "amount": f"{draft.amount:.2f}" if draft.amount is not None else None, "purpose": draft.purpose,
                "from_iban": ibans.get(draft.from_account_id or ""), "to_iban": ibans.get(draft.to_account_id or "")}  # fmt: skip
        raw = await self.call("POST", f"/clients/{self.client_id}/ext/documents", body=body, key=f"doc|{idempotency_key}")  # type: ignore[attr-defined]
        return self._ext_doc(raw)

    async def ext_document(self, document_id: str) -> Document:
        return self._ext_doc(await self.call("GET", f"/clients/{self.client_id}/ext/documents/{document_id}"))  # type: ignore[attr-defined]

    async def ext_cancel(self, document_id: str, idempotency_key: str) -> Document:
        raw = await self.call("POST", f"/clients/{self.client_id}/ext/documents/{document_id}/cancel", body={},  # type: ignore[attr-defined]
                              key=f"cancel|{idempotency_key}")  # fmt: skip
        return self._ext_doc(raw)

    async def list_documents_by_type(self, doc_type: str, *, status: DocStatus | None = None, limit: int = 50) -> list[Document]:
        if doc_type in ("payment_order", "budget_payment"):
            found = await self.list_documents(status=status, limit=limit)  # type: ignore[attr-defined]
            return [d for d in found if d.type == doc_type]
        raws = await self.call("GET", f"/clients/{self.client_id}/ext/documents", params={"type": doc_type})  # type: ignore[attr-defined]
        docs = [self._ext_doc(r) for r in raws]
        return [d for d in docs if status is None or d.status is status][:limit]


EXT_METHODS = frozenset(
    {"list_cards", "list_card_products", "list_tariff_plans", "list_deposit_offers", "list_deposits", "list_credit_offers",
     "get_fx_rates", "get_tariffs", "list_invoices", "list_obligations", "list_loans", "preview_early_repayment",
     "quote_full_repayment", "get_cashback_report", "get_savings_report", "list_schedules", "get_acquiring_summary", "create_document", "list_documents_by_type"}  # fmt: skip
)
