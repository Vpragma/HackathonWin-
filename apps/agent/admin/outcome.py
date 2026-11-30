"""Справился ли помощник с запросом — в одном месте (docs/20, часть 2, п. 1).

По этому помощник сам зовёт сотрудника (`apps/agent/feedback.py`), и по этому же пульт считает долю понятых запросов: если
помощник просил сказать иначе, запрос не понят, какими бы вежливыми словами он это ни сказал.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи, тексты и таблицы

from __future__ import annotations

import re
from typing import Any

from apps.agent import texts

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
    r"|переформулируйте|перефразируйте|не\s+могу\s+продолжить|уточните,?\s+(?:пожалуйста,?\s+)?(?:что|чего|запрос|вопрос)"
    r"|напишите,?\s+(?:пожалуйста,?\s+)?что\s+(?:нужно\s+)?сделать",
    re.IGNORECASE,
)


def unclear(summary: str) -> bool:
    """Ответ без дела: помощник не понял и просит сказать иначе."""
    return not summary or bool(UNCLEAR_RE.search(summary)) or summary.startswith(texts.t("summary.nothing_done")[:40])


# «Не понял ответ.», «Не понял, о чём речь» — помощник сам сказал, что не понял, хотя формально задал вопрос; «останавливаюсь» —
# сдался после двух вопросов, что бы он до этого ни прочитал (круг 3 проверяющих, А33: «понято 98,2 %» при десятках непонятых)
SAID_NO_RE = re.compile(r"^(?:не\s+(?:совсем\s+)?(?:понял|поняла|разобрал|разобрала)(?![а-яё])|я\s+спросил\s+дважды)", re.IGNORECASE)


def not_understood(kind: str, summary: str) -> bool:
    """Помощник прямо сказал, что не понял или сдался, — ответом или вопросом."""
    return kind in ("answer", "clarification") and bool(SAID_NO_RE.search(summary.strip()))


def outcome(run: Any, kind: str, summary: str) -> str:
    """Справился ли помощник с этим ходом: «failed» — нет, и сам не справится; «miss» — не понял; «ok» — справился;
    пусто — ход не в счёт (вопрос клиенту, отказ, вежливая реплика, запрет банка)."""
    if run.gave_up:
        return "miss"  # сотрудника предлагает кнопка; сам помощник зовёт, когда не справился несколько раз подряд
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
    if not run.draft_tried and not unclear(summary):
        return ""
    return "failed" if run.llm_failed else "miss"
