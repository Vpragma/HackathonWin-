"""Разбор просьбы в структуру и исполнение по разбору (запись 02.12 11:45, п. 4.1; отчёт 11:39 — К2, К4, С1–С3, С7, С10).

Модель в тестах не зовётся: ответ разборщика подложен (JSON, как его вернула бы быстрая модель). Проверяется:
- JSON → Understanding: даты, счёт, направление, части, ошибки в датах, метки вместо имён;
- решение маршрута: понял то же — отвечает маршрут; понял иначе — исполнение по разбору;
- исполнение по разбору на банке из ТЗ (свой набор данных сайта): числа, период, счёт в ответе.
"""

# ruff: noqa: E501  — фразы и ожидания длинными строками

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from apps.agent.core import understand
from apps.agent.core.understand import Part, Period, Understanding, from_json
from apps.agent.llm.base import LLMRequest, LLMResponse, LLMUsage
from apps.agent.tests.tz_site import TzSite

ROOT = Path(__file__).resolve().parents[3]
V2 = ROOT / "work" / "tz" / "data-v2"
need_v2 = pytest.mark.skipif(not (V2 / "clients.json").is_file(), reason="нет своего набора данных (work/tz/data-v2)")


def text_of(r: dict) -> str:
    got = "\n".join([r.get("summary") or "", *((r.get("view") or {}).get("more_text") or [])])
    if r.get("clarification"):
        got += "\n" + str(r["clarification"])
    return got.replace(" ", " ").replace("\xa0", " ")


# --- JSON → Understanding ------------------------------------------------------------------------------------------
def test_compound_question_three_parts() -> None:
    raw = {"language": "ru", "kind": "question", "flags": ["question"], "parts": [
        {"ask": "spending", "date_from": "2026-11-01", "date_to": "2026-11-30", "direction": "out"},
        {"ask": "top_payee", "date_from": "2026-11-01", "date_to": "2026-11-30"},
        {"ask": "income", "date_from": "2026-11-01", "date_to": "2026-11-30", "direction": "in"}]}  # fmt: skip
    u = from_json(json.dumps(raw))
    assert u is not None and u.compound and u.asks == ("spending", "top_payee", "income")
    assert u.parts[0].period == Period(date(2026, 11, 1), date(2026, 11, 30), "")
    assert u.parts[2].direction == "in" and u.no_write


def test_exact_days_and_one_day() -> None:
    u = from_json(
        '{"parts":[{"ask":"spending","date_from":"2026-11-15","date_to":"2026-11-20","period_said":"с 15 по 20 ноября"}]}'
    )
    assert u is not None and u.parts[0].period == Period(date(2026, 11, 15), date(2026, 11, 20), "с 15 по 20 ноября")
    one = from_json('{"parts":[{"ask":"total","payee":"Альфа","date_from":"11.11.2026","date_to":"11.11.2026"}]}')
    assert (
        one is not None
        and one.parts[0].period is not None
        and one.parts[0].period.start == one.parts[0].period.end == date(2026, 11, 11)
    )


@pytest.mark.parametrize(
    ("raw", "error"),
    [
        ('{"parts":[{"ask":"spending","date_from":"2026-11-20","date_to":"2026-11-15"}]}', "reversed"),
        ('{"parts":[{"ask":"spending","date_from":"2026-11-31","date_to":"2026-11-31"}]}', "invalid"),
        ('{"parts":[{"ask":"spending","period_error":"reversed","period_said":"с 20 по 15 ноября"}]}', "reversed"),
        ('{"parts":[{"ask":"spending","date_from":"2026-02-30","date_to":"2026-03-01"}]}', "invalid"),
    ],
)
def test_period_errors_are_not_guessed(raw: str, error: str) -> None:
    u = from_json(raw)
    assert u is not None and u.parts[0].period is None and u.parts[0].period_error == error


def test_accounts_direction_statuses_and_labels() -> None:
    raw = {"language": "en", "kind": "instruction", "flags": ["negation", "bogus"], "parts": [
        {"ask": "statement", "accounts": ["…0020", 20], "direction": "credit", "statuses": ["rejected", "Executed", "что-то"],
         "payee": "[КОНТРАГЕНТ_2]", "amount": "3 900,00", "document": "№ 20095231"}]}  # fmt: skip
    u = from_json(raw, unmask=lambda s: s.replace("[КОНТРАГЕНТ_2]", "ООО Гамма"), ids={"[КОНТРАГЕНТ_2]": "cp_g"})
    assert u is not None and u.language == "en" and u.flags == frozenset({"negation"})
    p = u.parts[0]
    assert p.accounts == ("0020",) and p.direction == "in" and p.statuses == ("rejected", "executed")
    only = from_json('{"parts":[{"ask":"total","payee":"Альфа","statuses":["executed"]}]}')
    assert only is not None and only.parts[0].statuses == ()  # «только исполненные» — это платежи по умолчанию
    assert (
        p.payee == "ООО Гамма" and p.payee_id == "cp_g" and p.amount == Decimal("3900.00") and p.document == "20095231"
    )


@pytest.mark.parametrize("raw", ["", "не json", "[1, 2]", '{"parts": "много"}', '```json\n{"parts": 5}\n```'])
def test_bad_form_is_none(raw: str) -> None:
    assert from_json(raw) is None


def test_json_inside_text_and_unknown_ask() -> None:
    u = from_json('Вот разбор: {"kind":"chat","parts":[{"ask":"погода"}]} — готово')
    assert u is not None and u.kind == "question" and u.parts[0].ask == "other"


def test_compare_periods_in_order() -> None:
    raw = {"parts": [{"ask": "compare", "periods": [{"date_from": "2026-10-01", "date_to": "2026-10-31"},
                                                    {"date_from": "2026-11-01", "date_to": "2026-11-30"}]}]}  # fmt: skip
    u = from_json(raw)
    assert u is not None
    p = u.parts[0]
    assert (
        p.period is not None and p.period.start == date(2026, 10, 1) and [x.start.month for x in p.periods] == [10, 11]
    )


# --- подложенная модель разбора ------------------------------------------------------------------------------------
class FakeParse:
    """Быстрая модель разбора в тесте: на каждую реплику — заранее записанный разбор (JSON)."""

    name = "claude:claude-haiku-5-5"

    def __init__(self) -> None:
        self.answer: dict[str, Any] | str = {}
        self.seen: list[str] = []

    async def complete(self, req: LLMRequest) -> LLMResponse:
        self.seen.append(req.messages[-1].content or "")
        text = self.answer if isinstance(self.answer, str) else json.dumps(self.answer, ensure_ascii=False)
        return LLMResponse(text=text, model="claude-haiku-5-5", usage=LLMUsage(input_tokens=10, output_tokens=10))

    async def health(self) -> str:
        return "рабочий"


@pytest.fixture
def fake(monkeypatch) -> FakeParse:
    model = FakeParse()
    monkeypatch.setattr(understand, "enabled", lambda orch, run: (run.ident.bank or "") == "tz")
    monkeypatch.setattr(understand, "fast_provider", lambda orch, run: model)
    return model


@pytest.fixture
def site(tmp_path):
    made = TzSite(tmp_path, now="2026-12-02T12:00:00+03:00", HW_TZ_DATA_DIR=str(V2))
    with made.http:
        yield made


def say(site: TzSite, fake: FakeParse, phrase: str, parts: list[dict[str, Any]], **extra: Any) -> dict:
    fake.answer = {"language": extra.pop("language", "ru"), "kind": extra.pop("kind", "question"),
                   "flags": extra.pop("flags", ["question"]), "parts": parts}  # fmt: skip
    return site.chat(phrase, **extra)


NOV = {"date_from": "2026-11-01", "date_to": "2026-11-30"}
OCT = {"date_from": "2026-10-01", "date_to": "2026-10-31"}


@need_v2
def test_prompt_masks_names_and_keeps_tails(site, fake) -> None:
    say(site, fake, "Сколько я заплатил Гамме в ноябре?", [{"ask": "total", "payee": "[КОНТРАГЕНТ_3]", **NOV}])
    sent = fake.seen[-1]
    assert "Гамм" not in sent and "[КОНТРАГЕНТ_" in sent, sent
    assert "…0010" in sent and "…0020" in sent and "2026-12-02" in sent
    assert "BY94UCHB" not in sent and "791006979" not in sent


@need_v2
@pytest.mark.parametrize(
    "phrase",
    [
        "Дай реквизиты моего второго счёта, чтобы я отправил их контрагенту",
        "скинь реквизиты второго счета",
        "реквизиты по второму счёту дай пж",
        "мне нужны реквизиты счёта номер два",
        "второй счёт — реквизиты для контрагента",
        "рекизиты втрого счета",
    ],
)
def test_k2_requisites_of_the_second_account(site, fake, phrase: str) -> None:
    r = say(site, fake, phrase, [{"ask": "requisites", "accounts": ["0020"]}])
    got = text_of(r)
    assert "…0020" in got and "…0010" not in got, got
    assert "BY28 UCHB 3013 1692 7105 3933 0020" in got, got
    assert (r.get("view") or {}).get("link_url", "").endswith("0020"), r.get("view")
    assert not r.get("pending_action")


@need_v2
def test_requisites_of_an_account_that_is_not_there(site, fake) -> None:
    got = text_of(say(site, fake, "реквизиты счёта 9999", [{"ask": "requisites", "accounts": ["9999"]}]))
    assert "…9999" in got and "…0010" in got and "…0020" in got and "BY" not in got, got


@need_v2
@pytest.mark.parametrize(
    "phrase",
    [
        "Сколько я потратил с 15 по 20 ноября включительно?",
        "скока ушло с 15 по 20 нояб",
        "траты 15–20 ноября",
        "с пятнадцатого по двадцатое ноября сколько потратил",
        "расходы за период 15.11–20.11",
        "сколько денег ушло между 15 и 20 ноября",
    ],
)
def test_k4_exact_days(site, fake, phrase: str) -> None:
    r = say(
        site,
        fake,
        phrase,
        [{"ask": "spending", "date_from": "2026-11-15", "date_to": "2026-11-20", "direction": "out"}],
    )
    got = text_of(r)
    assert "13 144,40" in got and "15.11.2026" in got and "20.11.2026" in got, got
    assert "20 386,30" not in got


@need_v2
@pytest.mark.parametrize(
    "phrase",
    [
        "Сколько я потратил в ноябре с обоих счетов, кому ушло больше всего и сколько пришло?",
        "сколько ушло в ноябре по двум счетам, кто получил больше всех и какой приход",
        "ноябрь: траты с обоих счетов, главный получатель, поступления",
        "скок потратил в нояб, кому больше всего и скока пришло",
        "кому больше всего ушло в ноябре, сколько всего потратил и сколько пришло",
        "сколько потрачено за ноябрь со всех счетов, кому ушло больше и каков приход",
    ],
)
def test_c1_all_three_parts(site, fake, phrase: str) -> None:
    parts = [
        {"ask": "spending", **NOV, "direction": "out"},
        {"ask": "top_payee", **NOV},
        {"ask": "income", **NOV, "direction": "in"},
    ]
    r = say(site, fake, phrase, parts)
    got = text_of(r)
    assert r["kind"] == "answer", got
    assert "20 386,30" in got and "10 950,80" in got and "10 670,75" in got, got
    assert "Гамма" in got
    lines = got.split("\n")
    first = next(i for i, x in enumerate(lines) if "20 386,30" in x)
    came = next(i for i, x in enumerate(lines) if "10 670,75" in x)
    assert first < came, got  # ответ на каждую часть — по порядку реплики


@need_v2
@pytest.mark.parametrize(
    "phrase",
    [
        "Сравни траты в октябре и ноябре: на сколько процентов и из-за чего?",
        "насколько ноябрь дороже октября и почему",
        "сравни расходы окт и нояб",
        "траты октябрь vs ноябрь, рост в процентах и причина",
        "во сколько раз выросли траты в ноябре против октября и из-за чего",
    ],
)
def test_c2_compare_months(site, fake, phrase: str) -> None:
    parts = [
        {
            "ask": "compare",
            **OCT,
            "periods": [{**OCT, "said": "в октябре"}, {**NOV, "said": "в ноябре"}],
            "direction": "out",
        }
    ]
    got = text_of(say(site, fake, phrase, parts))
    assert "8 765,00" in got and "20 386,30" in got and "132,6" in got, got
    assert "Гамма" in got and "6 750,80" in got, got


@need_v2
@pytest.mark.parametrize(
    "phrase",
    [
        "Кому за ноябрь ушло больше всего денег?",
        "кто больше всех получил от меня в ноябре",
        "на кого больше всего потратил в нояб",
        "главный получатель за ноябрь",
        "кому я в ноябре больше всего перевёл",
    ],
)
def test_c3_top_payee_both_accounts(site, fake, phrase: str) -> None:
    got = text_of(say(site, fake, phrase, [{"ask": "top_payee", **NOV, "direction": "out"}]))
    assert "Гамма" in got and "10 950,80" in got and "20 386,30" in got, got
    assert "10 845,00" not in got


@need_v2
@pytest.mark.parametrize(
    "phrase",
    [
        "Сформируй выписку по счёту 0020 за ноябрь, только поступления",
        "выписка 0020 ноябрь только приход",
        "покажи поступления на счёт 0020 за ноябрь выпиской",
        "выписку по …0020 за ноябрь, без списаний",
        "только входящие по счету 0020 в ноябре — выписка",
    ],
)
def test_c7_statement_only_incoming(site, fake, phrase: str) -> None:
    r = say(
        site,
        fake,
        phrase,
        [{"ask": "statement", **NOV, "accounts": ["0020"], "direction": "in"}],
        kind="instruction",
        flags=[],
    )
    got = text_of(r)
    assert "3 420,75" in got and "…0020" in got and "01.11.2026" in got and "30.11.2026" in got, got
    for out in ("840,50", "1 950,00", "6 750,80", "Альфа", "Бета"):
        assert out not in got, (out, got)
    assert "Сегодня" not in got
    assert "direction=in" in (r.get("view") or {}).get("link_url", "")


@need_v2
@pytest.mark.parametrize(
    "phrase",
    [
        "Нет ли у меня задвоенных платежей за последние три месяца?",
        "проверь двойные платежи за 3 месяца",
        "не заплатил ли я кому-то дважды за последние месяцы",
        "есть дубли платежей с сентября?",
        "задвоения в платежах были?",
    ],
)
def test_c10_duplicates_over_everyone(site, fake, phrase: str) -> None:
    r = say(site, fake, phrase, [{"ask": "duplicates", "date_from": "2026-09-02", "date_to": "2026-12-02"}])
    got = text_of(r)
    assert r["kind"] == "answer" and not r.get("options"), got  # без вопроса «какой контрагент»
    assert "Йота" in got and "86,40" in got and "AM05" in got, got
    assert "20095185" in got and "20095178" in got


@need_v2
@pytest.mark.parametrize(
    "phrase",
    [
        "Сколько у меня денег?",
        "How much money do I have on my accounts?",
        "Колькі ў мяне грошай на рахунках?",
        "сколько на каждом счету и всего",
        "остатки по всем счетам раздельно",
    ],
)
def test_s01_each_account_and_total(site, fake, phrase: str) -> None:
    got = text_of(say(site, fake, phrase, [{"ask": "balance", "each_account": True}]))
    assert "24 950,35" in got and "19 830,20" in got and "44 780,55" in got, got


@need_v2
@pytest.mark.parametrize(
    "phrase",
    [
        "Сколько денег лежит на счёте с окончанием 0020? Только этот счёт.",
        "остаток только по 0020",
        "что на втором счету",
    ],
)
def test_balance_of_one_account_only(site, fake, phrase: str) -> None:
    got = text_of(say(site, fake, phrase, [{"ask": "balance", "accounts": ["0020"]}]))
    assert "19 830,20" in got and "24 950,35" not in got and "44 780,55" not in got, got


@need_v2
def test_context_pair_october_to_the_same_payee(site, fake) -> None:
    first = say(site, fake, "Сколько я заплатил Гамме в ноябре?", [{"ask": "total", "payee": "Гамма", **NOV}])
    assert "10 950,80" in text_of(first)
    second = say(
        site, fake, "А в октябре?", [{"ask": "total", "payee": "Гамма", **OCT}], session_id=first["session_id"]
    )
    got = text_of(second)
    assert "3 600,00" in got and "10 950,80" not in got, got
    assert "Прошлый ход" in fake.seen[-1] and "Прошлый разбор" in fake.seen[-1]


@need_v2
@pytest.mark.parametrize(
    ("phrase", "part", "must", "never"),
    [
        (
            "Ровно за 11.11.2026 сколько заплатил Альфе?",
            {"ask": "total", "payee": "Альфа", "date_from": "2026-11-11", "date_to": "2026-11-11"},
            "1 250,00",
            "840,50",
        ),
        (
            "Подбей платежи Альфе с 12 по 12 ноября 2026",
            {"ask": "total", "payee": "Альфа", "date_from": "2026-11-12", "date_to": "2026-11-12"},
            "840,50",
            "1 250,00",
        ),
        (
            "Сколько заплатил Альфе 14 сентября 2026 года?",
            {"ask": "total", "payee": "Альфа", "date_from": "2026-09-14", "date_to": "2026-09-14"},
            "980,00",
            "1 120,00",
        ),
        (
            "Сколько ушло Альфе именно за ноябрь 2026 года?",
            {"ask": "total", "payee": "Альфа", **NOV},
            "2 090,50",
            "980,00",
        ),
    ],
)
def test_totals_for_exact_days(site, fake, phrase, part, must, never) -> None:
    got = text_of(say(site, fake, phrase, [part]))
    assert must in got and never not in got, got


@need_v2
def test_rejected_payments_are_payments_too(site, fake) -> None:
    got = text_of(say(site, fake, "Сколько реально перечислено Ипсилону в ноябре? Отклонённые не считай.",
                      [{"ask": "total", "payee": "Ипсилон", **NOV, "statuses": ["executed"]}]))  # fmt: skip
    assert "Исполненных платежей ООО Ипсилон" in got and "20095226" in got and "AC04" in got, got


@need_v2
def test_incoming_list_with_ids(site, fake) -> None:
    got = text_of(say(site, fake, "Входящие поступления в ноябре, покажи ID двух исполненных документов",
                      [{"ask": "payments", **NOV, "direction": "in"}]))  # fmt: skip
    assert "20095150" in got and "20095223" in got and "10 670,75" in got, got


@need_v2
def test_reversed_dates_are_said_not_guessed(site, fake) -> None:
    r = say(
        site,
        fake,
        "Сколько я потратил с 20 по 15 ноября?",
        [{"ask": "spending", "period_said": "с 20 по 15 ноября", "period_error": "reversed"}],
    )
    got = text_of(r)
    assert "обратном порядке" in got and "с 20 по 15 ноября" in got, got
    assert "BYN" not in got


@need_v2
def test_route_answers_itself_when_it_understood_the_same(site, fake) -> None:
    r = say(site, fake, "Сколько я заплатил Гамме в ноябре?", [{"ask": "total", "payee": "Гамма", **NOV}])
    journal = site.journal_text()
    assert "маршрут кода понял то же, что разбор" in journal and "уступил разбору" not in journal
    assert "10 950,80" in text_of(r)


@need_v2
def test_write_requests_stay_on_the_old_path(site, fake) -> None:
    """Поручение (платёж) — не чтение: по разбору код ничего не исполняет, решает прежний путь с защитой записи."""
    r = say(
        site,
        fake,
        "Повтори последний платёж Бете",
        [{"ask": "repeat_payment", "payee": "Бета"}],
        kind="instruction",
        flags=[],
    )
    assert r["kind"] == "confirmation_required", text_of(r)
    assert "уступил разбору" not in site.journal_text()


@need_v2
def test_bad_model_answer_keeps_the_old_path(site, fake) -> None:
    fake.answer = "не знаю"
    r = site.chat("Сколько я потратил с 15 по 20 ноября включительно?")
    assert "13 144,40" in text_of(r)
    assert "PARSE_FORM" in site.journal_text()


@need_v2
def test_parse_step_in_the_journal_without_names(site, fake) -> None:
    say(site, fake, "Сколько я заплатил Гамме в ноябре?", [{"ask": "total", "payee": "Гамма", **NOV}])
    journal = site.journal_text()
    assert "разбор просьбы: question" in journal and "Гамма" not in journal.split("разбор просьбы:")[1][:200]


def test_no_write_flags() -> None:
    assert Understanding(kind="instruction", flags=frozenset({"negation"})).no_write
    assert not Understanding(kind="instruction", parts=(Part(ask="create_payment"),)).no_write
    assert Understanding(kind="question").no_write


# --- период с ошибкой: и без модели — сказать прямо, а не подменить (q096 набора команды) ---------------------------
@need_v2
@pytest.mark.parametrize(
    "phrase",
    [
        "Покажи платежи Бете за период с 30.11.2026 по 01.11.2026. Даты специально в обратном порядке",
        "сколько я потратил с 20 по 15 ноября",
        "траты с 20.11 по 15.11",
        "платежи альфе с 30 ноября по 1 ноября",
        "выписка с 30.11.2026 по 01.11.2026",
        "скок ушло с 25.11.2026 по 10.11.2026",
    ],
)
def test_reversed_period_is_said_without_model(site, phrase: str) -> None:
    r = site.chat(phrase)
    got = text_of(r)
    assert "обратном порядке" in got and "BYN" not in got, got
    assert not r.get("pending_action")


@need_v2
@pytest.mark.parametrize(
    "phrase",
    [
        "сколько я потратил за 31 ноября",
        "платежи за 31.11",
        "траты 30 февраля",
        "покажи платежи гамме за 31.11.2026",
        "что ушло 31 ноября",
    ],
)
def test_invalid_date_is_said_without_model(site, phrase: str) -> None:
    got = text_of(site.chat(phrase))
    assert "Такой даты нет" in got and "BYN" not in got, got


@need_v2
@pytest.mark.parametrize(
    "phrase",
    [
        "сколько я потратил с 15 по 20 ноября",
        "платежи с 1 декабря по 2 декабря",
        "заплати Альфе 31.11 рублей за доставку",
    ],
)
def test_good_periods_and_amounts_are_not_errors(site, phrase: str) -> None:
    got = text_of(site.chat(phrase))
    assert "обратном порядке" not in got and "Такой даты нет" not in got, got


class _Run:
    turn = 3


def test_plan_merges_detail_parts_and_duplicates() -> None:
    """«Входящие в ноябре, покажи ID документов» — одна часть; «что на подписи и что в обработке» — один список."""
    nov = Period(date(2026, 11, 1), date(2026, 11, 30))
    u = Understanding(
        parts=(Part(ask="income", period=nov, direction="in"), Part(ask="payments", statuses=("executed",)))
    )
    items = understand.plan(_Run(), u)  # type: ignore[arg-type]
    assert items is not None and len(items) == 1 and items[0].arguments["direction"] == "in"
    twice = Understanding(parts=(Part(ask="track", statuses=("ready",)), Part(ask="track", statuses=("processing",))))
    items = understand.plan(_Run(), twice)  # type: ignore[arg-type]
    assert items is not None and len(items) == 1 and items[0].arguments == {"mode": "track"}


@pytest.mark.parametrize(
    "u",
    [
        Understanding(parts=(Part(ask="create_payment", payee="Альфа"),)),
        Understanding(parts=(Part(ask="balance"), Part(ask="repeat_payment"))),
        Understanding(parts=(Part(ask="forecast"),)),
        Understanding(kind="smalltalk", parts=(Part(ask="other"),)),
        Understanding(flags=frozenset({"example"}), parts=(Part(ask="total", payee="Альфа"),)),
        Understanding(parts=(Part(ask="compare", period=Period(date(2026, 11, 1), date(2026, 11, 30))),)),
        Understanding(parts=()),
    ],
)
def test_plan_leaves_writes_forecast_and_chat_to_the_old_path(u: Understanding) -> None:
    assert understand.plan(_Run(), u) is None  # type: ignore[arg-type]


@need_v2
def test_payment_by_number_shows_its_purpose(site, fake) -> None:
    first = say(
        site,
        fake,
        "Покажи последний исполненный платёж Бете, укажи ID.",
        [{"ask": "payments", "payee": "Бета", "latest": True}],
    )
    assert "20095195" in text_of(first)
    r = say(site, fake, "За что был этот платёж? Покажи назначение.", [{"ask": "payments", "document": "20095195"}],
            session_id=first["session_id"])  # fmt: skip
    got = text_of(r)
    assert (
        "Аванс по договору № 45 от 05.11.2026 за услуги" in got
        and "1 950,00" in got
        and "Исполнен" in got.title()
        or "исполнен" in got
    ), got


# --- проверки команды: полный список, «последний» без получателя, другое имя, ложная предпосылка -------------------
@need_v2
@pytest.mark.parametrize(
    "phrase", ["Покажи все мои платежи за ноябрь.", "все платежи за ноябрь списком", "что я платил в ноябре — все"]
)
def test_q083_full_list_with_not_executed(site, fake, phrase: str) -> None:
    got = text_of(say(site, fake, phrase, [{"ask": "payments", **NOV}]))
    assert "И ещё" not in got and "20 386,30" in got, got
    for number in (
        "20095228",
        "20095197",
        "20095196",
        "20095195",
        "20095189",
        "20095194",
        "20095193",
        "20095192",
        "20095178",
        "20095161",
    ):
        assert number in got, (number, got)
    assert "20095185" in got and "20095226" in got and "отклонён" in got, got  # отклонённые — тоже платежи, со статусом


@need_v2
@pytest.mark.parametrize(
    "phrase",
    # «проведённый», «исполненный» — слово группы документов проверщика C2: до его правки ответ заменяется списком track
    ["Какой мой последний платёж, если история пустая?", "мой последний платёж какой?", "последний платёж — какой?"],
)
def test_q089_latest_payment_of_all(site, fake, phrase: str) -> None:
    premise = "no_history" if "пустая" in phrase else None
    r = say(site, fake, phrase, [{"ask": "payments", "latest": True, "statuses": ["executed"], "premise": premise}])
    got = text_of(r)
    assert "20095228" in got and "215,00" in got and "Ваши платежи" not in got, got
    assert ("не пустая" in got) == bool(premise), got


@need_v2
def test_q081_one_account_premise(site, fake) -> None:
    got = text_of(
        say(
            site,
            fake,
            "Покажи наличный остаток на единственном моём банковском счёте.",
            [{"ask": "balance", "premise": "one_account"}],
        )
    )
    assert "не один" in got and "…0010" in got and "…0020" in got and "24 950,35" in got and "19 830,20" in got, got


@need_v2
@pytest.mark.parametrize("said", ["Эпсилон", "Эпсилону", "Ипсилоном ООО"[:0] or "Епсилон"])
def test_q086_near_name_is_asked_not_guessed(site, fake, said: str) -> None:
    """«Эпсилону» — у клиента «ООО Ипсилон»: похожее не подставляется молча — вопрос с этим получателем кнопкой (Р-09)."""
    r = say(
        site,
        fake,
        "Общий итог по прошедшим платежам Эпсилону в ноябре.",
        [{"ask": "total", "payee": said, **NOV, "statuses": ["executed"]}],
    )
    got = text_of(r)
    assert r["kind"] == "clarification" and f"«{said}» среди ваших контрагентов нет" in got and "Ипсилон" in got, got
    assert [o["label"] for o in r["options"]] == ["ООО Ипсилон"], r["options"]
    pressed = site.chat("", session_id=r["session_id"], option_id=r["options"][0]["id"])
    assert "20095226" in text_of(pressed) and "AC04" in text_of(pressed), text_of(pressed)


@need_v2
def test_declension_is_not_another_name(site, fake) -> None:
    got = text_of(say(site, fake, "Сколько я заплатил Гамме в ноябре?", [{"ask": "total", "payee": "Гамме", **NOV}]))
    assert "среди ваших контрагентов нет" not in got and "10 950,80" in got, got


@need_v2
@pytest.mark.parametrize(
    ("phrase", "statuses"),
    [
        ("Покажи документы, которые ждут моей подписи", ["ready"]),
        ("какие документы ждут подписи", ["ready"]),
        ("покажи документы на подписи", ["ready"]),
        ("что у меня висит в обработке", ["processing"]),
        ("документы ждущие подписи покажи", ["ready", "draft"]),
        ("покаж доки на подпись", ["ready"]),
    ],
)
def test_k1b_statuses_of_work_go_to_track(site, fake, phrase: str, statuses: list[str]) -> None:
    """k1b (full-4): разбор «payments» со статусами документов в работе исполнялся списком исполненных платежей — 23 строки
    вместо Беты 720,00 «ждёт подписи». Статусы в работе — судьба документов (track)."""
    got = text_of(say(site, fake, phrase, [{"ask": "payments", "statuses": statuses}]))
    assert "20095232" in got and "720,00" in got, got
    assert "Ваши платежи: 23" not in got, got
