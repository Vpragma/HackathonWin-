"""Взятое назад в той же реплике (docs/19, круги 9–10): верно последнее сказанное — и у кода, и у модели.

«Не 545, а 127. То есть 172, ой нет, 127» стало платежом на 172; «савицкому алексею, ой нет, олегу» ушло бы Алексею.
"""

# ruff: noqa: E501  — длинные строки: реплики людей

from __future__ import annotations

from decimal import Decimal

import pytest

from apps.agent.core import corrections, intent, payees, takeback
from apps.common.bank import Counterparty


def amounts(text: str) -> list[Decimal]:
    clean, _ = intent.normalize_money(text, about_money=True)
    return takeback.amounts(clean)


@pytest.mark.parametrize(
    ("said", "left"),
    [
        ("стоп, сумму надо исправить: не 545,25, а 127 рублей. то есть 172, ой нет, 127 рублей, без копеек.", ["127"]),
        ("заплати ковалёву 300, ой нет, 350 за аренду", ["350"]),
        ("скинь лесной поляне 300 рублей за доски, ой, 350", ["350"]),
        ("не 300, а 350", ["350"]),
        ("350, а не 300", ["350"]),
        ("300 не 350", ["300"]),
        ("вместо 300 пусть будет 350", ["350"]),
        ("переведи сто, точнее сто пятьдесят рублей", ["150"]),
        ("хочу внести 600, нет, 700 по кредиту", ["700"]),
        ("заплати ковалёву 300 за аренду\nнет, лучше 350", ["350"]),
        ("ковалеву 800 аренда за ноябрь, извиняюсь, 850", ["850"]),
        ("1000 рублей, хотя нет, давай 1200", ["1200"]),
        ("ковалёву 300 за аренду, а савицкому 200, ой, 250", ["300", "250"]),
        # поправки здесь нет: выбор, два дела, сдвиг суммы и её итог
        ("300 или 350 ковалёву", ["300", "350"]),
        ("ковалёву 300, савицкому 350", ["300", "350"]),
        ("убавить на 50, то есть на 220 вместо 270", ["50", "220"]),
        ("осталось не меньше 300, оплати 350", ["300", "350"]),
        ("сумма та же, то есть 354 рубля", ["354"]),
    ],
)
def test_amounts_taken_back(said: str, left: list[str]) -> None:
    assert amounts(said) == [Decimal(x) for x in left], said


def cp(cp_id: str, name: str, unp: str) -> Counterparty:
    return Counterparty(id=cp_id, name=name, unp=unp, iban=f"BY00{unp}", bic="XUCBBY2X", bank_name="Банк Вежа")


BOOK = [
    cp("cp_kovalev", "ИП Ковалёв Сергей Михайлович", "993000023"),
    cp("cp_savitsky_o", "ИП Савицкий Олег Петрович", "993000051"),
    cp("cp_savitsky_a", "ИП Савицкий Алексей Петрович", "993000064"),
    cp("cp_stroydrev", "ООО «Стройдрев»", "993000036"),
    cp("cp_stroydrevprom", "ООО «СтройДревПром»", "993000049"),
    cp("cp_lakkraska", "ООО «ЛакКраска»", "993000077"),
    cp("cp_svyaz", "ООО «Связь-Онлайн»", "993000100"),
    cp("cp_belmebeltorg", "ООО «Белмебельторг»", "993000010"),
    cp("cp_ofis_master", "ЧУП «Офис-Мастер»", "993000156"),
]


def named(text: str) -> list[str]:
    found = takeback.names(text, payees.mentions(text, BOOK), BOOK)
    return [c.id for m in found for c in m.cps]


@pytest.mark.parametrize(
    ("said", "who"),
    [
        ("ковалёву, то есть савицкому олегу 245 рублей за рейс", ["cp_savitsky_o"]),
        ("переведи савицкому алексею, ой нет, олегу 200 за доставку", ["cp_savitsky_o"]),
        ("да ооо лаккраска не связь-онлайн сумма та же 260 руб", ["cp_lakkraska"]),
        ("скинь лаккраске 100 рублей, точнее не лаккраске, а связь-онлайн", ["cp_svyaz"]),
        ("Платёж в Белмебельторг пока не подписывайте. Отправьте 129,35 ИП Ковалёву Сергею", ["cp_kovalev"]),
        ("сколько я перевёл стройдреву за всё время. Фирма «СтройДревПром»", ["cp_stroydrevprom"]),
        ("Нужен ООО «Стройдрев», не «СтройДревПром»", ["cp_stroydrev"]),
        # двое — это двое
        ("стройдреву 100 и стройдревпрому 200", ["cp_stroydrev", "cp_stroydrevprom"]),
        ("ковалёву 300, савицкому олегу 350", ["cp_kovalev", "cp_savitsky_o"]),
    ],
)
def test_names_taken_back(said: str, who: list[str]) -> None:
    assert named(said) == who, said


@pytest.mark.parametrize(
    ("said", "cp", "doubt"),
    [
        # чужое имя рядом с фамилией, чужая фамилия, общее слово названия — переспросить, а не платить
        ("заплати Ковалёву Ивану 300 за аренду", "cp_kovalev", True),
        ("переведи Кузнецову Алексею 300 за мебель", "cp_savitsky_a", True),
        ("переведи савицкому олегу ивановичу 300", "cp_savitsky_o", True),
        ("скинь мастеру 300 за работу", "cp_ofis_master", True),
        ("заплати Ковалёву Сергею 300", "cp_kovalev", False),
        ("заплати ковалёву 300 за аренду", "cp_kovalev", False),
        ("переведи Олегу 300 за доставку", "cp_savitsky_o", False),
        ("оплати офис-мастеру 100", "cp_ofis_master", False),
        ("офис мастер 100 картриджи", "cp_ofis_master", False),
    ],
)
def test_doubtful_payee(said: str, cp: str, doubt: bool) -> None:
    assert payees.doubtful(said, next(c for c in BOOK if c.id == cp)) is doubt, said


def test_strange_name_is_not_sure() -> None:
    """«Ковалёву Ивану» при Ковалёве Сергее — не точное имя: платёж код по нему не готовит (Р-09)."""
    text = "заплати ковалёву ивану 300 за аренду"
    assert not any(payees.sure(text, m) for m in payees.mentions(text, BOOK))
    text = "заплати ковалёву сергею 300 за аренду"
    assert [m.one.id for m in payees.mentions(text, BOOK) if m.one and payees.sure(text, m)] == ["cp_kovalev"]


def test_amount_of_correction_is_the_last_one() -> None:
    fix = corrections.find(
        "стоп, сумму надо исправить: не 545,25, а 127 рублей. то есть 172, ой нет, 127 рублей", Decimal("545.25"), fresh=True
    )
    assert fix is not None and fix.amount == Decimal("127")


@pytest.mark.parametrize("said", ["сумма такая же, то есть 354 рубля", "та же сумма, 354", "сумма та же 260 руб"])
def test_same_sum_is_not_a_correction(said: str) -> None:
    assert intent.draft_correction(said) is None
    fix = corrections.find(said, Decimal("354"), fresh=True)
    assert fix is None or fix.amount is None


@pytest.mark.parametrize(
    "said",
    [
        "тогда ещё одно: тот же самый перевод, только савицкому алексею, за монтаж шкафа",
        "и ему столько же",
        "такую же сумму ковалёву",
        "теперь лаккраске 100",
    ],
)
def test_another_payment_words(said: str) -> None:
    low = intent.spoken(said)
    assert corrections.ANOTHER_RE.search(low) and not corrections.NOT_HIM_RE.search(low)


@pytest.mark.parametrize("said", ["не ему, а лаккраске", "нет, давай савицкому олегу 350", "ошибся, надо ковалёву", "поменяй получателя на росток"])
def test_instead_of_him_words(said: str) -> None:
    assert corrections.NOT_HIM_RE.search(intent.spoken(said))


@pytest.mark.parametrize(
    ("said", "amount"),
    [
        ("надо перевести 510 рулей 50 копеек в уютный дом", "510.50"),
        ("перевод интернет 627р 01к", "627.01"),
        ("ковалёв 300 рбулей 20 коеек", "300.20"),
        ("прошу перевести двести тридцать рублёў ковалёву", "230"),
    ],
)
def test_money_with_typos(said: str, amount: str) -> None:
    clean, _ = intent.normalize_money(said)
    assert [a for a in intent.user_amounts(clean)] == [Decimal(amount)], clean


def test_rolls_are_not_rubles() -> None:
    clean, _ = intent.normalize_money("переведи лаккраске 300 рублей за 5 рулонов плёнки")
    assert intent.user_amounts(clean) == [Decimal("300")]


def test_translit_without_common_words() -> None:
    """Круг 10: «a pochemu stolko spishetsya? otkuda komissiya?» оставалось латиницей, и ответа о комиссии не было."""
    assert intent.translit_like("a pochemu stolko spishetsya? otkuda komissiya?")
    assert intent.from_translit("a pochemu stolko spishetsya? otkuda komissiya?") == "а почему столько спишется? откуда комиссия?"
    assert not intent.translit_like("please show my balance")
    assert not intent.translit_like("payment for invoice 315")


def test_currency_code_survives_the_wrong_layout() -> None:
    fixed = intent.fix_layout("plhfdcndeqnt. gjcvjnhtk dsgbcre, nfv cgbcfybt 55 byn 56 rjg jn 17.11.2026")
    assert "55 byn 56 коп" in fixed
