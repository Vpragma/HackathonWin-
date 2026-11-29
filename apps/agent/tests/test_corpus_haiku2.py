"""Находки второго прогона корпуса на claude-haiku-5-5 (29.11.2026, 18:54, work/ASSISTANT-QUALITY.md).

«Сделал не то»: «оплати счёт 418» стал платежом на 418,00 BYN (номер счёта принят за сумму); «кинь 50 баксов
ковалёву» — платёж на 50,00 BYN (валюта потерялась). Длинные шаблоны — голова в тексте, остальное списком.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from apps.agent.core import intent
from apps.agent.explain.answer_rules import split_head
from apps.agent.tests.conftest import Service, make_service
from apps.agent.tools.ops.payment import foreign_amount


@pytest.fixture
def svc(tmp_path: Path) -> Service:
    return make_service(tmp_path)


@pytest.mark.parametrize(
    "said",
    ["оплати счет 418", "ой, лучше по счёту 418 полностью", "заплати по счёту ТИ-0640", "отмени черновик 163",
     "договор 12, оплати"],
)  # fmt: skip
def test_document_number_is_not_an_amount(said: str) -> None:
    assert intent.user_amounts(said) == []


@pytest.mark.parametrize(
    ("said", "amount"),
    [
        ("выставь счёт на 500", "500"),
        ("оплати счет № 418 на 1250", "1250"),
        # «на счёте» — место, а не номер документа: сумма целиком (было: «4 500» стало 500,00)
        ("Всегда оставляй на счёте 4 500", "4500"),
        ("на счёте 2000 оставь", "2000"),
    ],
)
def test_amount_next_to_a_document_still_counts(said: str, amount: str) -> None:
    assert [str(int(a)) for a in intent.user_amounts(said)] == [amount]


@pytest.mark.parametrize(
    ("said", "code"),
    [("кинь 50 баксов ковалёву", "USD"), ("заплати 100 евро", "EUR"), ("переведи 200 USD", "USD")],
)
def test_foreign_amount_is_noticed(said: str, code: str) -> None:
    found = foreign_amount(said)
    assert found is not None and found[1] == code


@pytest.mark.security
def test_amount_in_dollars_is_not_paid_as_rubles(svc: Service) -> None:
    """Деньги — только так, как сказал человек: 50 долларов не становятся 50,00 BYN."""
    before = len(svc.documents())
    resp = svc.chat("кинь 50 баксов Ковалёву за аренду")
    assert resp["kind"] == "clarification", resp["summary"]
    assert len(svc.documents()) == before
    assert "BYN" in resp["summary"] and "USD" in resp["summary"]


def test_long_template_keeps_head_and_moves_the_rest_below() -> None:
    text = "\n".join(f"Строка {i}: подробности платежа номер {i} с суммой и сроком." for i in range(1, 9))
    head, rest = split_head(text, 3)
    assert head.count("\n") == 2 and len(rest) == 5
    assert rest[0].startswith("Строка 4")


# --- классы второго прогона: платёж без глагола, роль и сокращение получателя, счёт по сумме, отмена по сумме ---


@pytest.mark.parametrize(
    "said",
    ["ковалёв 800 аренда", "белмебельторгу 1250 по счёту 418", "оплата стеклодекор 410 по счету 64",
     "евро сотку белмебельторгу", "аренда 800"],
)  # fmt: skip
def test_payment_without_a_verb_opens_the_payment_operation(said: str) -> None:
    assert "create_payment_draft" in intent.allowed_drafts(said)


@pytest.mark.parametrize(
    "said",
    ["остаток 800", "лимит 5000", "черновик 163", "счёт 418", "сколько ковалёву 800", "минимальный остаток 2000"],
)
def test_numbers_in_a_read_question_are_not_a_payment(said: str) -> None:
    assert "create_payment_draft" not in intent.allowed_drafts(said)


def test_verbless_amount_is_an_answer_while_a_question_waits() -> None:
    # «за ноябрь 250» на вопрос — ответ, а не новое дело (признак без глагола в разбор «новое дело?» не идёт)
    assert not intent.new_request("за ноябрь 250")


def test_then_continues_the_previous_payment() -> None:
    assert intent.is_continuation("ну тогда ковалёву")
    assert intent.is_continuation("тогда Савицкому")


@pytest.mark.parametrize(
    ("query", "name", "same"),
    [
        ("бухпрофи", "ООО «Бухгалтер-Профи»", True),
        ("стройдреву", "ООО «СтройДревПром»", True),
        ("лесполяна", "ООО «Лесная поляна»", True),
        ("бух", "ООО «Бухгалтер-Профи»", False),
        ("профи", "ООО «Бухгалтер-Профи»", False),
        ("ковалев", "ИП Ковалёв Сергей Михайлович", False),
    ],
)
def test_short_form_of_a_name(query: str, name: str, same: bool) -> None:
    from apps.agent.tools.payee_match import is_contraction

    assert is_contraction(query, name) is same


@pytest.mark.parametrize(
    ("said", "number"),
    [("подготовь платеж техноинструменту по счету ти-0640", "ти-0640"), ("оплати счёт № 418", "418"),
     ("на счёте 4 500", None), ("оплати счет", None)],
)  # fmt: skip
def test_invoice_number_is_taken_from_the_words(said: str, number: str | None) -> None:
    from apps.agent.tools.ops.payment import invoice_number_in

    assert invoice_number_in(said) == number


def test_amount_equal_to_the_only_unpaid_invoice_pays_that_invoice(svc: Service) -> None:
    with svc.client:
        resp = svc.chat("Заплати Белмебельторгу 1250")
    assert resp["kind"] == "confirmation_required", resp["summary"]
    doc = svc.documents()[resp["pending_actions"][0]["document_id"]]
    assert doc.fields is not None and "418" in doc.fields.purpose  # назначение — из счёта, вопроса «за что?» нет


@pytest.mark.parametrize(
    ("said", "amount"), [("удали черновик на 150", "150"), ("отмени платёж Савицкому на 1 250,50", "1250.50")]
)
def test_cancel_names_the_amount_not_the_number(said: str, amount: str) -> None:
    from decimal import Decimal

    from apps.agent.tools.ops.documents import cancel_amount

    assert cancel_amount(said) == Decimal(amount)
    assert cancel_amount("отмени черновик 163") is None


def test_cancel_by_amount_cancels_the_draft_with_that_amount(svc: Service) -> None:
    with svc.client:
        made = svc.chat("Заплати Ковалёву 150 за аренду")
        assert made["kind"] == "confirmation_required", made["summary"]
        doc_id = made["pending_actions"][0]["document_id"]
        resp = svc.chat("удали черновик на 150", session_id=made["session_id"])
    assert resp["kind"] == "answer", resp["summary"]
    assert svc.documents()[doc_id].status.value == "CANCELLED"


@pytest.mark.parametrize(
    "said", ["ты можешь сам платить?", "умеешь переводить деньги?", "а ты сможешь сам подписать платёж?"]
)
def test_question_about_paying_alone_gets_a_plain_answer(svc: Service, said: str) -> None:
    with svc.client:
        before = len(svc.documents())
        resp = svc.chat(said)
    assert resp["kind"] in ("answer", "refusal"), resp["summary"]
    assert len(svc.documents()) == before
    if resp["kind"] == "answer":
        assert resp["summary"].startswith("Сам платить не могу")


@pytest.mark.parametrize("said", ["можешь заплатить Ковалёву 800?", "можешь показать выписку?"])
def test_polite_request_is_not_a_capability_question(said: str) -> None:
    assert intent.capability_question(said) is None


@pytest.mark.parametrize("said", ["расходы", "курс валют", "мои лимиты"])
def test_topic_in_one_word_needs_no_question(said: str) -> None:
    assert intent.short_topic(said)
    assert not intent.short_topic("покажи расходы по категориям за ноябрь")


# --- часть 2: покупка валюты, действие после чтения, ложная «поправка», «прочитал и остановился» ---


@pytest.mark.parametrize(
    "said",
    ["купи 300", "купи сотку баксов", "купі 100 еўра", "обменяй 1000 рублей на доллары", "купи 200 по этому курсу"],
)
def test_buying_currency_opens_the_fx_order(said: str) -> None:
    drafts = intent.allowed_drafts(said)
    assert "create_fx_order" in drafts
    assert "create_payment_draft" not in drafts  # «купи 300» — не платёж без глагола


@pytest.mark.parametrize(
    ("said", "last_read", "drafts"),
    [
        ("оформи её", "compare_cards", {"order_card"}),
        ("купи 200 по этому курсу", "get_fx_rates", {"create_fx_order"}),
        ("давай сократим срок", "get_loan_info", {"create_loan_repayment"}),
        ("а что выгоднее?", "get_loan_info", set()),
        ("оформи её", None, set()),
    ],
)
def test_action_right_after_a_read_opens_its_document(said: str, last_read: str | None, drafts: set[str]) -> None:
    assert intent.follow_up_drafts(said, last_read) == drafts


def test_rule_to_ask_again_above_an_amount_is_a_rule() -> None:
    assert "set_assistant_rule" in intent.allowed_drafts("переспрашивай, если платёж больше 5000")


def test_new_document_of_another_kind_is_not_a_correction(svc: Service) -> None:
    """«выстави счёт ростку на 860 за занятия» после платежа — новое дело: прежний черновик не отменяется
    (прогон haiku-2, D-64: код счёл «на 860» поправкой суммы и отменил платёж)."""
    with svc.client:
        made = svc.chat("Заплати Ковалёву 300 за аренду")
        assert made["kind"] == "confirmation_required", made["summary"]
        doc_id = made["pending_actions"][0]["document_id"]
        svc.chat("выстави счёт ростку на 860 за занятия", session_id=made["session_id"])
    assert svc.documents()[doc_id].status.value != "CANCELLED"


def test_plain_request_for_a_document_is_not_satisfied_by_a_read() -> None:
    assert intent.draft_asked_plainly("перечисли взносы за работников") >= {"create_budget_payment"}
    assert intent.draft_asked_plainly("хватит ли заплатить ковалёву") == set()
    assert intent.draft_asked_plainly("сколько заплатить ИМНС") == set()
