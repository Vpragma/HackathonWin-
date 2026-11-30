"""Ответ помощника таким, каким его видел клиент — для переписки на пульте (круг 2 проверяющих, находка 48).

Сотрудник читал на пульте весь текст ответа, а клиент — первую фразу, карточку и кнопки: говорили о разном. Здесь из ответа
берётся то, из чего экран клиента складывает свой вид, — слова, карточка, кнопки. Какие слова видны сразу, а какие под
«Подробнее», решает экран, одной функцией для клиента и для пульта (`apps/web/src/chat/shown.ts`): разойтись им негде.

Отпечатков, номеров счетов из фактов, адресов файлов и служебных номеров здесь нет: сотруднику нужны слова.
"""

from __future__ import annotations

from typing import Any

from apps.common.agent_response import AgentResponse, Option


def _options(options: list[Option]) -> list[dict[str, str]]:
    return [{"id": o.id, "label": o.label} for o in options]


def shown(resp: AgentResponse | None) -> dict[str, Any] | None:
    if resp is None:
        return None
    labels = {f.id: f"{f.value} {f.unit}" if f.unit else f.value for f in resp.facts}
    out: dict[str, Any] = {
        "kind": resp.kind,
        "summary": resp.summary,
        "summary_parts": [
            {"text": p.text or labels.get(p.fact_id or "", ""), **({"fact_id": p.fact_id} if p.fact_id else {})}
            for p in resp.summary_parts
        ],
        "options": _options(resp.options),
        "clarification_reason": resp.clarification_reason,
    }
    if resp.refusal is not None:
        out["refusal"] = {"code": resp.refusal.code, "text": resp.refusal.text}
    if resp.error is not None:
        e = resp.error
        out["error"] = {
            "code": e.code, "what": e.what, "why": e.why, "done": list(e.done), "next_text": e.next_text,
            "next": _options(e.next),
        }  # fmt: skip
    if resp.view is not None:
        v = resp.view
        out["view"] = {
            "headline_label": v.headline_label,
            "chart": {} if v.chart else None,
            "items": [{} for _ in v.items],
            "files": [{"file_label": f.file_label} for f in v.files],
            "link_url": v.link_url,
            "link_label": v.link_label,
            "more_text": list(v.more_text),
        }
    if resp.pending_action is not None:
        out["pending_action"] = {"document_number": resp.pending_action.document_number}
    if resp.fraud is not None:
        out["fraud"] = {"level": resp.fraud.level}
    return out
