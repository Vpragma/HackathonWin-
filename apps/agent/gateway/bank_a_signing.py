"""Адаптер подписи банка А: только для модуля подтверждения (`apps/agent/confirm`).

Принимает `sign_token` — пропуск «подпись», который интерфейс банка передаёт по нажатию человека. Оркестратор,
реестр операций и провайдеры модели этот модуль не импортируют: на это тест по графу импортов.
"""

from __future__ import annotations

import secrets

from apps.agent.gateway.bank_a import HttpBank, seg
from apps.common.bank import CodeChallenge, Document


class BankASigningGateway(HttpBank):
    """`SigningGateway` банка А."""

    async def request_signature_code(self, document_id: str, fingerprint: str) -> CodeChallenge:
        payload = await self._request(
            "POST",
            f"/documents/{seg(document_id)}/signature-code",
            json={"fingerprint": fingerprint},
            idempotency_key="code_" + secrets.token_hex(8),
        )
        return self._one(CodeChallenge, payload)

    async def sign_document(
        self, document_id: str, fingerprint: str, challenge_id: str | None, code: str | None
    ) -> Document:
        body: dict[str, str] = {"fingerprint": fingerprint}
        if challenge_id is not None:
            body["challenge_id"] = challenge_id
        if code is not None:
            body["code"] = code
        payload = await self._request(
            "POST", f"/documents/{seg(document_id)}/sign", json=body, idempotency_key="sign_" + secrets.token_hex(8)
        )
        return self._one(Document, payload)

    async def get_document(self, document_id: str) -> Document:
        return self._one(Document, await self._request("GET", f"/documents/{seg(document_id)}"))

    async def acknowledge_fraud_hold(self, document_id: str, answer: str) -> Document:
        payload = await self._request(
            "POST",
            f"/documents/{seg(document_id)}/fraud-hold/acknowledge",
            json={"answer": answer},
            idempotency_key="ack_" + secrets.token_hex(8),
        )
        return self._one(Document, payload)
