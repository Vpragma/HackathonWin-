"""Круг проверяющих 4: висящий вопрос не съедает чужие вопросы, названный покупатель — назван."""

from __future__ import annotations

import pytest

from apps.agent.core import answers
from apps.agent.tests.test_bank_caps import Stand
from apps.agent.tools.said_name import said_name

BILL = "выставь счёт покупателю ООО Ромашка 300 за услуги"
BACK = "Вернёмся к делу. Кому выставить счёт?"


@pytest.fixture(scope="module")
def stand(tmp_path_factory: pytest.TempPathFactory):  # noqa: ANN201
    s = Stand(str(tmp_path_factory.mktemp("round4")))
    with s.agent, s.banks["a"], s.banks["b"]:
        yield s


@pytest.mark.parametrize("bank", ["a", "b"])
@pytest.mark.parametrize(
    ("text", "name"),
    [
        (BILL, "ООО Ромашка"),
        ("выстави счёт ооо ромашка 300 за услуги", "ООО Ромашка"),
        ("выставь счёт ООО «Лютик и Ко» на 300 за услуги", "ООО Лютик и Ко"),
    ],
)
def test_a_named_buyer_is_not_called_unnamed(stand: Stand, bank: str, text: str, name: str) -> None:
    r = stand.say(bank, text)
    assert r.kind == "clarification" and r.body["pending_actions"] == []
    assert r.text.startswith(f"Не нашёл «{name}» среди ваших контрагентов."), r.text
    assert "не назвали" not in r.text + r.body["clarification_reason"]
    assert "добавьте нового" in r.body["clarification_reason"], "сказано, что можно сделать"


def test_a_buyer_who_is_in_the_book_is_found(stand: Stand) -> None:
    for text in ("выставь счёт Evolution 300 за услуги", "выставь счёт Савицкому 300 за услуги"):
        r = stand.say("a", text)
        assert "Не нашёл" not in r.text, r.text
    unsaid = stand.say("a", "выставь счёт на 300 за услуги")
    assert unsaid.kind == "clarification" and unsaid.text == "Кому выставить счёт?"


# свой вопрос, хоть в нём ни «какой», ни «?»: ответ первой строкой, дальше одна строка «Вернёмся к делу»
ASIDE = [
    ("сколько я потратил на рекламу", "реклам"),
    ("курс доллара", "USD"),
    ("остаток", "4 870,40"),
    ("сколько денег на счёте", "4 870,40"),
    ("когда платить налог", "срок"),
    ("траты на рекламу", "реклам"),
    ("а курс евро", "EUR"),
]


@pytest.mark.parametrize(("text", "part"), ASIDE)
def test_own_question_is_answered_first_and_the_deal_waits(stand: Stand, text: str, part: str) -> None:
    sid = stand.say("a", BILL).body["session_id"]
    r = stand.say("a", text, sid)
    assert r.kind == "answer" and r.body["pending_actions"] == [], r.text
    lines = r.text.split("\n")
    assert part in lines[0] and "Вернёмся" not in lines[0], r.text
    assert lines[-1] == BACK and r.text.count("Вернёмся к делу") == 1, r.text


def test_two_own_questions_in_a_row_then_the_answer(stand: Stand) -> None:
    """Дословно из круга 4: «сколько я потратил на рекламу», следом «курс доллара» — раньше вместо курса была ошибка."""
    sid = stand.say("a", BILL).body["session_id"]
    for text in ("сколько я потратил на рекламу", "курс доллара"):
        r = stand.say("a", text, sid)
        assert r.kind == "answer" and r.text.endswith(BACK), r.text
        assert "Остановился" not in r.text and "Ромашка" not in r.text
    done = stand.say("a", "Evolution", sid)
    assert done.kind == "confirmation_required" and "300,00" in done.text and "Эволюшн" in done.text, done.text


def test_absent_product_is_said_and_the_deal_still_waits(stand: Stand) -> None:
    """В Браме курсов нет: так и сказано первой строкой, а вопрос о счёте не потерян."""
    sid = stand.say("b", BILL).body["session_id"]
    r = stand.say("b", "курс доллара", sid)
    assert r.kind == "answer" and r.text.startswith("В Банке Брама валюты и курсов нет."), r.text
    assert r.text.endswith(BACK), r.text


def test_payment_question_keeps_waiting_too(stand: Stand) -> None:
    sid = stand.say("a", "заплати Ковалёву").body["session_id"]
    r = stand.say("a", "курс доллара", sid)
    assert r.text.split("\n")[0].startswith("USD") and "Вернёмся к делу. Сколько и за что" in r.text
    done = stand.say("a", "300 за доставку", sid)
    assert done.kind == "confirmation_required" and "300,00" in done.text and "Ковалёв" in done.text


@pytest.mark.parametrize(
    ("text", "topic", "own"),
    [
        ("курс доллара", "counterparty", True),
        ("расходы на материалы", "counterparty", True),
        ("расходы на материалы", "purpose", False),  # «за что?» — «расходы на материалы»: это ответ
        ("баланс телефона", "purpose", False),
        ("баланс", "purpose", True),
        ("курсы английского", "purpose", False),
        ("курс доллара", "purpose", True),
        ("Ковалёву", "counterparty", False),
        ("остаток 300", "counterparty", False),
        ("выписка за ноябрь", "amount", True),
        ("курс доллара", "model", False),
    ],
)
def test_what_is_an_own_question(text: str, topic: str, own: bool) -> None:
    assert answers.own_question(text, topic) is own


@pytest.mark.parametrize(
    ("text", "name"),
    [
        ("выставь счёт покупателю ООО Ромашка 300 за услуги", "ООО Ромашка"),
        ("счёт ооо ромашка триста рублей", "ООО Ромашка"),
        ("счёт ООО Ромашка Плюс на 300", "ООО Ромашка Плюс"),
        ("счёт на 300 для ЧУП «Лесной двор»", "ЧУП Лесной двор"),
        ("выставь счёт покупателю «Лютик» 300", "Лютик"),
        ("выставь счёт Лютику за «Сборку шкафов» 300", ""),
        ("выставь счёт клиенту Ромашка 300", "Ромашка"),
        ("выставь счёт покупателю 300 за услуги", ""),
        ("выставь счёт на 300", ""),
    ],
)
def test_name_is_taken_from_the_words(text: str, name: str) -> None:
    assert said_name(text) == name


# --- зарплата людям, которых в ведомости нет --------------------------------------------------------------------------
SALARY = "зарплату ивану 800 и пете 900 за ноябрь"


def test_payroll_names_nobody_has_are_said_first_and_nothing_hangs(stand: Stand) -> None:
    """Дословно из круга 4, Брама: раньше «Не понял, что сделать», а следующая реплика клеилась к этой."""
    before = stand.documents("b")
    one = stand.say("b", SALARY)
    sid = one.body["session_id"]
    assert one.kind == "answer" and one.text.startswith("Ивана и Пети в ведомости нет"), one.text
    assert "перевод одному человеку" in one.text and one.body["options"] == [] and not one.body["pending_actions"]
    two = stand.say("b", "нет, пете не 900 а 950", sid)
    assert two.kind == "answer" and two.text.startswith("Пети в ведомости нет"), two.text
    assert "ивану" not in two.text and "Вернёмся" not in two.text
    three = stand.say("b", "сколько денег на счёте", sid)
    assert "9 412,30" in three.text and "Вернёмся" not in three.text, three.text
    assert stand.documents("b") == before, "документа нет"


@pytest.mark.parametrize(
    "text",
    ["зарплату Лис 900 за ноябрь", "выплати зарплату за ноябрь", "зарплату как в прошлый раз, только Лис на 50 больше"],
)
def test_payroll_people_from_the_list_go_the_usual_way(stand: Stand, text: str) -> None:
    from apps.agent.core import payroll

    assert "в ведомости нет" not in stand.say("b", text).text
    assert payroll.names("зарплату за ноябрь 2026") == [] and payroll.names("зарплату всем 900") == []


@pytest.mark.parametrize(
    "text",
    ["аванс Ковалёву 500 за доставку", "зарплату Ковалёву 800 за ноябрь", "сколько зарплаты было ивану 800"],
)
def test_known_payee_advance_and_question_are_not_the_payroll(stand: Stand, text: str) -> None:
    assert "в ведомости нет" not in stand.say("a", text).text


@pytest.mark.parametrize(
    ("said", "whom"),
    [("ивану", "Ивана"), ("пете", "Пети"), ("савицкому", "Савицкого"), ("игорю", "Игоря"), ("лене", "Лены")],
)
def test_genitive(said: str, whom: str) -> None:
    from apps.agent.core import payroll

    assert payroll.genitive(said) == whom


def test_not_understood_words_do_not_stick_to_the_next_message(stand: Stand) -> None:
    """Модель ищет получателя в словах, где его нет: вопрос «Не понял, что сделать» следующую реплику не забирает."""
    from apps.agent.llm.base import ToolCall

    stand.spy.script = [ToolCall(id="1", name="find_counterparty", arguments={"query": "синяя зебра"})]
    one = stand.say("b", "синяя зебра и пальма 900")
    stand.spy.script = []
    assert one.text.startswith("Не понял, что сделать: «синяя зебра и пальма 900»"), one.text
    two = stand.say("b", "нет, 900 а не 950", one.body["session_id"])
    assert "зебра" not in two.text and "Вернёмся к делу" not in two.text, two.text
    three = stand.say("b", "сколько денег на счёте", one.body["session_id"])
    assert "9 412,30" in three.text and "Вернёмся к делу" not in three.text, three.text
