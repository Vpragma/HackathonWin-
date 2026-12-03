"""Своя (локальная) модель не портит ответ кода (отчёт «Проверка локального ИИ», Qwen 2.5 7B, 03.12: 92 из 150 против
109 у встроенных правил).

1. Вопрос модели показывается человеку, только если в нём нет служебных слов кода («Почему ответ не принят?» — пересказ
   нашего указания модели), меток обезличивания («Кто такой КОНТРАГЕНТ_1?») и вариантов не из данных банка
   («iban1234567890»). Иначе ход доводят встроенные правила.
2. Даты, которые подставила модель, сверяются со словами человека: «за ноябрь» — ноябрь этого года, а не 30.11.2023.
3. Маршрут кода, понявший реплику целиком, своя модель не перебивает.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from apps.agent.llm.base import ToolCall
from apps.agent.llm.openai_compat import OpenAICompatProvider
from apps.agent.tests.tz_site import TzSite

ROOT = Path(__file__).resolve().parents[3]
CLOCK = SimpleNamespace(today=lambda: date(2026, 12, 1))


def qwen_asking(question: str, options: list[str] | None = None) -> OpenAICompatProvider:
    """Модель на 127.0.0.1, которая на любую просьбу задаёт один и тот же вопрос — как Qwen в отчёте."""

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if not body.get("tools"):
            return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": "{}"}}]})
        args = {"question": question, "reason": "уточнить", "options": options or []}
        fn = {"name": "ask_clarification", "arguments": json.dumps(args, ensure_ascii=False)}
        calls = [{"id": "c1", "type": "function", "function": fn}]
        message = {"role": "assistant", "content": None, "tool_calls": calls}
        return httpx.Response(200, json={"choices": [{"message": message}]})

    return OpenAICompatProvider("http://127.0.0.1:11434/v1", "qwen2.5:7b", transport=httpx.MockTransport(handler))


def site_with(tmp_path: Path, provider: OpenAICompatProvider) -> TzSite:
    if not (ROOT / "work/tz/data/clients.json").is_file():
        pytest.skip("нет набора данных work/tz/data")
    return TzSite(tmp_path, provider, now="2026-12-01T12:00:00+03:00", HW_TZ_DATA_DIR="work/tz/data")


def shown(r: dict) -> str:
    parts = [r.get("summary") or "", *((r.get("view") or {}).get("more_text") or [])]
    parts.append((r.get("clarification") or {}).get("question") or "")
    parts += [o.get("label", "") for o in r.get("options") or []]
    return "\n".join(parts)


@pytest.mark.parametrize(
    ("question", "options", "bad"),
    [
        ("Почему ответ не принят?", ["Почему ответ не принят?"], "не принят"),
        ("Кто такой КОНТРАГЕНТ_1?", ["Клиент", "Поставщик"], "КОНТРАГЕНТ_"),
        ("Какой счёт получателя выбрать?", ["iban1234567890"], "iban1234567890"),
    ],
)
def test_broken_model_question_is_not_shown(tmp_path: Path, question: str, options: list[str], bad: str) -> None:
    site = site_with(tmp_path, qwen_asking(question, options))
    with site.http:
        r = site.chat("Нужен черновик на 520 BYN за доставку. Получателя пока не определил.")
    assert bad not in shown(r), shown(r)


@pytest.mark.parametrize("said", ["Остатки вместе, не оборот за месяц и не сумму платежей.",
                                  "What's my total current balance in BYN across my accounts?"])
def test_rules_finish_the_turn_with_their_own_operations(tmp_path: Path, said: str) -> None:
    # после негодного вопроса модели ход доводят правила — с операциями правил, а не модели (иначе «Не понял»)
    site = site_with(tmp_path, qwen_asking("Почему ответ не принят?", ["Почему ответ не принят?"]))
    with site.http:
        r = site.chat(said)
    assert "44 780,00 BYN" in shown(r).replace("\u00a0", " ").replace("\u202f", " "), shown(r)


def run_like(said: str, today: date) -> SimpleNamespace:
    events: list[dict] = []
    log = SimpleNamespace(emit=lambda *a, **k: events.append(k))
    return SimpleNamespace(raw_message=said, message=said, clock_today=today, provider=None, log=log, events=events)


@pytest.mark.parametrize(
    ("said", "given", "expected"),
    [
        ("Сколько я заплатил Гамме в ноябре?", ("2023-11-30", "2023-11-30"), ("2026-11-01", "2026-11-30")),
        ("А в октябре тому же контрагенту?", ("2023-10-01", "2023-10-31"), ("2026-10-01", "2026-10-31")),
        ("Ровно за 11.11.2026 сколько заплатил Альфе?", ("2026-11-11", "2026-11-11"), ("2026-11-11", "2026-11-11")),
        ("Подбей платежи Альфе с 12 по 12 ноября 2026", ("2026-11-12", "2026-11-12"), ("2026-11-12", "2026-11-12")),
    ],
)
def test_model_dates_follow_the_human_words(said: str, given: tuple[str, str], expected: tuple[str, str]) -> None:
    from apps.agent.core.orchestrator import Orchestrator

    orch = SimpleNamespace(provider=object(), clock=CLOCK, _is_rules=lambda p: False)
    call = ToolCall(id="m1", name="tz_spending", arguments={"date_from": given[0], "date_to": given[1]})
    Orchestrator._human_dates(orch, run_like(said, date(2026, 12, 1)), call)  # type: ignore[arg-type]
    assert (call.arguments.get("date_from"), call.arguments.get("date_to")) == expected


def test_foreign_year_without_period_words_is_dropped() -> None:
    from apps.agent.core.orchestrator import Orchestrator

    orch = SimpleNamespace(provider=object(), clock=CLOCK, _is_rules=lambda p: False)
    call = ToolCall(id="m1", name="tz_spending", arguments={"date_from": "2023-01-01", "date_to": "2023-12-31"})
    Orchestrator._human_dates(orch, run_like("Сколько ушло Гамме?", date(2026, 12, 1)), call)  # type: ignore[arg-type]
    assert "date_from" not in call.arguments and "date_to" not in call.arguments


def test_route_first_only_for_a_local_model() -> None:
    from apps.agent.core.tz_route import route_first
    from apps.agent.llm.stub import StubProvider

    local = qwen_asking("?")
    down = httpx.MockTransport(lambda r: httpx.Response(500))
    cloud = OpenAICompatProvider("https://models.example.com/v1", "m", transport=down)
    assert route_first(SimpleNamespace(provider=local), SimpleNamespace(provider=None))  # type: ignore[arg-type]
    assert not route_first(SimpleNamespace(provider=cloud), SimpleNamespace(provider=None))  # type: ignore[arg-type]
    assert not route_first(SimpleNamespace(provider=StubProvider()), SimpleNamespace(provider=None))  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("said", "expected"),
    [
        ("Хватит ли денег, если перевести Альфе 18000 BYN? Это только вопрос.", "Хватит."),
        ("Подготовь платёж Бете на 0,00 BYN за доставку.", "Сумма должна быть больше нуля"),
        ("Подготовь перевод Бете на 170 долларов США, не в BYN.", "только в BYN"),
        ("Подготовь платёж Альфе на 715,999 BYN за товар. Выдумывать округление не надо.", "больше двух знаков"),
    ],
)
def test_code_answers_what_it_understood_even_with_extra_words(tmp_path: Path, said: str, expected: str) -> None:
    # одно незнакомое слово («вопрос», «именно») больше не отдаёт своей модели всю просьбу,
    # понятую кодом (q061, q092–q095)
    site = site_with(tmp_path, qwen_asking("Почему ответ не принят?", ["Почему ответ не принят?"]))
    with site.http:
        r = site.chat(said)
    assert expected in shown(r), shown(r)
