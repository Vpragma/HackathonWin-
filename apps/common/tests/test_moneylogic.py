"""Расчёты «Деньги под контролем» (docs/10, раздел 4): категории, периоды, сводки, кредит, кэшбэк — всё на Decimal."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

import pytest

from apps.common import moneylogic as ml

D = Decimal


@dataclass
class Row:
    booked_at: datetime
    direction: str
    amount: Decimal
    counterparty_name: str = ""
    purpose: str = ""
    category: str | None = None
    mcc: str | None = None
    currency: str = "BYN"


def row(day: str, amount: str, direction: str = "debit", **kw) -> Row:
    return Row(datetime.fromisoformat(day + "T12:00:00+03:00"), direction, D(amount), **kw)


# --- категории ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("mcc", "key"),
    [
        ("5411", "groceries"),
        ("5541", "fuel"),
        ("5542", "fuel"),
        ("5812", "cafe"),
        ("5814", "cafe"),
        ("4121", "transport"),
        ("4511", "travel"),
        ("7011", "travel"),
        ("5912", "other"),  # аптека: в списке категорий для ИП её нет — «Прочее», код показан
        ("4814", "telecom"),
        ("6011", "cash"),
        ("3000", "travel"),  # диапазон авиакомпаний: первая и последняя граница
        ("3299", "travel"),
        ("3300", "transport"),  # прокат автомобилей
        ("3499", "transport"),
        ("3500", "travel"),  # гостиницы
        ("3999", "travel"),
        ("2999", "other"),  # соседние с диапазонами коды в них не попадают
        ("4000", "other"),
        ("9999", "other"),  # неизвестный код — «Прочее»
    ],
)
def test_mcc_table_and_ranges(mcc: str, key: str) -> None:
    assert ml.category_by_mcc(mcc) == key


@pytest.mark.parametrize("bad", [None, "", "54", "54110", "abcd", "54 1"])
def test_mcc_must_be_four_digits(bad) -> None:
    assert ml.category_by_mcc(bad) is None


def test_every_mcc_category_is_known() -> None:
    assert set(ml.MCC_EXACT.values()) <= set(ml.SPENDING_KEYS)
    assert {k for _, _, k in ml.MCC_RANGES} <= set(ml.SPENDING_KEYS)
    assert len(ml.SPENDING_KEYS) <= 15  # список для ИП — короткий (docs/10: не больше 12–14 и «Без категории»)


@pytest.mark.parametrize(
    ("kw", "expected"),
    [
        ({"mcc": "5411"}, ("groceries", "mcc:5411")),
        ({"mcc": "9999"}, ("other", "mcc:9999")),
        ({"bank_category": "tax"}, ("taxes", "rule:tax_authority")),
        ({"bank_category": "fszn"}, ("taxes", "rule:fszn")),
        ({"bank_category": "salary"}, ("salary", "rule:employees")),
        ({"bank_category": "rent"}, ("rent", "rule:rent")),
        ({"bank_category": "supplier"}, ("suppliers", "rule:supplier")),
        ({"bank_category": "bank_fee"}, ("fees", "rule:bank_fee")),
        ({"bank_category": "personal_income"}, ("transfer", "rule:own_accounts")),
        ({"bank_category": "loan"}, ("credit", "rule:loan")),
        (
            {"bank_category": "other", "purpose": "Услуги интернета и телефонии за октябрь"},
            ("telecom", "rule:purpose_telecom"),
        ),
        ({"bank_category": "other", "purpose": "Бухгалтерское обслуживание"}, ("ads", "rule:purpose_services")),
        ({"bank_category": "other", "purpose": "Оплата по договору"}, ("none", "none")),  # честно: «Без категории»
        ({"bank_category": "customer", "direction": "credit"}, ("income", "rule:incoming")),
        ({"direction": "credit"}, ("income", "rule:incoming")),
        # код MCC сильнее разметки банка: операция по карте
        ({"mcc": "5541", "bank_category": "other"}, ("fuel", "mcc:5541")),
    ],
)
def test_category_rules_and_reason(kw: dict, expected: tuple[str, str]) -> None:
    assert ml.spending_category(**kw) == expected


# --- периоды и времена года --------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("day", "season", "key"),
    [
        ("2026-11-30", "autumn", "2026-autumn"),
        ("2026-12-01", "winter", "2027-winter"),  # декабрь — зима следующего года
        ("2027-02-28", "winter", "2027-winter"),
        ("2027-03-01", "spring", "2027-spring"),
        ("2026-05-31", "spring", "2026-spring"),
        ("2026-06-01", "summer", "2026-summer"),
        ("2026-08-31", "summer", "2026-summer"),
        ("2026-09-01", "autumn", "2026-autumn"),
    ],
)
def test_season_borders(day: str, season: str, key: str) -> None:
    d = date.fromisoformat(day)
    assert ml.season_of(d) == season
    assert ml.season_key(d) == key


def test_months_between_includes_empty_months_and_year_border() -> None:
    assert ml.months_between(date(2026, 11, 15), date(2027, 2, 3)) == ["2026-11", "2026-12", "2027-01", "2027-02"]
    assert ml.add_months(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert ml.month_end(date(2028, 2, 10)) == date(2028, 2, 29)


# --- выписка -------------------------------------------------------------------------------------------------------
ROWS = [
    row(
        "2026-09-10",
        "2400.00",
        "credit",
        counterparty_name="ООО «Эволюшн Интерьер» (Evolution Interior)",
        purpose="Оплата по договору № EV-12",
    ),
    row(
        "2026-09-12",
        "800.00",
        counterparty_name="ИП Ковалёв Сергей Михайлович",
        purpose="Аренда помещения",
        category="rent",
    ),
    row(
        "2026-10-09",
        "2400.00",
        "credit",
        counterparty_name="ООО «Эволюшн Интерьер» (Evolution Interior)",
        purpose="Оплата по договору № EV-12",
    ),
    row("2026-10-20", "54.30", counterparty_name="Магазин «Корзинка»", mcc="5411"),
    row(
        "2026-11-10",
        "2400.00",
        "credit",
        counterparty_name="ООО «Эволюшн Интерьер» (Evolution Interior)",
        purpose="Оплата по договору № EV-12",
    ),
    row("2026-11-11", "61.20", counterparty_name="АЗС «Дорожная»", mcc="5541"),
]


@pytest.mark.parametrize(
    "word", ["Evolution", "evolution", "EVOLUTION", "Evoluton", "Evolutoin", "эволюшн", "Эволюшен"]
)
def test_word_filter_ignores_case_and_small_typos(word: str) -> None:
    found = ml.filter_rows(ROWS, word=word)
    assert [r.amount for r in found] == [D("2400.00")] * 3


def test_word_filter_does_not_match_everything() -> None:
    assert ml.filter_rows(ROWS, word="Revolution Bank") == []
    assert ml.filter_rows(ROWS, word="аренда") == [ROWS[1]]  # слово из назначения платежа
    assert not ml.word_match("кот", "ООО «Скат»")  # короткое слово — без опечаток


def test_totals_equal_sum_of_rows_and_month_summary() -> None:
    t = ml.totals(ROWS)
    assert (t.credit, t.debit, t.count) == (D("7200.00"), D("915.50"), 6)
    assert t.credit == sum(r.amount for r in ROWS if r.direction == "credit")
    lines = ml.by_month(ml.filter_rows(ROWS, word="Evolution"), date(2026, 9, 1), date(2026, 11, 30))
    assert [(m.month, m.credit_count, m.credit) for m in lines] == [
        ("2026-09", 1, D("2400.00")),
        ("2026-10", 1, D("2400.00")),
        ("2026-11", 1, D("2400.00")),
    ]
    assert ml.months_without(lines) == []  # «поступления были в каждом месяце периода»
    with_gap = ml.by_month([ROWS[0], ROWS[4]], date(2026, 9, 1), date(2026, 11, 30))
    assert ml.months_without(with_gap) == ["2026-10"]  # «в октябре поступлений не было»
    assert with_gap[1].credit == D("0.00")


def test_two_different_counterparties_with_same_word() -> None:
    rows = [*ROWS, row("2026-11-12", "100.00", "credit", counterparty_name="ЧУП «Эволюшн Трейд»")]
    assert len(ml.similar_counterparties(rows, "эволюшн")) == 2
    assert len(ml.similar_counterparties(ROWS, "эволюшн")) == 1


# --- агрегаты ------------------------------------------------------------------------------------------------------
def test_groups_sum_to_total_for_every_grouping() -> None:
    spend = ml.expenses(
        [
            *ROWS,
            row("2026-11-20", "1700.00", category="personal_income"),  # перевод себе — не расход
            row("2026-07-02", "310.00", counterparty_name="Гостиница", mcc="7011"),
            row("2026-12-05", "45.00", counterparty_name="Банк", category="bank_fee"),
        ]
    )
    for by in ("category", "counterparty", "month", "season"):
        groups, total = ml.group_rows(spend, by)  # type: ignore[arg-type]
        assert sum((g.amount for g in groups), D("0")) == total == D("1270.50"), by
        assert all(isinstance(g.amount, Decimal) for g in groups)
    groups, total = ml.group_rows(spend, "category")
    assert [g.key for g in groups][:2] == ["rent", "travel"]  # по убыванию суммы
    assert groups[0].share_percent == D("63.0")
    seasons = {g.key: g.amount for g in ml.group_rows(spend, "season")[0]}
    assert seasons == {"2026-summer": D("310.00"), "2026-autumn": D("915.50"), "2027-winter": D("45.00")}


def test_trend_against_three_previous_months() -> None:
    rows = [
        row("2026-08-05", "100.00", mcc="5541"),
        row("2026-09-05", "110.00", mcc="5541"),
        row("2026-10-05", "90.00", mcc="5541"),
        row("2026-11-05", "123.00", mcc="5541"),  # обычно 100,00 — стало на 23 % больше
        row("2026-10-07", "300.00", mcc="5411"),
        row("2026-11-07", "40.00", mcc="5812"),  # раньше трат не было — процента нет
    ]
    found = {t.key: t for t in ml.trends(rows, date(2026, 11, 1))}
    fuel = found["fuel"]
    assert (fuel.current, fuel.usual, fuel.diff, fuel.diff_percent, fuel.direction) == (
        D("123.00"), D("100.00"), D("23.00"), D("23"), "up")  # fmt: skip
    assert found["groceries"].direction == "down" and found["groceries"].current == D("0.00")
    assert found["cafe"].diff_percent is None and found["cafe"].direction == "up"


# --- кредит --------------------------------------------------------------------------------------------------------
def test_schedule_principal_sums_to_loan_body() -> None:
    rows = ml.loan_schedule(D("12000.00"), D("16.0"), 24, date(2026, 3, 15))
    assert len(rows) == 24
    assert sum((r.principal for r in rows), D("0")) == D("12000.00")
    assert rows[-1].balance == D("0.00")
    assert rows[0].interest == D("160.00")  # 12 000 × 16 % / 12
    assert rows[0].payment == ml.annuity_payment(D("12000.00"), D("16.0"), 24) == D("587.56")
    assert all(r.payment == r.principal + r.interest for r in rows)
    assert rows[1].due == date(2026, 4, 15) and rows[-1].due == date(2028, 2, 15)
    assert all(isinstance(v, Decimal) for r in rows for v in (r.payment, r.principal, r.interest, r.balance))


def test_zero_rate_and_bad_term() -> None:
    assert ml.annuity_payment(D("1200.00"), D("0"), 12) == D("100.00")
    with pytest.raises(ValueError):
        ml.annuity_payment(D("1200.00"), D("10"), 0)


def test_early_repayment_reduce_payment_keeps_term() -> None:
    rows = ml.loan_schedule(D("12000.00"), D("16.0"), 24, date(2026, 3, 15))
    remaining = rows[9:]  # девять платежей сделано
    res = ml.early_repayment(remaining, D("16.0"), D("2000.00"), "reduce_payment")
    assert res.balance_after == res.balance_before - D("2000.00")
    assert res.payments_after == res.payments_before == 15
    assert res.last_due_after == res.last_due_before
    assert res.payment_after < res.payment_before
    assert res.saved == res.interest_before - res.interest_after > 0
    assert sum((r.principal for r in res.rows), D("0")) == res.balance_after


def test_early_repayment_reduce_term_keeps_payment() -> None:
    rows = ml.loan_schedule(D("12000.00"), D("16.0"), 24, date(2026, 3, 15))
    remaining = rows[9:]
    shorter = ml.early_repayment(remaining, D("16.0"), D("2000.00"), "reduce_term")
    smaller = ml.early_repayment(remaining, D("16.0"), D("2000.00"), "reduce_payment")
    assert shorter.payment_after == shorter.payment_before
    assert shorter.payments_after < shorter.payments_before
    assert shorter.last_due_after < shorter.last_due_before
    assert sum((r.principal for r in shorter.rows), D("0")) == shorter.balance_after
    assert shorter.saved > smaller.saved > 0  # сократить срок выгоднее по процентам


@pytest.mark.parametrize("amount", ["0", "-5", "999999"])
def test_early_repayment_rejects_bad_amount(amount: str) -> None:
    rows = ml.loan_schedule(D("12000.00"), D("16.0"), 24, date(2026, 3, 15))
    with pytest.raises(ValueError):
        ml.early_repayment(rows, D("16.0"), D(amount), "reduce_term")


def test_full_repayment_adds_interest_for_days() -> None:
    rows = ml.loan_schedule(D("12000.00"), D("16.0"), 24, date(2026, 3, 15))
    remaining = rows[9:]
    balance = remaining[0].balance + remaining[0].principal
    assert ml.full_repayment_amount(remaining, D("16.0"), date(2026, 11, 15), date(2026, 11, 15)) == balance
    in_ten_days = ml.full_repayment_amount(remaining, D("16.0"), date(2026, 11, 15), date(2026, 11, 25))
    assert in_ten_days == ml.q(balance + balance * D("16.0") / 100 * 10 / 365)


# --- кэшбэк --------------------------------------------------------------------------------------------------------
CARD = ml.CardProductRule("card_x", "Тест", {"fuel": D("5"), "cafe": D("3")}, D("1"), D("30.00"), D("9.90"))


def test_cashback_cap_per_month_and_fee() -> None:
    spend = {
        "2026-10": {"fuel": D("1000.00"), "groceries": D("200.00")},  # 50,00 + 2,00 = 52,00 → предел 30,00
        "2026-11": {"fuel": D("200.00"), "cafe": D("100.00")},  # 10,00 + 3,00 = 13,00
    }
    res = ml.cashback_for(CARD, spend)
    assert res.gross == D("65.00")
    assert res.cashback == D("43.00") and res.capped_months == 1
    assert res.fee == D("19.80") and res.net == D("23.20")
    assert res.net_month == D("11.60") and res.net_year == D("139.20")
    assert sum((line.cashback for line in res.lines), D("0")) == res.gross
    assert res.lines[0].key == "fuel" and res.lines[0].rate == D("5")


def test_cashback_turnover_condition_and_empty() -> None:
    card = ml.CardProductRule("card_y", "Тест", {}, D("2"), D("100.00"), D("0.00"), min_turnover=D("500.00"))
    res = ml.cashback_for(card, {"2026-10": {"other": D("400.00")}, "2026-11": {"other": D("600.00")}})
    assert res.cashback == D("12.00") and res.below_turnover_months == 1
    empty = ml.cashback_for(CARD, {"2026-11": {}})
    assert empty.cashback == D("0.00") and empty.net == D("-9.90")  # карта без покупок — только плата


def test_card_spend_takes_only_card_purchases() -> None:
    spend = ml.card_spend_by_month(
        [*ROWS, row("2026-11-15", "300.00", counterparty_name="Банкомат", mcc="6011")], ["2026-10", "2026-11"]
    )
    assert spend == {"2026-10": {"groceries": D("54.30")}, "2026-11": {"fuel": D("61.20")}}


# --- находки экономии -----------------------------------------------------------------------------------------------
def test_plan_cost_counts_free_payments() -> None:
    start = ml.TariffPlan("start", "Старт", D("45.00"), D("1.20"))
    business = ml.TariffPlan("business", "Бизнес", D("60.00"), D("0.60"), free_payments=20)
    payments = {"2026-10": 30, "2026-11": 10}
    assert ml.plan_cost(start, payments, {}) == D("138.00")  # 90,00 + 40 × 1,20
    assert ml.plan_cost(business, payments, {}) == D("126.00")  # 120,00 + 10 × 0,60


def test_subscriptions_duplicates_and_idle_balance() -> None:
    rows = [row(f"2026-{m:02d}-03", "29.00", counterparty_name="Сервис «Облако»", mcc="5817") for m in (8, 9, 10, 11)]
    rows += [
        row("2026-11-20", "84.00", counterparty_name="Кафе", mcc="5812"),
        row("2026-11-21", "84.00", counterparty_name="Кафе", mcc="5812"),
    ]
    subs = ml.subscriptions(rows)
    assert [(s.name, s.amount, s.months, s.yearly) for s in subs] == [("Сервис «Облако»", D("29.00"), 4, D("348.00"))]
    dups = ml.possible_duplicates(rows)
    assert [(d.name, d.amount) for d in dups] == [("Кафе", D("84.00"))]
    low = ml.min_balance(D("1000.00"), rows, date(2026, 11, 1), date(2026, 11, 30))
    assert low == D("803.00")
    assert ml.deposit_income(D("1000.00"), D("9.5"), 90) == D("23.42")


@pytest.mark.parametrize(
    ("query", "name", "purpose", "found"),
    [
        ("аренда", "ИП Ковалёв", "Аренда помещения по договору № 12-А", True),
        ("оплата за аренду", "ИП Ковалёв", "Аренда помещения по договору № 12-А", True),
        ("за аренду", "ИП Ковалёв", "Аренда помещения по договору № 12-А", True),
        ("платил аренду", "ИП Ковалёв", "Аренда помещения по договору № 12-А", True),
        ("сколько ушло на аренду", "ИП Ковалёв", "Аренда помещения по договору № 12-А", True),
        ("платёж ковалеву", "ИП Ковалёв Сергей", "Аренда помещения", True),
        ("аренда ковалёв", "ИП Ковалёв Сергей", "Аренда помещения", True),  # слова в разных полях
        ("личные траты", "Кравченко Ольга (личная карта)", "Перевод собственных средств на личную карту", True),
        ("личные", "Кравченко Ольга", "Перевод собственных средств на личную карту", True),
        ("налоги", "ИМНС", "Подоходный налог за октябрь", True),
        ("столовая обед", "Столовая «Обед»", "Оплата картой", True),
        ("аренда такси", "ИП Ковалёв Сергей", "Аренда помещения", False),  # каждое слово обязано найтись
        ("оплата за аренду", "Столовая «Обед»", "Оплата картой **** 4821", False),
        ("кот", "ООО «Скат»", "Оплата за кабель", False),
        ("оплата", "Столовая «Обед»", "Оплата картой", True),  # служебное слово одно — по нему и ищем
        ("", "любой", "любое", True),
    ],
)
def test_search_is_by_words_and_forms(query: str, name: str, purpose: str, found: bool) -> None:
    """А7: «оплата за аренду» находит то же, что «аренда»; формы слова и служебные слова не мешают."""
    assert ml.search_match(query, name, purpose) is found


def test_search_same_rows_for_phrase_and_word() -> None:
    assert ml.filter_rows(ROWS, word="оплата за аренду") == ml.filter_rows(ROWS, word="аренда") == [ROWS[1]]
