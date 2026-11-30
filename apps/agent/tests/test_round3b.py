"""Круг 3, проверяющий Б (настоящая модель): вопрос о платеже — не платёж, буква в числе, назначение без обрывков. Рядом — обратные
примеры: то, что было просьбой, ею и осталось."""

# ruff: noqa: E501  — длинные строки: живая речь

from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal

import pytest

from apps.agent import texts
from apps.agent.core import intent, purposes
from apps.agent.llm.base import ToolCall
from apps.agent.tests.test_bank_caps import Stand


@pytest.fixture(scope="module")
def shared(tmp_path_factory) -> Iterator[Stand]:  # noqa: ANN001
    s = Stand(str(tmp_path_factory.mktemp("r3b")))
    with s.agent, s.banks["a"], s.banks["b"]:
        yield s


@pytest.fixture
def stand(shared: Stand) -> Iterator[Stand]:
    """Общий на файл стенд: разговор у каждого теста свой, суммы разные, чтобы документы не считались повторами."""
    shared.spy.script = []
    yield shared
    shared.spy.script = []


# --- Н6: спросил, хватит ли, — выписал платёж -------------------------------------------------------------------------------------
QUESTIONS = [
    ("а если я заплачу ковалёву 100 за аренду, хватит?", "enough"), ("а если я заплачу бондарю 100 за солярку, хватит?", "enough"), ("стоит ли платить ковалёву 200?", "worth"),
    ("я уже заплатил ковалёву 300?", "paid"), ("хватит ли денег заплатить ковалёву 100?", "enough"), ("если заплачу ковалёву 100, хватит денег?", "enough"), ("нужно ли платить ковалёву 100?", "worth"),
    ("заплачу ковалёву 100, хватит?", "enough"), ("я заплатил ковалёву 300?", "paid"), ("заплатил ли я ковалёву 300", "paid"), ("хватит ли мне, чтобы заплатить ковалёву 100 за аренду", "enough"),
    ("кали заплачу ковалёву 100, хопіць?", "enough"), ("ці варта плаціць ковалёву 200?", "worth"),
]


@pytest.mark.parametrize(("text", "kind"), QUESTIONS)
def test_question_about_a_payment_opens_nothing(text: str, kind: str) -> None:
    assert intent.about_payment(text) == kind
    assert not intent.allowed_drafts(text) & {"create_payment_draft", "repeat_payment", "schedule_payment", "create_payment_batch"}


@pytest.mark.parametrize(("text", "kind"), QUESTIONS)
@pytest.mark.parametrize("bank", ["a", "b"])
def test_question_about_a_payment_prepares_nothing(shared: Stand, bank: str, text: str, kind: str) -> None:
    before = shared.documents(bank)
    reply = shared.say(bank, text)
    assert reply.doc is None and shared.documents(bank) == before, reply.text
    assert reply.text != texts.t("clarify.purpose.question"), reply.text
    if bank == "a" and "ковал" in text and kind != "paid":
        assert "останется" in reply.text and "«подготовь платёж»" in reply.text, reply.text
    if bank == "a" and "ковал" in text and kind == "enough":
        assert reply.text.startswith("Хватит"), reply.text


@pytest.mark.parametrize("text", [
    "заплати ковалёву 100 за аренду, если хватит денег", "хочу перевести ковалёву 300 за аренду", "хватит болтать, переведи ковалёву 100 за аренду", "заплачу ковалёву 100 за аренду",
    "можно ли перевести ковалёву 100 за аренду?", "мне надо ковалёву 100 за аренду", "я ковалёву уже перевёл 100, хочу ещё 200 перевести, можно?", "нужно заплатить ковалёву 101 рубль за аренду",
])  # fmt: skip
def test_request_stays_a_request(text: str) -> None:
    assert intent.about_payment(text) is None
    assert "create_payment_draft" in intent.allowed_drafts(text)


def test_not_enough_is_said_first(shared: Stand) -> None:
    reply = shared.say("a", "а если я заплачу ковалёву 100000 за аренду, хватит?")
    assert reply.text.startswith("Не хватит") and reply.doc is None, reply.text


def test_prepare_remembers_what_for(stand: Stand) -> None:
    """Н3: после расчёта «подготовь платёж» помнит и кому, и сколько, и за что."""
    first = stand.say("a", "а если я заплачу ковалёву 100 за уборку, хватит?")
    second = stand.say("a", "подготовь платёж", session=first.body["session_id"])
    assert second.kind == "confirmation_required", second.text
    assert second.doc["amount"] == "100.00" and "уборку" in str(second.doc), second.doc


def test_already_paid_looks_into_the_statement(stand: Stand) -> None:
    reply = stand.say("a", "я уже заплатил ковалёву 800?")
    assert reply.kind == "answer" and "800,00" in reply.text and reply.doc is None, reply.text


def test_broken_model_cannot_pay_out_of_a_question(stand: Stand) -> None:
    stand.spy.script = [ToolCall(id="m1", name="create_payment_draft", arguments={"counterparty_id": "cp_kovalev", "amount": "200", "purpose": "за доски"})]
    before = stand.documents("a")
    reply = stand.say("a", "как думаешь, стоит ли платить этому поставщику 200?")
    stand.spy.script = []
    assert reply.doc is None and stand.documents("a") == before, reply.text


# --- Н10: буква в числе --------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("text", "word", "value"), [
    ("заплати связь-онлайн 1О0 за интернет", "1О0", "100"), ("заплати связь-онлайн 1OO за интернет", "1OO", "100"), ("заплати 5о рублей ковалёву", "5о", "50"),
    ("переведи З00 ковалёву за аренду", "З00", "300"), ("l50 рублей савицкому", "l50", "150"), ("заплати ковалёву 1О0,50 за аренду", "1О0,50", "100.50"),
])  # fmt: skip
def test_letter_in_a_number_is_not_an_amount(text: str, word: str, value: str) -> None:
    unsure = intent.unsure_amount(text)
    assert intent.user_amounts(text) == [] and unsure is not None and unsure.unsure == "letter"
    assert unsure.text == word and list(unsure.choices) == [Decimal(value)]


@pytest.mark.parametrize(("text", "amounts"), [
    ("заплати ковалёву 100 за аренду", ["100"]), ("заплати ковалёву 300р", ["300"]), ("кабинет 3б", []), ("оплати счёт № 1О0", []), ("договор 12-О", []), ("заплати О2 100 рублей", ["100"]),
    ("плати за А4 50 рублей", ["50"]), ("купи 100 евро", ["100"]),
])  # fmt: skip
def test_ordinary_number_is_read_as_before(text: str, amounts: list[str]) -> None:
    assert intent.user_amounts(text) == [Decimal(a) for a in amounts]
    assert intent.unsure_amount(text) is None


@pytest.mark.parametrize(("bank", "text"), [("a", "заплати связь-онлайн 1О0 за интернет"), ("b", "заплати Нить-Связь 1О0 за интернет"), ("a", "положи З00 на депозит на месяц")])
def test_letter_in_a_number_is_asked_with_a_button(stand: Stand, bank: str, text: str) -> None:
    before = stand.documents(bank)
    asked = stand.say(bank, text)
    assert asked.kind == "clarification" and asked.doc is None and stand.documents(bank) == before, asked.text
    labels = [o["label"] for o in asked.body.get("options") or []]
    assert any(",00 BYN" in x.replace(" ", " ") for x in labels), (asked.text, labels)


def test_letter_question_continues_the_payment(stand: Stand) -> None:
    asked = stand.say("a", "заплати связь-онлайн 1О0 за интернет")
    done = stand.say("a", "да, 100", session=asked.body["session_id"])
    assert done.kind == "confirmation_required" and done.doc["amount"] == "100.00", done.text
    assert "интернет" in str(done.doc), done.doc


# --- Н12: один сторож назначения ----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("raw", "kept"), [
    ("Оплата за солярку кинь", "Оплата за солярку"), ("белорусских", ""), ("рублей", ""), ("50 белорусских рублей", ""), ("срочно", ""), ("за интернет 18 BYN", "за интернет"),
    ("Оплата за интернет 18 BYN", "Оплата за интернет"), ("не аренда, а за воду", "Оплата за воду"), ("Оплата за не аренду, а воду", "Оплата за воду"), ("за воду, а не за аренду", "за воду"),
    ("Оплата за аренду и не плати", "Оплата за аренду"), ("Оплата за аренду и не плати ковалёву ничего", "Оплата за аренду"), ("кинь за солярку", "за солярку"), ("давай за доставку", "за доставку"),
])  # fmt: skip
def test_guard_of_the_purpose(raw: str, kept: str) -> None:
    assert purposes.guard(raw) == kept


@pytest.mark.parametrize("purpose", [
    "Аренда помещения по договору № 12-А от 10.01.2026 за декабрь 2026. Без НДС", "за услуги связи, договор 18 от 01.02.2026", "Оплата за пиломатериалы и лак", "Оплата по счёту № 64 от 19.11.2026 за доски",
    "Оплата за доски, в т. ч. НДС 20 % 25,00 BYN", "за уборку", "Взносы в ФСЗН за работников за ноябрь 2026", "Оплата за давальческое сырьё", "за кинопоказ", "Оплата за платиновую пластину",
])  # fmt: skip
def test_guard_keeps_a_good_purpose(purpose: str) -> None:
    assert purposes.guard(purpose) == purpose


def _purpose(reply) -> str:  # noqa: ANN001
    return str((reply.doc.get("fields") or {}).get("purpose") or "")


@pytest.mark.parametrize(("text", "kept"), [
    ("ковалёву 40 рублей за солярку кинь", "Оплата за солярку"), ("заплати ковалёву 41 рубль за солярку давай", "Оплата за солярку"), ("заплати ковалёву 42 за интернет 42 BYN", "Оплата за интернет"),
])  # fmt: skip
def test_command_is_not_a_part_of_the_purpose(stand: Stand, text: str, kept: str) -> None:
    reply = stand.say("a", text)
    assert reply.kind == "confirmation_required" and _purpose(reply) == kept, reply.doc


def test_currency_answer_keeps_the_purpose(stand: Stand) -> None:
    """Вопрос «сколько, в BYN?», ответ «50 белорусских»: валюта — не назначение, «за интернет» из первой реплики цело."""
    asked = stand.say("a", "заплати 50 российских рублей связь-онлайн за интернет")
    assert asked.kind == "clarification", asked.text
    done = stand.say("a", "50 белорусских", session=asked.body["session_id"])
    assert done.kind == "confirmation_required" and done.doc["amount"] == "50.00", done.text
    assert "белорусск" not in _purpose(done) and "интернет" in _purpose(done), done.doc


def test_pay_and_do_not_pay_is_asked(stand: Stand) -> None:
    before = stand.documents("a")
    asked = stand.say("a", "заплати ковалёву 31 рубль за аренду и не плати ковалёву ничего")
    assert asked.kind == "clarification" and stand.documents("a") == before and "не платить" in asked.text, asked.text
    done = stand.say("a", "заплатить", session=asked.body["session_id"])
    assert done.kind == "confirmation_required" and done.doc["amount"] == "31.00" and _purpose(done) == "Оплата за аренду", done.doc


def test_purpose_correction_is_guarded(stand: Stand) -> None:
    first = stand.say("a", "заплати ковалёву 43 рубля за аренду")
    second = stand.say("a", "и назначение не аренда, а за воду", session=first.body["session_id"])
    assert second.doc is not None and "воду" in _purpose(second) and "не аренда" not in _purpose(second).lower(), second.doc


# --- Н13: день и местоимение — только из предложения с просьбой ----------------------------------------------------------------------
STORY = ("слушай тут такое дело вчера звонил бухгалтер говорит надо ему что-то доплатить а я уже не помню сколько там было и вообще замотался с этими "
         "заказами короче ладно потом разберусь скажи просто сколько у меня денег")
STORY_DOTS = ("Слушай, вчера звонил бухгалтер. Говорит, надо ему что-то доплатить, а я уже не помню, сколько там было. Замотался с этими заказами. "
              "Скажи просто, сколько у меня денег.")


@pytest.mark.parametrize("text", [STORY, STORY_DOTS])
def test_day_and_pronoun_come_from_the_request(stand: Stand, text: str) -> None:
    talk = stand.say("a", "заплати Бухгалтер-Профи 41 рубль за отчёт").body["session_id"]
    reply = stand.say("a", text, session=talk)
    assert "4 870,40" in reply.text and "24.11.2026" not in reply.text, reply.text
    assert not any("Бухгалтер-Профи" in a for a in reply.assumptions), reply.assumptions


@pytest.mark.parametrize(("text", "part"), [
    (STORY, "скажи просто сколько у меня денег"), (STORY_DOTS, "Скажи просто, сколько у меня денег."), ("сколько было вчера на счёте?", "сколько было вчера на счёте?"),
    ("вчера сколько денег было", "вчера сколько денег было"), ("переведи ему 100", "переведи ему 100"),
])  # fmt: skip
def test_part_with_the_request(text: str, part: str) -> None:
    from apps.agent.core.references import asked_part

    assert asked_part(text) == part


def test_day_in_the_question_is_kept(shared: Stand) -> None:
    assert "24.11.2026" in shared.say("a", "сколько было вчера на счёте?").text


def test_pronoun_in_the_request_is_kept(stand: Stand) -> None:
    talk = stand.say("a", "заплати Бухгалтер-Профи 41 рубль за отчёт").body["session_id"]
    reply = stand.say("a", "переведи ему ещё 20 за консультацию", session=talk)
    assert reply.doc is not None and "Бухгалтер-Профи" in reply.text, reply.text


# --- Н16: придуманное назначение -----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text", ["заплати ковалёву 111", "transfer 50 rubles to kovalev", "ковалёву 111 рублей"])
def test_purpose_is_not_taken_from_the_past_silently(stand: Stand, text: str) -> None:
    before = stand.documents("a")
    reply = stand.say("a", text)
    assert reply.kind == "clarification" and reply.doc is None and stand.documents("a") == before, reply.text
    assert reply.text == texts.t("clarify.purpose.question") and "ренд" in (reply.body["options"][0]["label"]), reply.body["options"]


def test_usual_sum_takes_the_usual_purpose_without_a_future_month(stand: Stand) -> None:
    reply = stand.say("a", "заплати ковалёву 800")
    assert reply.kind == "confirmation_required" and "Аренда" in _purpose(reply), reply.text
    assert "декабрь" not in _purpose(reply) and "январь" not in _purpose(reply), _purpose(reply)
    assert any("Назначение" in a for a in reply.assumptions), reply.assumptions


@pytest.mark.parametrize("text", ["заплати ковалёву 112 как обычно", "заплати ковалёву 113 за аренду", "заплати ковалёву 114, за то же, что и раньше"])
def test_reference_to_the_past_is_enough(stand: Stand, text: str) -> None:
    reply = stand.say("a", text)
    assert reply.kind == "confirmation_required" and "ренд" in _purpose(reply), reply.text


def test_chosen_purpose_is_the_previous_one(stand: Stand) -> None:
    asked = stand.say("a", "заплати ковалёву 115")
    done = stand.say("a", "1", session=asked.body["session_id"])
    assert done.kind == "confirmation_required" and "Аренда" in _purpose(done) and "январь" not in _purpose(done), done.text


# --- С1, С17 и грамматика ------------------------------------------------------------------------------------------------------------
def test_forecast_shows_every_term(shared: Stand) -> None:
    """«мне грустно, денег нет»: показанные слагаемые сходятся с итогом."""
    import re

    reply = shared.say("a", "мне грустно, денег нет")
    # до конца месяца пять дней: привычные траты так близко не считаются; слагаемые — сегодня, приход, расход — сходятся с итогом
    whole = " ".join([reply.text, *((reply.body.get("view") or {}).get("more_text") or [])]).replace(" ", " ")
    total = re.search(r"останется (-?\d[\d ]*,\d\d) BYN", whole)
    parts = re.search(r"доступно (\d[\d ]*,\d\d) BYN.*?придёт (\d[\d ]*,\d\d) BYN, уйдёт (\d[\d ]*,\d\d) BYN", whole)
    assert total is not None and parts is not None, whole
    have, came, gone = (Decimal(x.replace(" ", "").replace(",", ".")) for x in parts.groups())
    assert have + came - gone == Decimal(total.group(1).replace(" ", "").replace(",", ".")), whole


@pytest.mark.parametrize(("raw", "good"), [
    ("Оплата за доставка мебели", "Оплата за доставку мебели"), ("за аренда", "за аренду"), ("Оплата за ремонт станка", "Оплата за ремонт станка"), ("Оплата за доставку", "Оплата за доставку"),
    ("Аренда помещения", "Аренда помещения"),
])  # fmt: skip
def test_grammar_of_the_purpose(raw: str, good: str) -> None:
    assert purposes.grammar(raw) == good


@pytest.mark.parametrize("text", [
    "подготовь платёж ковалёву 100 за аренду, но не плати без меня", "заплати ковалёву 101 за аренду, не отправляй без подписи", "заплати ковалёву 102 за аренду, не переводи пока",
])  # fmt: skip
def test_condition_is_not_a_contradiction(stand: Stand, text: str) -> None:
    from apps.agent.core import plain

    reply = stand.say("a", text)
    assert "и не платить" not in reply.text, reply.text
    assert plain.DONT_PAY_RE.search(plain.S(text))


def test_rule_about_the_balance_is_not_a_calculation(shared: Stand) -> None:
    reply = shared.say("a", "если после платежа ковалёву останется меньше 500, предупреди меня")
    assert reply.doc is None or reply.doc["type"] == "assistant_rule", reply.text
    assert "спишется" not in reply.text, reply.text


# --- проверяющий А: расчёт посреди разговора (А3, А15, А16, А21, А23, А26) ---------------------------------------------------------------
@pytest.mark.parametrize(("n", "ask"), list(enumerate((
    "скока выйдет если поменять 100 евро в рубли", "сколько будет, если продать 100 евро?", "а если 100 евро?", "какая комиссия за такую покупку?", "сколько получу, если продам 50 долларов",
))))  # fmt: skip
def test_calculation_never_touches_the_order(stand: Stand, n: int, ask: str) -> None:
    """А3 (а): вопрос-расчёт документа не создаёт и прежний не отменяет — есть документ в разговоре или нет."""
    first = stand.say("a", f"купи {51 + n} долларов")
    assert first.doc is not None and first.doc["type"] == "fx_order", first.text
    before = stand.documents("a")
    reply = stand.say("a", ask, session=first.body["session_id"])
    assert stand.documents("a") == before and reply.kind != "confirmation_required", reply.text
    kept = next(d for d in stand.apps["a"].state.core.data.documents if d.id == first.doc["id"])
    assert str(kept.status) in ("DRAFT", "AWAITING_SIGNATURE"), kept.status


@pytest.mark.parametrize(("text", "only"), [
    ("скока выйдет если поменять 100 евро в рубли", True), ("сколько будет, если продать 50 долларов", True), ("а если 100 евро?", True), ("а если на 12 месяцев?", True),
    ("поменяй 100 евро в рубли", False), ("нет, лучше продай 100 евро", False), ("хочу поменять 100 евро", False), ("исправь на 100, если можно", False), ("нет, лучше 70", False),
])  # fmt: skip
def test_what_only_counts(text: str, only: bool) -> None:
    assert intent.counts_only(text) is only


def test_correction_of_the_order_still_works(stand: Stand) -> None:
    first = stand.say("a", "купи 60 долларов")
    second = stand.say("a", "нет, лучше 70", session=first.body["session_id"])
    assert second.kind == "confirmation_required" and "70,00" in second.text.replace(" ", " "), second.text


def test_named_currency_is_never_replaced(stand: Stand) -> None:
    """А3 (б): евро ≠ доллар — заявка не создаётся, спрашиваем."""
    stand.spy.script = [ToolCall(id="m1", name="create_fx_order", arguments={"currency": "USD", "amount": "100", "side": "buy"})]
    before = stand.documents("a")
    reply = stand.say("a", "купи 100 евро")
    stand.spy.script = []
    assert stand.documents("a") == before and reply.doc is None, reply.text
    assert reply.kind == "clarification" and "евро" in reply.text and "доллары" in reply.text, reply.text


def test_waiting_order_is_mentioned_next_to_a_calculation(stand: Stand) -> None:
    """А15: «это расчёт, документа нет» при ждущей заявке — неправда."""
    first = stand.say("a", "положи 1000 на депозит на 3 месяца")
    assert first.kind == "confirmation_required", first.text
    reply = stand.say("a", "а сколько процентов набежит, если положить 2000 на 3 месяца?", session=first.body["session_id"])
    assert "документа нет" not in reply.text and f"№ {first.doc['number']}" in reply.text and "ждёт подписи" in reply.text, reply.text


def test_calculation_without_an_order_says_there_is_none(stand: Stand) -> None:
    reply = stand.say("a", "сколько процентов набежит, если положить 1000 на 3 месяца?")
    assert "документа нет" in reply.text and "ждёт подписи" not in reply.text, reply.text


def test_role_line_is_only_for_a_payee_chosen_by_role(stand: Stand) -> None:
    """А16: «не за ремонт, а за аренду шкафа» — получатель прежний, назвал его человек: приписки «аренду вы платите…» нет."""
    first = stand.say("a", "заплати Савицкому Олегу 60 рублей за ремонт")
    second = stand.say("a", "не, 70 и не за ремонт а за аренду шкафа", session=first.body["session_id"])
    assert "вы платите получателю" not in first.text + second.text, second.text


def test_certificate_language_is_said(stand: Stand) -> None:
    """А26: язык «для визы» выбран помощником — назван в ответе и предложен русский."""
    stand.spy.script = [ToolCall(id="m1", name="create_certificate_request", arguments={"kind": "certificate_balance", "language": "en"})]
    reply = stand.say("a", "нужна справка об остатке для визы")
    stand.spy.script = []
    assert reply.kind == "confirmation_required" and "английский, для визы" in reply.text and "на русском" in reply.text, reply.text


def test_certificate_language_said_by_the_person(stand: Stand) -> None:
    stand.spy.script = [ToolCall(id="m1", name="create_certificate_request", arguments={"kind": "certificate_balance", "language": "en"})]
    reply = stand.say("a", "нужна справка об остатке на английском")
    stand.spy.script = []
    assert "Нужен русский" not in reply.text and "английском" in reply.text, reply.text


def test_currency_balance_in_roubles(shared: Stand) -> None:
    """А21: остаток валютного счёта по курсу покупки банка."""
    reply = shared.say("a", "сколько у меня долларов и сколько это в рублях")
    assert "1 250,00 USD" in reply.text and "3 700,00 BYN" in reply.text and reply.doc is None, reply.text


def test_rate_question_is_not_a_balance(shared: Stand) -> None:
    assert "1 250,00 USD" not in shared.say("a", "сколько стоит доллар в рублях").text


@pytest.mark.parametrize("text", ["сколько я могу уйти в минус и сколько это будет стоить если взять 1000 на месяц", "сколько стоит овердрафт на 1000 на месяц"])
def test_cost_of_the_overdraft(shared: Stand, text: str) -> None:
    """А23: лимит, ставка и проценты за срок — считает код, это не «задачка»."""
    reply = shared.say("b", text)
    cost = (Decimal("1000") * Decimal("13.9") * 30 / Decimal(36500)).quantize(Decimal("0.01"))
    assert "Задачи решать" not in reply.text and "3 000,00" in reply.text and "13,9" in reply.text, reply.text
    assert str(cost).replace(".", ",") in reply.text and reply.doc is None, reply.text


def test_overdraft_cost_where_there_is_no_overdraft(shared: Stand) -> None:
    reply = shared.say("a", "сколько я могу уйти в минус и сколько это будет стоить если взять 1000 на месяц")
    assert "овердрафта нет" in reply.text and "Задачи решать" not in reply.text, reply.text


def test_arithmetic_is_still_arithmetic(shared: Stand) -> None:
    assert "овердрафт" not in shared.say("b", "сколько будет 5 минус 3").text.lower()


@pytest.mark.parametrize(("text", "operation"), [
    ("Добры дзень! Мне патрэбна даведка ад банка аб тым, колькі грошай зараз на маім рахунку. Калі ласка, падкажыце, як мне яе атрымаць?", "create_certificate_request"),
    ("Добры дзень! Мне трэба аплаціць узносы ў ФСЗН за маіх работнікаў. Ведаеце, колькі і да якога тэрміну? Калі ласка, падкажыце, як зрабіць гэта праз вас.", "create_budget_payment"),
    ("Привет! Нужно обменять рубли на доллары, хочу получить 50 USD по курсу банка. Сможете помочь? Ещё хотел уточнить по balance на карте, хватит ли для этого.", "create_fx_order"),
])  # fmt: skip
def test_please_in_belarusian_is_not_if(text: str, operation: str) -> None:
    """«Калі ласка» — «пожалуйста», а не «если»; просьба рядом с вопросом «хватит ли» остаётся просьбой (круги c1 и c2)."""
    assert not intent.counts_only(text) and intent.about_payment(text) is None
    assert operation in intent.allowed_drafts(text)
