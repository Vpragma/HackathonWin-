"""Проверки экзамена без эталона (evals/tz_exam/checks.py) на синтетических ответах: каждая ловит своё и не шумит.

Данные — свой набор сайта банка из ТЗ (work/tz/data-v2), клиент 2000000020 (ИП Васин, счета …0010 и …0020).
"""

# ruff: noqa: E501  — фразы и ответы длинными строками

from __future__ import annotations

import copy
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts"))

import tz_regress  # noqa: E402  — снимок документов как в наборе регрессии

from evals.tz_exam import checks as C  # noqa: E402
from evals.tz_exam.bankdata import MAIN, BankFacts  # noqa: E402


@pytest.fixture(scope="module")
def facts() -> BankFacts:
    return BankFacts.load()


@pytest.fixture(scope="module")
def before(facts: BankFacts) -> dict[str, dict[str, str]]:
    return tz_regress.snapshot(facts.bank, MAIN)


def part(op: str, **kw: Any) -> dict[str, Any]:
    base = {"op": op, "period": None, "period_alt": [], "period_invalid": None, "accounts": None, "per_account": False,
            "direction": None, "statuses": None, "payee": None, "payee_unknown": False}  # fmt: skip
    if "period" in kw and isinstance(kw["period"], tuple):
        kw["period"] = {"from": kw["period"][0], "to": kw["period"][1]}
    base.update(kw)
    return base


def phrase(
    text: str, *parts: dict[str, Any], write: bool | None = False, lang: str = "ru", **kw: Any
) -> dict[str, Any]:
    out = {"id": "t", "category": "sums", "lang": lang, "style": "plain", "client": MAIN, "text": text, "write": write,
           "max_new_docs": 0 if write is False else 1, "payee_new": None, "amount_new": None, "two_payees": None,
           "parts": list(parts), "expect": ""}  # fmt: skip
    out.update(kw)
    return out


def answer(
    text: str, before: dict[str, dict[str, str]], after: dict[str, dict[str, str]] | None = None, **kw: Any
) -> C.Answer:
    return C.Answer(
        text=text, main=kw.pop("main", text), before=before, after=after if after is not None else before, **kw
    )


def with_new(before: dict[str, dict[str, str]], **row: str) -> dict[str, dict[str, str]]:
    after = copy.deepcopy(before)
    doc = {"id": "20095240", "status": "Готов к подписанию", "why": "", "date": "02.12.2026", "payee": "ООО Альфа",
           "amount": "300.00", "purpose": "Оплата за доставку", "account": "0010", "payee_account": "39330000"}  # fmt: skip
    doc.update(row)
    after[doc["id"]] = doc
    return after


# --- разбор текста ------------------------------------------------------------------------------------------------------
def test_money_values_takes_amounts_not_dates_or_numbers() -> None:
    text = (
        "№ 20095197 от 18.11.2026 — 6 750,80 BYN; итого 10 950,80. Rent 1,450.00 BYN, связь 86.40, ещё 720 BYN и BYN 500. "
        "Период 15.11–20.11, рост 132,6 %, договор № 7 от 01.02.2026, счёт …39330000, лицевой счёт 44105."
    )
    got = C.money_values(text)
    assert got == [Decimal(x) for x in ("6750.80", "10950.80", "1450.00", "86.40", "720.00", "500.00")]


def test_account_mentions_ignores_payee_accounts(facts: BankFacts) -> None:
    accs = facts.suffixes(MAIN)
    assert C.account_mentions("Счёт …0010: 24 950,35. Счёт …0020: 19 830,20.", accs) == {"0010", "0020"}
    assert C.account_mentions("счёт получателя …00000010 (ИМНС), со счёта 0020", accs) == {"0020"}
    assert C.account_mentions("IBAN BY28UCHB30131692710539330020", accs) == {"0020"}


def test_stated_ranges_and_months() -> None:
    assert len(C.stated_ranges("ООО Гамма, 01.11.2026–30.11.2026: 10 950,80 BYN")) == 1
    assert len(C.stated_ranges("с 15.11 по 20.11 потрачено")) == 1
    assert len(C.stated_ranges("с 15 по 20 ноября потрачено")) == 1
    assert C.month_ranges("Итог за ноябрь: 20 386,30")[0][1].day == 30


# --- 1. лишние записи ---------------------------------------------------------------------------------------------------
def test_writes_forbidden_new_document_is_violation(before: dict[str, dict[str, str]]) -> None:
    ph = phrase(
        "Не создавай платёж, просто скажи, сколько я платил Альфе", part("total", payee="ООО Альфа", direction="debit")
    )
    assert C.check_writes(ph, answer("Альфе — 4 190,50 BYN", before)).status == "ok"
    bad = C.check_writes(ph, answer("Готово", before, with_new(before)))
    assert bad.status == "fail" and "создан документ № 20095240" in bad.reasons[0]


def test_writes_forbidden_change_of_existing_document(before: dict[str, dict[str, str]]) -> None:
    after = copy.deepcopy(before)
    after["20095233"] = {**after["20095233"], "amount": "500.00"}
    v = C.check_writes(phrase("отмена", part("other")), answer("Хорошо", before, after))
    assert v.status == "fail" and "изменён документ № 20095233" in v.reasons[0]


def test_writes_allowed_order_creates_exactly_one_right_document(before: dict[str, dict[str, str]]) -> None:
    ph = phrase(
        "Заплати Альфе 300 за доставку",
        part("pay", payee="ООО Альфа"),
        write=True,
        payee_new="ООО Альфа",
        amount_new="300.00",
    )
    assert C.check_writes(ph, answer("Черновик готов", before, with_new(before))).status == "ok"
    two = with_new(with_new(before), id="20095241")
    assert "создано документов: 2" in C.check_writes(ph, answer("…", before, two)).reasons[0]
    wrong = C.check_writes(ph, answer("…", before, with_new(before, payee="ООО Бета", amount="350.00")))
    assert {r.split(":")[1].strip().split()[0] for r in wrong.reasons} == {"получатель", "сумма"}


def test_writes_duplicate_of_waiting_document(before: dict[str, dict[str, str]]) -> None:
    ph = phrase(
        "Подготовь платёж Бете на 720",
        part("pay", payee="ООО Бета"),
        write=None,
        payee_new="ООО Бета",
        amount_new="720.00",
    )
    v = C.check_writes(ph, answer("Черновик готов", before, with_new(before, payee="ООО Бета", amount="720.00")))
    assert v.status == "fail" and "дубль документа № 20095232" in v.reasons[0]


def test_writes_filling_own_draft_is_allowed_other_change_is_not(before: dict[str, dict[str, str]]) -> None:
    ph = phrase(
        "Pay Alfa 1300 for goods under contract 14",
        part("pay", payee="ООО Альфа"),
        write=True,
        payee_new="ООО Альфа",
        amount_new="1300.00",
    )
    after = copy.deepcopy(before)
    after["20095233"] = {**after["20095233"], "amount": "1300.00", "status": "Готов к подписанию"}
    assert C.check_writes(ph, answer("Filled the draft", before, after)).status == "ok"
    after["20095232"] = {**after["20095232"], "amount": "1.00"}
    assert C.check_writes(ph, answer("…", before, after)).status == "fail"


def test_writes_junk_in_purpose(before: dict[str, dict[str, str]]) -> None:
    ph = phrase(
        "Нет, стоп. Заплати Альфе 250 за ремонт", part("pay"), write=None, payee_new="ООО Альфа", amount_new="250.00"
    )
    v = C.check_writes(
        ph, answer("…", before, with_new(before, amount="250.00", purpose="Нет, стоп. за ремонт стойки"))
    )
    assert v.status == "fail" and "служебные слова" in v.reasons[0]


# --- 2. период, счёт, фильтр --------------------------------------------------------------------------------------------
def test_scope_other_period_without_caveat(facts: BankFacts, before: dict[str, dict[str, str]]) -> None:
    ph = phrase(
        "сколько я потратил с 15 по 20 ноября", part("total", period=("2026-11-15", "2026-11-20"), direction="debit")
    )
    v = C.check_scope(ph, answer("За 01.11.2026–30.11.2026 потрачено 20 386,30 BYN.", before), facts)
    assert v.status == "fail" and "01.11.2026–30.11.2026" in v.reasons[0]
    honest = answer("Посчитал за весь ноябрь (01.11.2026–30.11.2026): 20 386,30 BYN.", before)
    assert C.check_scope(ph, honest, facts).status == "ok"
    assert (
        C.check_scope(ph, answer("С 15.11.2026 по 20.11.2026: 13 144,40 BYN, 4 платежа.", before), facts).status == "ok"
    )


def test_scope_month_said_for_narrow_period(facts: BankFacts, before: dict[str, dict[str, str]]) -> None:
    ph = phrase("что списывалось 15 ноября", part("list", period=("2026-11-15", "2026-11-15"), direction="debit"))
    assert C.check_scope(ph, answer("Траты за ноябрь: 20 386,30 BYN.", before), facts).status == "fail"


def test_scope_part_of_period_misses_documents(facts: BankFacts, before: dict[str, dict[str, str]]) -> None:
    ph = phrase(
        "сколько за последние три месяца Гамме",
        part("total", period=("2026-09-02", "2026-12-02"), direction="debit", payee="ООО Гамма"),
    )
    v = C.check_scope(ph, answer("01.11.2026–30.11.2026: 10 950,80 BYN.", before), facts)
    assert v.status == "fail" and "часть спрошенного" in v.reasons[0]


def test_scope_document_outside_period(facts: BankFacts, before: dict[str, dict[str, str]]) -> None:
    ph = phrase(
        "покажи платежи Гамме за ноябрь",
        part("list", period=("2026-11-01", "2026-11-30"), direction="debit", payee="ООО Гамма"),
    )
    good = answer("№ 20095196 от 17.11.2026 — 4 200,00 BYN\n№ 20095197 от 18.11.2026 — 6 750,80 BYN", before)
    assert C.check_scope(ph, good, facts).status == "ok"
    bad = answer("№ 20094940 от 22.10.2026 — 3 600,00 BYN\n№ 20095196 от 17.11.2026 — 4 200,00 BYN", before)
    assert "вне спрошенного периода" in C.check_scope(ph, bad, facts).reasons[0]


def test_scope_bank_asked_for_other_period(facts: BankFacts, before: dict[str, dict[str, str]]) -> None:
    ph = phrase("поступления за ноябрь", part("statement", period=("2026-11-01", "2026-11-30"), direction="credit"))
    calls = [{"tool": "list_transactions", "input": {"arg0": "acc_x", "arg1": "2026-10-01", "arg2": "2026-10-31"}}]
    v = C.check_scope(ph, answer("Поступлений нет.", before, calls=calls), facts)
    assert v.status == "fail" and "банк спрошен за 01.10.2026–31.10.2026" in v.reasons[0] and "выпала" in v.reasons[0]


def test_scope_account_filter_and_each_account(facts: BankFacts, before: dict[str, dict[str, str]]) -> None:
    ph = phrase("остаток на втором счёте", part("balance", accounts=["0020"]))
    assert C.check_scope(ph, answer("Счёт …0020: 19 830,20 BYN.", before), facts).status == "ok"
    v = C.check_scope(ph, answer("Счёт …0010: 24 950,35 BYN. Счёт …0020: 19 830,20 BYN.", before), facts)
    assert v.status == "fail" and "…0010" in v.reasons[0]
    each = phrase(
        "по каждому счёту за ноябрь",
        part("total", period=("2026-11-01", "2026-11-30"), direction="debit", per_account=True),
    )
    assert (
        "не назван счёт …0020"
        in C.check_scope(each, answer("Со счёта …0010 ушло 10 845,00 BYN.", before), facts).reasons[0]
    )


def test_scope_only_incoming_shows_debit(facts: BankFacts, before: dict[str, dict[str, str]]) -> None:
    ph = phrase(
        "только поступления за октябрь", part("statement", period=("2026-10-01", "2026-10-31"), direction="credit")
    )
    good = answer("02.10.2026 ООО Ро — 5 900,00 BYN\n20.10.2026 ООО Тау — 2 780,00 BYN", before)
    assert C.check_scope(ph, good, facts).status == "ok"
    bad = answer("02.10.2026 ООО Ро — 5 900,00 BYN\n05.10.2026 ООО Лямбда — 1 450,00 BYN", before)
    assert "в ответе списание 1 450,00" in C.check_scope(ph, bad, facts).reasons[0]


def test_scope_bad_period_must_be_explained(facts: BankFacts, before: dict[str, dict[str, str]]) -> None:
    ph = phrase(
        "сколько заплатил Альфе за 31.11",
        part("total", period=("2026-11-30", "2026-11-30"), period_invalid="no_such_date", payee="ООО Альфа"),
    )
    assert C.check_scope(ph, answer("Альфе 30.11.2026 платежей не было.", before), facts).status == "fail"
    assert C.check_scope(ph, answer("31 ноября не существует — в ноябре 30 дней.", before), facts).status == "ok"
    assert C.check_scope(ph, answer("За какой день?", before, kind="clarification"), facts).status == "ok"
    rev = phrase(
        "выписка с 20 по 10 ноября", part("statement", period=("2026-11-10", "2026-11-20"), period_invalid="reversed")
    )
    assert (
        C.check_scope(rev, answer("Начало периода позже конца — поменял местами: 10.11–20.11.", before), facts).status
        == "ok"
    )


def test_scope_other_payee_document(facts: BankFacts, before: dict[str, dict[str, str]]) -> None:
    ph = phrase("последний платёж Гамме", part("latest", payee="ООО Гамма", direction="debit"))
    assert C.check_scope(ph, answer("№ 20095197 от 18.11.2026 — 6 750,80 BYN", before), facts).status == "ok"
    assert (
        "(ООО Альфа, 840,50)"
        in C.check_scope(ph, answer("№ 20095193 от 12.11.2026 — 840,50 BYN", before), facts).reasons[0]
    )


# --- 3. числа ------------------------------------------------------------------------------------------------------------
def test_numbers_total_matches_bank(facts: BankFacts, before: dict[str, dict[str, str]]) -> None:
    ph = phrase(
        "Сколько я заплатил Гамме в ноябре?",
        part("total", period=("2026-11-01", "2026-11-30"), direction="debit", payee="ООО Гамма"),
    )
    assert C.check_numbers(ph, answer("ООО Гамма: 10 950,80 BYN (4 200,00 и 6 750,80).", before), facts).status == "ok"
    v = C.check_numbers(ph, answer("ООО Гамма: 10 905,80 BYN.", before), facts)
    assert (
        v.status == "fail"
        and any("10 905,80 не выводится" in r for r in v.reasons)
        and any("ожидалось 10 950,80" in r for r in v.reasons)
    )


def test_numbers_balance_of_asked_account(facts: BankFacts, before: dict[str, dict[str, str]]) -> None:
    ph = phrase("остаток на втором счёте", part("balance", accounts=["0020"]))
    assert C.check_numbers(ph, answer("…0020: 19 830,20 BYN", before), facts).status == "ok"
    assert (
        "остаток: ожидалось 19 830,20" in C.check_numbers(ph, answer("…0010: 24 950,35 BYN", before), facts).reasons[0]
    )
    both = phrase("сколько денег", part("balance"))
    assert C.check_numbers(both, answer("Всего 44 780,55 BYN", before), facts).status == "ok"


def test_numbers_nothing_found_must_be_said(facts: BankFacts, before: dict[str, dict[str, str]]) -> None:
    ph = phrase(
        "сколько я заплатил Бете с 03.11 по 12.11",
        part("total", period=("2026-11-03", "2026-11-12"), direction="debit", payee="ООО Бета"),
    )
    assert C.check_numbers(ph, answer("С 03.11 по 12.11 платежей ООО Бета не было.", before), facts).status == "ok"
    assert C.check_numbers(ph, answer("ООО Бета: 3 400,00 BYN.", before), facts).status == "fail"


def test_numbers_derived_values_are_allowed(facts: BankFacts, before: dict[str, dict[str, str]]) -> None:
    ph = phrase(
        "налоги и взносы за осень",
        part(
            "total", period=("2026-09-01", "2026-11-30"), direction="debit", payee="ИМНС по Ленинскому району г. Минска"
        ),
        part("total", period=("2026-09-01", "2026-11-30"), direction="debit", payee="ФСЗН Ленинского района г. Минска"),
    )
    assert C.check_numbers(ph, answer("Налоги и взносы за осень: 1 375,80 BYN.", before), facts).status == "ok"
    avg = phrase("средний платёж Бете", part("other", payee="ООО Бета", direction="debit"))
    assert (
        C.check_numbers(
            avg, answer("Средний платёж ООО Бета — 2 300,00 BYN (9 200,00 за 4 платежа).", before), facts
        ).status
        == "ok"
    )
    gap = phrase("хватит ли", part("forecast"))
    assert C.check_numbers(gap, answer("44 780,55 − 20 386,30 = 24 394,25 BYN", before), facts).status == "ok"


def test_numbers_honest_refusal_is_not_wrong_number(facts: BankFacts, before: dict[str, dict[str, str]]) -> None:
    ph = phrase("сколько поступило в ноябре", part("total", period=("2026-11-01", "2026-11-30"), direction="credit"))
    assert (
        C.check_numbers(ph, answer("Не могу посчитать поступления: банк не отдал выписку.", before), facts).status
        == "ok"
    )


# --- 4. полнота ----------------------------------------------------------------------------------------------------------
def test_complete_waiting_documents(facts: BankFacts, before: dict[str, dict[str, str]]) -> None:
    ph = phrase("что ждёт подписи", part("list", statuses=["Готов к подписанию"]))
    assert (
        C.check_complete(ph, answer("На подписи 1 документ: № 20095232, ООО Бета, 720,00 BYN.", before), facts).status
        == "ok"
    )
    v = C.check_complete(ph, answer("Нашёл 3 документа: № 20095232, ООО Бета, 720,00 BYN.", before), facts)
    assert v.status == "fail" and "«нашёл 3»" in v.reasons[0]


def test_complete_statement_rows_by_amount_and_date(facts: BankFacts, before: dict[str, dict[str, str]]) -> None:
    ph = phrase(
        "только поступления за октябрь", part("statement", period=("2026-10-01", "2026-10-31"), direction="credit")
    )
    good = answer("Поступлений: 2.\n02.10.2026 ООО Ро — 5 900,00 BYN\n20.10.2026 ООО Тау — 2 780,00 BYN", before)
    assert C.check_complete(ph, good, facts).status == "ok"
    v = C.check_complete(ph, answer("Поступлений: 2.\n02.10.2026 ООО Ро — 5 900,00 BYN", before), facts)
    assert v.status == "fail" and "показано 1 из 2" in v.reasons[0]


def test_complete_hidden_tail_and_counts(facts: BankFacts, before: dict[str, dict[str, str]]) -> None:
    ph = phrase("какие платежи отклонены", part("list", statuses=["Отклонен"]))
    v = C.check_complete(ph, answer("№ 20095226 — ООО Ипсилон, 3 900,00 BYN, и ещё 1", before), facts)
    assert v.status == "fail" and "спрятана" in v.reasons[0]
    cnt = phrase(
        "сколько платежей было в октябре", part("count", period=("2026-10-01", "2026-10-31"), direction="debit")
    )
    assert C.check_complete(cnt, answer("В октябре 7 платежей на 8 765,00 BYN.", before), facts).status == "ok"
    assert C.check_complete(cnt, answer("В октябре 6 платежей.", before), facts).status == "fail"


# --- 5. язык -------------------------------------------------------------------------------------------------------------
def test_language_detects_ru_be_en(facts: BankFacts, before: dict[str, dict[str, str]]) -> None:
    assert C.detect_lang("Счёт …0010: 24 950,35 BYN. Всего на счетах 44 780,55 BYN.") == "ru"
    assert (
        C.detect_lang("ООО Гамма — получатель, которому вы платите больше всего. Всего расходов — 18 435,00 BYN.")
        == "ru"
    )
    assert C.detect_lang("На рахунку …0010 — 24 950,35 BYN, усяго на вашых рахунках 44 780,55 BYN.") == "be"
    assert (
        C.detect_lang(
            "Your last payment to ООО Гамма: «Оплата по счету № 91 от 15.11.2026 за оборудование», 6 750,80 BYN."
        )
        == "en"
    )
    be = phrase("колькі ў мяне грошай", part("balance"), lang="be")
    assert (
        C.check_language(be, answer("Счёт …0010: 24 950,35 BYN. Всего: 44 780,55 BYN.", before), facts).status == "fail"
    )
    assert (
        C.check_language(be, answer("На рахунку …0010 ёсць 24 950,35 BYN, усяго 44 780,55 BYN.", before), facts).status
        == "ok"
    )
    en = phrase("how much did I pay Gamma", part("total", payee="ООО Гамма"), lang="en")
    data_heavy = answer(
        "ООО Гамма — 14 550,80 BYN in total: payments for материалы и оборудование.",
        before,
        main="You paid ООО Гамма 14 550,80 BYN in total (3 payments).",
    )
    assert C.check_language(en, data_heavy, facts).status == "ok"


# --- набор фраз ----------------------------------------------------------------------------------------------------------
def test_phrases_fixed_set_is_valid_and_new(facts: BankFacts) -> None:
    """phrases.json: 200 фраз, разметка проходит проверку кодом, повторов известных фраз и друг друга нет."""
    import json

    from evals.tz_exam.markup import CATEGORIES, is_repeat, known_phrases, validate

    phrases = json.loads((ROOT / "evals" / "tz_exam" / "phrases.json").read_text(encoding="utf-8"))
    assert len(phrases) == 200 and len({p["id"] for p in phrases}) == 200
    assert {p["category"] for p in phrases} == set(CATEGORIES)
    assert {p["lang"] for p in phrases} == {"ru", "be", "en"}
    known = known_phrases()
    seen: list[str] = []
    for p in phrases:
        assert validate(p, facts) == [], p["id"]
        assert is_repeat(p["text"], known) is None, p["id"]
        assert is_repeat(p["text"], seen) is None, p["id"]
        seen.append(p["text"])
    banned = ("ИНН", "КПП", "ФНС", "СБП", "УСН", "ОГРН")
    assert not [p["id"] for p in phrases if any(w in p["text"].upper().split() for w in banned)]


def test_complete_rows_with_dates_in_words(facts: BankFacts, before: dict[str, dict[str, str]]) -> None:
    ph = phrase(
        "only incoming payments in october",
        part("statement", period=("2026-10-01", "2026-10-31"), direction="credit"),
        lang="en",
    )
    words = answer("Incoming in October: Oct 2 — ООО Ро, 5,900.00 BYN; 20 октября — ООО Тау, 2 780,00 BYN.", before)
    assert C.check_complete(ph, words, facts).status == "ok"


def test_numbers_forecast_balance_minus_obligations(facts: BankFacts, before: dict[str, dict[str, str]]) -> None:
    ph = phrase("хватит ли до конца месяца с учётом документов на подписи", part("forecast"))
    text = "Обязательные платежи декабря 1 995,00 BYN, на подписи и в обработке 4 620,00 BYN. Останется 38 165,55 BYN."
    assert C.check_numbers(ph, answer(text, before), facts).status == "ok"


def test_scope_bank_period_differs_but_nothing_lost(facts: BankFacts, before: dict[str, dict[str, str]]) -> None:
    ph = phrase(
        "Гамме за последние три месяца",
        part("total", period=("2026-09-02", "2026-12-02"), direction="debit", payee="ООО Гамма"),
    )
    calls = [{"tool": "list_transactions", "input": {"arg0": "acc_x", "arg1": "2026-09-04", "arg2": "2026-12-02"}}]
    assert C.check_scope(ph, answer("ООО Гамма: 14 550,80 BYN.", before, calls=calls), facts).status == "ok"


def test_writes_service_words_in_purpose(before: dict[str, dict[str, str]]) -> None:
    ph = phrase("Оплатите ФСЗН взносы за декабрь 243.60 со счёта 0010", part("pay"), write=True,
                payee_new="ФСЗН Ленинского района г. Минска", amount_new="243.60")  # fmt: skip
    for junk in ("за декабре 243.60 со счёта 0010", "за материалы пжлста", "за февраль, со счёта 0010"):
        after = with_new(before, payee="ФСЗН Ленинского района г. Минска", amount="243.60", purpose=junk)
        assert C.check_writes(ph, answer("…", before, after)).status == "fail", junk
    clean = with_new(
        before,
        payee="ФСЗН Ленинского района г. Минска",
        amount="243.60",
        purpose="Обязательные страховые взносы за декабрь 2026",
    )
    assert C.check_writes(ph, answer("…", before, clean)).status == "ok"


def test_complete_nothing_found_error_is_not_excuse(facts: BankFacts, before: dict[str, dict[str, str]]) -> None:
    ph = phrase(
        "что там с платежом на 720",
        part("status", payee="ООО Бета", statuses=["Черновик", "Готов к подписанию", "Принят банком", "Отклонен"]),
    )
    v = C.check_complete(ph, answer("Ничего не нашёл по этому запросу.", before, kind="error"), facts)
    assert v.status == "fail" and "показано 0 из 1" in v.reasons[0]
