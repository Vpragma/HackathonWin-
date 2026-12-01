"""Круг 4: реплика о другом деле (обмен валюты, вклад, кредит, лимит, справка) не правит прежний документ."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from apps.agent.core import intent
from apps.agent.tests.test_bank_caps import Stand
from apps.agent.tests.test_round3 import KNOWN

OTHER = [
    "а можно поменять доллары на рубли, у меня 1250",
    "а депозит на 1250 можно?",
    "а кредит 5000 дадут?",
    "а можно лимит 500",
    "а купить 100 евро",
    "а справку за 2026",
]
FIXES = ["а можно 250", "нет, 1250", "давай лучше 300", "поменяй сумму на 1250", "поменяй на 300"]


@pytest.fixture
def stand(tmp_path) -> Iterator[Stand]:  # noqa: ANN001
    s = Stand(str(tmp_path))
    with s.agent, s.banks["a"], s.banks["b"]:
        yield s


@pytest.mark.parametrize("said", OTHER)
def test_other_deed_is_not_a_fix(said: str) -> None:
    assert intent.other_deed(said)


@pytest.mark.parametrize("said", FIXES)
def test_real_fix_is_still_a_fix(said: str) -> None:
    assert not intent.other_deed(said)


@pytest.mark.parametrize("bank", ["a", "b"])
@pytest.mark.parametrize("first", ["заплати {p} 200 за аренду", "переведи себе на личную карту 200"])
@pytest.mark.parametrize("said", OTHER)
def test_previous_document_is_untouched(stand: Stand, bank: str, first: str, said: str) -> None:
    one = stand.say(bank, first.format(p=KNOWN[bank][0]))
    if one.kind != "confirmation_required":
        pytest.skip(f"первая фраза не дала документ: {one.kind}")
    assert one.doc is not None
    stand.say(bank, said, session=one.body["session_id"])
    got = stand.banks[bank].get(
        f"/v1/documents/{one.doc['id']}", headers={"Authorization": f"Bearer {stand.tokens[bank]['access']}"}
    )
    assert got.json()["status"] == one.doc["status"], got.json()["status"]  # прежний документ не отменён и не заменён


@pytest.mark.parametrize(
    ("op_name", "said"),
    [
        ("create_deposit_order", "нет, депозит 1500"), ("create_certificate_request", "справка на русском"),
        ("create_loan_repayment", "нет, по кредиту 300"), ("create_salary_payment", "зарплату 2400"),
        ("manage_card", "лимит 400"), ("create_fx_order", "не 100, а 50 долларов"),
        ("create_payment_draft", "назначение: оплата по кредитному договору"),
    ],
)  # fmt: skip
def test_words_of_the_same_deed_are_a_correction(op_name: str, said: str) -> None:
    assert not intent.other_deed(said, op_name=op_name)


@pytest.mark.parametrize(
    ("op_name", "said"),
    [("create_deposit_order", "а кредит 5000 дадут?"), ("create_certificate_request", "а депозит на 1250 можно?".replace("депозит", "лимит"))],
)
def test_words_of_another_deed_are_not(op_name: str, said: str) -> None:
    assert intent.other_deed(said, op_name=op_name)
