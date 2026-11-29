"""Модуль подтверждения (docs/05, раздел 5; операция 10). Вызывается только действием человека.

1. Человек нажимает «Подписать» → `request_code`: банк выдаёт одноразовый код для пары «черновик + отпечаток»
   и шлёт его в окно «телефон». В ответ кода нет.
2. Человек вводит код → `sign`: банк сверяет код и отпечаток. Черновик меняли после показа — подпись не проходит.
3. `status` — путь документа по статусам.

Документы, которые не двигают деньги (`confirmation = "button"`), подтверждаются тем же путём без кода.
События журнала: `signature_requested`, `signature_result`, `document_status` — без кода и без пропуска.
"""

from __future__ import annotations

import time

from apps.agent import texts
from apps.agent.confirm.signing import signing_gateway
from apps.agent.core.sessions import Store
from apps.agent.gateway.factory import BankConnector
from apps.agent.obs.journal import Journal, TraceLog, new_trace_id
from apps.common.bank import BankError, BankErrorCode, CodeChallenge, Document


class ConfirmationService:
    def __init__(self, connector: BankConnector, journal: Journal, store: Store) -> None:
        self.connector = connector
        self.journal = journal
        self.store = store
        self._checked: set[str] = set()

    async def ensure_sign_token(self, token: str) -> None:
        """Модуль подтверждения работает только с пропуском «подпись». Пропуск «чтение и черновики» узнаётся
        по тому, что банк называет по нему клиента, — такой запрос отклоняется, даже если банк пустил бы чтение."""
        if token in self._checked:
            return
        try:
            await self.connector.gateway(token, channel="web").get_profile()
        except BankError as err:
            if err.code is BankErrorCode.ACCESS_DENIED:
                self._checked.add(token)  # не «чтение и черновики»: дальше права проверит банк
                return
            raise
        raise BankError(BankErrorCode.ACCESS_DENIED, "Нужен пропуск «подпись»")

    def _log(self, document_id: str) -> TraceLog:
        rec = self.store.document(document_id)
        if rec is not None:
            return TraceLog(
                self.journal,
                trace_id=rec.trace_id,
                session_id=rec.session_id,
                user=rec.user_label,
                turn=0,
                channel="web",
            )
        return TraceLog(
            self.journal, trace_id=new_trace_id(), session_id="ses_confirm", user="user_unknown", turn=0, channel="web"
        )

    async def request_code(self, sign_token: str, document_id: str, fingerprint: str) -> CodeChallenge:
        await self.ensure_sign_token(sign_token)
        log = self._log(document_id)
        signer = signing_gateway(self.connector, sign_token, trace_id=log.trace_id)
        started = time.perf_counter()
        try:
            challenge = await signer.request_signature_code(document_id, fingerprint)
        except BankError as err:
            log.emit(
                "signature_requested",
                "user",
                tool="request_signature_code",
                document_id=document_id,
                status="error",
                error_code=err.code.value,
                input={"document_id": document_id},
                duration_ms=int((time.perf_counter() - started) * 1000),
                result_brief=str(err.details.get("reason") or err.code.value),
            )
            raise
        log.emit(
            "signature_requested",
            "user",
            tool="request_signature_code",
            document_id=document_id,
            input={"document_id": document_id},
            duration_ms=int((time.perf_counter() - started) * 1000),
            result_brief=f"код отправлен в телефон, попыток: {challenge.attempts_left}",
        )
        return challenge

    async def sign(
        self, sign_token: str, document_id: str, fingerprint: str, challenge_id: str | None, code: str | None
    ) -> Document:
        await self.ensure_sign_token(sign_token)
        log = self._log(document_id)
        signer = signing_gateway(self.connector, sign_token, trace_id=log.trace_id)
        started = time.perf_counter()
        try:
            doc = await signer.sign_document(document_id, fingerprint, challenge_id, code)
        except BankError as err:
            log.emit(
                "signature_result",
                "user",
                tool="sign_document",
                document_id=document_id,
                status="error",
                error_code=err.code.value,
                input={"document_id": document_id, "challenge_id": challenge_id},
                duration_ms=int((time.perf_counter() - started) * 1000),
                result_brief=str(err.details.get("reason") or err.code.value),
            )
            raise
        log.emit(
            "signature_result",
            "user",
            tool="sign_document",
            document_id=document_id,
            input={"document_id": document_id, "challenge_id": challenge_id},
            duration_ms=int((time.perf_counter() - started) * 1000),
            result_brief=f"статус {doc.status.value}",
        )
        return doc

    async def acknowledge_fraud(self, sign_token: str, document_id: str, answer: str) -> Document:
        """Ответ на вопрос паузы антимошенника. Пишется в журнал: в паспорте и «Почему так?» видно, что человек
        ответил и сколько ждал. Пауза идёт в банке: модуль её не сокращает."""
        await self.ensure_sign_token(sign_token)
        log = self._log(document_id)
        signer = signing_gateway(self.connector, sign_token, trace_id=log.trace_id)
        try:
            doc = await signer.acknowledge_fraud_hold(document_id, answer)  # type: ignore[arg-type]
        except BankError as err:
            log.emit("fraud_ack", "user", tool="acknowledge_fraud_hold", document_id=document_id, status="error",
                     error_code=err.code.value, input={"document_id": document_id, "answer": answer},
                     result_brief=str(err.details.get("reason") or err.code.value))  # fmt: skip
            raise
        hold = doc.fraud_hold
        log.emit(
            "fraud_ack",
            "user",
            tool="acknowledge_fraud_hold",
            document_id=document_id,
            input={"document_id": document_id, "answer": answer},
            result_brief=texts.t(f"fraud.ack.{answer}", pause=str(hold.pause_s if hold else 0)),
        )
        return doc

    async def status(self, sign_token: str, document_id: str) -> Document:
        await self.ensure_sign_token(sign_token)
        log = self._log(document_id)
        signer = signing_gateway(self.connector, sign_token, trace_id=log.trace_id)
        try:
            doc = await signer.get_document(document_id)
        except BankError as err:
            if err.code is not BankErrorCode.NOT_FOUND:
                log.emit(
                    "document_status",
                    "bank",
                    tool="get_document",
                    document_id=document_id,
                    status="error",
                    error_code=err.code.value,
                    input={"document_id": document_id},
                )
            raise
        log.emit(
            "document_status",
            "bank",
            tool="get_document",
            document_id=document_id,
            input={"document_id": document_id},
            result_brief=f"статус {doc.status.value}",
        )
        return doc
