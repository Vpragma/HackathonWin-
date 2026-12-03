"""Что клиент делает с ответом помощника, кроме подписи: оценивает его и зовёт сотрудника (docs/20, часть 2, п. 1 и 2).

    POST /v1/chat/turns/{trace_id}/rating {"value": "good"|"bad", "comment"?}   — оценка ответа, уходит в пульт банка
    GET  /v1/sessions/{session_id}/handoff?after=n   — с кем сейчас разговор и новые сообщения сотрудника
    POST /v1/sessions/{session_id}/handoff           — позвать сотрудника (кнопкой)
    POST /v1/sessions/{session_id}/handoff/messages  — написать сотруднику, пока разговор у него

Чужой разговор и чужой ответ — 404. Пульт в этом запуске выключен — 404: оценивать и звать некому.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи, тексты и таблицы

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from apps.agent import texts
from apps.agent.admin.code_guard import hide_codes
from apps.agent.admin.error_buttons import error_button
from apps.agent.admin.handoff import Handoff
from apps.agent.admin.human_words import asks_human, only_human
from apps.agent.admin.outcome import MISSES, outcome
from apps.agent.admin.state import new_id
from apps.agent.api import _not_found, identify
from apps.agent.core.sessions import Identity, Session
from apps.agent.privacy.labeler import scrub
from apps.common.agent_response import AgentResponse

__all__ = ["after_turn", "asks_human", "call_operator", "error_button", "only_human", "open_handoff", "router", "summary_of"]

router = APIRouter(prefix="/v1", tags=["помощник"])


class RatingBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: Literal["good", "bad"]
    comment: str | None = Field(default=None, max_length=500)


class MessageBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=2000)


async def _own_session(request: Request, session_id: str, authorization: str | None) -> tuple[Identity, Session] | JSONResponse:
    ident = await identify(request, authorization)
    if isinstance(ident, JSONResponse):
        return ident
    sess = request.app.state.agent.store.owned_session(session_id, ident.client_id)
    if sess is None or getattr(request.app.state, "admin", None) is None:
        return _not_found()
    return ident, sess


@router.post("/chat/turns/{trace_id}/rating")
async def rate(trace_id: str, body: RatingBody, request: Request, authorization: str | None = Header(default=None)):
    ident = await identify(request, authorization)
    if isinstance(ident, JSONResponse):
        return ident
    admin = getattr(request.app.state, "admin", None)
    svc = request.app.state.agent
    state = svc.store.owned_turn(trace_id, ident.client_id)
    if state is None or state.response is None or admin is None:
        return _not_found()
    sess = svc.store.sessions.get(state.session_id)
    lab = sess.labeler if sess is not None else None
    record = next((t for t in sess.turns if t.trace_id == trace_id), None) if sess is not None else None
    said = hide_codes(record.user_message) if record is not None else ""
    admin.service.state.rate({
        "id": new_id("rate"), "at": svc.clock.now().isoformat(), "trace_id": trace_id, "session_id": state.session_id,
        "user": ident.user_label, "value": body.value, "comment": str(scrub(hide_codes(body.comment or ""), lab)),
        "question": str(scrub(said, lab)), "answer": str(scrub(state.response.summary, lab)),
    })  # fmt: skip
    admin.handoffs.keep_reason(trace_id, hide_codes(body.comment or ""))
    svc.journal.emit(
        labeler=lab, trace_id=trace_id, session_id=state.session_id, user=ident.user_label, actor="user", event="rating",
        input={"value": body.value}, result_brief="хорошо" if body.value == "good" else "плохо",
    )  # fmt: skip
    return {"value": body.value, "thanks": texts.t(f"rating.{body.value}")}


@router.get("/sessions/{session_id}/handoff")
async def handoff_state(
    session_id: str, request: Request, authorization: str | None = Header(default=None), after: int = 0
):  # fmt: skip
    got = await _own_session(request, session_id, authorization)
    if isinstance(got, JSONResponse):
        return got
    view = request.app.state.admin.handoff_view(session_id, max(0, after))
    return view or {"status": "none", "messages": []}


@router.post("/sessions/{session_id}/handoff")
async def ask_human(session_id: str, request: Request, authorization: str | None = Header(default=None)):
    got = await _own_session(request, session_id, authorization)
    if isinstance(got, JSONResponse):
        return got
    ident, sess = got
    admin = request.app.state.admin
    open_handoff(admin, ident, sess, "asked")
    return admin.handoff_view(session_id) or {}


class RevealBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    show: bool


@router.post("/sessions/{session_id}/handoff/reveal")
async def reveal(session_id: str, body: RevealBody, request: Request, authorization: str | None = Header(default=None)):
    """Клиент решает, видит ли сотрудник его данные: в ответ на просьбу оператора или сам. Можно передумать и скрыть."""
    got = await _own_session(request, session_id, authorization)
    if isinstance(got, JSONResponse):
        return got
    ident, sess = got
    admin = request.app.state.admin
    item = admin.handoffs.of_session(session_id)
    if item is None:
        return _not_found()
    changed = item.revealed != body.show or item.reveal_asked
    item.revealed, item.reveal_asked = body.show, False
    if changed:
        item.say("system", texts.t("handoff.revealed" if body.show else "handoff.kept_hidden"), request.app.state.agent.clock.now())
        admin.note(item, "handoff_reveal")
        request.app.state.agent.journal.emit(
            labeler=sess.labeler, trace_id="", session_id=session_id, user=ident.user_label, actor="user", event="handoff",
            input={"show": body.show}, result_brief="клиент раскрыл данные сотруднику" if body.show else "клиент не раскрыл данные сотруднику",
        )  # fmt: skip
    return admin.handoff_view(session_id) or {}


@router.post("/sessions/{session_id}/handoff/messages")
async def say(session_id: str, body: MessageBody, request: Request, authorization: str | None = Header(default=None)):
    got = await _own_session(request, session_id, authorization)
    if isinstance(got, JSONResponse):
        return got
    admin = request.app.state.admin
    item = admin.handoffs.of_session(session_id)
    if item is None:
        return _not_found()
    # коды подписи и пароли до сотрудника не доходят: их вырезает код, как и в разговоре с помощником
    item.say("client", hide_codes(body.text.strip()), request.app.state.agent.clock.now())
    admin.note(item, "handoff_message")
    return admin.handoff_view(session_id) or {}


# --- общее с ядром ---------------------------------------------------------------------------------------------------------
def call_operator(admin: Any, run: Any, reason: str, what: str = "") -> str:
    """Разговор этого хода — в очередь сотрудников. Возвращает, что сказать клиенту."""
    said = run.raw_message or run.message
    admin.handoffs.clear(run.session.id)
    _, fresh = open_handoff(admin, run.ident, run.session, reason, run.request.channel, said, what)
    run.log.emit("handoff", "system", tool="handoff_called", result_brief=texts.t(f"handoff.journal.{reason}"))
    return texts.t("handoff.called" if fresh else "handoff.already")


def after_turn(admin: Any, run: Any, kind: str, summary: str) -> str:
    """Помощник не справился — зовём сотрудника сами, не дожидаясь просьбы. Что добавить к ответу; пусто — ничего."""
    if admin is None or run.direct is not None:
        return ""
    result = outcome(run, kind, summary)
    if result == "ok":
        admin.handoffs.clear(run.session.id)
    if result == "miss" and admin.handoffs.miss(run.session.id) >= MISSES:
        result = "failed"
    if result != "failed":
        return ""
    said = call_operator(admin, run, "failed", run.error.what if run.error is not None else summary.split("\n")[0])
    if run.error is not None:
        # что делать дальше теперь одно: ждать сотрудника здесь же или повторить запрос
        run.error = run.error.model_copy(update={"next_text": f"{said} {texts.t('handoff.or_repeat')}"})
    return said


def _first_words(resp: AgentResponse | None) -> str:
    """Первая строка ответа — та, что видел клиент: у отказа и ошибки слова лежат не в summary."""
    if resp is None:
        return ""
    text = resp.refusal.text if resp.refusal else resp.error.what if resp.error else resp.summary
    return text.split("\n")[0]


def summary_of(sess: Session) -> str:
    """Краткое изложение разговора для сотрудника: что клиент просил и чем кончилось. Собирает код, а не модель."""
    lines: list[str] = []
    for t in sess.turns[-4:]:
        answer = _first_words(t.response)
        lines.append(texts.t("handoff.line", question=hide_codes(t.user_message)[:140], answer=hide_codes(answer)[:140]))
    # подготовленные документы — не здесь: изложение пишется раз, а документ могли отменить или подписать. Их список с
    # состоянием из банка пульт показывает отдельно (круг 3 проверяющих, А33)
    return "\n".join(lines)


def open_handoff(
    admin: Any, ident: Identity, sess: Session, reason: str, channel: str = "web", said: str = "", what: str = ""
) -> tuple[Handoff, bool]:
    """Поставить разговор в очередь сотрудников. Второй раз тот же разговор не ставится (второе значение — False)."""
    text, said = summary_of(sess), hide_codes(said)
    if said and reason == "failed":
        last = texts.t("handoff.last_failed", question=said[:200], what=hide_codes(what)[:200])
    else:
        last = texts.t("handoff.last", question=said[:200]) if said else ""
    text = "\n".join(x for x in (text, last) if x) or texts.t("handoff.empty")
    item, fresh = admin.handoffs.open(
        session_id=sess.id, client_id=ident.client_id, user=ident.user_label, client_name=ident.client_name, channel=channel,
        reason=reason, summary=text, at=admin.service.clock.now(),
    )  # fmt: skip
    if fresh:
        admin.note(item, "handoff_opened")
    return item, fresh
