"""Подпись в банке в памяти: `SigningGateway` по пропуску «sign». Только для модуля подтверждения."""

from __future__ import annotations

import copy
import hmac
import secrets
from datetime import timedelta

from apps.agent.gateway.memory import CODE_TTL, ClientData, MemoryBank, _Challenge, _hash_code
from apps.common.bank import (
    EDITABLE_STATUSES,
    BankError,
    BankErrorCode,
    CodeChallenge,
    DocStatus,
    Document,
    PhoneMessage,
)
from apps.common.money import format_money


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
        doc = self.bank._refresh(client, doc)
        hold = doc.fraud_hold
        if hold is not None:
            left = hold.pause_s
            if hold.release_at is not None:
                left = max(0, int((hold.release_at - self.bank.clock.now()).total_seconds() + 0.999))
            hold.seconds_left = left
            hold.can_sign = hold.acknowledged_at is not None and left == 0
        return doc

    def _fraud_gate(self, doc: Document) -> None:
        """Пока идёт пауза антимошенника, код не выдаётся и подпись не принимается."""
        hold = doc.fraud_hold
        if hold is not None and not hold.can_sign:
            raise BankError(
                BankErrorCode.COMPLIANCE_HOLD,
                "Платёж на паузе: похоже на обман",
                details={
                    "reason": "fraud_pause",
                    "document_id": doc.id,
                    "acknowledged": hold.acknowledged_at is not None,
                    "seconds_left": hold.seconds_left,
                },
            )

    async def acknowledge_fraud_hold(self, document_id: str, answer: str) -> Document:
        client = self._client("acknowledge_fraud_hold")
        doc = self._doc(client, document_id)
        hold = doc.fraud_hold
        if hold is None:
            raise BankError(BankErrorCode.NOT_FOUND, "У документа нет паузы", details={"entity": "hold"})
        if hold.acknowledged_at is None:
            now = self.bank.clock.now()
            hold.acknowledged_at = now
            hold.answer = answer  # type: ignore[assignment]
            hold.release_at = now + timedelta(seconds=hold.pause_s)
        return copy.deepcopy(self._doc(client, document_id))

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
        self._fraud_gate(doc)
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
        self._fraud_gate(doc)
        if doc.confirmation == "button":
            return self._confirm_button(doc, fingerprint)
        if challenge_id is None or code is None:
            raise BankError(BankErrorCode.SIGNATURE_INVALID, "Нужен одноразовый код", details={"reason": "code_wrong"})
        ch = self.bank._challenges.get(challenge_id)
        if ch is None or ch.document_id != doc.id:
            raise BankError(
                BankErrorCode.SIGNATURE_INVALID, "Код от другого документа", details={"reason": "other_document"}
            )
        if doc.status not in EDITABLE_STATUSES:
            raise BankError(
                BankErrorCode.ALREADY_PROCESSED,
                "Документ уже не ждёт подписи",
                details={"document_id": doc.id, "status": doc.status.value},
            )
        if ch.used:
            raise BankError(BankErrorCode.SIGNATURE_INVALID, "Код уже использован", details={"reason": "code_used"})
        # черновик правили после выдачи кода: код погашен, отпечаток другой (Р-12)
        if ch.revoked or doc.fingerprint != fingerprint or ch.fingerprint != fingerprint:
            raise BankError(
                BankErrorCode.SIGNATURE_INVALID, "Черновик изменился", details={"reason": "fingerprint_changed"}
            )
        if doc.status is not DocStatus.AWAITING_SIGNATURE:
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
        self._fraud_gate(doc)
        if doc.status is DocStatus.DRAFT:
            self.bank._set_status(doc, DocStatus.AWAITING_SIGNATURE)
        self.bank._set_status(doc, DocStatus.SIGNED)
        return copy.deepcopy(doc)

    async def get_document(self, document_id: str) -> Document:
        client = self._client("get_document")
        return copy.deepcopy(self._doc(client, document_id))
