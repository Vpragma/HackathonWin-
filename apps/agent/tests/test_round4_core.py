"""Круг проверяющих 4: три тяжёлых дефекта ядра — ложный дубль, неправда про остаток, чужое назначение у нового получателя."""

# ruff: noqa: E501  — длинные строки: живая речь и тексты

from __future__ import annotations

from typing import Any

import pytest

from apps.agent.tests.test_round2_money import BOTH, Both
from apps.agent.tools import repeats


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    s = Both(tmp_path_factory.mktemp("round4"))
    with s.client:
        yield s


# --- 1: ложный дубль -----------------------------------------------------------------------------------------------------------
TWO = {
    "a": ("заплати стеклодекору 410 по счёту 64 и лаккраске 640 по счёту 1183", "назначения перепутал: стеклодекору по счету 1183, лаккраске по счету 64"),
    "b": ("заплати Пчёлке-Учёт 100 за бухгалтерию и Чистому кругу 50 за вывоз отходов", "назначения перепутал: Пчёлке-Учёт за отчёт, Чистому кругу за мусор"),
}
ONE = {"a": "ЛакКраске", "b": "Чистому кругу"}


def done(site: Both, talk: Any, text: str) -> dict[str, Any]:
    """Сказать и дойти до карточки: банк Б при смене назначения спрашивает код — первый вариант."""
    a = talk.send(text)
    for _ in range(2):
        if a["kind"] == "clarification":
            a = talk.press("o1")
    return a


def said_in(site: Both, talk: Any, a: dict[str, Any], what: str) -> bool:
    return a["kind"] == "confirmation_required" and what in site.document(talk, a).purpose.lower()


def warnings(a: dict[str, Any]) -> list[str]:
    """Предупреждения о двойной оплате в ответе чата."""
    return [c["text"].replace("\xa0", " ") for c in a["checks"] if c["code"] == repeats.CODE and c["result"] != "passed"]


def on_cards(site: Both, talk: Any, a: dict[str, Any]) -> list[str]:
    """Они же на карточках подписи: проверки помощника и пометка банка на самом документе."""
    out: list[str] = []
    head = {"Authorization": f"Bearer {talk.token}", "X-Bank": talk.bank}
    for action in a["pending_actions"]:
        checks = site.client.get(f"/v1/documents/{action['document_id']}/checks", headers=head).json()["checks"]
        out += [c["text"].replace("\xa0", " ") for c in checks if c["code"] == repeats.CODE and c["result"] != "passed"]
        doc = site.entry[talk.bank].get(f"/v1/documents/{action['document_id']}", headers={"Authorization": head["Authorization"]}).json()
        out += [f for f in doc["flags"] if f == "duplicate_suspected"]
    return out


@BOTH
def test_replaced_documents_are_not_a_duplicate(site, bank):
    """Прежние документы заменены этой же репликой: «такой же черновик уже ждёт подписи» — неправда о них."""
    talk = site.talk(bank)
    old = talk.send(TWO[bank][0])
    assert len(old["pending_actions"]) == 2 and not warnings(old), old["summary"]
    new = talk.send(TWO[bank][1])
    assert len(new["pending_actions"]) == 2 and "отменены" in new["summary"], new["summary"]
    assert not warnings(new) and not on_cards(site, talk, new)


@BOTH
def test_changed_document_is_not_a_duplicate_of_itself(site, bank):
    """«Изменить» на карточке, дважды подряд: сумма и получатель те же, меняется назначение."""
    talk = site.talk(bank)
    a = talk.send(f"заплати {ONE[bank]} 71 за доставку")
    for what in ("за упаковку", "за сборку"):
        a = done(site, talk, f"измени платёж № {a['pending_actions'][0]['document_number']}: назначение {what}")
        assert said_in(site, talk, a, what), a["summary"]
        assert not warnings(a) and not on_cards(site, talk, a)


@BOTH
@pytest.mark.parametrize("said", ["нет, за сборку", "назначение другое: за сборку"])
def test_corrected_by_words_is_not_a_duplicate_of_itself(site, bank, said):
    talk = site.talk(bank)
    talk.send(f"заплати {ONE[bank]} 72 за доставку")
    a = done(site, talk, said)
    assert said_in(site, talk, a, "сборку"), a["summary"]
    assert not warnings(a) and not on_cards(site, talk, a)


@BOTH
def test_another_live_draft_still_warns(site, bank):
    """Настоящий дубль: в другом разговоре готов такой же, и после поправки он всё ещё ждёт подписи."""
    talk = site.talk(bank)
    first = talk.send(f"заплати {ONE[bank]} 73 за доставку")["pending_actions"][0]["document_number"]
    talk.sid = None  # новый разговор того же человека
    second = talk.send(f"заплати {ONE[bank]} 73 за упаковку")
    assert len(second["pending_actions"]) == 1 and [w for w in warnings(second) if f"№ {first}" in w], warnings(second)
    a = done(site, talk, "нет, за сборку")
    assert said_in(site, talk, a, "сборку"), a["summary"]
    assert [w for w in warnings(a) if f"№ {first}." in w], warnings(a)
    assert len(on_cards(site, talk, a)) == 2, "предупреждают и помощник, и пометка банка"


@pytest.mark.parametrize(("bank", "name"), [("a", "Бухгалтер-Профи"), ("b", "Теплодом")])
def test_executed_payment_still_warns(site, bank, name):
    """Столько же этому получателю уже уплачено: поправка назначения предупреждение не снимает."""
    talk = site.talk(bank)
    core = site.banks[bank].state.core
    mine = {x.id for x in core.data.accounts if x.client_id == talk.client_id}
    paid = max((t for t in core.data.transactions if t.account_id in mine and name in t.counterparty_name), key=lambda t: t.booked_at)
    assert (core.now() - paid.booked_at).days < 25
    talk.send(f"заплати {name} {paid.amount:.2f} за проверку".replace(".", ","))
    if talk.last["kind"] == "clarification":
        talk.press("o1")
    before = warnings(talk.last)
    assert before and "уже" in before[0], (name, paid.amount, talk.last["summary"], talk.last["checks"])
    a = done(site, talk, "нет, за сборку")
    assert said_in(site, talk, a, "сборку") and warnings(a) and "ждёт подписи" not in warnings(a)[0], a["summary"]


@BOTH
def test_twin_cancelled_later_is_not_shown_on_the_card(site, bank):
    """Похожий черновик отменили после: к моменту показа карточки предупреждать не о чем."""
    talk = site.talk(bank)
    first = talk.send(f"заплати {ONE[bank]} 74 за доставку")["pending_actions"][0]
    talk.sid = None
    second = talk.send(f"заплати {ONE[bank]} 74 за упаковку")
    assert len(on_cards(site, talk, second)) == 2
    site.entry[bank].post(f"/v1/documents/{first['document_id']}/cancel", json={}, headers={"Authorization": f"Bearer {talk.token}", "Idempotency-Key": f"round4-{bank}-cancel"})
    assert next(d for d in site.documents(talk) if d.id == first["document_id"]).status == "CANCELLED"
    assert not on_cards(site, talk, second)


def test_text_of_the_check_after_the_twin_is_gone(site):
    """Ушёл один из двух похожих — предупреждение о живом; ушли оба — «другого такого же нет»."""
    talk = site.talk("a")
    ids = []
    for what in ("доставку", "упаковку"):
        talk.sid = None
        ids.append(talk.send(f"заплати ЛакКраске 75 за {what}")["pending_actions"][0])
    talk.sid = None
    third = talk.send("заплати ЛакКраске 75 за сборку")
    drop = lambda n: site.entry["a"].post(f"/v1/documents/{ids[n]['document_id']}/cancel", json={}, headers={"Authorization": f"Bearer {talk.token}", "Idempotency-Key": f"round4-t{n}"})  # noqa: E731
    named = next(n for n in (0, 1) if any(f"№ {ids[n]['document_number']}" in w for w in warnings(third)))
    drop(named)
    assert any(f"№ {ids[1 - named]['document_number']}" in w for w in on_cards(site, talk, third))
    drop(1 - named)
    head = {"Authorization": f"Bearer {talk.token}", "X-Bank": "a"}
    checks = site.client.get(f"/v1/documents/{third['pending_actions'][0]['document_id']}/checks", headers=head).json()["checks"]
    (check,) = [c for c in checks if c["code"] == repeats.CODE]
    assert check["result"] == "passed" and check["text"] == "Похожий черновик отменён, другого такого же нет."
