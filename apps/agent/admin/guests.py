"""Разговоры гостей сайта (docs/21, раздел 1.3): фильтр «гости» в оценках и выгрузка живых фраз для тренировки (этап 13).

Гость — посетитель сайта без пароля: ему заведён свой учебный предприниматель, имя — «Гость 12». Личных данных посетителя у
нас нет, но человек может написать своё в разговоре, поэтому выгрузка собирается из журнала (имена, УНП и счета там уже
метками) и чистится ещё раз: коды, пароли, телефоны, почта, паспорта, ФИО. Строка выгрузки — один запрос.

Кто гость, решает одна функция на весь проект — `apps/common/guests.py`.
"""

# ruff: noqa: E501, S608  — запросы собраны из постоянных частей и знаков «?», значения идут параметрами

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator
from typing import Any

from apps.agent.admin.code_guard import hide_codes
from apps.agent.admin.stats import Stats, moment
from apps.agent.privacy.labeler import scrub
from apps.common.guests import is_guest

_PHONE = re.compile(r"(?<![\w.,])\+?\d(?:[ \xa0()-]{0,2}\d){9,14}(?!\w)")
_MY_NAME = re.compile(r"((?:[Мм]еня|[Мм]яне)\s+(?:зовут|завуць)\s+|(?<!\w)(?:[Яя]|[Ээ]то)\s+[—–-]\s*)[А-ЯЁ][а-яё]+(?:\s+[А-ЯЁ][а-яё]+)*")


def clean(text: str) -> str:
    """Текст для выгрузки: без кодов, паролей и личных данных, даже если человек написал их сам."""
    out = str(scrub(hide_codes(text)))
    out = _PHONE.sub("[ТЕЛЕФОН]", out)
    return _MY_NAME.sub(lambda m: m.group(1) + "[ИМЯ]", out)


class GuestTalks:
    """Выгрузка разговоров гостей: из журнала — реплики, ответы, операции и документы, из оценок — «хорошо / плохо» и почему."""

    def __init__(self, stats: Stats, state: Any, full_answer: Callable[[str], str] = lambda trace: "") -> None:
        self.stats = stats
        self.journal = stats.journal
        self.state = state
        self.full_answer = full_answer  # ответ целиком, пока он в памяти сервиса: в журнале — первые 200 знаков

    def rows(self, since: str | None = None) -> list[dict[str, Any]]:
        """Строки, которые появились или изменились после `since` (оценка и подпись меняют строку), по порядку изменений."""
        guests = self.state.guests()
        if not guests:
            return []
        marks = ",".join("?" * len(guests))
        asked = self.journal.select(
            "SELECT trace_id, session_id, user, ts, channel, turn, json_extract(body,'$.input.text') FROM events "
            f"WHERE event='user_message' AND trace_id LIKE 'tr_%' AND user IN ({marks}) ORDER BY event_id",
            tuple(guests),
        )
        border = moment(since)
        out: list[dict[str, Any]] = []
        for chunk in _chunks(asked, 200):
            brief = self.stats.brief_of([r[0] for r in chunk])
            ends = self._ends([r[0] for r in chunk])
            for trace, session, user, ts, channel, turn, said in chunk:
                row = brief.get(trace, {})
                if not row.get("kind"):
                    continue  # ответ ещё готовится: строка попадёт в следующую выгрузку целиком
                rating = self.state.rating_of(trace) or {}
                changed = max(x for x in (ends.get(trace, ts), str(rating.get("at") or ""), ts) if x)
                if border is not None and (moment(changed) or border) <= border:
                    continue
                out.append({
                    "at": ts, "updated_at": changed, "guest": guests[user], "session": session, "turn": turn, "trace": trace,
                    "channel": channel, "said": clean(said or ""), "answer": clean(self.full_answer(trace) or row.get("answer") or ""),
                    "kind": row["kind"],
                    "operations": [{"name": o["name"], "title": o["title"], "ok": o["ok"]} for o in row.get("operations", [])],
                    "documents": row.get("numbers", []), "signed": bool(row.get("signed")), "error": row.get("code"),
                    "rating": rating.get("value"), "what": clean(rating.get("comment") or ""),
                })  # fmt: skip
        return sorted(out, key=lambda r: r["updated_at"])

    def _ends(self, traces: list[str]) -> dict[str, str]:
        marks = ",".join("?" * len(traces))
        return dict(self.journal.select(f"SELECT trace_id, MAX(ts) FROM events WHERE trace_id IN ({marks}) GROUP BY trace_id", tuple(traces)))

    def export(self, since: str | None = None) -> Iterator[str]:
        """Файл JSONL: одна строка — один запрос гостя."""
        for row in self.rows(since):
            yield json.dumps(row, ensure_ascii=False) + "\n"


def valid_since(since: str | None) -> bool:
    """Время — с часовым поясом: иначе «после которого» понять нельзя."""
    found = moment(since)
    return not since or (found is not None and found.tzinfo is not None)


def _chunks(rows: list[Any], size: int) -> Iterator[list[Any]]:
    for i in range(0, len(rows), size):
        yield rows[i : i + size]


__all__ = ["GuestTalks", "clean", "is_guest", "valid_since"]
