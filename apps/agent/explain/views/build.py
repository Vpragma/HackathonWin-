"""Сборка паспорта платежа и «Почему так?» из журнала и ответа банка. Модель здесь не участвует.

Зона devops (решение Р-46). Источники:
- журнал помощника по trace_id: реплика (уже с метками), план, шаги, проверки, подпись, статусы — он переживает
  перезапуск сервиса;
- документ банка, прочитанный пропуском того, кто спрашивает: номер, отпечаток, путь по статусам, trace_id;
- если ход ещё в памяти сервиса — точные проверки и факты по паре «черновик + отпечаток» и допущения ответа.
Персональные данные — метками: всё собранное проходит через обезличивание (Labeler) с именами из документа.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from typing import Any

from apps.agent import texts as tx
from apps.agent.privacy.labeler import Labeler
from apps.common.agent_response import (
    Assumption,
    Check,
    Fact,
    PassportConfirmation,
    PassportRequester,
    PaymentPassport,
    PlanStep,
    StepRecord,
)
from apps.common.bank import Document
from apps.common.journal import JournalEvent

# Журнал пишет результат проверки статусом события; обратно — результат проверки (apps/agent/core/orchestrator.py).
CHECK_RESULT = {"ok": "passed", "warning": "warning", "error": "failed", "skipped": "not_checked"}
STEP_STATUS = {"ok": "ok", "warning": "ok", "error": "error", "skipped": "skipped"}
LEVEL_TITLES = {1: "short", 2: "steps", 3: "trace"}
# Технические поля паспорта: идентификаторы и время обезличивать нечего, а шаблоны меток могли бы их задеть.
KEEP_AS_IS = {
    "document_id",
    "document_number",
    "trace_id",
    "fingerprint",
    "event_id",
    "id",
    "plan_step_id",
    "source_step_id",
    "fact_ids",
    "depends_on",
    "at",
    "ts",
    "generated_at",
    "started_at",
    "status",
    "code",
    "operation",
    "kind",
    "unit",
    "result",
    "source",
    "method",
    "channel",
    "created_via",
    "reason_code",
    "user",
}


def text(key: str, fallback: str, **values: Any) -> str:
    """Текст из texts/agent.ru.json, а пока ключа нет — черновая формулировка с теми же подстановками."""
    try:
        return tx.t(key, **values)
    except tx.TextError:
        return tx.fill(fallback, **values)


def owned(events: Iterable[JournalEvent], user_label: str) -> bool:
    """След принадлежит тому, кто спрашивает: в нём есть его события и нет чужих."""
    users = {e.user for e in events if e.user and e.user != "system"}
    return users == {user_label}


def user_message(events: list[JournalEvent]) -> JournalEvent | None:
    return next((e for e in events if e.event == "user_message"), None)


def plan_from(events: list[JournalEvent]) -> list[PlanStep]:
    plans = [e for e in events if e.event == "plan" and isinstance(e.input, dict)]
    if not plans:
        return []
    steps = plans[-1].input.get("steps") or []
    out = []
    for raw in steps:
        try:
            out.append(PlanStep.model_validate(raw))
        except ValueError:
            continue
    return out


def steps_from(events: list[JournalEvent]) -> list[StepRecord]:
    out = []
    for n, e in enumerate((e for e in events if e.event == "tool_call" and e.tool), start=1):
        title = text(f"operations.{e.tool}.title", e.tool or "")
        out.append(
            StepRecord(
                id=e.step or f"s{n}",
                operation=e.tool or "",
                title=title,
                brief=e.result_brief or "",
                status=STEP_STATUS.get(e.status, "ok"),
                started_at=e.ts,
                duration_ms=e.duration_ms or 0,
                event_id=e.event_id,
            )
        )
    return out


def checks_from(events: list[JournalEvent]) -> list[Check]:
    """Проверки политик из журнала; повторная проверка того же кода заменяет прежнюю."""
    found: dict[str, Check] = {}
    for e in events:
        if e.event != "policy_check" or not e.tool:
            continue
        found[e.tool] = Check(code=e.tool, result=CHECK_RESULT.get(e.status, "passed"), text=e.result_brief or "")
    return list(found.values())


def confirmation_from(events: list[JournalEvent], doc: Document, user_label: str) -> PassportConfirmation | None:
    signed = [e for e in events if e.event == "signature_result" and e.status == "ok" and e.document_id == doc.id]
    if signed:
        return PassportConfirmation(method=doc.confirmation, by=user_label, at=signed[-1].ts)
    history = [h for h in doc.status_history if h.status == "SIGNED"]
    if history:  # документ подписан не через помощника (кнопкой в интерфейсе банка)
        return PassportConfirmation(method=doc.confirmation, by=user_label, at=history[-1].at)
    return None


def understood_as(plan: list[PlanStep], steps: list[StepRecord]) -> str:
    """Как помощник понял запрос: какие операции он решил выполнить, по порядку и без повторов."""
    ops = [p.operation for p in plan if p.operation] or [s.operation for s in steps]
    titles = list(dict.fromkeys(text(f"operations.{op}.title", op) for op in ops if op))
    return " → ".join(titles)


def masker(doc: Document | None, labeler: Labeler | None) -> Labeler:
    """Обезличивание: метки сессии (те же, что в журнале), плюс имена и реквизиты из самого документа."""
    lab = labeler or Labeler()
    if doc is not None:
        for party in (doc.payee, doc.payer):
            if party is None:
                continue
            name = getattr(party, "name", None)
            if name:
                lab.register_counterparty(name, getattr(party, "unp", None), getattr(party, "iban", None))
    return lab


def mask(payload: Any, lab: Labeler, key: str | None = None) -> Any:
    if key in KEEP_AS_IS:
        return payload
    if isinstance(payload, dict):
        return {k: mask(v, lab, k) for k, v in payload.items()}
    if isinstance(payload, list):
        return [mask(v, lab, key) for v in payload]
    if isinstance(payload, str):
        return lab.mask_text(payload)
    return payload


def build_passport(
    doc: Document,
    events: list[JournalEvent],
    *,
    user_label: str,
    now: datetime,
    checks: list[Check] | None = None,
    facts: list[Fact] | None = None,
    assumptions: list[Assumption] | None = None,
    labeler: Labeler | None = None,
) -> dict[str, Any]:
    """PaymentPassport в JSON. `checks`/`facts` — из памяти сервиса по той же паре «черновик + отпечаток»."""
    msg = user_message(events)
    plan = plan_from(events)
    steps = steps_from(events)
    requested_by = None
    if msg is not None:
        channel = msg.channel if msg.channel in ("web", "mobile", "telegram", "voice", "mcp") else "web"
        requested_by = PassportRequester(user=user_label, client_name=user_label, channel=channel, at=msg.ts)
    passport = PaymentPassport(
        document_id=doc.id,
        document_number=doc.number,
        trace_id=doc.trace_id,
        requested_by=requested_by,
        user_message=(msg.input or {}).get("text") if msg is not None and isinstance(msg.input, dict) else None,
        understood_as=understood_as(plan, steps) if events else "",
        plan=plan,
        assumptions=assumptions or [],
        steps=steps,
        facts=facts or [],
        checks=checks if checks is not None else checks_from(events),
        fingerprint=doc.fingerprint,
        confirmation=confirmation_from(events, doc, user_label),
        status=doc.status,
        status_history=[h.model_dump(mode="json") for h in doc.status_history],
        created_via=doc.created_via,
        generated_at=now,
    )
    return mask(passport.model_dump(mode="json"), masker(doc, labeler))


def why_view(
    trace_id: str,
    events: list[JournalEvent],
    level: int,
    *,
    assumptions: list[Assumption] | None = None,
    labeler: Labeler | None = None,
) -> dict[str, Any]:
    """«Почему так?» в трёх уровнях: 1 — одна строка; 2 — шаги и проверки; 3 — полный след с событиями банка."""
    ui = tx.texts().get("_ui_levels") if False else None  # noqa: SIM108 — подписи уровней берёт интерфейс из ui.ru.json
    del ui
    msg = user_message(events)
    steps = steps_from(events)
    checks = checks_from(events)
    answer = next((e for e in reversed(events) if e.event == "answer"), None)
    result = (answer.result_brief or "") if answer else ""
    if ":" in result.split(" ", 1)[0]:  # «confirmation_required: Готово…» → «Готово…»
        result = result.split(":", 1)[1].strip()
    warnings = sum(c.result in ("warning", "failed") for c in checks)
    line = text(
        "why.short_line",
        "«{request}» → шагов: {steps}, запросов к банку: {bank_calls}, проверок: {checks}, "
        "предупреждений: {warnings} → {result}",
        request=((msg.input or {}).get("text") if msg is not None and isinstance(msg.input, dict) else "") or "—",
        steps=len(steps),
        bank_calls=sum(e.event == "bank_response" for e in events),
        checks=len(checks),
        warnings=warnings,
        result=result or "—",
    )
    view: dict[str, Any] = {"trace_id": trace_id, "level": level, "kind": LEVEL_TITLES[level], "line": line}
    if level >= 2:
        view["plan"] = [p.model_dump(mode="json") for p in plan_from(events)]
        view["steps"] = [s.model_dump(mode="json") for s in steps]
        view["checks"] = [c.model_dump(mode="json") for c in checks]
        view["assumptions"] = [a.model_dump(mode="json") for a in assumptions or []]
        view["signature"] = [
            {"event": e.event, "at": e.ts.isoformat(), "status": e.status, "brief": e.result_brief or ""}
            for e in events
            if e.event in ("signature_requested", "signature_result", "document_status")
        ]
    if level >= 3:
        view["events"] = [e.model_dump(mode="json") for e in events]
    return mask(view, labeler or Labeler())
