"""Правила разбора фраз «Деньги под контролем»: пять и больше формулировок на операцию, включая разговорные,
с опечаткой и по-белорусски; и фразы, которые эти правила забирать не должны."""

from __future__ import annotations

import pytest

from apps.agent.tools.money.stub_rules import categories, filter_word, match

CASES: dict[str, list[tuple[str, dict]]] = {
    "get_statement_report": [
        ("Выписка за три месяца, только где есть Evolution", {"word": "Evolution"}),
        ("Покажи выписку за полгода со словом «Эволюшн»", {"word": "Эволюшн"}),
        ("скинь выписку с лета где упоминается Evolution", {"word": "Evolution"}),
        ("Выпиши поступления от Evolution за 3 месяца", {"word": "Evolution", "direction": "income"}),
        ("Пакажы выпіску за тры месяцы, дзе ёсць Evolution", {"word": "Evolution"}),
        ("Выписка за квартал в PDF", {}),
        ("Регулярно ли приходит оплата от Evolution? Покажи поступления", {"word": "Evolution"}),
    ],
    "analyze_spending": [
        ("Куда я трачу больше — на поездки или на продукты?", {"categories": ["travel", "groceries"]}),
        ("Сколько ушло на топливо с лета?", {"categories": ["fuel"]}),
        ("скока я трачу на кафе", {"categories": ["cafe"]}),
        ("Колькі пайшло на паліва за паўгода?", {"categories": ["fuel"]}),
        ("Кому я плачу чаще всего?", {"group_by": "counterparty", "sort": "count"}),
        ("Покажи расходы по месяцам", {"group_by": "month"}),
        ("Сравни траты на такси и на связь", {"categories": ["transport", "telecom"]}),
    ],
    "get_spending_trends": [
        ("На что я стал тратить больше, чем обычно?", {}),
        ("Какие расходы выросли против обычного?", {}),
        ("на что я стал больше тратить чем обычно", {}),
        ("На што я стаў траціць больш, чым звычайна?", {}),
        ("Расходы выросли в октябре — на что?", {}),
    ],
    "find_savings": [
        ("Как мне сэкономить?", {}),
        ("Где я переплачиваю?", {}),
        ("как бы мне сэканомить", {}),
        ("Як мне зэканоміць?", {}),
        ("Покажи, где я теряю деньги", {}),
    ],
    "compare_cards": [
        ("Какая карта с кэшбэком мне выгоднее?", {}),
        ("Подбери мне карту с кэшбэком", {}),
        ("какая карта выгоднее при моих тратах", {}),
        ("Какая карта с кешбеком выгаднее?", {}),
        ("Посчитай кэшбэк по картам за год", {"months": 12}),
    ],
    "get_loan_info": [
        ("Когда платёж по кредиту и хватит ли денег?", {}),
        ("Сколько мне ещё платить по кредиту?", {}),
        ("скока осталось по кредиту", {}),
        ("Калі плацёж па крэдыце?", {}),
        ("Покажи график платежей по кредиту", {}),
    ],
    "create_loan_repayment": [
        ("Внеси досрочно 2 000", {"amount": "2 000"}),
        ("Погаси кредит досрочно на 1 000, уменьши платёж", {"amount": "1 000", "mode": "reduce_payment"}),
        ("хочу досрочна внести 1500 по кредиту и сократить срок", {"amount": "1500", "mode": "reduce_term"}),
        ("Зрабі датэрміновае пагашэнне крэдыту на 700", {"amount": "700"}),
        ("Хочу закрыть кредит полностью", {"mode": "full"}),
        ("Досрочное погашение 900 — платёж меньше", {"amount": "900", "mode": "reduce_payment"}),
    ],
    "order_card": [
        ("Оформи карту «Поездки»", {"product": "Поездки"}),
        ("Закажи карту «Обед»", {"product": "Обед"}),
        ("хочу карту «Дорога», оформи", {"product": "Дорога"}),
        ("Замов карту «Всё включено»", {"product": "Всё включено"}),
        ("Оформи мне самую выгодную карту с кэшбэком", {}),
    ],
    "change_tariff_plan": [
        ("Смени пакет услуг на «Лёгкий»", {"plan": "Лёгкий"}),
        ("Перейди на пакет «Лёгкий»", {"plan": "Лёгкий"}),
        ("хочу поменять пакет услуг на «Бизнес»", {"plan": "Бизнес"}),
        ("Подключи пакет «Лёгкий» вместо моего", {"plan": "Лёгкий"}),
        ("Хочу сменить пакет услуг", {}),
    ],
    "create_certificate_request": [
        ("Справка об остатке на английском", {"kind": "certificate_balance", "language": "en"}),
        ("Нужна справка об остатке на счёте для визы", {"language": "en"}),
        ("Закажи справку, что у меня на счёте есть деньги", {"kind": "certificate_balance"}),
        ("справка о наличии счета нужна", {"kind": "certificate_account"}),
        ("Зрабі даведку аб астатку на рахунку", {"kind": "certificate_balance"}),
    ],
}


@pytest.mark.parametrize(
    ("operation", "phrase", "expected"), [(op, p, a) for op, rows in CASES.items() for p, a in rows]
)
def test_phrase_goes_to_operation(operation: str, phrase: str, expected: dict) -> None:
    found = match(phrase)
    assert found is not None, phrase
    name, args = found
    assert name == operation, (phrase, name)
    for key, value in expected.items():
        assert args.get(key) == value, (phrase, key, args)


def test_every_operation_has_five_phrasings() -> None:
    assert all(len(rows) >= 5 for rows in CASES.values())


# Фразы первой и второй волны остаются своим операциям: правила «денег» их не забирают.
@pytest.mark.parametrize(
    "phrase",
    [
        "Покажи выписку за ноябрь",
        "Сделай выписку за ноябрь в Excel",
        "Сколько ушло на аренду за квартал?",
        "На что я больше всего трачу?",
        "Какой овердрафт мне доступен?",
        "Дадут мне кредит на новый станок?",
        "Подай заявку на кредит",
        "Заблокируй карту",
        "Подними лимит по карте до 5 000",
        "Закажи справку об оборотах за год",
        "Заплати Ковалёву 800 за аренду",
        "Сколько у меня денег?",
        "Сколько стоит платёж в другой банк?",
        "Хватит ли денег до конца месяца?",
    ],
)
def test_other_phrases_are_not_taken(phrase: str) -> None:
    assert match(phrase) is None, phrase


def test_amount_and_mode_come_only_from_words() -> None:
    assert match("Внеси досрочно")[1] == {}
    assert "mode" not in match("Внеси досрочно 2 000")[1], "вариант графика не угадывается"
    assert "amount" not in match("Погаси кредит полностью")[1], "сумму полного погашения даёт банк"


def test_filter_word_and_categories() -> None:
    assert filter_word("выписка, только где есть Evolution Interior") == "Evolution Interior"
    assert filter_word("выписка в PDF") is None
    assert filter_word("выписка по слову «аренда»") == "аренда"
    assert categories("на поездки или на продукты") == ["travel", "groceries"]
    assert categories("на продукты или на поездки") == ["groceries", "travel"]
    assert categories("на аренду") == []
