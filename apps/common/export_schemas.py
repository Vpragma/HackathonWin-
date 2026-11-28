"""Выгрузка контрактов в JSON Schema — для интерфейса и внешних клиентов.

Запуск:  .venv/Scripts/python.exe -m apps.common.export_schemas
Пишет файлы в apps/common/schemas/. Тест проверяет, что файлы в репозитории совпадают с кодом.
"""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel
from pydantic.json_schema import models_json_schema

from apps.common import CONTRACTS_VERSION, agent_response, bank, bank_money, bank_wave2, journal, operations

SCHEMA_DIR = Path(__file__).resolve().parent / "schemas"

GROUPS: dict[str, list[type[BaseModel]]] = {
    "bank": [
        bank.ClientProfile,
        bank.LoginResult,
        bank.PhoneMessage,
        bank.Account,
        bank.Balance,
        bank.Transaction,
        bank.Counterparty,
        bank.CounterpartyMatch,
        bank.Invoice,
        bank.Obligation,
        bank.Tariff,
        bank.Limits,
        bank.FxRate,
        bank.BankErrorBody,
        bank.PaymentDraftInput,
        bank.DocumentDraftInput,
        bank.Precheck,
        bank.StatusChange,
        bank.RejectReason,
        bank.Payer,
        bank.Document,
        bank.CodeChallenge,
    ],
    "agent_response": [
        agent_response.AgentResponse,
        agent_response.ChatRequest,
        agent_response.ConfirmCodeRequest,
        agent_response.ConfirmSignRequest,
        agent_response.StreamState,
        agent_response.StreamPlan,
        agent_response.StreamStep,
        agent_response.StreamError,
        agent_response.DocumentChecks,
        agent_response.SessionHistory,
        agent_response.LlmExchange,
        agent_response.PaymentPassport,
    ],
    "bank_wave2": [
        bank_wave2.Card,
        bank_wave2.Employee,
        bank_wave2.PaymentTemplate,
        bank_wave2.PaymentSchedule,
        bank_wave2.DepositOffer,
        bank_wave2.Deposit,
        bank_wave2.CreditOffer,
        bank_wave2.AcquiringSummary,
        bank_wave2.Statement,
        *bank_wave2.DETAILS_BY_TYPE.values(),
    ],
    "bank_money": [
        bank_money.StatementReport,
        bank_money.SpendingReport,
        bank_money.TrendReport,
        bank_money.MonthlyReport,
        bank_money.Loan,
        bank_money.EarlyRepaymentPreview,
        bank_money.FullRepaymentQuote,
        bank_money.CardProduct,
        bank_money.CashbackReport,
        bank_money.SavingsReport,
        bank_money.TariffPlanInfo,
    ],
    "journal": [journal.JournalEvent],
    "operations": [operations.OperationInfo],
}


def build() -> dict[str, str]:
    """Имя файла → содержимое."""
    files: dict[str, str] = {}
    for name, models in GROUPS.items():
        _, schema = models_json_schema(
            [(model, "serialization") for model in models],
            title=f"HackathonWin contracts: {name}",
            description=f"Версия контрактов {CONTRACTS_VERSION}. Источник — apps/common/{name}.py",
        )
        files[f"{name}.schema.json"] = json.dumps(schema, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    return files


def main() -> int:
    SCHEMA_DIR.mkdir(parents=True, exist_ok=True)
    for filename, content in build().items():
        (SCHEMA_DIR / filename).write_text(content, encoding="utf-8", newline="\n")
        print(f"записан apps/common/schemas/{filename}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
