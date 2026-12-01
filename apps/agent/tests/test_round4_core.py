"""Круг проверяющих 4: три тяжёлых дефекта ядра — ложный дубль, неправда про остаток, чужое назначение у нового получателя."""

# ruff: noqa: E501  — длинные строки: живая речь и тексты

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest

from apps.agent.explain import balance_words
from apps.agent.llm.base import LLMRequest, LLMResponse, ToolCall
from apps.agent.llm.stub import StubProvider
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


# --- 2: неправда про остаток -----------------------------------------------------------------------------------------------------
class Says(StubProvider):
    """Модель, которая читает остатки и говорит о них заготовленное."""

    name = "test-balance"

    def __init__(self, text: str) -> None:
        super().__init__()
        self.text, self.asked = text, 0

    async def complete(self, req: LLMRequest) -> LLMResponse:
        self.asked += 1
        if self.asked == 1:
            return LLMResponse(tool_calls=[ToolCall(id="m1", name="get_balances", arguments={})], stop_reason="tool_use", model=self.name)
        return LLMResponse(text=self.text, model=self.name)


def ask(site: Both, bank: str, text: str, *, reserve: str = "") -> dict[str, Any]:
    """Сколько денег — у нового гостя; `reserve` — подписанный платёж, который банк ещё не провёл: деньги под него отложены."""
    talk = site.talk(bank)
    if reserve:
        doc = site.document(talk, talk.send(f"заплати {ONE[bank]} {reserve} за доставку"))
        doc.status, doc.fee = "SIGNED", Decimal("0.00")
    orch = site.client.app.state.agent.orchestrator
    real, orch.provider = orch.provider, Says(text)
    try:
        talk.sid = None
        return talk.send("сколько у меня денег")
    finally:
        orch.provider = real


LIE = {"a": "Доступно 4 870,40 BYN.", "b": "Доступно сейчас 9 412,30 BYN. Фактический остаток — 6 412,30 BYN: разница — это уже зарезервированные суммы."}


def test_overdraft_is_not_called_a_reserve(site):
    """Брама: доступно больше остатка — это овердрафт 3 000,00, а не «зарезервированные суммы»."""
    a = ask(site, "b", LIE["b"])
    said = a["summary"].replace("\xa0", " ")
    assert a["summary_source"] == "template" and "резервир" not in said, said
    assert "доступно 9 412,30 BYN" in said and "овердрафт — 3 000,00 BYN" in said, said
    true = ask(site, "b", "Доступно 9 412,30 BYN: своих 6 412,30 BYN и овердрафт 3 000,00 BYN.")
    assert true["summary_source"] == "model" and "овердрафт 3 000,00" in true["summary"].replace("\xa0", " "), true["summary"]


def test_reserve_is_named_when_the_bank_named_it(site):
    """Вежа: доступно меньше остатка — зарезервировано; «это овердрафт» — неправда, овердрафта к счёту у банка нет."""
    a = ask(site, "a", "Доступно 4 770,40 BYN, на счёте 4 870,40 BYN: разница — это овердрафт.", reserve="100")
    said = a["summary"].replace("\xa0", " ")
    assert a["summary_source"] == "template" and "овердрафт" not in said, said
    assert "На счёте 4 870,40 BYN, из них 100,00 BYN банк зарезервировал." in said, said
    true = ask(site, "a", "Доступно 4 770,40 BYN: из 4 870,40 BYN банк зарезервировал 100,00 BYN.", reserve="100")
    assert true["summary_source"] == "model" and "зарезервировал" in true["summary"], true["summary"]


def test_both_reasons_at_once(site):
    """Брама: овердрафт и подписанный платёж вместе — названы оба, каждый своей суммой."""
    said = ask(site, "b", "Причину не знаю, разница — это комиссия.", reserve="100")["summary"].replace("\xa0", " ")
    assert "доступно 9 312,30 BYN" in said and "овердрафт — 3 000,00 BYN" in said and "100,00 BYN банк зарезервировал" in said and "комисс" not in said, said


def test_no_difference_no_reason(site):
    said = ask(site, "a", LIE["a"])["summary"].replace("\xa0", " ")
    assert "4 870,40 BYN" in said and "резервир" not in said and "овердрафт" not in said, said


@pytest.mark.parametrize(("funds", "text", "ok"), [
    ({"overdraft"}, "Остаток — 6 412,30 BYN: разница — это уже зарезервированные суммы.", False), ({"overdraft"}, "Разница — это овердрафт 3 000,00 BYN.", True),
    ({"overdraft"}, "Часть денег заблокирована? Деньги временно удержаны банком.", False), ({"held"}, "Банк зарезервировал 100,00 BYN.", True),
    ({"held"}, "Разница между ними — это кредитная линия.", False), (set(), "Разница — это комиссия банка.", False), (set(), "Банк не назвал причину разницы.", True),
    (set(), "Зарезервированных сумм нет.", True), (set(), "Овердрафта к счёту нет.", True), (None, "Карта заблокирована.", True), (None, "Лимит овердрафта — 3 000,00 BYN.", True),
    (set(), "Доступно 4 870,40 BYN на расчётном счёте.", True),
])  # fmt: skip
def test_reason_words(funds, text, ok):
    """Причину разницы называет банк: чего он не говорил, того в тексте модели нет."""
    assert (balance_words.wrong(text, funds) == []) is ok, text


def test_unnamed_difference_has_no_reason(site, monkeypatch):
    """Банк причины не назвал — остаток сказан, причины нет."""
    from apps.mockbank import views

    real = views.balance
    monkeypatch.setattr(views, "balance", lambda core, acc: real(core, acc).model_copy(update={"available": real(core, acc).available - 50, "blocked": Decimal("0.00"), "overdraft": None}))
    for bank, rest in (("a", "4 870,40"), ("b", "6 412,30")):
        said = ask(site, bank, "Разница — это зарезервированные суммы.")["summary"].replace("\xa0", " ")
        assert f"Остаток на счёте — {rest} BYN." in said and "резервир" not in said and "овердрафт" not in said, said


# --- 3: назначение при смене получателя ---------------------------------------------------------------------------------------------
MOVED = {"a": ("стройдревпрому", "за доски", "савицкому олегу", "Савицкий Олег"), "b": ("Пчёлке-Учёт", "за бухгалтерию", "чистому кругу", "Чистый круг")}


@BOTH
def test_purpose_of_another_payee_is_not_carried_silently(site, bank):
    """«стоп, 50 это савицкому олегу, а не стройдреву»: за доски платили не ему — спрашиваем, прежний ждёт до ответа."""
    old, what, new, name = MOVED[bank]
    talk = site.talk(bank)
    first = site.document(talk, talk.send(f"заплати {old} 56 {what}"))
    a = talk.send(f"стоп, 56 это {new}, а не {old}")
    assert a["kind"] == "clarification" and "назначени" in a["summary"].lower() and not a["pending_actions"], a["summary"]
    assert first.status == "DRAFT" and len([d for d in site.documents(talk) if str(d.amount) == "56.00" and d.status == "DRAFT"]) == 1
    done = talk.send("за доставку")
    if done["kind"] == "clarification":
        done = talk.press("o1")  # банк Б: код назначения
    doc = site.document(talk, done)
    assert name in doc.payee_name and str(doc.amount) == "56.00" and "доставку" in doc.purpose and what not in doc.purpose, doc.purpose
    assert next(d for d in site.documents(talk) if d.id == first.id).status == "CANCELLED"


@BOTH
@pytest.mark.parametrize("said", ["стоп, 57 это {new} за доставку, а не {old}", "нет, {new} за доставку"])
def test_purpose_named_in_the_correction_is_taken(site, bank, said):
    old, what, new, name = MOVED[bank]
    talk = site.talk(bank)
    talk.send(f"заплати {old} 57 {what}")
    a = done(site, talk, said.format(old=old, new=new))
    doc = site.document(talk, a)
    assert name in doc.payee_name and str(doc.amount) == "57.00" and "доставку" in doc.purpose and what not in doc.purpose, (a["summary"], doc.purpose)
