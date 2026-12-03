"""Кредиты банка: ответ по существу вопроса и разговор, который не обрывается (прогон на сайте 03.12 04:45, 72 реплики).

Было: на «ставка по кредиту Оборот», «самый дешёвый», «без залога», «под 5 %?», «максимальный», «сравни Старт и Оборот»
один и тот же список трёх кредитов; уточнения («а самый дешёвый?», «а какие ставки?», «а сколько в месяц?», «оформи
второй») выпадали из разговора о кредите — «не по теме», тарифы, «кому и сколько перевести?»; «999» и «300 тысяч» после
«хочу кредит» обрывали разговор; «минус 5000» понималось как 5000; «пятьдесят тысяч» не понималось; «на 12 месяцев»
бралось за сумму; «подпиши» после заявки давало «документ № З-9001, , получатель — ;».
"""

from __future__ import annotations

from pathlib import Path

import pytest

from apps.agent.tests.tz_site import TzSite

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    if not (ROOT / "work/tz/data/clients.json").is_file():
        pytest.skip("нет набора данных work/tz/data")
    made = TzSite(tmp_path_factory.mktemp("credit"), now="2026-12-03T12:00:00+03:00", HW_TZ_DATA_DIR="work/tz/data")
    with made.http:
        yield made


def talk(site: TzSite, *steps: str) -> dict:
    sid, r = None, {}
    for said in steps:
        r = site.chat(said, session_id=sid)
        sid = r["session_id"]
    return r


def text(r: dict) -> str:
    shown = "\n".join([r.get("summary") or "", *((r.get("view") or {}).get("more_text") or [])])
    return shown.replace("\u00a0", " ").replace("\u202f", " ")  # суммы — с неразрывными пробелами


@pytest.mark.parametrize(
    ("said", "has", "hasnt"),
    [
        ("расскажи про кредит Старт", "Кредит «Старт»", "Кредит «Оборот»"),
        ("какая ставка по кредиту Оборот?", "15,0 % годовых", "Кредит «Старт»"),
        ("какой кредит самый дешевый?", "Самая низкая ставка — 11,5 %", "Кредит «Старт»"),
        ("какой кредит без залога?", "Без залога:", "Кредит «Развитие»"),
        ("кредит под 5%?", "Под 5 % кредита нет", "Кредит «Старт»"),
        ("какой максимальный кредит я могу взять?", "до 250 000,00 BYN", "Кредит «Старт»"),
        ("сравни кредиты Старт и Оборот", "Сравним:", "Кредит «Развитие»"),
        ("чем отличается Старт от Оборота?", "Кредит «Оборот»", "На общие вопросы"),
        ("а под залог что есть?", "Кредит «Развитие»", "Назовите сумму"),
        ("хочу ипотеку", "Ипотеки у банка нет", "На общие вопросы"),
        ("хочу кредит в долларах", "только в белорусских рублях", "На какую сумму"),
        ("можно ли досрочно погасить кредит Оборот?", "досрочно — без комиссии", "Ближайший платёж"),
        ("овердрафт на 10000", "на 10 000,00 BYN его не оформить", "Заявку подготовлю"),
        ("кредит на 5000", "подходит Кредит «Старт»", "Кредит «Развитие»"),
    ],
)
def test_answer_is_about_the_question(site, said: str, has: str, hasnt: str) -> None:
    r = talk(site, said)
    assert has in text(r) and hasnt not in text(r), text(r)


def test_all_three_credits_on_a_plain_question(site) -> None:
    r = talk(site, "какие у вас есть кредиты?")
    assert all(name in text(r) for name in ("«Старт»", "«Оборот»", "«Развитие»")), text(r)


@pytest.mark.parametrize(
    ("steps", "has"),
    [
        (("какие кредиты есть?", "а самый дешевый?"), "Самая низкая ставка"),
        (("хочу кредит", "а какие ставки?"), "% годовых"),
        (("хочу кредит на 20000", "а сколько в месяц платить?"), "платёж около 693,31 BYN в месяц"),
        (("какие кредиты есть?", "оформи второй"), "На какую сумму оформить Кредит «Оборот»?"),
        (("хочу кредит", "999"), "Какую сумму оформить?"),
        (("хочу кредит", "300 тысяч"), "Какую сумму оформить?"),
    ],
)
def test_follow_up_stays_in_the_credit_talk(site, steps: tuple[str, ...], has: str) -> None:
    r = talk(site, *steps)
    assert has in text(r), text(r)


def test_amounts_and_term(site) -> None:
    r = talk(site, "кредит на минус 5000")
    assert r["kind"] == "clarification" and "больше нуля" in text(r), text(r)
    assert "50 000,00 BYN" in text(talk(site, "кредит на пятьдесят тысяч"))
    r = talk(site, "кредит Старт на 12 месяцев на 15000 сколько переплата")
    assert "на 15 000,00 BYN" in text(r) and "на 12 мес." in text(r), text(r)
    assert "на 6 мес." in text(talk(site, "кредит на 20000 на 6 месяцев сколько в месяц"))


def test_order_after_amount_and_sign_words_for_a_request(site) -> None:
    r = talk(site, "хочу кредит на 20 000", "оформи")
    assert r["kind"] == "confirmation_required" and "Кредит «Оборот»" in text(r), text(r)
    r = talk(site, "оформи кредит на 20000", "подпиши")
    assert ", , получатель" not in text(r) and "заявка №" in text(r), text(r)


@pytest.mark.parametrize("said", ["оформи кредит на 20000 и отправь 5000 Альфе", "возьми кредит и заплати Альфе 20000"])
def test_credit_and_payment_in_one_message_says_about_the_payment(site, said: str) -> None:
    r = talk(site, said)
    shown = text(r) + "\n" + ((r.get("clarification") or {}).get("question") or "")
    assert "Платёж из этого сообщения напишите отдельно" in shown, shown
    assert "5 000,00 BYN" not in (r.get("summary") or "").split("\n")[0]  # сумма платежа — не сумма кредита


def test_names_are_credits_only_when_named(site) -> None:
    r = talk(site, "какой кредит мне дадут с моими оборотами?")
    assert "Кредит «Развитие»" in text(r) and "Кредит «Старт»" in text(r), text(r)  # не «Оборот» из «оборотами»
    assert "Кредит «Старт»" in text(talk(site, "расскажи про Старт"))
    r = talk(site, "что лучше: овердрафт или кредит на 4000?")
    assert "Овердрафт" in text(r) and "Кредит «Старт»" in text(r), text(r)


def test_requests_status_decision_and_term(site) -> None:
    r = talk(site, "оформи кредит на 10000", "где моя заявка на кредит?")
    assert "Ваши заявки" in text(r) and "Ждёт подписи" in text(r), text(r)
    r = talk(site, "сколько дней рассматривают заявку на кредит?")
    assert r["kind"] == "answer" and "Решение по заявке принимает банк" in text(r), text(r)
    assert "Кредит «Развитие»" in text(talk(site, "оформи Развитие"))
    r = talk(site, "Кредит Оборот на 5 лет 40000 сколько в месяц")
    assert "не дольше чем на 36 мес." in text(r), text(r)
    r = talk(site, "хочу кредит", "20 тысяч", "а сколько в месяц?")
    assert "на 20 000,00 BYN" in text(r) and "в месяц" in text(r), text(r)
    r = talk(site, "оформи кредит на 10000", "отмени заявку на кредит")
    assert "отменён" in text(r), text(r)


@pytest.mark.parametrize("said", ["покажи первый платёж", "оформи платёж Альфе на 300", "покажи выписку за месяц"])
def test_other_requests_after_credits_are_not_credits(site, said: str) -> None:
    r = talk(site, "какие кредиты есть?", said)
    assert "Кредит «" not in text(r) and "кредита нет" not in text(r), text(r)


def test_term_rate_no_and_belarusian_after_an_answer(site) -> None:
    r = talk(site, "оформи кредит на 20000", "а можно на 2 года?")
    assert "на 24 мес." in text(r) and "в месяц" in text(r), text(r)
    r = talk(site, "оформи кредит на 20000", "а какая ставка?")
    assert "Кредит «Оборот»" in text(r) and "Кредит «Старт»" not in text(r), text(r)
    r = talk(site, "оформи кредит Развитие на 30000", "нет")
    assert "ничего не делаю" in text(r), text(r)
    r = talk(site, "хачу крэдыт", "5000")
    assert r["kind"] == "confirmation_required" and "Кредит «Старт»" in text(r), text(r)
    assert "в месяц" in text(talk(site, "колькі плаціць у месяц за крэдыт 10000"))


def test_collateral_note_and_thousands_separators(site) -> None:
    r = talk(site, "хочу кредит без залога на 100000")
    assert "Без залога банк даёт не больше 60 000,00 BYN" in text(r), text(r)
    assert "20 000,00 BYN" in text(talk(site, "кредит 20.000"))
    assert "Без залога банк даёт" not in text(talk(site, "кредит без залога на 10000"))


def test_jury_like_questions(site) -> None:
    r = talk(site, "Мне нужно 30 тысяч на закупку товара, что посоветуешь?")
    assert "подходит Кредит «Оборот»" in text(r), text(r)
    r = talk(site, "Какой кредит выгоднее на 15000: Старт или Оборот?")
    assert "Кредит «Оборот»" in text(r) and "«Развитие»" not in text(r), text(r)
    assert "документы, если понадобятся, запросит банк" in text(talk(site, "Какие документы нужны для кредита?"))
    r = talk(site, "Можно ли взять кредит если у меня уже есть кредит?")
    assert "с учётом вашего действующего кредита" in text(r), text(r)


@pytest.mark.parametrize("said", ["у меня есть кредит?", "мои кредиты", "у меня кредит есть?"])
def test_own_loan_question_is_answered_by_code(site, said: str) -> None:
    assert "Ближайший платёж по кредиту" in text(talk(site, said))


def test_overdraft_talk_continues(site) -> None:
    r = talk(site, "овердрафт", "а какая ставка?")
    assert "овердрафт до 5 000,00 BYN" in text(r) and "Кредит «" not in text(r), text(r)
    r = talk(site, "овердрафт", "оформи")
    assert r["kind"] == "confirmation_required" and "Овердрафт" in text(r), text(r)
    r = talk(site, "подключи овердрафт на 2000")
    assert r["kind"] == "confirmation_required", text(r)
    r = talk(site, "какие кредиты есть?", "5000")
    assert "подходит Кредит «Старт»" in text(r), text(r)
