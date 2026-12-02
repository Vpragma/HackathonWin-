"""Адаптер подписи банка из ТЗ: только для модуля подтверждения (`apps/agent/confirm`).

Принимает пропуск «подпись», который интерфейс банка передаёт по нажатию человека. Седьмой запрос API организаторов —
`POST /api/v1/clients/{id}/documents/{documentId}/sign` с `signType: OTP_SMS` — вызывается только отсюда. Оркестратор,
реестр операций и провайдеры модели этот модуль не импортируют: на это тест по графу импортов.

Точки «прислать код» в описании API нет: код выдаёт внутренняя точка банка (`/internal/v1/…/otp`), он приходит на
«телефон» клиента. Документ перед кодом и перед подписью читается заново, отпечаток сверяется: изменили после показа —
подписи не будет.
"""

from __future__ import annotations

import re
from typing import Any

from apps.agent.gateway.adapter_kit import bad_body, seg
from apps.agent.gateway.bank_tz import BankTzGateway
from apps.common.bank import BankError, BankErrorCode, CodeChallenge, Document

E = BankErrorCode
INTERNAL = "/internal/v1"
LEFT_RE = re.compile(r"осталось попыток:\s*(\d+)")


def _refusal(err: BankError) -> BankError:
    """Отказ банка в подписи → причина нашими словами. Кода причины в их формате ошибки нет — читаем текст банка."""
    if err.code is not E.INVALID_REQUISITES:
        return err
    low = err.message.lower()
    reason = "code_wrong"
    if "исчерпан" in low:
        reason = "attempts_exceeded"
    elif "истёк" in low or "истек" in low:
        reason = "code_expired"
    elif "не запрашивался" in low or "использован" in low:
        reason = "code_used"
    elif "изменён" in low or "изменен" in low:
        reason = "fingerprint_changed"
    details: dict[str, Any] = {"reason": reason}
    if (left := LEFT_RE.search(low)) is not None:
        details["attempts_left"] = int(left.group(1))
    return BankError(E.SIGNATURE_INVALID, err.message, details=details)


class BankTzSigningGateway(BankTzGateway):
    """`SigningGateway` банка из ТЗ. Пропуск подписи карточку клиента и справочник не читает — только документы."""

    async def _client_data(self) -> dict[str, Any]:
        return {"accounts": [], "name": "", "unp": ""}

    async def _directory(self) -> list[dict[str, Any]]:
        return []

    async def _checked(self, document_id: str, fingerprint: str) -> Document:
        doc = await self.get_document(document_id)
        if doc.fingerprint != fingerprint:
            raise BankError(
                E.SIGNATURE_INVALID, "Документ изменён после показа", details={"reason": "fingerprint_changed"}
            )
        return doc

    async def request_signature_code(self, document_id: str, fingerprint: str) -> CodeChallenge:
        await self._checked(document_id, fingerprint)
        # заявки банка (депозит, погашение, справка…) — свои точки имитации, тот же код на «учебный телефон»
        part = "ext/documents" if self.is_ext(document_id) else "documents"
        path = f"{INTERNAL}/clients/{seg(self.client_id)}/{part}/{seg(document_id)}/otp"
        raw = await self.call("POST", path, body={})
        if not isinstance(raw, dict) or not raw.get("challengeId"):
            raise bad_body()
        return self.valid(
            CodeChallenge,
            {
                "challenge_id": raw["challengeId"],
                "document_id": document_id,
                "fingerprint": fingerprint,
                "expires_at": raw.get("expiresAt"),
                "attempts_left": raw.get("attemptsLeft", 3),
            },
        )

    async def sign_document(
        self, document_id: str, fingerprint: str, challenge_id: str | None, code: str | None
    ) -> Document:
        await self._checked(document_id, fingerprint)
        if not challenge_id or not code:
            raise BankError(E.SIGNATURE_INVALID, "Нужен одноразовый код", details={"reason": "code_wrong"})
        body = {"signerId": self.user_id, "signType": "OTP_SMS", "signature": str(code)}
        part = "ext/documents" if self.is_ext(document_id) else "documents"
        path = f"/clients/{seg(self.client_id)}/{part}/{seg(document_id)}/sign"
        try:
            raw = await self.call("POST", path, body=body, key=f"sign|{document_id}|{challenge_id}|{code}")
        except BankError as err:
            raise _refusal(err) from err
        finally:
            self._forget()
        if not isinstance(raw, dict):
            raise bad_body()
        if self.is_ext(document_id):
            return self._ext_doc(raw)
        return await self._document(raw)

    async def acknowledge_fraud_hold(self, document_id: str, answer: str) -> Document:
        """Паузы антимошенника в API банка нет: «стоп» остаётся на стороне помощника."""
        return await self.get_document(document_id)
