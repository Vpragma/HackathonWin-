"""Операции реестра. Новая операция — новый файл здесь и строка в списке ниже."""

from apps.agent.tools.ops import (
    balances,
    counterparty,
    documents,
    iso_export,
    obligations,
    overdraft,
    payment,
    reference,
    transactions,
)

ALL_OPERATIONS = [
    balances.OPERATION,
    transactions.OPERATION,
    counterparty.OPERATION,
    payment.OPERATION,
    documents.STATUS_OPERATION,
    documents.CANCEL_OPERATION,
    obligations.OBLIGATIONS_OPERATION,
    obligations.INVOICES_OPERATION,
    reference.FX_OPERATION,
    reference.CARDS_OPERATION,
    reference.REQUISITES_OPERATION,
    iso_export.OPERATION,
    overdraft.OVERDRAFT_OPERATION,
    overdraft.CHANGE_OVERDRAFT_OPERATION,
]
