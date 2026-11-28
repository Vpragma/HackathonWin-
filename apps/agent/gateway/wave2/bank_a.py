"""Банк А по HTTP: одиннадцать методов чтения второй волны (CONTRACTS.md, раздел 9)."""

from __future__ import annotations

from datetime import date

from apps.agent.gateway.bank_a import BankAGateway
from apps.common.bank import DocStatus, Document, Transaction
from apps.common.bank_wave2 import (
    AcquiringSummary,
    Card,
    CreditOffer,
    Deposit,
    DepositOffer,
    Employee,
    PaymentSchedule,
    PaymentTemplate,
    Statement,
)


class BankAGatewayWave2(BankAGateway):
    """`BankGatewayWave2` банка А: всё из `BankAGateway` плюс чтение второй волны. Записей новых нет."""

    async def list_cards(self) -> list[Card]:
        return self._many(Card, await self._request("GET", "/cards"))

    async def list_employees(self) -> list[Employee]:
        return self._many(Employee, await self._request("GET", "/employees"))

    async def list_templates(self) -> list[PaymentTemplate]:
        return self._many(PaymentTemplate, await self._request("GET", "/templates"))

    async def list_schedules(self, *, status: str | None = None) -> list[PaymentSchedule]:
        return self._many(PaymentSchedule, await self._request("GET", "/schedules", params={"status": status}))

    async def list_deposit_offers(self) -> list[DepositOffer]:
        return self._many(DepositOffer, await self._request("GET", "/deposit-offers"))

    async def list_deposits(self) -> list[Deposit]:
        return self._many(Deposit, await self._request("GET", "/deposits"))

    async def list_credit_offers(self) -> list[CreditOffer]:
        return self._many(CreditOffer, await self._request("GET", "/credit-offers"))

    async def get_acquiring_summary(self, date_from: date, date_to: date) -> AcquiringSummary:
        payload = await self._request("GET", "/acquiring/summary", params={"date_from": date_from, "date_to": date_to})
        return self._one(AcquiringSummary, payload)

    async def get_statement(self, account_id: str, date_from: date, date_to: date) -> Statement:
        payload = await self._request(
            "GET", f"/accounts/{account_id}/statement", params={"date_from": date_from, "date_to": date_to}
        )
        return self._one(Statement, payload)

    async def list_transactions_by_category(
        self, account_id: str, date_from: date, date_to: date, category: str, *, limit: int = 500
    ) -> list[Transaction]:
        params = {"date_from": date_from, "date_to": date_to, "category": category, "limit": limit}
        payload = await self._request("GET", f"/accounts/{account_id}/transactions", params=params)
        return self._many(Transaction, payload)

    async def list_documents_by_type(
        self, doc_type: str, *, status: DocStatus | None = None, limit: int = 50
    ) -> list[Document]:
        payload = await self._request("GET", "/documents", params={"type": doc_type, "status": status, "limit": limit})
        return self._many(Document, payload)
