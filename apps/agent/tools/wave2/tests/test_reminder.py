"""Операция 33 «Напоминания»: срок и сумма — из календаря банка, дата и текст — только из слов человека."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from apps.agent.tools.wave2.reminder import parse_when
from apps.agent.tools.wave2.stub_rules import match
from apps.agent.tools.wave2.tests.conftest import Harness

D = Decimal
TODAY = date(2026, 11, 25)
pytestmark = pytest.mark.e2e


@pytest.mark.parametrize(
    ("phrase", "expected"),
    [
        ("завтра", date(2026, 11, 26)),
        ("послезавтра", date(2026, 11, 27)),
        ("через 10 дней", date(2026, 12, 5)),
        ("через неделю", date(2026, 12, 2)),
        ("05.12.2026", date(2026, 12, 5)),
        ("5.12", date(2026, 12, 5)),
        ("5 декабря", date(2026, 12, 5)),
        ("15-го января", date(2027, 1, 15)),  # январь уже прошёл — значит, следующий
        ("3 мая", date(2027, 5, 3)),
        ("когда-нибудь", None),
        ("31.02.2027", None),
        ("", None),
    ],
)
def test_parse_when(phrase: str, expected: date | None) -> None:
    assert parse_when(phrase, TODAY) == expected


def test_phrases() -> None:
    assert match("Напомни за три дня до налога") == ("create_reminder", {"obligation": "tax", "days_before": 3})
    assert match("Пни меня перед налогом") == ("create_reminder", {"obligation": "tax"})
    assert match("Нагадай за тры дні да падатку") == ("create_reminder", {"obligation": "tax", "days_before": 3})
    assert match("Напомни за неделю до взносов в ФСЗН") == ("create_reminder", {"obligation": "fszn", "days_before": 7})
    assert match("Напомни завтра позвонить бухгалтеру") == (
        "create_reminder",
        {"when": "завтра", "text": "позвонить бухгалтеру"},
    )
    assert match("Напомни мне 5 декабря про договор аренды") == (
        "create_reminder",
        {"when": "5 декабря", "text": "договор аренды"},
    )
    assert match("Какие у меня напоминания?") == ("create_reminder", {"action": "list"})
    # «напомни должнику» — это про счета покупателей, а не напоминание себе
    assert (
        match("Напомни должникам об оплате")[0] != "create_reminder" if match("Напомни должникам об оплате") else True
    )


async def test_reminder_about_tax_takes_date_and_amount_from_calendar(h: Harness) -> None:
    r = await h.run("create_reminder", obligation="tax", days_before=3)
    assert r.status == "ok" and r.document.type == "assistant_reminder" and r.document.confirmation == "button"
    obligations = [o for o in await h.inner.list_obligations(TODAY, date(2027, 3, 25))
                   if o.status != "paid" and o.kind == "tax"]  # fmt: skip
    nearest = min(obligations, key=lambda o: (o.due_date, o.id))
    details = r.document.details
    assert details["obligation_id"] == nearest.id and details["days_before"] == 3
    assert D(h.fact(r, nearest.title).raw) == nearest.amount  # сумма — из календаря
    assert h.fact(r, "Срок").raw == nearest.due_date.isoformat()
    assert r.document.amount in (None, D("0.00"))  # напоминание денег не двигает


async def test_own_reminder_needs_text_and_date_from_the_human(h: Harness) -> None:
    r = await h.run("create_reminder", when="завтра")
    assert r.status == "clarification" and "О чём напомнить" in r.clarification.question
    r = await h.run("create_reminder", text="позвонить бухгалтеру")
    assert r.status == "clarification" and "Когда напомнить" in r.clarification.question
    r = await h.run("create_reminder", text="позвонить бухгалтеру", remind_on="2026-11-20")
    assert r.status == "error" and r.document is None  # дата уже прошла
    r = await h.run("create_reminder", text="позвонить бухгалтеру", when="завтра")
    assert r.status == "ok" and r.document.details == {
        "action": "create", "text": "позвонить бухгалтеру", "remind_on": "2026-11-26",
    }  # fmt: skip
    assert any("26.11.2026" in line and "позвонить бухгалтеру" in line for line in r.summary_lines)


async def test_list_is_empty_until_the_human_confirms(h: Harness) -> None:
    await h.run("create_reminder", text="позвонить бухгалтеру", when="завтра")
    r = await h.run("create_reminder", action="list")
    assert r.status == "ok" and r.document is None
    assert r.summary_lines == ["Напоминаний нет."]  # черновик без подтверждения — ещё не напоминание


def test_weekday_is_a_date() -> None:
    """haiku-3, H-437: «пни меня в пятницу оплатить аренду» — дата есть, вопроса «Когда напомнить?» быть не должно."""
    from datetime import date

    from apps.agent.tools.wave2.reminder import parse_when

    wednesday = date(2026, 11, 25)
    assert parse_when("пни меня в пятницу оплатить аренду", wednesday) == date(2026, 11, 27)
    assert parse_when("в среду", wednesday) == date(2026, 12, 2)  # сегодня среда — следующая
    assert parse_when("напомни позвонить", wednesday) is None
