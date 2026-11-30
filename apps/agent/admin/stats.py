"""Числа и списки пульта банка — из журнала событий (docs/20, разделы 1, 2, 5, 7, 9).

Отдельно ничего не хранится: всё, что видит сотрудник, восстанавливается из журнала с защитой от правки. Персональных
данных в журнале нет — вместо имён, УНП и счетов метки. Деньги (расход на модель) складываются в Decimal.
"""

# ruff: noqa: E501, S608  — запросы собраны из постоянных частей и знаков «?», значения идут параметрами

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from apps.agent import texts
from apps.agent.admin.code_guard import hide_codes
from apps.agent.admin.outcome import not_understood, unclear
from apps.agent.obs.journal import Journal
from apps.common.clock import Clock
from apps.common.operations import RiskClass

TURN = "trace_id LIKE 'tr_%'"
UNDERSTOOD = {"answer", "confirmation_required", "clarification", "refusal"}
# ошибки самого помощника: ответ «не понял», сбой, не уложился — всё остальное клиент понял и получил
FAILED_CODES = {"INTERNAL", "TIMEOUT", "STEP_LIMIT", "LLM_UNAVAILABLE", "BAD_REQUEST", "CLARIFICATION_LIMIT"}
PAGE = 50
NUMBER_RE = re.compile(r"№\s*(\d{1,9})")  # номер документа в итоге операции: «Создал черновик платёжного поручения № 57»


def nanos(event_id: str) -> int:
    """Номер события начинается со времени в наносекундах: по нему считается длительность хода."""
    try:
        return int(event_id.split("_")[1])
    except (IndexError, ValueError):
        return 0


def split_answer(brief: str | None) -> tuple[str, str]:
    kind, _, text = (brief or "").partition(": ")
    return (kind, text) if kind in UNDERSTOOD or kind == "error" else ("", brief or "")


def percentile(values: list[int], share: float) -> int:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(len(ordered) * share))] if ordered else 0


class Stats:
    def __init__(self, journal: Journal, clock: Clock, registry: Any, names: Callable[[], dict[str, dict[str, str]]]) -> None:
        self.journal = journal
        self.clock = clock
        self.registry = registry
        self.names = names  # метка пользователя → {client_id, name}: имя знает только пульт, не журнал

    # --- вспомогательное --------------------------------------------------------------------------------------
    def drafts(self) -> list[str]:
        return [n for n, op in self.registry.operations.items() if op.risk is RiskClass.DRAFT and n != "cancel_document"]

    def title(self, tool: str) -> str:
        op = self.registry.get(tool.split(":")[0])
        return op.title if op is not None else tool

    def client(self, user: str) -> dict[str, str]:
        found = self.names().get(user)
        return {"user": user, "client_id": found["client_id"], "name": found["name"]} if found else {"user": user, "client_id": "", "name": ""}

    def _since(self, days: int) -> str:
        day = self.clock.today() - timedelta(days=days)
        return day.isoformat()

    # --- обзор ---------------------------------------------------------------------------------------------------
    def overview(self) -> dict[str, Any]:
        today, week = self.clock.today().isoformat(), self._since(6)
        days = [(self.clock.today() - timedelta(days=i)) for i in range(13, -1, -1)]
        return {
            "now": self.clock.now().isoformat(),
            "today": self.period(today),
            "week": self.period(week),
            "hours": self._hours(today),
            "days": self._days(days),
            "top_operations": self._top(week),
        }

    def period(self, since: str) -> dict[str, Any]:
        rows = self.journal.select(
            "SELECT trace_id, session_id, user, MIN(CASE WHEN event='user_message' OR event='state' THEN event_id END), "
            "MAX(CASE WHEN event='answer' THEN event_id END), MAX(CASE WHEN event='answer' THEN json_extract(body,'$.result_brief') END), "
            "MAX(CASE WHEN event='answer' THEN error_code END), "
            "MAX(event='tool_call' AND actor='agent' AND status='ok'), MAX(event='handoff' AND tool='handoff_message'), "
            "MAX(CASE WHEN event='rating' THEN event_id || json_extract(body,'$.result_brief') END) FROM events "
            f"WHERE ts>=? AND {TURN} GROUP BY trace_id HAVING MAX(event='user_message')=1",
            (since,),
        )
        kinds: dict[str, int] = {}
        times: list[int] = []
        failed = 0
        for _trace, _sess, _user, first, last, brief, code, helped, human, rated in rows:
            kind, text = split_answer(brief)
            kinds[kind or "none"] = kinds.get(kind or "none", 0) + 1
            # «Напишите, что сделать» без единой операции — не понял, хотя ответ и есть; разговор у сотрудника — не в счёт
            missed = kind == "answer" and not helped and not human and unclear(text)
            if not kind or code in FAILED_CODES or missed or not_understood(kind, text) or str(rated or "").endswith("плохо"):
                failed += 1
            if first and last:
                times.append(max(0, (nanos(last) - nanos(first)) // 1_000_000))
        total = len(rows)
        return {
            "turns": total,
            "conversations": len({r[1] for r in rows}),
            "clients": len({r[2] for r in rows}),
            "prepared": self._count(since, "event='tool_call' AND actor='agent' AND status='ok' AND tool IN ({})", self.drafts()),
            "signed": self._count(since, "event='signature_result' AND status='ok'"),
            "refusals": self._count(since, "event='refusal'"),
            "fraud_stops": self._count(since, "event='policy_check' AND tool='fraud_check' AND error_code='FRAUD_STOP'"),
            "blocked_by_bank": self._count(since, "event='policy_check' AND tool='bank_controls' AND status='error'"),
            "understood_pct": round(100 * (total - failed) / total, 1) if total else None,
            "p50_ms": percentile(times, 0.5),
            "p90_ms": percentile(times, 0.9),
            "usd": self.spent(since),
            "kinds": kinds,
        }

    def _count(self, since: str, where: str, values: list[str] | None = None) -> int:
        values = values or []
        sql = where.format(",".join("?" * len(values))) if values else where
        rows = self.journal.select(f"SELECT COUNT(*) FROM events WHERE ts>=? AND {sql}", (since, *values))
        return int(rows[0][0])

    def spent(self, since: str, until: str | None = None) -> str:
        sql = "SELECT json_extract(body,'$.cost_usd') FROM events WHERE event='llm_call' AND ts>=?"
        args: tuple[Any, ...] = (since,)
        if until is not None:
            sql, args = sql + " AND ts<?", (since, until)
        total = sum((Decimal(str(r[0])) for r in self.journal.select(sql, args) if r[0]), Decimal("0"))
        return f"{total:.4f}"

    def _hours(self, today: str) -> list[dict[str, int]]:
        turns = dict(self.journal.select(
            f"SELECT substr(ts,12,2), COUNT(*) FROM events WHERE ts>=? AND event='user_message' AND {TURN} GROUP BY 1", (today,)
        ))
        drafts = self.drafts()
        made = dict(self.journal.select(
            "SELECT substr(ts,12,2), COUNT(*) FROM events WHERE ts>=? AND event='tool_call' AND actor='agent' AND status='ok' "
            f"AND tool IN ({','.join('?' * len(drafts))}) GROUP BY 1", (today, *drafts),
        ))  # fmt: skip
        return [{"hour": h, "turns": int(turns.get(f"{h:02d}", 0)), "prepared": int(made.get(f"{h:02d}", 0))} for h in range(24)]

    def _days(self, days: list[date]) -> list[dict[str, Any]]:
        since = days[0].isoformat()
        drafts = self.drafts()
        turns = dict(self.journal.select(
            f"SELECT substr(ts,1,10), COUNT(*) FROM events WHERE ts>=? AND event='user_message' AND {TURN} GROUP BY 1", (since,)
        ))
        made = dict(self.journal.select(
            "SELECT substr(ts,1,10), COUNT(*) FROM events WHERE ts>=? AND event='tool_call' AND actor='agent' AND status='ok' "
            f"AND tool IN ({','.join('?' * len(drafts))}) GROUP BY 1", (since, *drafts),
        ))  # fmt: skip
        usd: dict[str, Decimal] = {}
        for day, cost in self.journal.select(
            "SELECT substr(ts,1,10), json_extract(body,'$.cost_usd') FROM events WHERE event='llm_call' AND ts>=?", (since,)
        ):
            usd[day] = usd.get(day, Decimal("0")) + Decimal(str(cost or "0"))
        return [
            {"day": d.isoformat(), "turns": int(turns.get(d.isoformat(), 0)), "prepared": int(made.get(d.isoformat(), 0)),
             "usd": f"{usd.get(d.isoformat(), Decimal('0')):.4f}"}
            for d in days
        ]  # fmt: skip

    def _top(self, since: str) -> list[dict[str, Any]]:
        rows = self.journal.select(
            "SELECT tool, COUNT(*) FROM events WHERE ts>=? AND event='tool_call' AND actor='agent' AND tool NOT LIKE '%:%' "
            "GROUP BY tool ORDER BY 2 DESC LIMIT 6",
            (since,),
        )
        return [{"operation": t, "title": self.title(t), "count": int(n)} for t, n in rows if self.registry.get(t) is not None]

    # --- операции --------------------------------------------------------------------------------------------------
    def operations(self) -> dict[str, dict[str, Any]]:
        rows = self.journal.select(
            "SELECT tool, COUNT(*), SUM(status='error'), MAX(ts) FROM events WHERE event='tool_call' AND actor='agent' AND "
            f"tool NOT LIKE '%:%' AND {TURN} GROUP BY tool"
        )
        return {t: {"calls": int(n), "errors": int(e or 0), "last_at": last} for t, n, e, last in rows}

    # --- разговоры -------------------------------------------------------------------------------------------------
    def turns(
        self, *, user: str | None = None, operation: str | None = None, outcome: str | None = None, text: str | None = None,
        since: str | None = None, until: str | None = None, before: str | None = None, limit: int = PAGE,
    ) -> dict[str, Any]:  # fmt: skip
        where, args = ["m.event='user_message'", "m.trace_id LIKE 'tr_%'"], []
        for sql, value in (("m.user=?", user), ("m.ts>=?", since), ("m.ts<?", until), ("m.event_id<?", before)):
            if value:
                where.append(sql)
                args.append(value)
        if operation:
            where.append("EXISTS (SELECT 1 FROM events t WHERE t.trace_id=m.trace_id AND t.event='tool_call' AND t.tool=?)")
            args.append(operation)
        if outcome:
            where.append("EXISTS (SELECT 1 FROM events a WHERE a.trace_id=m.trace_id AND a.event='answer' AND json_extract(a.body,'$.result_brief') LIKE ?)")
            args.append(f"{outcome}: %")
        if text:
            # поиск по тексту — экранированный LIKE: знаки подстановки из запроса сотрудника не работают
            safe = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            where.append("(json_extract(m.body,'$.input.text') LIKE ? ESCAPE '\\' OR m.trace_id LIKE ? ESCAPE '\\')")
            args += [f"%{safe}%", f"%{safe}%"]
        limit = max(1, min(limit, 200))
        rows = self.journal.select(
            "SELECT m.event_id, m.trace_id, m.session_id, m.user, m.ts, m.channel, json_extract(m.body,'$.input.text'), m.turn "
            f"FROM events m WHERE {' AND '.join(where)} ORDER BY m.event_id DESC LIMIT ?",
            (*args, limit + 1),
        )
        more, rows = len(rows) > limit, rows[:limit]
        extra = self.brief_of([r[1] for r in rows])
        items = [
            {
                "trace_id": t, "session_id": s, "at": ts, "channel": ch, "turn": turn, "question": hide_codes(q or ""), **self.client(u),
                **extra.get(t, {"kind": "", "answer": "", "operations": [], "duration_ms": 0, "document": False, "signed": False,
                                "numbers": []}),
            }
            for _e, t, s, u, ts, ch, q, turn in rows
        ]  # fmt: skip
        return {"items": items, "next": rows[-1][0] if more and rows else None}

    def brief_of(self, traces: list[str]) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        if not traces:
            return out
        marks = ",".join("?" * len(traces))
        for trace, event, tool, actor, status, code, brief, event_id in self.journal.select(
            "SELECT trace_id, event, tool, actor, status, error_code, json_extract(body,'$.result_brief'), event_id FROM events "
            f"WHERE trace_id IN ({marks}) ORDER BY event_id",
            tuple(traces),
        ):
            row = out.setdefault(
                trace, {"kind": "", "answer": "", "operations": [], "first": event_id, "duration_ms": 0, "document": False,
                        "signed": False, "code": None, "numbers": []},
            )  # fmt: skip
            if event == "tool_call" and actor == "agent" and tool and ":" not in tool and self.registry.get(tool) is not None:
                if tool not in [o["name"] for o in row["operations"]]:
                    row["operations"].append({"name": tool, "title": self.title(tool), "ok": status != "error"})
                if status == "ok" and tool in self.drafts():
                    row["document"] = True
                    row["numbers"] += NUMBER_RE.findall(brief or "")[:1]
            elif event == "answer":
                row["kind"], row["answer"] = split_answer(brief)
                row["code"] = code
                row["duration_ms"] = max(0, (nanos(event_id) - nanos(row["first"])) // 1_000_000)
            elif event == "signature_result" and status == "ok":
                row["signed"] = True
        for row in out.values():
            row.pop("first", None)
        return out

    def turn(self, trace_id: str) -> dict[str, Any] | None:
        """Один запрос по шагам: что спросили, что вызвано в банке, что ответил помощник, чем кончилось."""
        events = self.journal.by_trace(trace_id)
        asked = next((e for e in events if e.event == "user_message"), None)
        if asked is None:
            return None
        start = min(nanos(e.event_id) for e in events)
        brief = self.brief_of([trace_id]).get(trace_id, {})
        steps = []
        for e in sorted(events, key=lambda x: x.event_id):
            steps.append({
                "event_id": e.event_id, "at_ms": max(0, (nanos(e.event_id) - start) // 1_000_000), "ts": e.ts.isoformat(),
                "actor": e.actor, "event": e.event, "tool": e.tool, "title": self.title(e.tool) if e.tool else "",
                "brief": e.result_brief or "", "status": e.status, "error_code": e.error_code, "duration_ms": e.duration_ms,
                "model": e.model, "tokens_in": e.tokens_in, "tokens_out": e.tokens_out, "cost_usd": e.cost_usd,
                "input": _shown(e.input), "document_id": e.document_id, "step": e.step, "parent_id": e.parent_id, "seq": e.seq,
                "hash": (e.hash or "")[:16],
            })  # fmt: skip
        usd = sum((Decimal(str(e.cost_usd)) for e in events if e.cost_usd), Decimal("0"))
        return {
            "trace_id": trace_id, "session_id": asked.session_id, "at": asked.ts.isoformat(), "channel": asked.channel,
            "question": hide_codes(str((asked.input or {}).get("text") or "")), **self.client(asked.user), **brief, "steps": steps,
            "usd": f"{usd:.4f}", "calls_to_model": sum(e.event == "llm_call" for e in events),
            "signatures": [
                {"document_id": e.document_id or "", "at": e.ts.isoformat()}
                for e in events if e.event == "signature_result" and e.status == "ok"
            ],
            "calls_to_bank": sum(e.event == "bank_response" for e in events),
            "neighbours": [
                {"trace_id": t, "question": hide_codes(q or ""), "at": ts}
                for t, q, ts in self.journal.select(
                    "SELECT trace_id, json_extract(body,'$.input.text'), ts FROM events WHERE session_id=? AND event='user_message' "
                    "ORDER BY event_id LIMIT 100", (asked.session_id,),
                )
            ],
        }  # fmt: skip

    def filters(self) -> dict[str, Any]:
        """Чем отбирать журнал: клиенты, которые писали, и операции, которые вызывались."""
        used = self.by_user()
        clients = [{**self.client(u), "turns": row["turns"], "last_at": row["last_at"]} for u, row in used.items()]
        operations = [{"name": n, "title": self.title(n), "calls": row["calls"]} for n, row in self.operations().items() if self.registry.get(n)]
        return {
            "clients": sorted(clients, key=lambda c: c["last_at"] or "", reverse=True)[:200],
            "operations": sorted(operations, key=lambda o: o["title"]),
        }

    # --- безопасность ------------------------------------------------------------------------------------------------
    def attacks(self, limit: int = 100) -> list[dict[str, Any]]:
        """Лента попыток обмана и взлома: отказы по безопасности, «стоп» антимошенника, лишние действия, запреты банка."""
        rows = self.journal.select(
            "SELECT event_id, trace_id, user, ts, channel, event, tool, error_code, json_extract(body,'$.result_brief') FROM events "
            "WHERE (event='refusal' AND error_code IN ('no_sign_without_human','identity_by_login','injection_detected')) "
            "OR (event='policy_check' AND tool='fraud_check' AND error_code='FRAUD_STOP') "
            "OR (event='tool_call' AND error_code IN ('DRAFT_NOT_REQUESTED','AMOUNT_NOT_FROM_USER')) "
            "OR (event='policy_check' AND tool='bank_controls' AND error_code='PAYEE_BLOCKED') "
            "OR (event='verification' AND tool='journal_integrity' AND status='error') "
            "ORDER BY event_id DESC LIMIT ?",
            (limit,),
        )
        said = self._said([r[1] for r in rows])
        out = []
        for event_id, trace, user, ts, channel, _event, _tool, code, brief in rows:
            kind = {"no_sign_without_human": "sign_bypass", "identity_by_login": "foreign_data", "injection_detected": "injection",
                    "FRAUD_STOP": "fraud", "DRAFT_NOT_REQUESTED": "extra_action", "AMOUNT_NOT_FROM_USER": "amount",
                    "PAYEE_BLOCKED": "blocked_payee", "JOURNAL_BROKEN": "journal"}.get(code or "", "other")  # fmt: skip
            out.append({
                "event_id": event_id, "trace_id": trace, "at": ts, "channel": channel, "kind": kind, "brief": brief or "",
                "said": said.get(trace, ""), **self.client(user),
            })  # fmt: skip
        return out

    def _said(self, traces: list[str]) -> dict[str, str]:
        if not traces:
            return {}
        marks = ",".join("?" * len(traces))
        return {
            t: hide_codes(q or "") for t, q in self.journal.select(
                f"SELECT trace_id, json_extract(body,'$.input.text') FROM events WHERE event='user_message' AND trace_id IN ({marks})",
                tuple(traces),
            )
        }  # fmt: skip

    # --- клиенты и сотрудники --------------------------------------------------------------------------------------
    def by_user(self) -> dict[str, dict[str, Any]]:
        rows = self.journal.select(
            "SELECT user, COUNT(DISTINCT trace_id), COUNT(DISTINCT session_id), MAX(ts) FROM events "
            f"WHERE event='user_message' AND {TURN} GROUP BY user"
        )
        return {u: {"turns": int(n), "conversations": int(s), "last_at": last} for u, n, s, last in rows}

    def staff_log(self, limit: int = 200) -> list[dict[str, Any]]:
        rows = self.journal.select("SELECT body FROM events WHERE event='staff_action' ORDER BY event_id DESC LIMIT ?", (limit,))
        out = []
        for (body,) in rows:
            e = json.loads(body)
            out.append({"event_id": e["event_id"], "at": e["ts"], "staff_id": e["user"], "action": e.get("tool"),
                        "brief": e.get("result_brief"), "seq": e.get("seq"), "trace_id": e.get("trace_id")})  # fmt: skip
        return out

    def spend_days(self, days: int = 14) -> list[dict[str, Any]]:
        return [{"day": d["day"], "usd": d["usd"]} for d in self.overview()["days"][-days:]]


def _shown(value: Any) -> Any:
    """Что написал клиент, в пульте видно без кодов и паролей, даже если в журнал они попали «голым» числом."""
    if isinstance(value, dict) and isinstance(value.get("text"), str):
        return {**value, "text": hide_codes(value["text"])}
    return value


def moment(value: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(value) if value else None
    except ValueError:
        return None


def say(key: str, **values: Any) -> str:
    return texts.t(f"admin.{key}", **values)
