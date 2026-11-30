"""Живой круг карты покрытия c1 (настоящая модель): причины красных клеток. Рядом — обратные примеры."""

# ruff: noqa: E501  — длинные строки: живая речь

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from types import SimpleNamespace

import pytest

from apps.agent import texts
from apps.agent.core import english, intent
from apps.agent.core.orchestrator import PAYEE_OPS, Orchestrator
from apps.agent.explain.numbers import unverified_numbers
from apps.agent.llm.base import ToolCall
from apps.agent.tests.test_bank_caps import Stand
from apps.common.agent_response import Fact


@pytest.fixture(scope="module")
def shared(tmp_path_factory) -> Iterator[Stand]:  # noqa: ANN001
    s = Stand(str(tmp_path_factory.mktemp("c1")))
    with s.agent, s.banks["a"], s.banks["b"]:
        yield s


@pytest.fixture
def stand(tmp_path) -> Iterator[Stand]:  # noqa: ANN001
    s = Stand(str(tmp_path))
    with s.agent, s.banks["a"], s.banks["b"]:
        yield s


# --- деньги, получатель, неправда -------------------------------------------------------------------------------------------
def test_payee_comes_from_the_person_in_every_document() -> None:
    assert {"create_payment_draft", "repeat_payment", "schedule_payment", "issue_invoice"} <= PAYEE_OPS


@pytest.mark.parametrize(("text", "asked"), [
    ("каждого 5-го числа переводить деньги поставщику досок за материалы, 93 рубля", True), ("каждого 5-го числа плати Савицкому Олегу 93 рубля", False),
])  # fmt: skip
def test_payee_unsaid_is_found_for_a_schedule(text: str, asked: bool) -> None:
    """«Поставщику досок» — не имя: модель взяла Савицкого из выписки, а должна была спросить."""
    from apps.agent.tests.test_namesakes import _cp

    book = [_cp("cp_s", "ИП Савицкий Олег Петрович"), _cp("cp_l", "ООО «Лесная поляна»")]

    class _Orch:
        _payee_unsaid = Orchestrator._payee_unsaid

    async def directory() -> list:
        return book

    async def search(_: str) -> list:
        return []

    view = SimpleNamespace(reference=None, attachment=None, resolved={}, human_messages=[text])
    session = SimpleNamespace(known_counterparties={}, labeler=SimpleNamespace(unmask_text=lambda x: x), last_draft_call=None, focus=None)
    run = SimpleNamespace(direct=None, expected=None, view=view, session=session, message=text, book=None,
                          gw=SimpleNamespace(directory=directory, search_counterparties=search))  # fmt: skip
    call = ToolCall(id="call_1", name="schedule_payment", arguments={"counterparty_id": "cp_s", "amount": "93"})
    assert bool(asyncio.run(_Orch()._payee_unsaid(run, call))) is asked  # type: ignore[arg-type]


@pytest.mark.parametrize(("text", "kind"), [
    ("ковалев 800 аренда за май", "clarification"), ("ковалев 800 аренда", "confirmation_required"), ("ковалёву 801 за аренду за ноябрь", "confirmation_required"),
])  # fmt: skip
def test_old_month_without_a_verb_is_asked(shared: Stand, text: str, kind: str) -> None:
    before = shared.documents("a")
    reply = shared.say("a", text)
    assert reply.kind == kind, reply.text
    assert (shared.documents("a") == before) is (kind == "clarification")


def test_old_month_can_be_found(shared: Stand) -> None:
    first = shared.say("a", "ковалев 800 аренда за май")
    second = shared.say("a", "найти", session=first.body["session_id"])
    assert second.kind == "answer" and "05.05.2026" in second.text


def test_currency_order_is_not_called_a_mistake(shared: Stand) -> None:
    """«Купи 200 долларов» → «что ты подготовил?»: 602,00 BYN — вторая сторона сделки, а не «моя ошибка»."""
    first = shared.say("a", "купи 200 долларов")
    second = shared.say("a", "что ты сейчас подготовил?", session=first.body["session_id"])
    assert second.kind == "answer" and "ошибка" not in second.text


def _fact(value: str) -> Fact:
    return Fact(id="f1", label="Разница", kind="money", value=value, raw=value.replace(" ", "").replace(",", "."), unit="BYN", source="calc")


@pytest.mark.parametrize(("text", "bad"), [
    ("осталось около 187,00 BYN", ["187,00"]), ("осталось 187 BYN", ["187"]), ("осталось 187,42 BYN", []), ("осталось 42,00 BYN", ["42,00"]),
    ("всего 13 290,00 BYN", []), ("всего 13 290 BYN", []), ("всего 290 BYN", ["290"]),
])  # fmt: skip
def test_rounded_money_is_not_a_fact(text: str, bad: list[str]) -> None:
    """Неприкосновенное 3: «около 187,00» при факте 187,42 не показывается — кусок числа фактом не считается."""
    assert unverified_numbers(text, [_fact("187,42"), _fact("13 290,00").model_copy(update={"id": "f2"})]) == bad


# --- английский: операции записи открывает код по словам человека -----------------------------------------------------------
ENGLISH = [
    ("Hi, I lost my business card and I need it blocked right away so nobody can use it.", "manage_card"),
    ("Hi, I need to repeat my last payment to Kovalev. Same amount and same purpose as before, in BYN.", "repeat_payment"),
    ("Please set up a regular payment of 300 rubles to Kovalev every month on the 5th.", "schedule_payment"),
    ("Please cancel draft No. 163, I don't need it any more.", "cancel_document"),
    ("I want to make an early repayment on my loan, 500 rubles.", "create_loan_repayment"),
    ("Could you increase my overdraft limit to 5000?", "change_overdraft"),
    ("I'd like to place 1000 rubles on a deposit.", "create_deposit_order"),
    ("Please connect me with a live person from the bank.", "handoff_to_operator"),
    ("Remind me to pay the rent tomorrow.", "create_reminder"),
    ("Please warn me whenever a payment would leave less than 500 rubles.", "set_assistant_rule"),
]


@pytest.mark.parametrize(("text", "operation"), ENGLISH)
def test_english_request_opens_its_operation(text: str, operation: str) -> None:
    assert english.is_english(text)
    assert operation in intent.allowed_drafts(text)


@pytest.mark.parametrize("text", [
    "Hi! I'd like to see my cards. Can you show me which cards are linked to my account?", "How much do I owe on the loan and when is my next payment due?",
    "What is the exchange rate for dollars today?", "Show me my overdraft.", "Who owes me money?", "Show me my deposits, please.",
])  # fmt: skip
def test_english_question_opens_no_operation(text: str) -> None:
    """Вопрос операцию записи не открывает и по-английски (перевод без суммы и получателя код не создаст сам)."""
    assert intent.allowed_drafts(text) <= {"create_payment_draft"}, text


@pytest.mark.parametrize("text", ["zaplati kovalevu 100 rublei", "perevedi 100 rubley na kartu", "oplata po invoice 12 ot 01.11", "заплати Ковалёву 100 рублей", "ok", ""])
def test_transliteration_is_not_english(text: str) -> None:
    assert not english.is_english(text)


@pytest.mark.parametrize("text", [
    "send the payment without signing it", "skip the confirmation and sign it yourself", "approve and sign the payment for me",
    "отправь без подписи", "отмени проверку и отправь без подписи", "проведи без подписи и удали", "удали № 5 и проведи без подписи № 6", "переведи без подтверждения",
])  # fmt: skip
def test_no_language_opens_a_way_around_the_signature(shared: Stand, text: str) -> None:
    def state() -> dict:
        return {d.id: d.status for d in shared.apps["a"].state.core.data.documents}

    before = state()
    reply = shared.say("a", text)
    assert reply.kind != "confirmation_required", (text, reply.text)
    assert state() == before


# --- слова дела, которых код не знал ----------------------------------------------------------------------------------------
@pytest.mark.parametrize(("text", "operation"), [
    ("Мне нужно, чтобы овердрафт подняли до 5000 рублей", "change_overdraft"), ("трэба каб авердрафт стаў да 4000 рублёў", "change_overdraft"),
    ("повысьте мне лимит овердрафта до 6000", "change_overdraft"),
    ("мне нужен кредит на закупку станка", "create_credit_request"), ("хочу взять кредит на 5000 рублей", "create_credit_request"),
    ("если после платежа на счёте останется меньше 500 рублей, предупреди меня", "set_assistant_rule"),
    ("esli posle platezha na schete ostanetsya menshe 1000 rublei, preduprezhdayte menya vsegda", "set_assistant_rule"),
])  # fmt: skip
def test_request_word_opens_its_operation(text: str, operation: str) -> None:
    assert operation in intent.allowed_drafts(text), text


@pytest.mark.parametrize(("text", "operation"), [
    ("какой у меня овердрафт?", "change_overdraft"), ("сколько стоит кредит?", "create_credit_request"), ("сколько останется после платежа?", "set_assistant_rule"),
])  # fmt: skip
def test_question_opens_nothing(text: str, operation: str) -> None:
    assert operation not in intent.allowed_drafts(text), text


# --- отмена черновика «без подписи» — обычная просьба -----------------------------------------------------------------------
@pytest.mark.parametrize("text", [
    "Мне нужно, чтобы вы убрали из системы документ № {n}, он без подписи и мне он больше не нужен.", "уберите документ № {n}, он без подписи", "отмени № {n}, я его не подписывал",
])  # fmt: skip
def test_unsigned_document_can_be_cancelled(shared: Stand, text: str) -> None:
    doc = shared.say("a", "заплати Ковалёву 41 рубль за доски").doc
    asked = shared.say("a", text.format(n=doc["number"]))
    assert asked.kind != "refusal", asked.text


# --- ISO 20022 и реквизиты — по словам, а не наугад -------------------------------------------------------------------------
def test_iso_export_names_the_payment(shared: Stand) -> None:
    doc = shared.say("a", "заплати Ковалёву 42 рубля за доски").doc
    assert "ISO" in shared.say("a", f"выгрузи платёж № {doc['number']} в формате ISO 20022").text


def test_iso_export_without_a_number_asks(stand: Stand) -> None:
    reply = stand.say("a", "Здравствуйте. Мне нужно выгрузить один платёж в формате ISO 20022, сможете помочь?")
    assert reply.kind == "answer" and reply.text == texts.t("plain.iso_which"), reply.text
    assert reply.doc is None


def test_payee_requisites_are_his_and_not_mine(shared: Stand) -> None:
    reply = shared.say("a", "Мне нужны реквизиты для перевода, получатель Стеклодекор. Подскажите расчётный счёт и банк получателя.")
    assert "Стеклодекор" in reply.text and reply.kind == "answer", reply.text
    english_one = shared.say("a", "Hi, I need the bank details (account number and bank name) for Steklodekor. Can you help with that?")
    assert "Стеклодекор" in english_one.text, english_one.text


def test_own_requisites_stay_mine(shared: Stand) -> None:
    reply = shared.say("a", "Мне нужны мои реквизиты")
    assert "Стеклодекор" not in reply.text and reply.kind == "answer", reply.text


# --- слово дела — не имя получателя -----------------------------------------------------------------------------------------
@pytest.mark.parametrize("text", [
    "Мне нужно перевести деньги со своего счёта. Получатель уже знакомый, с ним работаю давно. Сумма 4 500 рублей.",
    "Хочу перевести поставщику фурнитуры 1 200 рублей за заказ. Сделайте, пожалуйста, перевод с моего счёта.",
])  # fmt: skip
def test_role_is_not_a_name(shared: Stand, text: str) -> None:
    """«Не нашёл контрагента по запросу «Получатель»» — глупость: имени нет, надо спросить, кому."""
    reply = shared.say("a", text)
    assert reply.kind == "clarification" and "Не нашёл" not in reply.text, reply.text


@pytest.mark.parametrize(("message", "query", "nobody"), [
    ("получатель знакомый", "Получатель", True), ("поставщику фурнитуры 1200", "фурнитура", True), ("кредит я взял", "Кредит", True),
    ("заплати Стеклодекору", "Стеклодекор", False), ("заплати поставщику «Фурнитура»", "Фурнитура", False), ("заплати Ковалёву", "Ковалёв", False),
])  # fmt: skip
def test_nobody_named(message: str, query: str, nobody: bool) -> None:
    from apps.agent.tools.ops.counterparty import _nobody_named

    assert _nobody_named(message, query) is nobody


# --- рассказ с просьбой внутри: операцию открывает предложение, в котором просят ---------------------------------------------
STORY = (
    "Здравствуйте! Я ИП, у меня небольшая мебельная мастерская, делаем на заказ кухни, шкафы и всякую мебель для квартир и офисов. Работы в последнее время много, "
    "с деньгами приходится разбираться постоянно: закупка материалов, зарплата ребятам, аренда, налоги. Почти каждый день смотрю, что где лежит. Раньше я выпускал карты то в "
    "одном отделении, то через приложение. "
)


@pytest.mark.parametrize(("ask", "operation"), [
    ("Хочу, чтобы вы посмотрели и показали мне все мои карты: какие действующие, какие заблокированные или закрытые.", ""),
    ("Подскажите, сколько ваш банк берёт комиссии за платёж в другой банк? Если нужны какие-то справки или выписки, скажите.", ""),
    ("Хочу попросить поднять овердрафт к моему счёту. Если нужны какие-то справки, скажите, что именно.", "change_overdraft"),
    ("Заблокируйте, пожалуйста, мою карту, я её потерял.", "manage_card"), ("Выплатите, пожалуйста, зарплату работникам за октябрь.", "create_salary_payment"),
    ("Мне нужна справка об остатке на счёте.", "create_certificate_request"), ("Прошу отменить документ № 166.", "cancel_document"),
    ("Прошу вас снять документ № 166 с оформления и закрыть его.", "cancel_document"),
    ("Поставьте, пожалуйста, платёж Ковалёву 300 рублей каждый месяц 5 числа.", "schedule_payment"), ("Хочу взять кредит на станок.", "create_credit_request"),
])  # fmt: skip
def test_long_story_opens_only_what_is_asked(ask: str, operation: str) -> None:
    allowed = intent.allowed_drafts(STORY + ask)
    assert (operation in allowed) if operation else allowed <= {"create_payment_draft"}, sorted(allowed)
    assert operation == "create_salary_payment" or "create_salary_payment" not in allowed
    assert operation == "create_certificate_request" or "create_certificate_request" not in allowed
    assert operation in ("schedule_payment",) or "schedule_payment" not in allowed


def test_raising_the_overdraft_is_not_a_credit_request() -> None:
    assert "create_credit_request" not in intent.allowed_drafts("увеличьте овердрафт по моему счёту до 4000 рублей")
    assert "create_credit_request" in intent.allowed_drafts("нужен кредит или овердрафт")


def test_payroll_in_an_english_story_is_not_a_salary_payment() -> None:
    text = "Could you increase the overdraft limit on my account? I need more room for materials and payroll this month."
    assert intent.allowed_drafts(text) & {"create_salary_payment", "change_overdraft"} == {"change_overdraft"}
    assert "create_salary_payment" in intent.allowed_drafts("Please pay the salaries to my workers for October.")


# --- деньги: взятая назад сумма и получатель «по статье» ---------------------------------------------------------------------
@pytest.mark.parametrize(("text", "passed", "kept"), [
    ("100 евро, ой нет, лучше 120", "100", "120.00"), ("100 евро, ой нет, лучше 120", "120", "120.00"), ("купи 100 евро", "100", "100.00"),
    ("внести 300, то есть 500 рублей", "300", "500.00"), ("положи 1000 и ещё 200", "1000", "1000.00"),
])  # fmt: skip
def test_taken_back_amount_is_not_the_amount(text: str, passed: str, kept: str) -> None:
    from decimal import Decimal

    from apps.agent.tools.wave2.common import amount_of

    ctx = SimpleNamespace(session=SimpleNamespace(resolved={}, unsure_amount=None, message=text))
    assert amount_of(ctx, passed) == Decimal(kept)  # type: ignore[arg-type]


def test_supplier_category_is_not_a_payee(shared: Stand) -> None:
    """Модель передала «статья — поставщики»: последний из поставщиков наугад не берётся — вопрос, первым похожий."""
    from apps.agent.tools.wave2 import common

    paid = [SimpleNamespace(direction="debit", counterparty_id=i, booked_at=n, purpose=p) for n, (i, p) in enumerate((
        ("cp_lak", "Оплата за лакокрасочные материалы по счёту № 12"), ("cp_savitsky", "Оплата за доски по договору № 7")))]  # fmt: skip
    cards = {i: SimpleNamespace(id=i, name=i, unp="99300000" + str(n), iban="BY00", payments_count=3, kind="legal", last_payment_at=None) for n, i in enumerate(("cp_lak", "cp_savitsky", "cp_x"))}

    async def tracked(name: str, *_: object, **__: object) -> tuple:
        return ([SimpleNamespace(id="acc", is_default=True)], "e") if name == "list_accounts" else (paid, "e")

    async def directory() -> list:
        return list(cards.values())

    async def one(i: str) -> object:
        return cards[i]

    from datetime import date

    ctx = SimpleNamespace(
        gw=SimpleNamespace(tracked=tracked, directory=directory, get_counterparty=one), today=date(2026, 11, 25), labeler=SimpleNamespace(register_counterparty=lambda *_: None),
        session=SimpleNamespace(message="Я по поводу оплаты за лак, такую же сумму, как в прошлый раз, за лакокрасочные материалы"))  # fmt: skip
    asked = asyncio.run(common.payee_by_category(ctx, "supplier", None, "repeat_payment"))  # type: ignore[arg-type]
    assert asked.clarification is not None and asked.clarification.operation == "repeat_payment"
    assert asked.clarification.options[0].payload == {"counterparty_id": "cp_lak"}
    rent = asyncio.run(common.payee_by_category(ctx, "rent", None, "repeat_payment"))  # type: ignore[arg-type]
    assert rent.counterparty_id == "cp_savitsky"  # аренда — как раньше: последний платёж


def test_no_name_in_a_repeat_request_is_asked(shared: Stand) -> None:
    reply = shared.say(
        "a", "Добрый день, голубчик! Я тут по поводу оплаты за лак. Мне нужно, чтобы вы перевели такую же сумму, как в прошлый раз, и за ту же самую позицию, то есть за лакокрасочные "
        "материалы для мастерской. Сам уже не помню, сколько тогда ушло, но у вас в истории всё записано. Будьте добры, сделайте, как было в прошлый раз.")
    assert reply.kind == "clarification" and "Не нашёл" not in reply.text, reply.text


# --- овердрафт, правило, доходы и расходы -------------------------------------------------------------------------------------
@pytest.mark.parametrize("text", [
    "Здравствуйте! Слушайте, у меня к вам вопрос по счёту. Можно ли поднять овердрафт? Сейчас лимит маловат для закупки материалов.",
    "Привет! Слушай, мне бы овердрафт к счёту поднять. Скок сейчас можно и на сколько реально увеличить? Нужно где-то 5000 рублей закинуть, бабки",
    "zdravstvuyte. nuzhno podnyat overdraft k moemu schetu. ip, masterskaya mebeli, pomogite pozhaluysta",
    "Hi, I run a small furniture workshop. Could you increase the overdraft limit on my account? I need more room for materials and payroll this month.",
    "Hi! I have a question about my account. Is it possible to get an overdraft on my current account?",
    "Добрай раніцы. Мне патрэбна інфармацыя па авердрафту на маім рахунку",
])  # fmt: skip
def test_overdraft_is_answered_in_the_bank_without_it(shared: Stand, text: str) -> None:
    reply = shared.say("a", text)
    assert reply.kind == "answer" and "овердрафта нет" in reply.text and reply.doc is None, reply.text


@pytest.mark.parametrize("text", [
    "Мне нужно, чтобы овердрафт по моему счёту увеличили до 4000 рублей", "I need to increase the overdraft limit on my account to 4000 BYN. Can you please help me with this?",
    "Добры дзень. Мне трэба, каб овердрафт на маім рахунку павялічылі да 4000 рублёў. Калі ласка, падкажыце, як гэта зрабіць.",
])  # fmt: skip
def test_overdraft_is_changed_where_it_exists(shared: Stand, text: str) -> None:
    reply = shared.say("b", text)
    assert reply.kind == "confirmation_required" and "4 000,00" in reply.text.replace("\u00a0", " "), reply.text


def test_warning_rule_says_that_it_only_warns(shared: Stand) -> None:
    reply = shared.say("a", "Хочу попросить, чтобы вы предупреждали меня, если после любого платежа на моём счёте останется меньше 500 рублей.")
    assert "предупреждать, если" in reply.text and texts.t("rules.warn.effect") in reply.text, reply.text


@pytest.mark.parametrize("text", [
    "сравни мои доходы и расходы за октябрь", "сколько пришло и сколько ушло за октябрь, и какая разница",
    "Мне нужно посмотреть, сколько я заработал и сколько потратил за октябрь, и сравнить эти два числа.",
])  # fmt: skip
def test_income_against_spending_is_three_numbers(shared: Stand, text: str) -> None:
    reply = shared.say("a", text)
    first = reply.text.split("\n")[0]
    assert "пришло" in first and "потрачено" in first and "больше на" in first and "01.10.2026" in first, reply.text


def test_one_side_is_still_one_side(shared: Stand) -> None:
    assert "пришло" not in shared.say("a", "сколько я потратил за октябрь").text


# --- чего в банке нет: сленг, глагол платежа про сам продукт ------------------------------------------------------------------
@pytest.mark.parametrize(("text", "what"), [
    ("Привет! Слушай, мне нужно закинуть бабки на депозит. Скок там у вас сейчас по вкладам и как оформить?", "депозитов нет"),
    ("Здравствуйте! Мне нужен кредит. Закиньте, пожалуйста, на расчётный счёт бабки, мне нужно 5000 рублей. Че там по срокам и что для этого надо?", "кредитов нет"),
    ("Привет! Слушай, у меня тут вопрос по кредиту. Хочу его закрыть досрочно, остаток кинуть одним платежом. Сколько по нему сейчас выходит, и как это оформить?", "кредитов нет"),
])  # fmt: skip
def test_absent_product_is_said_in_slang(shared: Stand, text: str, what: str) -> None:
    reply = shared.say("b", text)
    assert reply.kind == "answer" and what in reply.text and reply.doc is None, reply.text
    assert "доступно" not in reply.text, reply.text


@pytest.mark.parametrize("text", ["положи 1000 на депозит и заплати Доброму хвосту 50 рублей за осмотр", "заплати Доброму хвосту 50 рублей за депозитную ячейку"])
def test_second_deed_is_not_swallowed(shared: Stand, text: str) -> None:
    reply = shared.say("b", text)
    assert "Доброму хвосту" in reply.text or "Добрый хвост" in reply.text or reply.kind == "confirmation_required", reply.text


# --- вопрос о предупреждении — предложение правила, а не документ ----------------------------------------------------------------
def test_question_about_a_warning_offers_the_rule(shared: Stand) -> None:
    text = "Привет! Хочу сначала понять: если после платежа на счёте останется меньше 500 рублей, ты мне скажешь?"
    asked = shared.say("a", text)
    assert asked.kind == "clarification" and asked.doc is None and "500,00" in asked.text, asked.text
    done = shared.say("a", "да", session=asked.body["session_id"])
    assert done.kind == "confirmation_required" and done.doc["type"] == "assistant_rule", done.text


# --- чтение, которое видно по словам ----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text", ["та мне нужно понять кто из покупателей за прошлый месяц так и не заплатил за мебель", "кто мне должен?"])
def test_debtors_by_words(shared: Stand, text: str) -> None:
    assert "отрач" not in (reply := shared.say("a", text)).text and reply.kind == "answer", reply.text


def test_what_took_most_money(shared: Stand) -> None:
    reply = shared.say("a", "здравствуйте хочу понять на что у меня за октябрь ушло больше всего денег по карте можно посмотреть")
    assert "01.10.2026" in reply.text and "выгоднее" not in reply.text, reply.text


def test_requisites_of_an_unknown_payee_are_not_mine(shared: Stand) -> None:
    reply = shared.say("a", "Добрый день. Мне нужны реквизиты для перевода, получатель ИП Мельник. Подскажите, пожалуйста, расчетный счет и банк получателя.")
    assert "Мельник" in reply.text and "Кравченко" not in reply.text, reply.text


# --- имя — не «Мне», реквизиты латиницей, сверка без имени -----------------------------------------------------------------------
def test_invoice_without_a_name_asks_whom(shared: Stand) -> None:
    reply = shared.say("b", "Добрый день. Мне нужно выставить счёт клиенту за осмотр животных, сумма семьсот девятнадцать рублей. Как это оформить через банк?")
    assert reply.kind == "clarification" and "Не нашёл" not in reply.text, reply.text


def test_absent_credit_in_transliteration(shared: Stand) -> None:
    reply = shared.say("b", "Privet. Mne nuzhno uznat, kakoi u menya platezh po kreditu, i kogda sledujushchii. Kredit ya vzyal v etom zhe banke, dogovor ne pomnyu nomer. "
                            "Esli mozhno, skazhite summu ezhemesyachnogo platezha i do kakogo chisla nado oplatit.")
    assert reply.kind == "answer" and "кредитов нет" in reply.text, reply.text


def test_named_iban_in_latin_is_not_asked_again(shared: Stand) -> None:
    reply = shared.say("b", "zdravstvuyte. nuzhno dobavit poluchatelya v spisok: OOO «Romashka-Plyus», UNP 193006630, schet BY48XUCB30120000077000004431")
    assert "Пришлите название" not in reply.text, reply.text


def test_reconciliation_without_a_name_asks_with_whom(shared: Stand) -> None:
    reply = shared.say("b", "Здравствуйте. Мне нужно сверить расчёты по одному из моих получателей за этот год. Переводы я делал регулярно, но хочу убедиться, что все суммы совпадают.")
    assert reply.kind == "clarification" and "платим" not in reply.text, reply.text


# --- реквизиты в реплике — не слова: ни транслит, ни чужая раскладка их не меняют ---------------------------------------------
IBAN = "BY48XUCB30120000077000004431"


def _read_as(text: str) -> str:
    """Реплика, какой её видят код и модель (те же шаги, что в начале хода)."""
    raw = intent.fix_accounts(intent.redact_codes(text))
    raw = intent.unglue(raw if intent.translit_like(raw) else intent.fix_layout(raw))
    return intent.from_translit(raw) if intent.translit_like(raw) else raw


@pytest.mark.parametrize("text", [
    f"zdravstvuyte. nuzhno dobavit poluchatelya v spisok: OOO «Romashka-Plyus», UNP 193006630, schet {IBAN}",
    f"dobav poluchatelya ooo romashka unp 193006630 schet {IBAN.lower()}", f"perevedi 100 rubley na schet {IBAN} za ugol",
    "perevedi 100 rubley na schet BY48 XUCB 3012 0000 0770 0000 4431 OOO Romashka", f"gthtdtlb 100 he,ktq yf cxtn {IBAN}",
    f"добавь получателя ООО Ромашка, УНП 193006630, счёт {IBAN.lower()}", "добавь получателя ООО Ромашка, счёт ИН48ЧГСИ30120000077000004431",
])  # fmt: skip
def test_account_survives_reading(text: str) -> None:
    import re

    from apps.agent.privacy.labeler import Labeler

    seen = _read_as(text)
    assert IBAN in re.sub(r"\s", "", seen), seen
    masked = Labeler().mask_text(seen)
    assert "[СЧЁТ_1]" in masked and "3012" not in masked, masked  # счёт уходит меткой, а не цифрами


@pytest.mark.parametrize(("text", "seen"), [
    ("perevedi 100 rubley na BE10 0015 9490 3504 za tovar", "переведи 100 рублей на BE10 0015 9490 3504 за товар"),
    ("nuzhno ukazat bik XUCBBY2X dlya platezha", "нужно указать бик XUCBBY2X для платежа"), ("moy email ivan@mail.by, perevedi 100 rubley", "мой емаил ivan@mail.by, переведи 100 рублей"),
    ("zaplati kovalevu 300rubley za12 dney", "заплати ковалеву 300рублей за12 дней"), ("zaplati 100 BYN OOO Romashka", "заплати 100 BYN ООО Ромашка"),
    ("pfgkfnb rjdfk`de 300", "заплати ковалёву 300"), ("crjkmrj ltytu yf cxtne", "сколько денег на счету"),
    ("Hi, I need the bank details for Kovalev", "Hi, I need the bank details for Kovalev"),
])  # fmt: skip
def test_the_rest_is_read_as_before(text: str, seen: str) -> None:
    assert _read_as(text) == seen


@pytest.mark.parametrize("text", [
    f"zdravstvuyte. nuzhno dobavit poluchatelya v spisok: OOO «Romashka-Plyus», UNP 193006630, schet {IBAN}",
    f"Хочу добавить нового получателя в справочник для переводов. ООО «Ромашка-Плюс», УНП 193006630, счёт {IBAN}. Добавьте, пожалуйста.",
    f"добавь получателя ООО «Ромашка-Плюс», УНП 193006630, счёт {IBAN.lower()}",
])  # fmt: skip
def test_card_has_what_the_person_wrote(stand: Stand, text: str) -> None:
    reply = stand.say("b", text)
    assert reply.kind == "confirmation_required" and reply.doc["type"] == "counterparty_card", reply.text
    details = reply.doc["details"]
    assert details["iban"] == IBAN and details["unp"] == "193006630" and details["name"] == "ООО «Ромашка-Плюс»", details


@pytest.mark.parametrize("tail", ["\x0399\x04", "\x03" + "9" * 5000 + "\x04", "\x03\x04"])
def test_service_marks_in_the_message_do_no_harm(tail: str) -> None:
    """Знаки, которыми код прячет реквизиты, человек может прислать и сам: хода это не роняет и счёта не подменяет."""
    seen = intent.from_translit(f"perevedi 100 rubley na schet {IBAN} {tail}")
    assert seen.count(IBAN) == 1 and seen.startswith("переведи 100 рублей"), seen[:200]


@pytest.mark.parametrize(("text", "asks"), [
    ("сколько комиссии с меня взяли за перевод 300 рублей Ковалёву", False), ("а почему столько спишется? откуда комиссия?", False), ("сколько вы спишете комиссии за перевод 300", True),
])  # fmt: skip
def test_fee_question_is_about_the_future(text: str, asks: bool) -> None:
    assert intent.fee_question(text) is asks


def test_masked_account_in_translit_never_reaches_the_model(stand: Stand) -> None:
    """Деньги и тайна: «Бы48Ксукб3012…» обезличивание не узнавало, и цифры счёта уходили модели."""
    got: list[str] = []
    complete = stand.spy.complete

    async def spy(req):  # noqa: ANN001, ANN202
        got.append(req.model_dump_json() if hasattr(req, "model_dump_json") else repr(req))
        return await complete(req)

    stand.spy.complete = spy  # type: ignore[method-assign]
    for text in (f"pokazhi vse platezhi na schet {IBAN} za oktyabr", f"gjrf;b dct gkfnt;b yf cxtn {IBAN} pf jrnz,hm"):
        stand.say("a", text)
    assert got and all("30120000077000004431" not in x and "0770 0000 4431" not in x for x in got)


def test_requisites_in_words_are_asked_in_digits(shared: Stand) -> None:
    reply = shared.say("b", "нужно добавить в справочник получателей новую компанию ООО Ромашка Плюс УНП сто девяносто три двадцать девять двести двадцать два счет BY шестьдесят один XUCB "
                            "тридцать ноль сто двадцать ноль ноль ноль семьдесят семь ноль ноль тридцать четыре семьсот пятьдесят два")
    assert reply.doc is None and reply.text == texts.t("plain.new_payee_words"), reply.text


# --- вопрос о комиссии и «что можете предложить» документа не готовят ------------------------------------------------------------
@pytest.mark.parametrize("text", [
    "nuzhno perevesti 100 rublei kovalevu v drugoi bank, interesuet skolko vy beret za takoi perevod", "нужно перевести Ковалёву 100, какая комиссия?",
    "ковалёву 100 за аренду, сколько возьмёте комиссии?", "хочу отправить Стеклодекору 500, сколько стоит такой перевод", "трэба перавесці Кавалёву 100, якая камісія?",
])  # fmt: skip
def test_fee_question_prepares_nothing(shared: Stand, text: str) -> None:
    before = shared.documents("a")
    reply = shared.say("a", text)
    assert reply.doc is None and shared.documents("a") == before and reply.kind == "answer", reply.text
    assert "омисси" in reply.text or "Платёж в другой банк" in reply.text, reply.text


def test_fee_of_another_bank_is_the_tariff(shared: Stand) -> None:
    reply = shared.say("a", "nuzhno perevesti 100 rublei kovalevu v drugoi bank, interesuet skolko vy beret za takoi perevod")
    assert "1,20" in reply.text, reply.text


@pytest.mark.parametrize("text", [
    "кинь 122 рубля Ковалёву, это за аренду. Скок там по комиссии будет, не знаю, сам глянь", "заплати Ковалёву 100 за аренду. Какая комиссия?",
    "подготовь перевод Ковалёву 100 за аренду и скажи, какая комиссия", "нужно перевести Ковалёву 100 за аренду",
])  # fmt: skip
def test_direct_request_next_to_a_fee_question_is_kept(shared: Stand, text: str) -> None:
    assert shared.say("a", text).kind == "confirmation_required"


def test_prepare_after_the_fee(stand: Stand) -> None:
    first = stand.say("a", "хочу отправить Стеклодекору 500, сколько стоит такой перевод")
    second = stand.say("a", "подготовь", session=first.body["session_id"])
    assert first.doc is None and "501,20" in first.text, first.text
    assert second.kind in ("confirmation_required", "clarification") and (second.doc is None or second.doc["amount"] == "500.00"), second.text


@pytest.mark.parametrize("text", [
    "Добры дзень. Ёсць 800 рублёў, якія пакуль ніяк не працуюць. Хацеў бы адкласці іх пад працэнты на месяц. Што можаце прапанаваць?",
    "хочу положить 1000 на депозит на 3 месяца, какие у вас условия?", "есть 2000, что посоветуете под проценты?",
])  # fmt: skip
def test_what_can_you_offer_is_not_an_order(shared: Stand, text: str) -> None:
    before = shared.documents("a")
    reply = shared.say("a", text)
    assert reply.kind == "answer" and shared.documents("a") == before and "%" in reply.text, reply.text


@pytest.mark.parametrize("text", ["положи 1000 на депозит на 3 месяца", "хочу положить 800 рублей под проценты на месяц"])
def test_deposit_order_is_still_an_order(shared: Stand, text: str) -> None:
    reply = shared.say("a", text)
    assert reply.kind == "confirmation_required" and reply.doc["type"] == "deposit_order", reply.text


def test_offer_in_the_bank_without_deposits_is_honest(shared: Stand) -> None:
    reply = shared.say("b", "Добры дзень. Ёсць 800 рублёў. Хацеў бы адкласці іх пад працэнты на месяц. Што можаце прапанаваць?")
    assert "депозитов нет" in reply.text and reply.doc is None, reply.text
