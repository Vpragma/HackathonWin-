"""«Как в том месяце» — повтор прошлого платежа с тем же назначением (проверяющий с браузером, п. 22)."""

# ruff: noqa: E501  — длинные строки: живая речь

from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal

import pytest

from apps.agent.core.references import spoken
from apps.agent.core.repeats import AS_BEFORE_RE
from apps.agent.tests.test_bank_caps import Stand


@pytest.mark.parametrize(("text", "hit"), [
    ("заплати за аренду как в том месяце", True), ("заплати за аренду как в прошлом месяце", True), ("заплати ковалёву как в тот раз", True),
    ("оплати интернет как тогда", True), ("заплати аренду как раньше", True), ("заплати ковалёву то же, что в октябре", True),
    ("аплаці арэнду як у мінулым месяцы", True), ("переведи столько же, сколько в прошлый раз", True),
    ("заплати за аренду", False), ("заплати ковалёву 300 за аренду", False), ("как дела", False), ("как в банке узнать курс", False),
    ("заплати как договаривались", False),
])  # fmt: skip
def test_words_of_the_repeat(text: str, hit: bool) -> None:
    assert bool(AS_BEFORE_RE.search(spoken(text))) is hit


@pytest.fixture
def stand(tmp_path) -> Iterator[Stand]:  # noqa: ANN001
    s = Stand(str(tmp_path))
    with s.agent, s.banks["a"], s.banks["b"]:
        yield s


@pytest.mark.parametrize(("text", "amount"), [
    ("заплати за аренду как в том месяце", "800.00"), ("заплати ковалёву как в тот раз", "800.00"), ("аплаці арэнду як у мінулым месяцы", "800.00"),
    ("заплати за аренду 900 как в прошлом месяце", "900.00"),
])  # fmt: skip
def test_repeat_keeps_the_purpose(stand: Stand, text: str, amount: str) -> None:
    """Назначение — прежнее, из выписки; «как в том месяце» в платёжку не попадает. Названная сумма — главная."""
    reply = stand.say("a", text)
    assert reply.doc is not None and Decimal(str(reply.doc["amount"])) == Decimal(amount)
    body = str(reply.doc)
    assert "Аренда помещения по договору" in body and "как в" not in body and "як у" not in body
    assert "Ковалёв" in reply.text


def test_new_purpose_is_a_new_payment(stand: Stand) -> None:
    reply = stand.say("a", "заплати ковалёву как в том месяце, но за ремонт")
    assert "Аренда помещения" not in str(reply.doc or "")


def test_salary_and_taxes_are_not_a_repeat(stand: Stand) -> None:
    reply = stand.say("a", "заплати налоги как в том месяце")
    assert "по образцу платежа" not in reply.text
