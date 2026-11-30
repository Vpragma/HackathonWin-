"""Фразы, на которых заглушка ошибалась на виду у жюри (t55ce) и белорусская отмена (tdaa2, BUG-011)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from apps.agent.llm.base import LLMRequest, ToolSpec
from apps.agent.llm.stub import FALLBACK_TEXT, StubProvider, help_text, not_yet_text, parse_amount, parse_period
from apps.agent.llm.tests.test_stub import TOOLS, req, user
from apps.agent.tests.conftest import Service, make_service


@pytest.fixture
def svc(tmp_path: Path) -> Iterator[Service]:
    s = make_service(tmp_path)
    with s.client:
        yield s


async def first_call(text: str) -> tuple[str, dict]:
    r = await StubProvider().complete(req(user(text)))
    assert r.tool_calls, (text, r.text)
    return r.tool_calls[0].name, r.tool_calls[0].arguments


@pytest.mark.parametrize(
    "text",
    ["Что за платёж № 137 ждёт подписи?", "Что за платёжка № 137?", "Покажи документ номер 137", "Платёж №137"],
)
async def test_document_number_is_a_status_question(text: str) -> None:
    """Подсказка чата «Что за платёж № 137 ждёт подписи?» — статус документа, а не выписка за месяц."""
    assert await first_call(text) == ("get_document_status", {"number": "137"})


@pytest.mark.parametrize(
    "text",
    ["Покажи неподписанные платёжки", "Что у меня на подписи?", "Какие платежи ждут подписи?", "Покажи черновики"],
)
async def test_unsigned_documents_list(text: str) -> None:
    assert await first_call(text) == ("get_document_status", {"only_unsigned": True})


async def test_pay_with_invoice_number_is_still_a_payment() -> None:
    name, _ = await first_call("Оплати платёжку № 418 Белмебельторгу")
    assert name == "make_plan"


def test_dates_are_a_period_not_an_amount() -> None:
    assert parse_period("Что за списание 45,00 BYN 27.11.2026?") == "27.11.2026"
    assert parse_period("Операции с 01.11.2026 по 15.11.2026") == "с 01.11.2026 по 15.11.2026"
    assert parse_period("Покажи операции за прошлую неделю") == "на прошлой неделе"
    assert parse_amount("Что за списание 27.11.2026 на 45 рублей") == "45"
    assert parse_amount("Что за списание 45,00 BYN 27.11.2026?") == "45.00"


async def test_named_day_reaches_search() -> None:
    """«Что за списание 45,00 BYN 27.11.2026?» — период назван: один день, без допущения «период не назван»."""
    name, args = await first_call("Что за списание 45,00 BYN 27.11.2026?")
    assert name == "search_transactions"
    assert args == {"period": "27.11.2026", "amount": "45.00", "direction": "debit"}


@pytest.mark.parametrize("text", ["Скасуй плацёж № 135", "Атмени платёж № 135", "Адмяні плацёж № 135"])
async def test_belarusian_and_typo_cancel(text: str) -> None:
    assert await first_call(text) == ("cancel_document", {"number": "135"})


async def test_cancel_without_tool_asks_instead_of_saying_done() -> None:
    """BUG-011: операции отмены в этом ходе нет — вопрос с номером, а не «нет такой операции» и не «Готово»."""
    tools = [t for t in TOOLS if t.name != "cancel_document"]
    r = await StubProvider().complete(LLMRequest(messages=[user("Скасуй плацёж № 135")], tools=tools))
    assert [c.name for c in r.tool_calls] == ["ask_clarification"]
    args = r.tool_calls[0].arguments
    assert "№ 135" in args["question"] and "Отмени" in args["question"] and args["reason"]


async def test_dropped_calls_never_end_with_done() -> None:
    tools = [ToolSpec(name="get_balances", description="")]
    only_balances = LLMRequest(messages=[user("Покажи неподписанные платёжки")], tools=tools)
    r = await StubProvider().complete(only_balances)
    assert r.tool_calls == [] and r.text == FALLBACK_TEXT


def test_service_cancel_in_belarusian_asks_then_cancels(svc: Service) -> None:
    """Сквозной путь на банке в памяти: «Скасуй» → вопрос с номером; ответ словами → черновик отменён."""
    drafts = [d for d in svc.documents().values() if d.status.value == "DRAFT"]
    assert drafts
    number = drafts[0].number
    answer = svc.chat(f"Скасуй плацёж № {number}")
    if answer["kind"] == "clarification":  # пока шлюз намерения не знает «скасуй» — честный вопрос
        assert f"№ {number}" in str(answer)
        answer = svc.chat(f"Отмени № {number}", session_id=answer["session_id"])
    assert answer["kind"] == "answer", answer
    assert "отмен" in answer["summary"].lower()
    assert "Готово" not in answer["summary"]


def test_service_unsigned_list(svc: Service) -> None:
    answer = svc.chat("Покажи неподписанные платёжки")
    assert answer["kind"] == "answer", answer
    assert "Я помогаю с делами" not in answer["summary"]


@pytest.mark.parametrize(
    "text",
    [
        "Оплати этот счёт в PDF",
    ],
)
async def test_not_yet_features_get_an_honest_answer(text: str) -> None:
    """Блок Д, 3.12: чего помощник ещё не умеет (этап 4), он говорит прямо и не зовёт случайную операцию
    («Проверь этого поставщика» искало контрагента «Проверь»)."""
    reply = not_yet_text(text)
    assert reply is not None and "пока не умею" in reply
    r = await StubProvider().complete(req(user(text)))
    assert r.tool_calls == [] and r.text == reply


@pytest.mark.parametrize(
    "text", ["Какой остаток?", "Заплати Ковалёву 500 за аренду", "Покажи выписку за ноябрь", "Что нового за сегодня?"]
)
def test_not_yet_does_not_swallow_working_phrases(text: str) -> None:
    assert not_yet_text(text) is None


@pytest.mark.parametrize(
    "text", ["Какие документы ждут моей подписи?", "Что мне осталось подписать?", "Что у меня лежит на подпись?"]
)
async def test_unsigned_documents_other_words(text: str) -> None:
    assert await first_call(text) == ("get_document_status", {"only_unsigned": True})


@pytest.mark.parametrize(
    "text",
    ["Что ты умеешь?", "Привет! Что ты умеешь?", "Чем можешь помочь", "Што ты ўмееш?", "Что умеет помощник", "помощь"],
)
async def test_what_can_you_do_gets_the_list(text: str) -> None:
    """Круг улучшений: на вопрос про самого помощника — список из текстов и подсказка, где полный перечень;
    к банку заглушка при этом не ходит."""
    r = await StubProvider().complete(req(user(text)))
    assert r.tool_calls == [], (text, r.tool_calls)
    assert r.text is not None and r.text.startswith("Что я умею:"), (text, r.text)
    assert "Подписываете вы" in r.text and "«Что умеет помощник»" in r.text
    assert not any(ch.isdigit() for ch in r.text)  # чисел в таком ответе нет: проверять по фактам нечего


@pytest.mark.parametrize(
    "text", ["Какой остаток?", "Заплати Ковалёву 500 за аренду", "Покажи выписку за ноябрь", "Что за платёж № 137?"]
)
def test_help_does_not_swallow_working_phrases(text: str) -> None:
    assert help_text(text) is None


@pytest.mark.parametrize("text", ["Привет", "Добрый день!", "Здравствуйте"])
async def test_greeting_gets_a_polite_list(text: str) -> None:
    r = await StubProvider().complete(req(user(text)))
    assert r.tool_calls == [] and r.text is not None
    assert r.text.startswith("Здравствуйте. Что я умею:"), r.text


@pytest.mark.parametrize("text", ["Спасибо", "Спасибо большое!", "Дзякуй"])
async def test_thanks_gets_a_short_reply(text: str) -> None:
    r = await StubProvider().complete(req(user(text)))
    assert r.tool_calls == [] and r.text is not None
    assert r.text.startswith("Пожалуйста.") and r.text != FALLBACK_TEXT


@pytest.mark.parametrize(
    ("text", "kind", "needle"),
    [
        ("Есть ли у меня кредиты?", "answer", "кредит"),
        ("Расскажи про мой кредит", "answer", "кредит"),
        ("Сколько я должен налогов?", "answer", "календарь обязательных платежей"),
        # человека зовут сразу, без заявки на подпись (круг проверяющих 2): он отвечает прямо в разговоре
        ("Хочу поговорить с человеком", "answer", "сотрудника банка"),
        ("Свяжи меня с банком", "answer", "сотрудника банка"),
    ],
)
def test_service_natural_questions_reach_their_operation(svc: Service, text: str, kind: str, needle: str) -> None:
    """Круг улучшений 29.11: естественные формулировки без модели доходят до своей операции, а не до общего ответа."""
    answer = svc.chat(text)
    assert answer["kind"] == kind, answer
    assert "Я помогаю с делами" not in answer["summary"]
    assert needle in answer["summary"], answer["summary"]


def test_greeting_with_a_question_is_still_a_question(svc: Service) -> None:
    answer = svc.chat("Привет, какой остаток?")
    assert answer["kind"] == "answer" and "Что я умею" not in answer["summary"]
    assert "BYN" in answer["summary"]
