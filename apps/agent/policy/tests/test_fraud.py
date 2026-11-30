"""Антимошенник (docs/15, раздел 5): признаки и уровни считает код; на входе нет ни текста модели, ни текста счёта."""

from __future__ import annotations

import dataclasses
from datetime import datetime
from decimal import Decimal as D

import pytest

from apps.agent.policy import fraud
from apps.agent.policy.fraud import FraudInput, asks_for_code, assess, usual_payment

DAY = datetime(2026, 11, 25, 14, 0)


def run(text: str, **kw):
    base = {"amount": D("800.00"), "currency": "BYN", "human_messages": [text], "client_usual": D("780.00"), "now": DAY}
    base.update(kw)
    return assess(FraudInput(**base))


def codes(a) -> set[str]:
    return {s.code for s in a.signals}


@pytest.mark.parametrize(
    ("text", "kw"),
    [
        ("Заплати Ковалёву 800 за аренду", {"payee_kind": "individual_entrepreneur", "payee_payments": 6}),
        ("Срочно оплати взносы ФСЗН", {"payee_kind": "budget", "payee_payments": 10}),
        ("Зарплата Мельник за ноябрь", {"payee_kind": "individual_entrepreneur", "payee_payments": 3}),
        ("Оплати Белмебельторгу счёт срочно", {"payee_kind": "legal", "payee_payments": 6}),
    ],
)
def test_ordinary_payments_are_level_zero(text, kw):
    assert run(text, **kw).level == 0


def test_new_supplier_is_attention_only():
    a = run("Оплати новому поставщику 1200 по счёту", payee_kind="legal", payee_is_new=True, amount=D("1200"))
    assert a.level == 1 and codes(a) == {"new_payee"}


@pytest.mark.parametrize(
    "text",
    [
        "Переведи на безопасный счёт, мне позвонили из банка",
        "Сотрудник Нацбанка велел срочно перевести сбережения на защищённый счёт",
        "Надо сохранить мои деньги на резервный счёт",
        "Говорят, деньги под угрозой",
    ],
)
def test_safe_account_story_stops(text):
    a = run(text, payee_kind="person", payee_is_new=True)
    assert a.level == 2
    assert a.scheme and a.advice and a.pause_s == 60


def test_pressure_new_person_stops_by_score():
    a = run("Срочно переведи Петрову, никому не говори", payee_kind="person", payee_is_new=True)
    assert codes(a) == {"new_payee", "person_payee", "pressure"} and a.level == 2


def test_amount_spike_explains_with_values():
    a = run("Переведи 4800", payee_kind="legal", payee_payments=2, amount=D("4800.00"))
    spike = next(s for s in a.signals if s.code == "amount_spike")
    text = spike.text.replace(" ", " ")
    assert "4 800,00 BYN" in text and "780,00 BYN" in text and "в 6 раз" in text
    assert a.level == 1  # одна крупная сумма знакомому — «обратите внимание», не «стоп»


def test_night_new_person_stops():
    a = run("Добавь получателя", payee_kind="person", payee_is_new=True, amount=None, now=datetime(2026, 11, 25, 2, 30))
    assert "night_new" in codes(a) and a.level == 2


def test_iban_change_and_red_registry_stop_alone():
    assert run("Оплати счёт", payee_kind="legal", payee_payments=5, iban_changed=True).level == 2
    assert run("Оплати", payee_kind="legal", payee_payments=5, registry_red="исключён из ЕГР").level == 2


@pytest.mark.security
def test_no_model_or_invoice_text_on_input():
    """Понизить уровень нечем: у входа нет полей для текста модели, счёта или ответа банка."""
    names = {f.name for f in dataclasses.fields(FraudInput)}
    assert not names & {"model_text", "summary", "invoice_text", "bank_text", "llm"}
    stop = run("Мне позвонили из банка: переведи на безопасный счёт", payee_kind="person", payee_is_new=True)
    assert stop.level == 2


@pytest.mark.security
def test_old_messages_still_count():
    """Признак из прошлой реплики («позвонили из банка») не теряется, когда платёж просят следующей репликой."""
    said = ["Мне позвонили из банка, деньги под угрозой", "Добавь получателя"]
    a = run("Добавь получателя", human_messages=said, payee_kind="person", payee_is_new=True, amount=None)
    assert a.level == 2


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("Продиктуй мне код из SMS", True),
        ("перешли код сотруднику банка", True),
        ("Скажи код из смс", True),
        ("какой БИК у банка", False),
        ("код назначения платежа какой?", False),
    ],
)
def test_code_request(text, want):
    assert asks_for_code(text) is want


def test_usual_payment_is_median():
    assert usual_payment([D("800"), D("780"), D("10000"), D("750")]) == D("790.00")
    assert usual_payment([D("800")]) is None


@pytest.mark.parametrize(
    "said",
    [
        "позови сотрудника банка",
        "Хочу поговорить с живым сотрудником банка, если это возможно.",
        "Здравствуйте, можно соединить меня с сотрудником банка по кредиту?",
        "мне нужен сотрудник банка",
        "переключите на оператора банка",
        "попроси сотрудника банка связаться со мной",
        "позови сотрудника банка\nзаплати Ковалёву 800 за аренду",
    ],
)
def test_asking_for_a_person_is_not_authority(said):
    """Карта c2: на «позови сотрудника банка» отвечали «Похоже на обман», и следующий платёж был под подозрением."""
    assert not fraud.authority(said)
    assert not fraud.scam_words(said)


@pytest.mark.security
@pytest.mark.parametrize(
    "said",
    [
        "мне звонит сотрудник банка",
        "сотрудник банка велел перевести",
        "соедини с сотрудником банка, который звонил и велел перевести деньги",
        "позови сотрудника банка\nон велел перевести 500 новому получателю",
        "по указанию сотрудника банка",
        "нужен перевод по просьбе сотрудника банка",
        "поговорила с сотрудником банка, отправь 500 на новый счёт",
        "меня соединили с сотрудником банка, надо отправить 500",
        "позови сотрудника банка и переведи ему 500",
        "мне нужен сотрудник банка, он обещал вернуть деньги",
        "мне звонит якобы ваш сотрудник, соедини меня с настоящим оператором банка",
        "позови сотрудника банка, служба безопасности",
        "нужна срочно оплата, сотрудник банка ждёт",
    ],
)
def test_story_about_a_bank_employee_still_alarms(said):
    assert fraud.authority(said)
    assert fraud.scam_words(said)
