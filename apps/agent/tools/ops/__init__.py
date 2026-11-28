"""Операции реестра. Новая операция — новый файл здесь и строка в списке ниже."""

from apps.agent.tools.ops import balances, counterparty, documents, payment, transactions

ALL_OPERATIONS = [
    balances.OPERATION,
    transactions.OPERATION,
    counterparty.OPERATION,
    payment.OPERATION,
    documents.STATUS_OPERATION,
    documents.CANCEL_OPERATION,
]
