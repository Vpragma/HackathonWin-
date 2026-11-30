"""Живой круг c2 карты покрытия: причины, найденные по красным клеткам (01.12.2026)."""

# ruff: noqa: E501  — длинные строки: живые фразы

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from apps.agent.core import intent, second, wishes
from apps.agent.core.plain import COUNT_RE
from apps.agent.core.references import spoken
from apps.agent.tests.test_bank_caps import Stand
from apps.agent.tests.test_dialog_state import make_service


@pytest.fixture
def stand(tmp_path) -> Iterator[Stand]:  # noqa: ANN001
    s = Stand(str(tmp_path))
    with s.agent, s.banks["a"], s.banks["b"]:
        yield s


@pytest.mark.parametrize(
    "said",
    [
        "Мне нужна выписка по счёту за октябрь, но только по операциям, где в назначении платежа есть слово «аренда». Остальное не нужно.",
        "заплати ковалёву 800 за аренду, печать не нужна",
        "нужна справка для документа, подпись не нужна",
        "переведи 100 себе на карту, больше ничего не нужно",
    ],
)
def test_other_thing_not_needed_is_not_a_cancel(said: str) -> None:
    assert "cancel_document" not in wishes.wished(said) | intent.allowed_drafts(said)


@pytest.mark.parametrize(
    "said",
    ["черновик 166 мне больше не нужен", "этот платёж больше не нужен", "неподписанный на 150 Савицкому не нужен", "документ № 163 не нужен"],
)
def test_document_not_needed_is_a_cancel(said: str) -> None:
    assert "cancel_document" in wishes.wished(said) | intent.allowed_drafts(said)


def test_statement_with_a_word_is_shown_not_cancelled(tmp_path: Path) -> None:
    s = make_service(tmp_path)
    with s.client:
        r = s.chat("Мне нужна выписка по счёту за октябрь, но только по операциям, где в назначении платежа есть слово «аренда». Остальное не нужно.")
        assert r["kind"] == "answer" and "отмен" not in r["summary"].lower(), r["summary"]
        assert "аренда" in r["summary"] and "800,00" in r["summary"], r["summary"]


@pytest.mark.parametrize(
    ("said", "op"),
    [
        ("Мне нужны два напоминания: завтра позвонить поставщику, и подскажите, пожалуйста, сколько сейчас денег на счёте.", "create_reminder"),
        ("мне нужна справка из банка: сколько сейчас денег на моём счёте", "create_certificate_request"),
        ("закажи справку об остатке и скажи, сколько денег на счёте", "create_certificate_request"),
    ],
)
def test_paper_next_to_a_question_stays_a_request(said: str, op: str) -> None:
    assert op in second.papers(said)
    assert second.both(said, "get_balances", {op})


@pytest.mark.parametrize("said", ["сколько стоит справка", "напомни, сколько денег на счёте", "сколько денег на счёте", "где моя справка"])
def test_question_alone_is_not_a_paper(said: str) -> None:
    assert not second.papers(said)


@pytest.mark.parametrize("bank", ["a", "b"])
@pytest.mark.parametrize(
    "said",
    [
        "Мне нужно перевести деньги своему поставщику {dat}, но мне нужны его реквизиты. И ещё подскажите, сколько сейчас денег на моём счёте.",
        "Здравствуйте! Покажите реквизиты {gen}. И ещё подскажите, сколько сейчас денег на моём счёте.",
    ],
)
def test_requisites_and_balance_in_one_phrase(stand: Stand, bank: str, said: str) -> None:
    dat, gen, unp, money = {"a": ("Ковалёву", "Ковалёва", "993000023", "4 870,40"), "b": ("Пчёлке-Учёт", "Пчёлки-Учёт", "996200120", "9 412,30")}[bank]
    r = stand.say(bank, said.format(dat=dat, gen=gen)).body
    text = r["summary"].replace(chr(0xA0), " ")
    assert r["kind"] == "answer" and unp in text and money in text, text


@pytest.mark.parametrize(("said", "sum_"), [("что там ещё нужно, реши сам", False), ("решите сами", False), ("реши за меня", False), ("реши уравнение", True), ("реши 2+2", True)])
def test_decide_yourself_is_not_a_sum(said: str, sum_: bool) -> None:
    assert bool(COUNT_RE.search(spoken(said))) is sum_


@pytest.mark.parametrize("bank", ["a", "b"])
def test_payment_order_without_a_name_offers_recent_ones(stand: Stand, bank: str) -> None:
    r = stand.say(bank, "Мне нужна платёжка по одному из моих переводов, распечатать надо для бухгалтерии. Можно её прислать файлом?").body
    assert r["kind"] == "clarification" and len(r["options"]) >= 2, r["summary"]
    assert all(o["label"].startswith("№") for o in r["options"] if o.get("payload", {}).get("document_id")), r["options"]


@pytest.mark.parametrize(
    "said",
    ["когда у меня следующий платёж по кредиту?", "у меня кредит в банке, хочу закрыть его раньше срока", "skolko ostalos platit po kreditu"],
)
def test_own_loan_where_there_are_no_loans(stand: Stand, said: str) -> None:
    """Вопрос о своём кредите в банке без кредитов: ответ на вопрос, а не реклама овердрафта (судья, c2)."""
    r = stand.say("b", said)
    assert r.kind == "answer" and "кредитов нет" in r.text and "в другом банке" in r.text, r.text
    assert "овердрафт" not in r.text.splitlines()[0].lower() and not r.body["pending_actions"], r.text


def test_raise_overdraft_where_it_is_not_connected(stand: Stand) -> None:
    r = stand.say("a", "мне нужно поднять овердрафт к счёту")
    assert r.text.startswith("В Банке Вежа подключённого овердрафта нет.") and "Назовите сумму" in r.text, r.text
