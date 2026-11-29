"""Маршруты подтверждения. Вызывает только интерфейс банка по нажатию человека, с пропуском «подпись»."""

from __future__ import annotations

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse

from apps.agent.confirm.service import ConfirmationService
from apps.agent.explain.errors import explain_agent_error, explain_bank_error
from apps.common.agent_response import AgentErrorCode, ConfirmCodeRequest, ConfirmFraudAckRequest, ConfirmSignRequest
from apps.common.bank import BankError, BankErrorCode

router = APIRouter(prefix="/v1/confirm", tags=["подтверждение"])


def _token(authorization: str | None) -> str | None:
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    token = authorization[7:].strip()
    return token or None


def _unauthorized() -> JSONResponse:
    info = explain_agent_error(AgentErrorCode.UNAUTHORIZED.value)
    return JSONResponse(status_code=401, content={"error": info.model_dump(mode="json")})


def _bank_error(err: BankError) -> JSONResponse:
    info = explain_bank_error(err, stage="sign")
    status = 401 if err.code is BankErrorCode.ACCESS_DENIED else err.http_status
    body = {"error": {**info.model_dump(mode="json"), "reason": err.details.get("reason")}}
    if "attempts_left" in err.details:
        body["error"]["attempts_left"] = err.details["attempts_left"]
    return JSONResponse(status_code=status, content=body)


def _service(request: Request) -> ConfirmationService:
    return request.app.state.confirm


@router.post("/{document_id}/code")
async def request_code(
    document_id: str, body: ConfirmCodeRequest, request: Request, authorization: str | None = Header(default=None)
):
    token = _token(authorization)
    if token is None:
        return _unauthorized()
    try:
        challenge = await _service(request).request_code(token, document_id, body.fingerprint)
    except BankError as err:
        return _bank_error(err)
    return challenge.model_dump(mode="json")


@router.post("/{document_id}/sign")
async def sign(
    document_id: str, body: ConfirmSignRequest, request: Request, authorization: str | None = Header(default=None)
):
    token = _token(authorization)
    if token is None:
        return _unauthorized()
    try:
        doc = await _service(request).sign(token, document_id, body.fingerprint, body.challenge_id, body.code)
    except BankError as err:
        return _bank_error(err)
    return doc.model_dump(mode="json")


@router.post("/{document_id}/fraud-ack")
async def fraud_ack(
    document_id: str, body: ConfirmFraudAckRequest, request: Request, authorization: str | None = Header(default=None)
):
    """«Всё равно продолжить» на паузе антимошенника: человек ответил на вопрос — с этой минуты идёт пауза."""
    token = _token(authorization)
    if token is None:
        return _unauthorized()
    try:
        doc = await _service(request).acknowledge_fraud(token, document_id, body.answer)
    except BankError as err:
        return _bank_error(err)
    return doc.model_dump(mode="json")


@router.get("/{document_id}/status")
async def status(document_id: str, request: Request, authorization: str | None = Header(default=None)):
    token = _token(authorization)
    if token is None:
        return _unauthorized()
    try:
        doc = await _service(request).status(token, document_id)
    except BankError as err:
        return _bank_error(err)
    return doc.model_dump(mode="json")
