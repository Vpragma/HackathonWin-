"""Прогноз остатка: что человек назвал — в расчёте, слагаемые ответа сходятся с итогом, срок — его словами
(круг проверяющих 3: А17, А31)."""

# ruff: noqa: E501  — длинные строки: живая речь

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import date
from decimal import Decimal

import pytest

from apps.agent.tests.test_bank_caps import Stand
from apps.agent.tools.wave2.forecast import LOAN_RE, SAID_TERM_RE, SALARY_RE, TAX_RE, said_until

D = Decimal
MONEY_RE = re.compile(r"(−?\d[\d ]*,\d\d) BYN")


@pytest.fixture(scope="module")
def shared(tmp_path_factory) -> Iterator[Stand]:  # noqa: ANN001
    s = Stand(str(tmp_path_factory.mktemp("forecast")))
    with s.agent, s.banks["a"], s.banks["b"]:
        yield s


@pytest.fixture
def stand(tmp_path) -> Iterator[Stand]:  # noqa: ANN001
    s = Stand(str(tmp_path))
    with s.agent, s.banks["a"], s.banks["b"]:
        yield s


def lines(body: dict) -> list[str]:
    """Что видит человек: текст ответа и тихий список под ним."""
    view = body.get("view") or {}
    raw = [*body["summary"].splitlines(), *view.get("more_text", [])]
    return [x.replace("\u00a0", " ") for x in raw]


def amounts(text: str) -> list[Decimal]:
    return [D(x.replace(" ", "").replace(",", ".").replace("−", "-")) for x in MONEY_RE.findall(text)]


def check_sum(body: dict) -> tuple[Decimal, Decimal]:
    """Строка-расклад: доступно + придёт − уйдёт = итог, а «уйдёт» — сумма показанных слагаемых."""
    shown = lines(body)
    line = next(x for x in shown if x.startswith("Сегодня доступно"))
    head, _, tail = line.partition("уйдёт")
    available, income = amounts(head)
    total, *parts = amounts(tail)
    assert sum(parts, D("0")) == total, line
    result = available + income - total
    first = shown[0]
    said = amounts(first)[0]
    assert (said == -result and first.startswith("Не хватит")) or (said == result and first.startswith("Хватит")), shown
    return result, total


@pytest.mark.parametrize("bank", ["a", "b"])
@pytest.mark.parametrize("text", [
    "хватит ли на зарплату в декабре", "хватит ли на зарплату и налоги в декабре", "хватит ли до нового года",
    "ці хопіць грошай да новага года", "хватит ли денег в декабре",
])  # fmt: skip
def test_parts_add_up_to_the_answer(shared: Stand, bank: str, text: str) -> None:
    """А17: показанные слагаемые давали −3 634,80, а в ответе было «не хватит 4 891,73»."""
    check_sum(shared.say(bank, text).body)


@pytest.mark.parametrize(("bank", "text", "words"), [
    ("a", "хватит ли на зарплату в декабре", ["зарплата 2 500,00 BYN (как в ноябре)"]),
    ("a", "хватит ли на зарплату и налоги в декабре", ["зарплата 2 500,00 BYN (как в ноябре)", "налоги и взносы"]),
    ("b", "хватит ли на зарплату и налоги в декабре", ["зарплата 2 630,00 BYN (как в ноябре)", "налоги и взносы"]),
])  # fmt: skip
def test_named_by_the_person_is_counted_and_said(shared: Stand, bank: str, text: str, words: list[str]) -> None:
    reply = shared.say(bank, text)
    answer = reply.body["summary"].replace("\u00a0", " ")
    assert "В расчёте — " in answer and all(w in answer for w in words), answer
    whole = " ".join(lines(reply.body))
    assert ("платежи по кредиту 587,56 BYN" in whole) is (bank == "a"), whole  # кредит есть только в банке А


def test_salary_only_when_named(shared: Stand) -> None:
    with_salary = check_sum(shared.say("a", "хватит ли на зарплату в декабре").body)
    plain = check_sum(shared.say("a", "хватит ли денег в декабре").body)
    assert with_salary[1] - plain[1] == D("2500.00")
    assert "зарплата" not in " ".join(lines(shared.say("a", "хватит ли денег в декабре").body)).lower()


@pytest.mark.parametrize(("text", "said"), [
    ("хватит ли на зарплату в декабре", "«в декабре» понял как период с"),
    ("хватит ли до нового года", "«до Нового года» понял как период с"),
    ("хватит ли денег до конца месяца?", "«до конца месяца» понял как период с"),
    ("Хватит ли денег?", "Срок вы не назвали — посчитал до конца месяца, по"),
    ("хватит ли на зарплату", "Срок вы не назвали — посчитал до конца месяца, по"),
])  # fmt: skip
def test_note_quotes_only_the_person(shared: Stand, text: str, said: str) -> None:
    """А17: приписка цитировала «до конца месяца», а человек так не говорил."""
    notes = [x["text"] for x in shared.say("a", text).body["assumptions"]]
    assert len(notes) == 1 and notes[0].startswith(said), notes


@pytest.mark.parametrize(("text", "term"), [
    ("хватит ли на зарплату в декабре", "в декабре"), ("хватит до пятницы?", "до пятницы"),
    ("дотяну до конца месяца", "до конца месяца"), ("хватит ли на 15.12.2026", "15.12.2026"),
    ("останется что-нибудь к концу года", "к концу года"), ("через 10 дней сколько останется", "через 10 дней"),
    ("хватит ли денег", None), ("хватит ли на зарплату", None), ("на налоги хватит?", None),
])  # fmt: skip
def test_said_term(text: str, term: str | None) -> None:
    m = SAID_TERM_RE.search(text)
    assert (m.group(0) if m else None) == term


@pytest.mark.parametrize(("text", "day"), [
    ("прогноз остатка на 10.12.2026", "2026-12-10"), ("хватит ли до 15.12", "2026-12-15"), ("что останется к 15 декабря", "2026-12-15"),
    ("хватит ли до 5 января", "2027-01-05"), ("хватит до пятницы?", "2026-11-27"), ("хватит ли на эту среду, к среде", "2026-11-25"),
    ("сколько останется к концу недели", "2026-11-27"), ("через 10 дней сколько останется", "2026-12-05"), ("хватит ли на завтра", "2026-11-26"),
    ("через неделю хватит?", "2026-12-02"), ("хватит ли до нового года", "2026-12-31"), ("хватит ли на зарплату в декабре", None),
    ("хватит ли денег", None), ("хватит ли на 31.02.2026", None),
])  # fmt: skip
def test_date_named_by_the_person(text: str, day: str | None) -> None:
    """«Прогноз на 10.12.2026» считался до конца месяца, а приписка цитировала названный день."""
    assert said_until(text, date(2026, 11, 25)) == (date.fromisoformat(day) if day else None)


@pytest.mark.parametrize(("text", "salary", "tax", "loan"), [
    ("хватит на зарплату", True, False, False), ("хватит ли на зп и налоги", True, True, False),
    ("ці хопіць на зарплату і падаткі", True, True, False), ("хватит на выплату сотрудникам", True, False, False),
    ("хватит ли на кредит", False, False, True), ("хватит на запчасти", False, False, False),
])  # fmt: skip
def test_named_words(text: str, salary: bool, tax: bool, loan: bool) -> None:
    assert (bool(SALARY_RE.search(text)), bool(TAX_RE.search(text)), bool(LOAN_RE.search(text))) == (salary, tax, loan)


def test_waiting_documents_are_a_separate_part(stand: Stand) -> None:
    """А31: документ, который ждёт подписи, прогноз не видел; подготовили ещё один — строка выросла на его сумму."""
    before, total = check_sum(stand.say("a", "Хватит ли денег?").body)
    doc = stand.say("a", "Оплати Ковалёву 381,20 за доставку").doc
    assert doc is not None and doc["status"] == "DRAFT"
    reply = stand.say("a", "Хватит ли денег?")
    after, grown = check_sum(reply.body)
    assert grown - total == D(str(doc["total_debit"])) and before - after == D(str(doc["total_debit"]))
    line = next(x for x in lines(reply.body) if "ждут вашей подписи" in x)
    assert f"№ {doc['number']}" in line


def test_invoice_with_a_document_is_not_counted_twice(stand: Stand) -> None:
    """Счёт, на который документ уже подготовлен, в «счетах к оплате» второй раз не стоит."""
    before, _ = check_sum(stand.say("a", "хватит ли денег в декабре").body)
    doc = stand.say("a", "оплати счёт № 418 от Белмебельторга").doc
    assert doc is not None, "счёт № 418 должен готовиться по номеру"
    after, _ = check_sum(stand.say("a", "хватит ли денег в декабре").body)
    assert before - after == D(str(doc["fee"])), (before, after)  # прибавилась только комиссия


def test_salary_draft_is_counted_once(stand: Stand) -> None:
    """Выплата уже подготовлена и ждёт подписи — по прошлому месяцу её второй раз не считаем."""
    doc = stand.say("a", "подготовь выплату зарплаты за декабрь").doc
    reply = stand.say("a", "хватит ли на зарплату в декабре")
    check_sum(reply.body)
    whole = " ".join(lines(reply.body))
    if doc is not None and doc["type"] == "salary":
        assert "(как в" not in whole and f"№ {doc['number']}" in whole, whole


@pytest.mark.parametrize("text", ["хватит ли денег заплатить ковалёву 100?", "если заплачу ковалёву 100, хватит денег?"])
def test_calculation_of_a_payment_is_not_contradicted_by_the_forecast(shared: Stand, text: str) -> None:
    """«Хватит: останется 4 770,40» и тут же «Не хватит 406,40 к 30.11.2026» — два ответа на один вопрос."""
    reply = shared.say("a", text)
    assert reply.text.startswith("Хватит") and "Не хватит" not in " ".join(lines(reply.body)), reply.text
    assert "forecast_balance" not in [s["operation"] for s in reply.body["steps"]]


@pytest.mark.parametrize(("text", "both"), [
    ("Когда платёж по кредиту и хватит ли денег?", False), ("Когда платёж по кредиту и хватит ли денег до конца декабря?", True),
])  # fmt: skip
def test_loan_question_has_one_answer_about_money(shared: Stand, text: str, both: bool) -> None:
    """Рядом с «на платёж по кредиту не хватит …» стояло «Не хватит … к 31.12»: две суммы на один вопрос. Срок назван — нужны обе."""
    reply = shared.say("a", text)
    assert ("forecast_balance" in [s["operation"] for s in reply.body["steps"]]) is both, reply.text
    assert "Ближайший платёж по кредиту" in reply.text and re.search("может не хватить|На него хватит", reply.text), reply.text  # и ответ «хватит ли» — в видимом тексте


@pytest.mark.parametrize("text", [
    "Оплати счёт от Белмебельторга за фурнитуру и скажи, хватит ли потом на подоходный",
    "заплати ковалёву 100 за доставку, и хватит ли потом на налог?",
])  # fmt: skip
def test_enough_for_the_tax_is_answered_by_the_payment(stand: Stand, text: str) -> None:
    """Запись показа: под документом стояло «Не хватит 6 270,62 к 31.12», а «хватит и на подоходный» ушло в подробности."""
    reply = stand.say("a", text)
    assert reply.doc is not None and "на «Подоходный налог" in reply.text, reply.text
    assert "forecast_balance" not in [s["operation"] for s in reply.body["steps"]], reply.text


def test_date_of_the_salary_is_said_by_month(shared: Stand) -> None:
    from apps.agent.tools.wave2.forecast import PREPOSITIONAL

    assert PREPOSITIONAL[date(2026, 11, 10).month - 1] == "ноябре" and len(PREPOSITIONAL) == 12
