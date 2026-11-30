"""Причины кругов 9–10 и голосовой диктовки (docs/19): правила, которые понимает код, — без банка и модели.

Рядом с каждым правилом — обратные примеры: похожие слова, где так делать нельзя.
"""

# ruff: noqa: E501  — длинные строки: живая речь

from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest

from apps.agent.core import corrections, dialog, expected, intent, payees, takeback, wishes
from apps.agent.tools.wave2 import reminder
from apps.common.agent_response import Option
from apps.common.bank import Counterparty

TODAY = date(2026, 11, 25)
D = Decimal


def _cp(cid: str, name: str, unp: str) -> Counterparty:
    return Counterparty(id=cid, name=name, unp=unp, iban="BY00TEST30120000000000000000", bic="TESTBY2X", bank_name="Банк")


STROY, STROYPROM = _cp("s1", "ООО «Стройдрев»", "993000036"), _cp("s2", "ООО «СтройДревПром»", "993000049")
OFFICE, SVYAZ = _cp("o1", "ЧУП «Офис-Мастер»", "993000156"), _cp("v1", "ООО «Связь-Онлайн»", "993000102")
KOVALEV = _cp("k1", "ИП Ковалёв Сергей Михайлович", "993000023")


def _run(text: str, **extra: Any) -> Any:
    clean, _ = intent.normalize_money(intent.unglue(text))
    view = SimpleNamespace(attachment=None, unsure_amount=None)
    run = SimpleNamespace(message=clean, raw_message=text, allowed_drafts=intent.allowed_drafts(clean), qa=[], scam_said=False, view=view)
    run.session = SimpleNamespace(last_read_op=None)
    run.resume_call, run.turn = None, 1
    for k, v in extra.items():
        setattr(run, k, v)
    return run


# --- обмен валюты ----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("text", "side"), [
    ("купи 100 долларов", "buy"),
    ("хочу продать 100 долларов, курс какой", "sell"),
    ("поменять 100 долларов на рубли", "sell"),
    ("мне бы рубли поменять на евро, пятьдесят евро нужно", "buy"),
    ("поменять рубли на доллары значит 50 долларов сумма в белорусских рублях у меня есть", "buy"),
    ("нужны рубли, есть 100 долларов, обменяйте", "sell"),
    ("ОТДАЮ 300 ДОЛЛАРОВ, ХОЧУ ПОЛУЧИТЬ РУБЛИ ПО КУРСУ БАНКА", "sell"),
    ("обмен 150 евро рубли есть", "buy"),
    ("купи долларов на 500 рублей", "buy"),
    ("продай долларов на 500 рублей", "sell"),
    ("прадай 100 даляраў", "sell"),
    ("Хачу купіць 100 еўра па курсе банка", "buy"),
    # «купить» относится к материалам, а меняют доллары на рубли
    ("поменять доллары на рубли, чтобы купить материалы, 100 долларов", "sell"),
    # «курс продажи» — не просьба продать
    ("какой курс продажи, возьму 100 долларов", "buy"),
    ("Поменяй 500 баксов", None),
])  # fmt: skip
def test_fx_side_is_taken_from_words(text: str, side: str | None) -> None:
    assert expected.fx_side(text) == side


@pytest.mark.parametrize(("text", "byn", "foreign"), [
    ("поменять 300 BYN на доллары", D("300"), None),
    ("купи на 500 BYN долларов", D("500"), None),
    ("купи долларов на 500 BYN", D("500"), None),
    ("купи 100 долларов", None, (D("100"), "USD")),
    ("по 3 рубля один доллар… возьму 50 долларов", None, (D("50"), "USD")),
    ("поменять рубли на 50 евро", None, (D("50"), "EUR")),
    ("продай 100 даляраў", None, (D("100"), "USD")),
])  # fmt: skip
def test_fx_amount_in_roubles_is_not_dollars(text: str, byn: Decimal | None, foreign: tuple[Decimal, str] | None) -> None:
    assert expected.fx_byn(text) == byn
    assert expected.fx_amount(text) == foreign


@pytest.mark.parametrize(("text", "now", "want"), [
    ("нет, продать", "buy", "sell"),
    ("не купить, а продать", "buy", "sell"),
    ("наоборот", "sell", "buy"),
    ("нет, купить", "buy", None),  # и так покупка
    ("продать 200 долларов", "buy", None),  # новая просьба с суммой — не поправка
    ("а почему не продать?", "buy", None),
])  # fmt: skip
def test_side_fix(text: str, now: str, want: str | None) -> None:
    assert corrections.side_fix(text, now) == want


# --- диктовка ----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("text", "said"), [
    ("переведи переведи лак краске триста триста рублей за лак", [D("300")]),
    ("переведи двести сорок пять двести сорок пять рублей белмебель торгу", [D("245")]),
    ("пром снаб комплект три девятьсот восемьдесят по счёту оплати", [D("3980")]),
    ("две пятьсот переведи стройдревпрому", [D("2500")]),
    ("техно инструмент тысяча сто двадцать за дрель перевод сделай", [D("1120")]),
    ("заплати ковалёву э восемьсот нет девятьсот за аренду", [D("900")]),
    ("переведи шестьдесят четыре девяносто", [D("64.90")]),
    # обратное: штуки и номера — не тысячи
    ("переведи за три двери двести рублей", [D("200")]),
    ("номер три двести рублей оплати", [D("200")]),
])  # fmt: skip
def test_dictated_amounts(text: str, said: list[Decimal]) -> None:
    clean, _ = intent.normalize_money(intent.unglue(text))
    assert takeback.amounts(clean) == said


def test_repeats_of_small_numbers_are_kept() -> None:
    # «двадцать двадцать» бывает рублями и копейками: повтором не считаем
    assert "двадцать двадцать" in intent.unglue("переведи двадцать двадцать")
    assert intent.unglue("э переведи эм ковалёву").strip() == "переведи ковалёву"
    assert intent.unglue("этому ковалёву") == "этому ковалёву"


def test_wait_is_not_weather() -> None:
    assert intent.precheck("отправь ковалёву нет погоди савицкому олегу сто семьдесят за доставку").refusal is None
    assert intent.precheck("какая сегодня погода").refusal == "out_of_scope"


# --- вопрос о прежнем платеже ----------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("text", "asks"), [
    ("платёж лаккраска 640 не прошёл почему", True),
    ("Вчера пытался оплатить ЛакКраске 640 рублей с карты, но платёж не прошёл. Можете посмотреть почему?", True),
    ("Учора спрабаваў заплаціць ЛакКраске 640 рублёў, а плацёж не прайшоў. Можаце паглядзець, чаму банк яго не прыняў?", True),
    ("платёж лаккраске не прошёл, отправь ещё раз 640 рублей", False),
    ("вчера не прошёл платёж, поэтому переведи лаккраске 640 рублей за лак", False),
    ("у меня завис неподписанный платёж, он мне не нужен, отмените", False),
    ("переведи лаккраске 640 рублей", False),
])  # fmt: skip
def test_question_about_failed_payment(text: str, asks: bool) -> None:
    assert expected.asks_why_failed(intent.spoken(text)) is asks
    run = _run(text)
    expected.withhold(run)
    if asks:
        assert "create_payment_draft" not in run.allowed_drafts


# --- показ списка и создание -----------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("text", "op"), [
    ("какие у меня напоминания", "create_reminder"),
    ("какие правила стоят", "set_assistant_rule"),
    ("что у меня на автоплатеже", "schedule_payment"),
    ("какие шаблоны есть", "repeat_payment"),
    ("какие счета я выставил", "issue_invoice"),
    ("поставь напоминание на завтра позвонить бухгалтеру", None),
    ("заплати ковалёву по шаблону 300 рублей", None),
])  # fmt: skip
def test_list_question_shows_and_never_creates(text: str, op: str | None) -> None:
    run = _run(text)
    call = expected.list_question(run)
    assert (call.name if call else None) == op
    assert call is None or expected.only_shows(call)


def test_list_only_rights_are_by_action() -> None:
    run = _run("какие у меня напоминания")
    expected.withhold(run)
    assert "create_reminder" not in run.allowed_drafts
    assert "create_reminder" in run.list_only
    create = expected._call(run, "create_reminder", {"action": "create"})
    assert not expected.only_shows(create)


# --- напоминания ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("text", "day"), [
    ("бухгалтер просила не забыть про взносы, напомните мне завтра", date(2026, 11, 26)),
    ("чтобы не забыть оплатить налог, напомни 5-го", date(2026, 12, 5)),
    ("напомни 25-го про налог", date(2026, 12, 25)),
    ("напомни в пятницу про налог", date(2026, 11, 27)),
    ("напомни за три дня до налога", None),
    ("напомни про налог до 7 декабря", None),
    ("завтра переведи ковалёву 300, и напомни про налог", None),  # «завтра» — о переводе
])  # fmt: skip
def test_reminder_day_is_the_one_person_named(text: str, day: date | None) -> None:
    assert reminder.own_day(text, TODAY) == day


@pytest.mark.parametrize(("text", "opens"), [
    ("Жена тоже напоминала, чтоб не забыть. Переведи лаккраске 47 рублей", False),
    ("бухгалтер просила не забыть про взносы", False),
    ("бухгалтер просила не забыть про взносы, напомните мне завтра", True),
    ("чтобы не забыть оплатить налог, напомни 25-го", True),
    ("не забыть бы заплатить налог, дай знать завтра", True),
])  # fmt: skip
def test_told_reminder_is_not_a_request(text: str, opens: bool) -> None:
    assert ("create_reminder" in wishes.wished(text)) is opens


# --- имена ---------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("text", "cp", "exact"), [
    ("оплати ООО «Стройдрев» 100 рублей", STROY, True),
    ('нужен ООО "Стройдрев", не "СтройДревПром"', STROY, True),
    ("оплати стройдреву 100 рублей", STROY, False),
    ("оплати «Стройдрев» 100 рублей", STROY, False),
    ("оплати ООО «СтройДревПром» 100 рублей", STROY, False),
])  # fmt: skip
def test_official_name_is_not_a_twin(text: str, cp: Counterparty, exact: bool) -> None:
    assert payees.exact_said(text, cp) is exact


@pytest.mark.parametrize(("text", "ids"), [
    ("на ЧУП «Офис-Мастер» я не работаю, нужна «Связь-Онлайн»", {"v1"}),
    ("«Офис-Мастер» не надо, переведи «Связь-Онлайн»", {"v1"}),
    ("Ковалёву я не платил за ноябрь, переведи 300", {"k1"}),
    ("переведи «Офис-Мастер» 300", {"o1"}),
])  # fmt: skip
def test_rejected_name_is_not_a_payee(text: str, ids: set[str]) -> None:
    book = [OFFICE, SVYAZ, KOVALEV]
    found = takeback.names(text, payees.mentions(text, book), book)
    assert {c.id for m in found for c in m.cps} == ids


@pytest.mark.parametrize(("answer", "taken"), [
    ("да", "o1"),
    ("ага, офис-мастер", "o1"),
    ("нет, не ему", None),
    ("Нет, на ЧУП «Офис-Мастер» я не работаю, выбирайте «Напишу сам»", None),
])  # fmt: skip
def test_single_payee_option_refused(answer: str, taken: str | None) -> None:
    option = Option(id="o1", label="ЧУП «Офис-Мастер», УНП 993000156", payload={"counterparty_id": "o1"})
    other = Option(id="other", label="Напишу сам", payload={"action": "other"})
    assert dialog._payee_answer(answer, [option, other]) == taken


# --- обрывки: верно ли открыта операция ----------------------------------------------------------------------------------------
@pytest.mark.parametrize(("text", "hit"), [
    ("счёт уютный дом 1196,50 стеллажи", True),
    ("лесная поляна счёт 2691,04 шкаф-купе", True),
    ("платёж на счёт уютный дом 100", False),
    ("счёт № 64 стеклодекор 410", False),
    ("счёт от лаккраски 640", False),
])  # fmt: skip
def test_short_invoice_words(text: str, hit: bool) -> None:
    low = intent.spoken(text)
    assert bool(expected.SHORT_INVOICE_RE.search(low)) is hit


@pytest.mark.parametrize(("text", "words"), [
    ("«савицкий алексей 222,15 сборка савицкий олег петрович 210 доставка»", {D("222.15"), D("210")}),
    ("переведи ковалёву 300 за аренду и савицкому олегу 350 за доставку", {D("300"), D("350")}),
])  # fmt: skip
def test_two_payments_keep_both_amounts(text: str, words: set[Decimal]) -> None:
    assert set(takeback.amounts(text)) == words


# --- передумал на полуслове ------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("text", "taken"), [
    ("переведи ковалёву 300... хотя нет, не надо пока", True),
    ("переведи ковалёву 300, ой, нет, передумал", True),
    ("оплати счёт лаккраски, стоп, потом", True),
    ("заплати ковалёву 300. нет, отбой", True),
    # обратное: снято не дело
    ("переведи ковалёву 300 за аренду, назначение писать не надо", False),
    ("переведи ковалёву 300, а остальное ладно потом", False),
    ("хотя нет, переведи 350", False),
    ("спасибо, нет, больше ничего не надо", False),
    ("а если нет, то не надо?", False),
])  # fmt: skip
def test_request_taken_back_in_the_same_line(text: str, taken: bool) -> None:
    assert intent.taken_back_request(text) is taken


# --- срок вклада -----------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("text", "days"), [
    ("на месяц", 30),
    ("месяц", 30),
    ("на 30 дней", 30),
    ("на три месяца", 90),
    ("на 3 месяца", 90),
    ("на квартал", 90),
    ("на полгода", 180),
    ("на шесть месяцев", 180),  # было: 30
    ("на год", 365),
    ("на пять месяцев", None),
])  # fmt: skip
def test_deposit_term_is_not_shortened(text: str, days: int | None) -> None:
    from apps.agent.tools.wave2.deposit import term_days

    assert term_days(text) == days
