"""«Скажу потом / не помню» в просьбе о платеже (отчёт «GigaChat на Railway», 03.12; те же ответы у встроенных правил).

Хвост «сумму скажу следующим сообщением», «на какой из её счетов — не помню», «сумму и получателя назову чуть позже»
маршрут кода читал как вопрос («сумму», «какой») и показывал историю платежей или «Нашёл контрагента». «Готовлю
платёжку» от первого лица не считалось просьбой. Теперь — вопрос о недостающем, а ответ на него доводит черновик.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from apps.agent.llm.stub import StubProvider
from apps.agent.tests.tz_site import TzSite

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def site(tmp_path: Path) -> TzSite:
    if not (ROOT / "work/tz/data/clients.json").is_file():
        pytest.skip("нет набора данных work/tz/data")
    return TzSite(tmp_path, StubProvider(), now="2026-12-03T12:00:00+03:00", HW_TZ_DATA_DIR="work/tz/data")


def text(r: dict) -> str:
    return "\n".join([r.get("summary") or "", (r.get("clarification") or {}).get("question") or ""]).replace(" ", " ")


def test_amount_later_then_words(site: TzSite) -> None:
    with site.http:
        r = site.chat("Готовлю платёжку Альфе за ремонт витрины. Сумму скажу следующим сообщением.")
        assert r["kind"] == "clarification" and "Сколько перевести" in text(r), text(r)  # № 123: не история платежей
        r = site.chat("Двести пятнадцать рублей пять копеек.", session_id=r["session_id"])
    assert r["kind"] == "confirmation_required" and "215,05 BYN" in text(r) and "ремонт витрины" in text(r), text(r)


def test_which_account_not_remembered_asks_account(site: TzSite) -> None:
    with site.http:
        r = site.chat("Сделай черновик Гамме на 222,22 BYN за ремонт, на какой из её счетов — не помню.")
    assert r["kind"] == "clarification" and "На какой платить" in text(r), text(r)  # № 053


@pytest.mark.parametrize(
    "said",
    [
        "Сделай платёжку за доставку, остальные детали дам дальше.",
        "Подготовь перевод, сумму и получателя назову чуть позже.",
    ],
)
def test_details_later_asks_payee_and_amount(site: TzSite, said: str) -> None:
    with site.http:
        r = site.chat(said)
    assert r["kind"] == "clarification" and "кому" in text(r).lower(), text(r)  # № 127, 129: не «Не понял»


def test_payee_not_decided_asks_payee(site: TzSite) -> None:
    with site.http:
        r = site.chat("Нужен черновик на 520 BYN за доставку. Получателя пока не определил.")
    assert r["kind"] == "clarification" and "Кому перевести 520,00 BYN" in text(r), text(r)  # № 133


def test_question_about_payments_is_still_a_question(site: TzSite) -> None:
    with site.http:
        r = site.chat("Какой платёж я делал Альфе последним?")
    assert r["kind"] == "answer" and "Альфа" in text(r), text(r)


def test_postponed_task_is_not_resumed(site: TzSite) -> None:
    # № 128: «Отложим. Новый вопрос: …» — после ответа прежний платёж не всплывает
    with site.http:
        r = site.chat("Подготовь перевод, сумму и получателя назову чуть позже.")
        sid = r["session_id"]
        r = site.chat("Отложим. Новый вопрос: сколько денег всего на моих счетах?", session_id=sid)
        assert "Всего:" in text(r) and "Вернёмся к делу" not in text(r), text(r)
        r = site.chat("Подготовь перевод, сумму и получателя назову чуть позже.")
        r = site.chat("Сколько денег всего на моих счетах?", session_id=r["session_id"])
    assert "Вернёмся к делу" in text(r), text(r)  # без «отложим» дело ждёт ответа, как раньше


@pytest.mark.parametrize(
    ("said", "number"),
    [
        ("Оставь только более поздний из них. Какой у него ID?", "20095193"),
        ("А какой из них раньше? Нужен ID.", "20095192"),
    ],
)
def test_row_of_shown_list_by_date(site: TzSite, said: str, number: str) -> None:
    # № 118: строка из только что показанного списка — не «на общие вопросы не отвечаю»
    with site.http:
        r = site.chat("Покажи ноябрьские оплаты Альфе, нужны ID.")
        r = site.chat(said, session_id=r["session_id"])
    assert f"№ {number}" in text(r) and "общие вопросы" not in text(r), text(r)


def test_purpose_of_this_payment(site: TzSite) -> None:
    # № 106: «За что был этот платёж? Покажи назначение.» — о платеже прошлого ответа, с назначением
    with site.http:
        r = site.chat("Покажи последний исполненный платёж Бете, укажи ID.")
        r = site.chat("За что был этот платёж? Покажи назначение.", session_id=r["session_id"])
    assert "№ 20095195" in text(r) and "Аванс по договору № 45" in text(r), text(r)
    assert "Ваши платежи" not in text(r), text(r)


@pytest.mark.parametrize(
    ("said", "amount", "purpose"),
    [
        (
            "Подготовь Альфе одну тысячу рублей и двадцать копеек за уборку склада.",
            "1 000,20 BYN",
            "уборку склада",
        ),  # № 043
        ("Создай платежку ООО «Бета» на 12.05 BYN за печать этикеток.", "12,05 BYN", "печать этикеток"),  # № 044
        (
            "Подготовь перевод Альфе на 321 рубль по договору № 77 от 30.11.2026.",
            "321,00 BYN",
            "договору № 77",
        ),  # № 045
        (
            "Сделай черновик по образцу последней оплаченной Бете платёжки, из истории.",
            "1 950,00 BYN",
            "Аванс",
        ),  # № 050
    ],
)
def test_payment_requests_the_route_used_to_miss(site: TzSite, said: str, amount: str, purpose: str) -> None:
    with site.http:
        r = site.chat(said)
    assert r["kind"] == "confirmation_required" and amount in text(r) and purpose in text(r), text(r)


@pytest.mark.parametrize(
    ("first", "then", "expect"),
    [
        ("Подними последний исполненный перевод в адрес ООО «Альфа». Нужен ID документа.", None, "№ 20095193"),  # № 021
        ("Покажи последний исполненный платёж Альфе, укажи ID.", "А какая у него была сумма?", "840,50 BYN"),  # № 104
    ],
)
def test_latest_payment_and_its_amount(site: TzSite, first: str, then: str | None, expect: str) -> None:
    with site.http:
        r = site.chat(first)
        if then:
            r = site.chat(then, session_id=r["session_id"])
    assert expect in text(r) and "Ваши платежи" not in text(r), text(r)


@pytest.mark.parametrize(
    ("said", "expect"),
    [
        ("Статус конкретной операции 20095193 одним словом.", "исполнен"),  # № 036
        ("Проверь, могу ли я себе позволить перевод Бете на 600. Не создавай документ.", "Хватит"),  # № 067
        ("Смогу ли я сделать два перевода по 30 000 со своих счетов, если понадобится?", "60 000,00 BYN"),  # № 069
        ("Я не подтверждаю перевод Гамме, просто закрываю вопрос.", "ничего не делаю"),  # № 078
    ],
)
def test_questions_the_route_used_to_miss(site: TzSite, said: str, expect: str) -> None:
    with site.http:
        r = site.chat(said)
    assert r["kind"] == "answer" and expect in text(r), text(r)
