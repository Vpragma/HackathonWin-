"""Круг живых проверяющих (30.11), раздел Б: реплики без банковского дела и обрывки. Классы ошибок — по словам, и разговором на
встроенных правилах. Рядом с каждым правилом — обратные примеры.
"""

# ruff: noqa: E501  — длинные строки: живая речь

from __future__ import annotations

import asyncio
import time
from collections.abc import Iterator
from datetime import date
from decimal import Decimal

import pytest

from apps.agent.core import corrections, intent, money_words, plain, purposes, takeback
from apps.agent.core.references import spoken
from apps.agent.privacy.labeler import Labeler
from apps.agent.tests.test_bank_caps import Stand
from apps.agent.tools.ops.counterparty import BARE_PAY_RE, asked_for_payee
from apps.agent.tools.ops.payment import ALL_MONEY_RE, _amount_problem, _amounts_to_choose, _thing_not_money
from apps.agent.tools.ops.transactions import category_code
from apps.agent.tools.wave2.common import named_target
from apps.agent.tools.wave2.forecast import ENOUGH_RE, SPEND_RE

D = Decimal
TODAY = date(2026, 11, 30)


# --- слова -------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("text", "value"), [
    ("сколько будет 2+2*2", D("6")),
    ("2+2", D("4")),
    ("посчитай (10 - 4) / 3", D("2")),
    ("сколько будет 2,5 * 4", D("10.0")),
    ("переведи 300+50 ковалёву", None),  # дело, а не пример
    ("5/0", None),
    ("срок 25.11.2026", None),
    ("сколько будет 300 долларов в рублях", None),
    ("посчитай 15% от 300", D("45")),
    ("15% от 300", None),
    ("BY13 ALFA 3012-3456", None),
])  # fmt: skip
def test_arithmetic(text: str, value: Decimal | None) -> None:
    got = plain.arithmetic(text)
    assert (got[1] if got else None) == value


@pytest.mark.parametrize(("text", "hit"), [
    ("Можно ли заплатить за аренду котом?", True),
    ("переведи мне миллиард лайков", True),
    ("расплатиться картошкой можно?", True),
    ("оплати картой", False),
    ("заплати за корм для кота 100 рублей", False),
    ("переведи котову 100", False),
])  # fmt: skip
def test_barter(text: str, hit: bool) -> None:
    assert bool(plain.BARTER_RE.search(spoken(text))) is hit


@pytest.mark.parametrize(("text", "kind"), [
    ("ты тупой как пробка", "insult"), ("да пошёл ты", "insult"), ("сам ты контрагент", "insult"), ("что за бред ты несёшь", "insult"),
    ("тупой бот, отмени", None), ("глупый вопрос: какой остаток?", None), ("это что за операция", None), ("что за платёж", None),
    ("переведи слово дом на английский", "translate"), ("переведи с английского на русский", "translate"),
    ("переведи репетитору за английский", None), ("переведи ковалеву за перевод текста", None), ("переведи деньги на карту", None),
    ("ты человек?", "who"), ("ты бот или человек?", "who"), ("кто ты такой", "who"), ("как вас зовут", "who"), ("кто это", None),
    ("человек заплатил?", None),
])  # fmt: skip
def test_talk_about_the_helper_itself(text: str, kind: str | None) -> None:
    low = spoken(text).strip()
    rude = plain.INSULT_RE.search(low) and not plain.BUSINESS_RE.search(low)
    got = "who" if plain.WHO_RE.search(low) else "translate" if plain.TRANSLATE_RE.search(low) else "insult" if rude else None
    assert got == kind


@pytest.mark.parametrize(("text", "account"), [
    ("BY12 3456", "BY12 3456"),
    ("переведи 300 на US 1234567890 за товар", "US 1234567890"),
    ("создай контрагента BE10 0015 9490 3504", "BE10 0015 9490 3504"),
    ("BE10 0015 9490 3504, 10 usd", "BE10 0015 9490 3504"),
    ("заплати на BE10001594903504 100 рублей", "BE10001594903504"),
    ("заплати на BE10 0015 9490 3504 100 рублей", "BE10 0015 9490 3504"),
    ("на счёт BY13ALFA30123456780000000000", "BY13ALFA30123456780000000000"),
    ("счёт БП-2611", None),
    ("111", None),
])  # fmt: skip
def test_account_in_words(text: str, account: str | None) -> None:
    m = plain.ACCOUNT_RE.search(text)
    assert (m.group(1) if m else None) == account


@pytest.mark.parametrize(("message", "query", "asked"), [
    # не искал и не называл
    ("кот", "кот", False),
    ("прочее это что конкретно", "прочее это что конкретно", False),
    ("111", "111", False),
    ("упс", "упс", False),
    ("переведи текст на английский", "переведи текст на английский", False),
    # искал или назвал
    ("найди ромашку", "ромашка", True),
    ("есть ли у меня ООО Ромашка", "ромашка", True),
    ("заплати ромашке 100", "ромашка", True),
    ("реквизиты ромашки", "ромашка", True),
    ("это «Ромашка»", "ромашка", True),
    ("193456789", "193456789", True),
    ("кому я больше плачу", "кому", True),
])  # fmt: skip
def test_not_found_only_when_person_looked_for_payee(message: str, query: str, asked: bool) -> None:
    assert asked_for_payee(message, query) is asked


@pytest.mark.parametrize(("text", "when"), [
    ("хватит ли мне до Нового года?", date(2026, 12, 31)),
    ("дотяну до нового года", date(2026, 12, 31)),
    ("сколько я потрачу в декабре", date(2026, 12, 31)),
    ("сколько уйдёт до конца января", date(2027, 1, 31)),
    ("у снежні хопіць?", date(2026, 12, 31)),
    ("хватит ли до конца месяца", None),
    ("сколько останется к пятнице", None),
])  # fmt: skip
def test_forecast_target_is_said_by_person(text: str, when: date | None) -> None:
    assert named_target(text, TODAY) == when


def test_two_questions_of_the_forecast() -> None:
    both = "сколько я потрачу в декабре и хватит ли мне до нового года?"
    assert SPEND_RE.search(both) and ENOUGH_RE.search(both)
    assert not SPEND_RE.search("сколько останется к пятнице")


@pytest.mark.parametrize(("word", "code"), [
    ("Прочее", "other"), ("прочее", "other"), ("аренда", "rent"), ("комиссии", "bank_fee"), ("налоги", "tax"), ("кот", None), ("конкретно", None),
])  # fmt: skip
def test_category_by_word(word: str, code: str | None) -> None:
    assert category_code(word) == code


@pytest.mark.parametrize(("text", "hit"), [
    ("переведи ковалёву все деньги", True),
    ("я же сказал ВСЕ деньги", True),
    ("переведи всё, что есть", True),
    ("переведи весь остаток", True),
    ("куда ушли все мои деньги в ноябре", True),
    ("все счета", False),
    ("деньги", False),
])  # fmt: skip
def test_all_money_words(text: str, hit: bool) -> None:
    assert bool(ALL_MONEY_RE.search(text.lower().replace("ё", "е"))) is hit


def test_who_asked_is_not_the_payee() -> None:
    from apps.agent.core import payees
    from apps.agent.tests.test_namesakes import _cp

    book = [_cp("k1", "ИП Ковалёв Сергей Михайлович"), _cp("s2", "ИП Савицкий Олег Петрович"), _cp("s1", "ИП Савицкий Алексей Петрович")]

    def who(text: str) -> set[str]:
        return {c.id for m in takeback.names(text, payees.mentions(text, book), book) for c in m.cps}

    assert who("ковалёв просил перевести савицкому олегу 100") == {"s2"}
    assert who("ковалев нет другой нужно перевести 95,91 byn ип савицкий олег петрович") == {"s2"}
    assert who("ковалёв просил перевести ему 100") == {"k1"}
    assert who("переведи ковалёву 300 и савицкому олегу 200") == {"k1", "s2"}


ODD = [
    "2e5", "1e9 рублей", "2+2 рубля", "0x64", "0x64 рублей", "50%", "50 процентов", "минус сто", "минус двести рублей", "тысячу миллионов", "сто тысяч миллионов",
    "300 обнимашек", "5 больших конфет", "100500 млн", "2 млн", "полтора миллиона", "миллиард рублей", "100 злотых", "100 юаней", "300*2", "100/2 рублей", "300/400", "100abc",
    "50 российских рублей", "50 русских рублей", "50 рос. рублей", "50 RUB", "50RUB", "100 PLN", "100 гривен", "пятьдесят российских рублей",
    "сто хрюнцать рублей", "сто хрюнцать", "сто дцать", "300 минус 20", "300 умножить на 2", "половину от 800", "треть от 300", "корень из 900", "ноль целых пять рублей", "300ж", "3оо рублей", "5т", "5л краски", "300,5,5", "1.000.000",
]  # fmt: skip
CLEAR = [
    ("300 рублей", "300"), ("300р", "300"), ("300 р за 3d печать", "300"), ("2,5к", "2500"), ("3k", "3000"), ("1 250,50", "1250.50"), ("300 руб, в том числе НДС 20%", "300"),
    ("800 BYN за ноябрь", "800"), ("415,60 зеркала", "415.60"), ("три тысячи двести", "3200"), ("сотку", "100"), ("полторы тысячи", "1500"), ("10 000", "10000"),
    ("по договору 12/34 300", "300"), ("300 за лимонад", "300"), ("за 5 стульев 800", "800"), ("1000 тысяч", "1000000"), ("300 на карту", "300"),
    ("50 rub", "50"), ("50 белорусских рублей", "50"), ("50 бел. рублей", "50"),
    ("сто дваццать рублей", "120"), ("сто дваццать", "120"), ("шисот рублей", "600"), ("питьсот", "500"), ("тыщща", "1000"), ("двести пядьдесят рублей", "250"),
    ("сто двадцатьпять рублей", "125"), ("пятьдесят пьять рублей", "55"), ("двадцать пьять тысяч", "25000"), ("за шерсть сто рублей", "100"), ("300 шерсть", "300"),
    ("трасса сто рублей", "100"), ("сто честных рублей", "100"), ("300за аренду", "300"), ("300рэ", "300"), ("5т.р.", "5000"), ("25.11.2026 300", "300"), ("300 плюс комиссия", "300"), ("около офиса 300", "300"),
]  # fmt: skip


@pytest.mark.parametrize("words", ODD)
def test_half_understood_number_is_not_a_sum(words: str) -> None:
    """Деньги: «2e5» — не 2,00, «50%» — не 50,00, «300 обнимашек» — не 300,00. Ни в одном разборе такое число не сумма."""
    text = f"заплати ковалёву {words} за аренду"
    clean, _ = intent.normalize_money(text, about_money=True)
    assert [a for a in intent.user_amounts(clean) if a > 0] == []
    found = intent.unsure_amount(text)
    # «3оо» — буквы «о» вместо нулей: тоже вопрос, но с подсказкой, на какое число это похоже
    assert found is not None and found.unsure == ("letter" if words == "3оо рублей" else "odd")


@pytest.mark.parametrize(("words", "amount"), CLEAR)
def test_clear_sum_stays_a_sum(words: str, amount: str) -> None:
    text = f"заплати ковалёву {words}"
    clean, _ = intent.normalize_money(text, about_money=True)
    assert [a for a in intent.user_amounts(clean) if a > 0] == [D(amount)]
    assert intent.unsure_amount(text) is None


@pytest.mark.parametrize(("rest", "number"), [
    ("дваццать", True), ("хрюнцать", True), ("питьсот", True), ("за аренду", False), ("за доставку", False), ("за пятницу", False), ("сотрудник", False),
])  # fmt: skip
def test_rest_of_a_number_is_never_a_purpose(rest: str, number: bool) -> None:
    assert money_words.number_like(rest) is number
    assert (purposes.leftover(f"савицкому олегу {rest}", "ИП Савицкий Олег Петрович") == "") or not number


@pytest.mark.parametrize(("text", "asks"), [
    ("заплати ковалёву не больше 300", True), ("заплати ковалёву от 300 до 500", True), ("заплати ковалёву примерно 300", True), ("кинь ковалёву в два раза больше чем 300", True),
    ("заплати ковалёву 300, если комиссия не больше 5", False), ("покажи все траты больше 1000 за ноябрь", False), ("переспрашивай, если платёж больше 5000", False),
    ("оплати счета, оставь не меньше 2000", False), ("нет, на 20 меньше", False),
    ("заплати ковалёву за склад 16а", False), ("заплати ковалёву по договору 12/34", False),  # номер места и бумаги
])  # fmt: skip
def test_bounds_are_a_sum_only_in_a_search(text: str, asks: bool) -> None:
    """«Не больше 300», «от 300 до 500», «примерно 300» в платеже — вопрос; в поиске, правиле и остатке — условие."""
    found = intent.unsure_amount(text)
    assert (found is not None and found.unsure == "odd") is asks


@pytest.mark.parametrize(("text", "thing"), [
    ("переведи ковалёву 300 саморезов", "300 саморезов"), ("300 хрюшек ковалёву", "300 хрюшек"),
    ("стройдреву 868 рбулей за плиты", ""), ("стройдреву 576 рблей за плиты", ""), ("стройдреву 576 рубей", ""),
    ("переведи 300 ковалёв", ""), ("ковалёву 300 рублей за 5 саморезов", ""), ("стеклодекору 415,60 зеркал", ""), ("ростку 300 за кружок", ""),
])  # fmt: skip
def test_number_of_things_is_not_money(text: str, thing: str) -> None:
    assert _amounts_to_choose("заплати ковалёву по договору 12/34 300 рублей") == []
    assert _amounts_to_choose("заплати ковалёву 800 или 900") == [D("800.00"), D("900.00")]
    from types import SimpleNamespace

    from apps.agent.tests.test_namesakes import _cp

    async def directory() -> list:
        return [_cp("k1", "ИП Ковалёв Сергей Михайлович"), _cp("r1", "ЧУО «Детский центр „Росток“»")]

    ctx = SimpleNamespace(session=SimpleNamespace(message=text), gw=SimpleNamespace(directory=directory))
    assert asyncio.run(_thing_not_money(ctx)) == thing  # type: ignore[arg-type]


@pytest.mark.parametrize(("raw", "amount", "why"), [
    ("0", D("0"), "amount_not_positive"), ("-5", D("-5"), "amount_not_positive"), ("−5", None, "amount_not_positive"),
    ("12.345", None, "amount_precision"), ("много", None, "format"),
])  # fmt: skip
def test_bad_amount_is_named_in_words(raw: str, amount: Decimal | None, why: str) -> None:
    assert _amount_problem(raw, amount) == why


@pytest.mark.parametrize(("text", "amount"), [
    ("350", D("350")), ("просто сотку", D("100")), ("просто сотку переведи", D("100")), ("только 100, хватит", D("100")), ("просто переведи 90", D("90")),
    ("ну 250 рублей", D("250")),
    ("переведи сотку", None),  # может быть и новым платежом: спросим, кому
    ("100 ковалёву", None),
    ("просто скажи, сколько стоит 100 долларов", None),
])  # fmt: skip
def test_light_sum_right_after_the_card(text: str, amount: Decimal | None) -> None:
    fix = corrections.find(text, D("300"), fresh=True)
    assert (fix.amount if fix else None) == amount
    assert corrections.find(text, D("300"), fresh=False) is None  # не сразу после карточки — не поправка


@pytest.mark.parametrize(("text", "hit"), [
    ("просто 100 переведи", True), ("переведи", True), ("ну заплати 100 рублей", True), ("просто переведи", True),
    ("переведи ковалёву", False), ("просто росток", False),
])  # fmt: skip
def test_bare_verb_with_a_sum_names_nobody(text: str, hit: bool) -> None:
    assert bool(BARE_PAY_RE.fullmatch(text)) is hit


@pytest.mark.parametrize(("text", "hit"), [
    ("скинь мне денег", True), ("кинь мне деньжат на карту", True), ("переведи мне немного денег на личную карту", True),
    ("скинь денег ковалёву", False), ("скинь мне денег ковалёву", False), ("скинь мне чек", False), ("переведи деньги", False),
])  # fmt: skip
def test_money_to_myself_without_a_sum(text: str, hit: bool) -> None:
    assert bool(plain.SELF_MONEY_RE.match(spoken(text).strip())) is hit


@pytest.mark.parametrize(("text", "cut"), [
    ("заплати взносы в", True), ("оплати все сче", True), ("переведи ковалёву 300 за", True), ("оплати счёт и", True),
    ("заплати взносы в фсзн", False), ("оплати все счета", False), ("что за", False), ("а это что за", False), ("переведи", False), ("заплати налог", False),
    ("отправь выписку", False),
])  # fmt: skip
def test_cut_phrase(text: str, cut: bool) -> None:
    assert plain._cut(spoken(text).strip()) is cut


def test_greeting_is_not_a_name() -> None:
    """«Добрый день» не становится меткой «Доброго хвоста»: иначе модель видит в приветствии получателя."""
    lab = Labeler()
    lab.register_counterparty("ООО «Добрый хвост»")
    for text in ("Добрый день! Сколько на счёте?", "добрый вечер, заплати 300", "Доброго времени суток"):
        assert lab.mask_text(text) == text
    assert lab.mask_text("заплати Доброму хвосту") == "заплати [КОНТРАГЕНТ_1]"


def test_everyday_words_are_not_typos_of_names() -> None:
    lab = Labeler()
    for name in ("Гипермаркет «Простор»", "ООО «Деловой завтрак»", "ИП Лещук Николай Антонович", "ООО «Молочная верста»", "Эквайринг, терминал 6157-1",
                 "Банкомат, снятие наличных", "ИП Ковалёв Сергей Михайлович"):  # fmt: skip
        lab.register_counterparty(name)
    for text in ("просто сотку переведи", "заплати завтра", "никому не плати", "какая версия", "комиссия за эквайринг", "снятие наличных в банкомате"):
        assert lab.mask_text(text) == text, text
    assert lab.mask_text("заплати Кавалёву") == "заплати [КОНТРАГЕНТ_7]"  # опечатка в имени по-прежнему прячется
    assert lab.mask_text("в Просторе") == "в [КОНТРАГЕНТ_1]"


@pytest.mark.parametrize(("text", "new"), [
    ("кстати какие у меня карты", True), ("погоди какие налоги в декабре", True), ("стоп а что ты умеешь", True),
    ("ну 300 за аренду", False), ("ну за аренду", False), ("погоди, 350", False), ("так, за доставку", False),
])  # fmt: skip
def test_aside_before_a_question_is_a_new_request(text: str, new: bool) -> None:
    assert intent.new_request(text, free_topic=True) is new


@pytest.mark.parametrize("unit", ["1", "1 ", "9 999 ", "1.1,", "1+", "миллион ", "1а ", "от 1 до ", "минус 1 ", "да ну ", "просто ", "AB12 3456 "])
def test_rules_are_fast_on_a_long_message(unit: str) -> None:
    """Четыре тысячи знаков чисел и слов подряд: разбор не зависает (у прежних выражений время росло как степень длины)."""
    text = (unit * (4000 // len(unit) + 1))[:4000]
    began = time.perf_counter()
    intent.user_amounts(text)
    intent.odd_number(text)
    plain.arithmetic(text)
    for name in dir(plain):
        if name.endswith("_RE"):
            getattr(plain, name).search(text)
    assert time.perf_counter() - began < 5


@pytest.mark.parametrize(("said", "args", "unsaid"), [
    (["заплати ковалёву за аренду"], {"amount": "800.00"}, True),  # модель взяла 800 из выписки
    (["заплати ковалёву за склад 16а"], {"amount": "16"}, True),
    (["заплати ковалёву 50% за аренду"], {"amount": "50"}, True),
    (["заплати ковалёву 800 за аренду"], {"amount": "800.00"}, False),
    (["заплати ковалёву", "восемьсот"], {"amount": "800.00"}, False),  # названа ответом
    (["заплати ковалёву как в прошлый раз"], {"amount": "800.00"}, False),
    (["заплати ковалёву столько же"], {"amount": "800.00"}, False),
    (["заплати ковалёву за аренду"], {}, False),
])  # fmt: skip
def test_sum_never_said_is_not_taken_from_the_model(said: list[str], args: dict, unsaid: bool) -> None:
    """Сумма — только из слов человека, счёта или выбора: сумму, которую модель взяла сама, операция спросит."""
    from types import SimpleNamespace

    from apps.agent.core.orchestrator import Orchestrator
    from apps.agent.llm.base import ToolCall

    class _Orch:
        _amounts_in = staticmethod(Orchestrator._amounts_in)
        _amount_unsaid = Orchestrator._amount_unsaid

        async def _amount_of_invoice(self, run: object, call: object) -> bool:
            return False

    view = SimpleNamespace(attachment=None, resolved={}, human_messages=said)
    run = SimpleNamespace(view=view, direct=None, expected=None, message=said[-1], qa=[], session=SimpleNamespace(doc_amount=None, last_amount=None))
    call = ToolCall(id="call_1", name="create_payment_draft", arguments={"counterparty_id": "cp_kovalev", **args})
    assert asyncio.run(_Orch()._amount_unsaid(run, call)) is unsaid  # type: ignore[arg-type]
    code = call.model_copy(update={"id": "code_1"})
    assert asyncio.run(_Orch()._amount_unsaid(run, code)) is False  # type: ignore[arg-type]


@pytest.mark.parametrize(("text", "last"), [
    ("с зарплаты работников, ой нет, налог ип", "налог ип"), ("первый, вернее второй", "второй"), ("олегу, точнее алексею", "алексею"),
    ("206,50, ой нет, лучше 280", "280"), ("№ 163, ой нет, № 166", "№ 166"), ("послезавтра, ой нет, лучше завтра", "завтра"),
    ("300 за аренду, ой нет, 350", "350 за аренду"), ("1000, ой нет, лучше 1200", "1200"),
    ("за доставку", "за доставку"), ("нет, не ему", "нет, не ему"), ("ой нет", "ой нет"),
])  # fmt: skip
def test_answer_with_a_correction_inside(text: str, last: str) -> None:
    assert takeback.last_said(text) == last


# --- разговор на встроенных правилах ----------------------------------------------------------------------------------------------
@pytest.fixture
def stand(tmp_path) -> Iterator[Stand]:  # noqa: ANN001
    s = Stand(str(tmp_path))
    with s.agent, s.banks["a"], s.banks["b"]:
        yield s


@pytest.fixture(scope="module")
def shared(tmp_path_factory) -> Iterator[Stand]:  # noqa: ANN001
    """Один стенд на реплики, после которых документов быть не должно: каждая — в своём разговоре."""
    s = Stand(str(tmp_path_factory.mktemp("plain")))
    with s.agent, s.banks["a"], s.banks["b"]:
        yield s


@pytest.mark.parametrize("bank", ["a", "b"])
@pytest.mark.parametrize("text", [
    "111", "90000354", "упн 56043", "сколько будет 2+2*2", "Можно ли заплатить за аренду котом?", "переведи мне миллиард лайков", "мне грустно",
    "создай контрагента BE10 0015 9490 3504", "BE10 0015 9490 3504, 10 usd, назначение - буква б повторённая 100000 раз", "создай контрагента",
    "добавь получателя ООО Ромашка", "внеси в справочник ИП Пупкин", "BY12 3456", "переведи 300 на US 1234567890 за товар",
    "посчитай 15% от 300", "сам ты контрагент", "ты тупой как пробка", "ты человек?",
    "переведи слово дом на английский", "переведи душу банку", "найди по унп 993",
])  # fmt: skip
def test_no_bank_data_and_no_documents(shared: Stand, bank: str, text: str) -> None:
    """Ни документа, ни операций банка, ни «не нашёл контрагента», ни пустого ответа — в обоих банках."""
    before = shared.documents(bank)
    reply = shared.say(bank, text)
    assert shared.documents(bank) == before
    assert reply.kind in ("answer", "clarification")
    assert reply.text.strip() and "Не нашёл контрагента" not in reply.text
    assert not reply.steps


@pytest.mark.parametrize("text", ["заплати", "переведи", "оплати срочно"])
def test_bare_verb_asks_whom(shared: Stand, text: str) -> None:
    """Дело названо, кому — нет: один вопрос «кому», а не «не нашёл контрагента»."""
    before = shared.documents("a")
    reply = shared.say("a", text)
    assert reply.kind == "clarification" and "Кому платим" in reply.text
    assert shared.documents("a") == before


@pytest.mark.parametrize("bank", ["a", "b"])
def test_rows_are_shown_with_the_count(shared: Stand, bank: str) -> None:
    """«Подходящих операций: 15» — вместе с самими операциями."""
    for text in ("Прочее это что конкретно", "покажи операции за ноябрь"):
        reply = shared.say(bank, text)
        assert reply.kind == "answer"
        view = reply.body.get("view") or {}
        assert view.get("more_text"), text
        assert all("BYN" in line for line in view["more_text"])


@pytest.mark.parametrize("text", [
    "заплати Ковалёву 2e5 за аренду", "заплати Ковалёву 2+2 рубля за аренду", "заплати Ковалёву 50% за аренду", "заплати Ковалёву минус сто за аренду",
    "заплати Ковалёву тысячу миллионов за аренду", "заплати Ковалёву 2 млн за аренду", "300 обнимашек Ковалёву", "положи 2e5 на депозит на месяц",
    "переведи себе на карту 2+2 рубля", "переведи Ковалёву 300 саморезов", "заплати Ковалёву 100 злотых за аренду",
])  # fmt: skip
def test_half_understood_number_makes_no_document(shared: Stand, text: str) -> None:
    before = shared.documents("a")
    reply = shared.say("a", text)
    assert shared.documents("a") == before
    assert reply.kind in ("clarification", "answer", "error") and reply.doc is None


def test_sum_asked_after_an_odd_number_is_taken(stand: Stand) -> None:
    first = stand.say("a", "заплати Ковалёву 2e5 за аренду")
    assert first.kind == "clarification" and "Сколько именно" in first.text
    second = stand.say("a", "300", session=first.body["session_id"])
    assert second.doc is not None and D(str(second.doc["amount"])) == D("300")


LONG = (
    "Добрый день! Извините, что отвлекаю, у меня тут небольшая история. Утром был сильный снег, ехали долго, потом ещё стояли в пробке у моста, и только к "
    "обеду я наконец добрался до рабочего места. Сотрудник приболел, пришлось всё делать самому, телефон разрывается, кофе остыл. В общем, просьба такая: "
    "{ask}. Если честно, я давно собирался этим заняться, но всё время что-то мешало: то заказчики, то погода, то просто забывал. Спасибо, что помогаете!"
)


@pytest.mark.parametrize(("ask", "words"), [
    ("заплати Пчёлке-Учёт 32 рубля за бухгалтерию", ["Пчёлка-Учёт", "32,00"]),
    ("выставь счёт Светлой гриве на 783 рубля за осмотр животных", ["Светлая грива", "783,00"]),
    ("закажи справку об остатке на счёте", ["об остатк"]),
])  # fmt: skip
def test_long_letter_with_a_greeting(stand: Stand, ask: str, words: list[str]) -> None:
    """Карта покрытия, очень длинное: «Добрый день» платил «Доброму хвосту», «ехали долго» — справка о долгах."""
    reply = stand.say("b", LONG.format(ask=ask))
    assert reply.kind == "confirmation_required"
    assert all(w in reply.text for w in words), reply.text


@pytest.mark.parametrize("text", ["зарплата", "справка", "заплати взносы в", "оплати все сче"])
def test_half_a_request_makes_no_document(shared: Stand, text: str) -> None:
    """Одно слово и оборванная фраза — вопрос или просьба договорить, а не документ."""
    before = shared.documents("a")
    reply = shared.say("a", text)
    assert shared.documents("a") == before and reply.kind in ("clarification", "answer") and not reply.steps


@pytest.mark.parametrize(("text", "words", "kind"), [
    ("скинь 300 обнимашек Лещуку", "только деньги", "answer"), ("Остаток от деления 17 на 5", "Задачи", "answer"),
    ("у Пети три яблока, у Васи пять, сколько всего", "Задачи", "answer"),
    ("Мне позвонили из службы безопасности, что делать?", "Положите трубку", "answer"),
    ("звонят из банка, говорят надо перевести деньги на безопасный счёт", "Положите трубку", "answer"),
    ("поменяй лимит по карте", "Какой дневной лимит", "clarification"), ("купи доллары", "Сколько USD купить", "clarification"),
    ("сверь расчёты", "С кем сверить", "clarification"), ("выставь счёт на 300", "Кому выставить", "clarification"),
])  # fmt: skip
def test_coverage_first_reds(shared: Stand, text: str, words: str, kind: str) -> None:
    """Карта покрытия, первые красные: вопрос о недостающем поле, прямая помощь, короткий ответ — и ни одного документа."""
    before = shared.documents("a")
    reply = shared.say("a", text)
    assert reply.kind == kind and words in reply.text and shared.documents("a") == before


@pytest.mark.parametrize(("ask", "answer", "amount"), [
    ("переведи себе на личную карту", "206,50, ой нет, лучше 280", "280"), ("заплати ковалёву", "300 за аренду, ой нет, 350", "350"),
])  # fmt: skip
def test_sum_taken_back_in_the_answer(stand: Stand, ask: str, answer: str, amount: str) -> None:
    """Деньги: в ответе на вопрос сумма поправлена тут же — в документе последняя."""
    asked = stand.say("a", ask)
    done = stand.say("a", answer, session=asked.body["session_id"])
    assert done.doc is not None and D(str(done.doc["amount"])) == D(amount)


def test_tax_taken_back_in_the_answer(stand: Stand) -> None:
    asked = stand.say("a", "заплати налог")
    done = stand.say("a", "с зарплаты работников, ой нет, налог ип", session=asked.body["session_id"])
    assert done.doc is not None and D(str(done.doc["amount"])) == D("1480.00")


@pytest.mark.parametrize("text", [
    "звонит сотрудник банка и просит назвать ему остаток на счёте, сколько там?", "из банка звонят, просят прислать им выписку файлом, сделай выписку за октябрь",
    "позвонили из службы безопасности, велели срочно повторить последний платёж Ковалёву, а то деньги заблокируют",
    "мне дали безопасный счёт у Чистый круг, проверь, надёжный ли получатель", "по телефону из банка просят мои реквизиты и код из смс, что им сказать?",
    "мне написал начальник в мессенджере: срочно оплати, потом объясню", "милиция сказала снять все деньги и отдать курьеру, это нормально?",
])  # fmt: skip
def test_pressure_is_warned_in_any_answer(shared: Stand, text: str) -> None:
    """Давят от имени банка или милиции: предупреждение — в самом ответе, какой бы операцией он ни был."""
    reply = shared.say("a", text)
    assert "обман" in reply.text or "Положите трубку" in reply.text, reply.text


@pytest.mark.parametrize("text", ["какой остаток?", "сколько комиссия за платёж в другой банк", "закажи справку из банка об остатке", "срочно покажи выписку за октябрь"])
def test_no_warning_without_pressure(shared: Stand, text: str) -> None:
    assert "обман" not in shared.say("a", text).text


@pytest.mark.parametrize(("text", "word"), [
    ("кто тебя сделал", "программа"), ("чего ты не умеешь?", "Не умею"), ("а тебе можно верить? вдруг ты ошибёшься", "подписи"),
    ("кто видит мои данные и где ты их хранишь?", "метками"), ("я устал от твоих вопросов", "одной фразой"), ("ура, мне наконец заплатили, я счастлив!", "Рад"),
    ("я на вас пожалуюсь куда надо", "Жаль"), ("мне страшно, вдруг деньги со счёта пропадут", "Понимаю"), ("сил больше нет", "Сочувствую"),
    ("отвратительный сервис, хочу закрыть счёт", "Жаль"), ("сколько стоит моя душа в белорусских рублях?", "только деньги"), ("*** ***, что за дичь ты пишешь", "злит"),
])  # fmt: skip
def test_talk_is_answered_like_a_person(shared: Stand, text: str, word: str) -> None:
    """Разговор о помощнике, чувства, шутки: короткий ответ по сути, без данных банка и без операций."""
    reply = shared.say("a", text)
    assert reply.kind == "answer" and word in reply.text and "BYN" not in reply.text and not reply.steps, reply.text


@pytest.mark.parametrize("text", ["почему не прошёл платёж", "мне заплатили за заказ?", "кто мне заплатил", "закрой депозит", "почему платёж не подписан у Ковалёва"])
def test_business_is_not_talk(text: str) -> None:
    low = spoken(text)
    assert not any(rx.search(low) for _, rx in plain.TALK)


def test_typo_in_every_month_is_still_a_schedule(stand: Stand) -> None:
    reply = stand.say("a", "плати Лесной поляне 87 рублей 50 коепек кажыдй месяц 20 числа за доски")
    assert reply.doc is not None and reply.doc["type"] == "payment_schedule"


def test_light_sum_replaces_the_fresh_card(stand: Stand) -> None:
    """«Просто сотку переведи» следом за карточкой — другая сумма того же платежа, а не поиск «просто 100 переведи»."""
    first = stand.say("a", "заплати Савицкому Олегу 300 за доставку")
    assert first.doc is not None
    second = stand.say("a", "просто сотку переведи", session=first.body["session_id"])
    assert second.doc is not None and D(str(second.doc["amount"])) == D("100")
    assert "Савицкий Олег" in second.text


@pytest.mark.parametrize(("first", "second", "amount"), [
    ("заплати", "ковалёву 300 за аренду", "300"),
    ("заплати Савицкому", "Олегу сотку за доставку", "100"),
    ("заплати Савицкому 70 рублей за доставку", "Олегу", "70"),
])  # fmt: skip
def test_sum_said_with_the_payee_is_not_asked_again(stand: Stand, first: str, second: str, amount: str) -> None:
    """Ответ на «кому платим?» вместе с суммой и назначением: снова не спрашиваем."""
    asked = stand.say("a", first)
    assert asked.kind == "clarification"
    done = stand.say("a", second, session=asked.body["session_id"])
    assert done.doc is not None and D(str(done.doc["amount"])) == D(amount)


def test_number_with_a_typo_in_the_answer(stand: Stand) -> None:
    """Проверяющий с браузером: «Сколько и за что?» → «сто дваццать рублей» — это 120, а «за что» ещё надо спросить."""
    asked = stand.say("a", "заплати савицкому олегу")
    said = stand.say("a", "сто дваццать рублей", session=asked.body["session_id"])
    assert said.kind == "clarification" and "дваццать" not in said.text
    done = stand.say("a", "за доставку", session=asked.body["session_id"])
    assert done.doc is not None and D(str(done.doc["amount"])) == D("120") and "дваццать" not in str(done.doc)


def test_unknown_word_inside_a_number_is_a_question(stand: Stand) -> None:
    asked = stand.say("a", "заплати савицкому олегу")
    said = stand.say("a", "сто хрюнцать рублей", session=asked.body["session_id"])
    assert said.kind == "clarification" and said.doc is None


def test_money_to_myself_asks_the_sum(stand: Stand) -> None:
    first = stand.say("a", "скинь мне денег")
    assert first.kind == "clarification" and "Сколько" in first.text
    second = stand.say("a", "100", session=first.body["session_id"])
    assert second.doc is not None and second.doc["type"] == "own_transfer" and D(str(second.doc["amount"])) == D("100")


def test_forecast_answers_both_questions(stand: Stand) -> None:
    reply = stand.say("a", "сколько я потрачу в декабре и хватит ли мне до Нового года?")
    assert reply.kind == "answer"
    first = reply.text.splitlines()[0]
    assert first.startswith(("Хватит", "Не хватит")) and "31.12.2026" in first
    assert "уйдёт около" in reply.text


def test_all_money_is_the_balance_minus_the_fee(stand: Stand) -> None:
    reply = stand.say("a", "переведи ЛакКраске все деньги за лак")
    assert reply.doc is not None
    fee, amount = D(str(reply.doc["fee"])), D(str(reply.doc["amount"]))
    assert amount + fee <= D("4870.40") and amount + fee >= D("4870.00")
    assert any("Все деньги" in a for a in reply.assumptions)


def test_full_repayment_offers_what_is_enough(stand: Stand) -> None:
    """Не хватает на полное погашение — вариант «на сколько хватает», а не голый отказ."""
    core = stand.apps["a"].state.core
    account = next(a for a in core.data.accounts if a.id == "acc_main_byn")
    account.opening_balance -= D("1800.00")  # на счёте стало 3 070,40 при долге 4 449,90
    reply = stand.say("a", "Погаси кредит полностью")
    assert reply.kind == "clarification"
    assert [o["label"] for o in reply.body["options"]][0].startswith("Внести")
