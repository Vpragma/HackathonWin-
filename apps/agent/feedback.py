"""Что клиент делает с ответом помощника, кроме подписи: оценивает его и зовёт сотрудника (docs/20, часть 2, п. 1 и 2).

    POST /v1/chat/turns/{trace_id}/rating {"value": "good"|"bad", "comment"?}   — оценка ответа, уходит в пульт банка
    GET  /v1/sessions/{session_id}/handoff?after=n   — с кем сейчас разговор и новые сообщения сотрудника
    POST /v1/sessions/{session_id}/handoff           — позвать сотрудника (кнопкой)
    POST /v1/sessions/{session_id}/handoff/messages  — написать сотруднику, пока разговор у него

Чужой разговор и чужой ответ — 404. Пульт в этом запуске выключен — 404: оценивать и звать некому.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи, тексты и таблицы

from __future__ import annotations

import re
from typing import Any, Literal

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from apps.agent import texts
from apps.agent.admin.code_guard import hide_codes
from apps.agent.admin.handoff import Handoff
from apps.agent.admin.state import new_id
from apps.agent.api import _not_found, identify
from apps.agent.core import intent
from apps.agent.core.sessions import Identity, Session
from apps.agent.privacy.labeler import scrub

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
    return admin.handoff_view(session_id) or {}


# --- общее с ядром ---------------------------------------------------------------------------------------------------------
MISSES = 3  # столько раз подряд помощник не справился — разговор сам встаёт в очередь сотрудников
# сбой самого помощника: второго раза не ждём
FAILED = frozenset({"INTERNAL", "TIMEOUT", "LLM_UNAVAILABLE", "STEP_LIMIT"})
# остановил банк: сотрудник тут не поможет, и очередь этим не забиваем
BANK_STOPPED = frozenset(
    {"DRAFTS_STOPPED", "OPERATION_DISABLED", "PAYEE_BLOCKED", "ASSISTANT_DISABLED"}
    | {"BANK_LIMIT_OPERATION", "BANK_LIMIT_DRAFT", "BANK_LIMIT_DAY", "BANK_LIMIT_COUNT"}
)
# ответ без единой операции, в котором помощник просит сказать иначе
UNCLEAR_RE = re.compile(
    r"не\s+(?:совсем\s+)?(?:понял|поняла|разобрал|разобрала)(?![а-яё])|не\s+(?:могу|получается|удалось)\s+(?:вас\s+)?(?:понять|разобрать)"
    r"|переформулируйте|перефразируйте|уточните,?\s+(?:пожалуйста,?\s+)?(?:что|чего|запрос|вопрос)"
    r"|напишите,?\s+(?:пожалуйста,?\s+)?что\s+(?:нужно\s+)?сделать",
    re.IGNORECASE,
)


def outcome(run: Any, kind: str, summary: str) -> str:
    """Справился ли помощник с этим ходом: «failed» — нет, и сам не справится; «miss» — не понял; «ok» — справился;
    пусто — ход не в счёт (вопрос клиенту, отказ, вежливая реплика, запрет банка)."""
    if run.gave_up:
        return "failed"
    if kind == "error":
        code = run.error.code if run.error is not None else ""
        return "failed" if code in FAILED else "" if code in BANK_STOPPED else "miss"
    if kind == "confirmation_required":
        return "ok"
    if kind != "answer":
        return ""
    if run.drafts or any(s.status == "ok" for s in run.steps):
        return "ok"
    if run.keep_template:
        return ""
    unclear = run.draft_tried or not summary or bool(UNCLEAR_RE.search(summary))
    unclear = unclear or summary.startswith(texts.t("summary.nothing_done")[:40])
    if not unclear:
        return ""
    return "failed" if run.llm_failed else "miss"


def call_operator(admin: Any, run: Any, reason: str, what: str = "") -> str:
    """Разговор этого хода — в очередь сотрудников. Возвращает, что сказать клиенту."""
    said = run.raw_message or run.message
    admin.handoffs.clear(run.session.id)
    _, fresh = open_handoff(admin, run.ident, run.session, reason, run.request.channel, said, what)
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


def error_button(run: Any) -> None:
    """Кнопки под ошибкой — не ответ на вопрос помощника: «Повторить» отправляет прошлую просьбу ещё раз, «Позвать
    оператора» зовёт сотрудника. Свой вопрос помощника с такими же вариантами важнее."""
    chosen, pending = run.request.option_id, run.session.pending
    if chosen not in ("retry", "operator") or (pending is not None and any(o.id == chosen for o in pending.options)):
        return
    said = run.raw_message or run.message or texts.t("handoff.call_words")
    if chosen == "retry":
        said = next((t.user_message for t in reversed(run.session.turns) if t.user_message and t.option_id != "retry"), said)
    run.request = run.request.model_copy(update={"option_id": None})
    run.raw_message = said
    run.message, run.money_words = intent.normalize_money(said)
    run.masked_message = run.view.message = run.message
    run.view.human_messages[-1:] = [run.message]


def summary_of(sess: Session) -> str:
    """Краткое изложение разговора для сотрудника: что клиент просил и чем кончилось. Собирает код, а не модель."""
    lines: list[str] = []
    for t in sess.turns[-4:]:
        answer = (t.response.summary if t.response else "").split("\n")[0]
        lines.append(texts.t("handoff.line", question=hide_codes(t.user_message)[:140], answer=answer[:140]))
    docs = [p.document_number for t in sess.turns for p in (t.response.pending_actions if t.response else [])]
    if docs:
        lines.append(texts.t("handoff.documents", numbers=", ".join(docs[-4:])))
    return "\n".join(lines)


def open_handoff(
    admin: Any, ident: Identity, sess: Session, reason: str, channel: str = "web", said: str = "", what: str = ""
) -> tuple[Handoff, bool]:
    """Поставить разговор в очередь сотрудников. Второй раз тот же разговор не ставится (второе значение — False)."""
    text, said = summary_of(sess), hide_codes(said)
    if said and reason == "failed":
        last = texts.t("handoff.last_failed", question=said[:200], what=what[:200])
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
