"""Модель сама сузила поиск операций до сегодняшнего дня, хотя человек периода не называл (GigaChat, 03.12 08:29):
«Посмотрел выписку с 03.12.2026 по 03.12.2026: подходящих операций нет». Такой день — не период: берём период по
умолчанию и честно называем его. Если человек сам сказал «сегодня» или дату — день остаётся."""

from __future__ import annotations

from apps.agent.llm.base import ToolCall
from apps.agent.tests.test_answer_quality import Scripted, run_with
from apps.common.money import normalize_spaces

TODAY = "2026-11-25"  # FixedClock сервиса в тестах


def _said(tmp_path, message: str, **arguments: object) -> str:
    call = ToolCall(id="t1", name="search_transactions", arguments=arguments)
    resp, _ = run_with(tmp_path, Scripted([call], None), message)
    return normalize_spaces(resp["summary"] + "\n" + "\n".join(a["text"] for a in resp.get("assumptions", [])))


def test_model_dates_today_without_human_period_are_not_a_period(tmp_path):
    said = _said(tmp_path, "покажи мои последние платежи", date_from=TODAY, date_to=TODAY, direction="debit")
    assert "с 25.11.2026 по 25.11.2026" not in said, said
    assert "Период не назван" in said or "период не назван" in said.lower(), said


def test_model_period_today_without_human_period_is_not_a_period(tmp_path):
    said = _said(tmp_path, "кому я платил", period="сегодня", direction="debit")
    assert "с 25.11.2026 по 25.11.2026" not in said, said


def test_human_said_today_keeps_the_day(tmp_path):
    said = _said(tmp_path, "что я сегодня платил", date_from=TODAY, date_to=TODAY, direction="debit")
    assert "25.11.2026" in said and "Период не назван" not in said, said
