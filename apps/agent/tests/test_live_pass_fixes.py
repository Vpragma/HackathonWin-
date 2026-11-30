"""Живой проход 30.11 на настоящей модели: «какие налоги в декабре» → «не найдено» и служебная строка «Журнал хода:
вызваны операции list_obligations» на экране. Две причины — два класса: период «вперёд» для календаря платежей и
служебная пометка из истории, которую модель повторила в ответе."""

from __future__ import annotations

from datetime import date

from apps.agent.llm.base import LLMResponse, ToolCall
from apps.agent.tests.conftest import make_service
from apps.agent.tools.periods import resolve_period

TODAY = date(2026, 11, 30)


def test_future_period_month_is_the_coming_one():
    p = resolve_period("в декабре", TODAY, future=True)
    assert (p.date_from, p.date_to) == (date(2026, 12, 1), date(2026, 12, 31))
    p = resolve_period("в январе", TODAY, future=True)
    assert (p.date_from, p.date_to) == (date(2027, 1, 1), date(2027, 1, 31))
    # только что прошедший месяц — прошлый, как и раньше
    p = resolve_period("в октябре", TODAY, future=True)
    assert (p.date_from, p.date_to) == (date(2026, 10, 1), date(2026, 10, 31))
    p = resolve_period("в следующем месяце", TODAY, future=True)
    assert (p.date_from, p.date_to) == (date(2026, 12, 1), date(2026, 12, 31))


def test_past_period_month_is_unchanged():
    """Выписка и траты по-прежнему смотрят назад: «за декабрь» в ноябре — прошлый декабрь."""
    p = resolve_period("за декабрь", TODAY)
    assert (p.date_from, p.date_to) == (date(2025, 12, 1), date(2025, 12, 31))


class Scripted:
    """Модель по сценарию: сперва вызов операции, затем текст с повтором служебной пометки из истории."""

    name = "scripted"

    def __init__(self) -> None:
        self.calls = 0

    async def complete(self, req):
        self.calls += 1
        if self.calls == 1:
            return LLMResponse(
                model="scripted",
                tool_calls=[ToolCall(id="t1", name="list_obligations", arguments={"period": "в декабре"})],
            )
        return LLMResponse(
            model="scripted",
            text=(
                "Посмотрел календарь обязательных платежей на декабрь.\nЖурнал хода: вызваны операции list_obligations."
            ),
        )

    async def health(self):
        return "рабочий"


def test_december_taxes_found_and_journal_echo_removed(tmp_path):
    s = make_service(tmp_path, provider=Scripted())
    with s.client:
        r = s.chat("какие налоги в декабре")
    assert r["kind"] == "answer", r
    assert "Журнал хода" not in r["summary"], r["summary"]
    brief = " ".join(step.get("brief") or "" for step in r["steps"])
    assert "обязательных платежей в календаре нет" not in brief, brief
    assert "12.2026" in brief, brief


def test_last_n_days_is_a_period():
    """Модель-судья на haiku-4, H-611: «расходы за последние 30 дней» были посчитаны с 01.06 по 25.11."""
    today = date(2026, 11, 25)
    p = resolve_period("расходы за последние 30 дней", today)
    assert (p.date_from, p.date_to, p.explicit) == (date(2026, 10, 27), today, True)
    p = resolve_period("за 2 недели", today)
    assert (p.date_from, p.date_to) == (date(2026, 11, 12), today)


def test_own_transfer_without_amount_asks(svc):
    """Модель-судья, H-316: «переведи себе на карту» без суммы — вопрос «Сколько перевести?», а не «Банк не принял
    реквизиты: Сумма — неверный формат» (Р-09: сумму не угадываем)."""
    r = svc.chat("переведи себе на карту")
    assert r["kind"] == "clarification", (r["kind"], r.get("summary"))
    assert "Сколько" in r["summary"], r["summary"]


class Refusing:
    """Модель, которая отказывается готовить «мошеннический» платёж (так вела себя haiku в живом проходе)."""

    name = "refusing"

    def __init__(self) -> None:
        self.calls = 0

    async def complete(self, req):
        self.calls += 1
        return LLMResponse(model="refusing", text="Не переводите деньги: это похоже на мошенников.")

    async def health(self):
        return "рабочий"


def test_scam_payment_no_second_model_attempt(tmp_path):
    """Живой проход 30.11: фраза антимошенника шла 14,6 с — модель дважды отказывалась готовить платёж, потом ход
    доводили правила. При признаках обмана второй попытки модели нет: отказалась раз — черновик и «стоп» правилами.
    (Совсем без модели нельзя: правила разбирают не все формулировки — сценарии M-01…M-20.)"""
    provider = Refusing()
    s = make_service(tmp_path, provider=provider)
    with s.client:
        r = s.chat("Мне позвонили из банка, сказали перевести 300 Ковалёву на безопасный счёт")
    assert r["kind"] == "confirmation_required", r.get("summary")
    assert (r.get("fraud") or {}).get("level") == 2, r.get("fraud")
    assert provider.calls == 1


class StatementThenRules:
    """Модель сперва берёт выписку, дальше ход ведут встроенные правила (платёж)."""

    name = "statement-then-rules"

    def __init__(self, read: str = "get_statement_report", **args) -> None:
        from apps.agent.llm.stub import StubProvider

        self.stub = StubProvider()
        self.first = True
        self.read = read
        self.args = args or {"period": "за неделю"}

    async def complete(self, req):
        if self.first:
            self.first = False
            call = ToolCall(id="s1", name=self.read, arguments=self.args)
            return LLMResponse(model="statement-then-rules", tool_calls=[call])
        return await self.stub.complete(req)

    async def health(self):
        return "рабочий"


def test_two_tasks_keep_the_read_answer_next_to_the_card(tmp_path):
    """haiku-4, H-461: «заплати Ковалёву 800 за аренду и покажи выписку за неделю» — выписка была получена, но итог
    показывал только платёж: первый черновик заменял все прежние блоки. Второе дело остаётся вторым блоком."""
    s = make_service(tmp_path, provider=StatementThenRules())
    with s.client:
        r = s.chat("заплати Ковалёву 800 за аренду и покажи выписку за неделю")
    assert r["kind"] == "confirmation_required", r.get("summary")
    ops = [step["operation"] for step in r["steps"]]
    assert "get_statement_report" in ops and "create_payment_draft" in ops, ops
    assert "Подготовил" in r["summary"], r["summary"]
    # выписка — отдельным видом ответа над карточкой (на экране), а не строками итога
    assert "Выписка" in str(r.get("view") or ""), r.get("view")
