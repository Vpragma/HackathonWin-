"""Круг проверяющих 3 (01.12), часть денег: Н15, С3, С4, С5, С8, С10, С14, С15, С16, А12 — на обоих банках, словами человека."""

# ruff: noqa: E501  — длинные строки: живая речь и тексты

from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal
from typing import Any

import pytest

from apps.agent.tests.test_round2_money import Both, text_of

BOTH = pytest.mark.parametrize("bank", ["a", "b"])
NOW = datetime.fromisoformat("2026-11-30T12:00:00+03:00")
PAYEE = {"a": ("ковалёву", "ИП Ковалёв Сергей Михайлович"), "b": ("гурко павлу", "ИП Гурко Павел Андреевич")}


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    s = Both(tmp_path_factory.mktemp("round3"))
    with s.client:
        yield s


def plain(a: dict[str, Any]) -> str:
    return text_of(a).replace(" ", " ")


def waiting(site: Both, talk: Any) -> list[Any]:
    return [d for d in site.documents(talk) if d.status in ("DRAFT", "AWAITING_SIGNATURE")]


def execute(site: Both, talk: Any, doc: Any) -> None:
    """Человек подписал, банк исполнил: документ и проводка — как их записал бы банк."""
    core = site.banks[talk.bank].state.core
    stored = next(d for d in core.data.documents if d.id == doc.id)
    stored.status, stored.signed_at, stored.executed_at = "EXECUTED", NOW, NOW


# --- Н15: «уже был» — только про исполненный или отправленный; про черновик — «такой уже есть» ---------------------------------
@BOTH
def test_which_tax_is_asked_again_and_the_amount_is_kept(site, bank):
    """«заплати налог» → «111»: сумма названа, а какой из двух налогов — нет. Не угадываем: спрашиваем, сумму помним."""
    talk = site.talk(bank)
    asked = talk.send("заплати налог")
    assert asked["kind"] == "clarification" and len(asked["options"]) == 2
    again = talk.send("111")
    assert again["kind"] == "clarification" and "111,00 BYN" in plain(again) and [o["id"] for o in again["options"]] == ["o1", "o2"]
    doc = site.document(talk, talk.press("o1"))
    assert doc.amount == Decimal("111.00") and "Подоходный налог" in doc.purpose


@BOTH
def test_the_same_draft_is_shown_and_not_called_paid(site, bank):
    talk = site.talk(bank)
    talk.send("заплати налог")
    talk.send("111")
    first = site.document(talk, talk.press("o1"))
    talk.send("заплати налог")
    talk.send("111")
    a = talk.press("o1")
    assert site.document(talk, a).id == first.id  # тот же черновик, второго нет
    assert a["kind"] == "confirmation_required" and "уже был" not in plain(a)
    assert f"Такой черновик уже есть — № {first.number}" in plain(a)
    assert len([d for d in waiting(site, talk) if d.amount == Decimal("111.00")]) == 1


def same_tax_again(site: Both, talk: Any) -> tuple[Any, dict[str, Any]]:
    """Налог на 111 подготовлен и исполнен, человек просит тот же ещё раз: банк отвечает «такой документ уже есть»."""
    for _ in range(2):
        talk.send("заплати налог")
        talk.send("111")
        a = talk.press("o1")
        if a["pending_actions"]:
            doc = site.document(talk, a)
            execute(site, talk, doc)
    return doc, a


def test_done_payment_is_called_done_with_number_and_day(site):
    talk = site.talk("a")
    doc, a = same_tax_again(site, talk)
    assert a["kind"] == "error" and a["error"]["code"] == "DUPLICATE_SUSPECTED" and not a["pending_actions"], plain(a)
    said = f"{a['error']['what']} {a['error']['why']}".replace("\xa0", " ")
    assert f"№ {doc.number}" in said and "30.11.2026" in said and "ждёт подписи" not in said, said


@pytest.mark.parametrize("status", ["EXECUTED", "DRAFT"])
def test_open_card_is_about_that_document(site, status):
    """«Открыть карточку» — карточка того самого документа, а не список неподписанных; исполненный — его статус."""
    talk = site.talk("a")
    doc, a = same_tax_again(site, talk)
    button = next(o for o in talk.buttons() if o["id"] == "open_card")
    stored = next(d for d in site.banks["a"].state.core.data.documents if d.id == doc.id)
    stored.status = status
    b = talk.press(button["id"])
    assert f"№ {doc.number}" in plain(b) and "№ 164" not in plain(b) and "№ 166" not in plain(b), plain(b)
    assert [p["document_id"] for p in b["pending_actions"]] == ([doc.id] if status == "DRAFT" else [])


# --- С3: «что будет, если подпишу» ---------------------------------------------------------------------------------------------
@BOTH
@pytest.mark.parametrize("ask", ["что будет, если я подпишу {n}?", "если я его подпишу, сколько у меня останется?", "что если подпишу № {n}",
                                 "сколько спишется, если подписать {n}?", "а сколько останется после подписи?", "что будет, калі я падпішу {n}?"])  # fmt: skip
def test_what_happens_if_signed(site, bank, ask):
    talk = site.talk(bank)
    who, name = PAYEE[bank]
    doc = site.document(talk, talk.send(f"заплати {who} 50 за доставку"))
    before = {d.id: d.status for d in site.documents(talk)}
    a = talk.send(ask.format(n=doc.number))
    text = plain(a)
    total = f"{doc.amount + doc.fee:.2f}".replace(".", ",")
    assert a["kind"] == "answer" and not a["pending_actions"], a["summary"]
    assert f"№ {doc.number}" in text and total in text and name.split()[1] in text and "доставку" in text, text
    assert re.search(r"(?:На счёте|Своих денег) останется \d", text), text
    assert {d.id: d.status for d in site.documents(talk)} == before  # ничего не подписано и не создано


@BOTH
def test_what_happens_if_all_are_signed(site, bank):
    talk = site.talk(bank)
    who = PAYEE[bank][0]
    for amount, what in ((50, "доставку"), (60, "ремонт")):
        talk.send(f"заплати {who} {amount} за {what}")
    open_ = waiting(site, talk)
    total = sum((d.amount + d.fee for d in open_), Decimal("0"))
    a = talk.send("что будет, если подпишу все?")
    assert f"{total:,.2f}".replace(",", " ").replace(".", ",") in plain(a), (total, plain(a))
    assert all(f"№ {d.number}" in plain(a) for d in open_)


@BOTH
def test_done_document_is_not_signed_again(site, bank):
    talk = site.talk(bank)
    doc = site.document(talk, talk.send(f"заплати {PAYEE[bank][0]} 50 за доставку"))
    execute(site, talk, doc)
    text = plain(talk.send(f"что будет, если я подпишу {doc.number}?"))
    assert f"№ {doc.number}" in text and "30.11.2026" in text and "останется" not in text, text


# --- С4: два документа одной фразы — оба с номерами и карточками, остаток один ----------------------------------------------------
@BOTH
def test_two_documents_one_rest(site, bank):
    talk = site.talk(bank)
    who = PAYEE[bank][0]
    other = "лаккраске" if bank == "a" else "лапа-фарм"
    a = talk.send(f"заплати {who} 100 за ремонт и {other} 50 за доставку")
    docs = {d.id: d for d in site.documents(talk)}
    cards = [docs[p["document_id"]] for p in a["pending_actions"]]
    assert sorted(d.amount for d in cards) == [Decimal("50.00"), Decimal("100.00")], plain(a)
    text = plain(a)
    assert all(f"№ {d.number}" in a["summary"].replace("\xa0", " ") for d in cards), a["summary"]  # на виду, не под «Подробнее»
    assert len(re.findall(r"(?:На счёте|Своих денег) останется", text)) == 1, text


@pytest.mark.parametrize("said", ["переведи 100 себе и 50 ковалёву за аренду", "переведи 50 ковалёву за аренду и 100 себе"])
def test_own_transfer_and_a_payment(site, said):
    talk = site.talk("a")
    a = talk.send(said)
    docs = {d.id: d for d in site.documents(talk)}
    cards = [docs[p["document_id"]] for p in a["pending_actions"]]
    assert sorted(d.amount for d in cards) == [Decimal("50.00"), Decimal("100.00")], plain(a)
    assert all(f"№ {d.number}" in plain(a) for d in cards)
    assert len(re.findall(r"На счёте останется", plain(a))) == 1, plain(a)


def test_warning_of_each_document_is_in_the_answer(site):
    """Второй документ с записью в реестре: предупреждение — в самом ответе и рядом со своим номером."""
    talk = site.talk("a")
    a = talk.send("переведи 100 себе и 50 савицкому олегу за доставку")
    docs = {d.id: d for d in site.documents(talk)}
    pay = next(docs[p["document_id"]] for p in a["pending_actions"] if docs[p["document_id"]].amount == Decimal("50.00"))
    (line,) = [x for x in a["summary"].replace("\xa0", " ").splitlines() if x.startswith(f"№ {pay.number} ")]
    assert "Савицкий Олег" in line and "исключении" in line, a["summary"]


@BOTH
@pytest.mark.parametrize("said", ["заблокируй карту и поставь лимит 500", "поставь лимит по карте 500 в день и заблокируй её",
                                  "заблакіруй карту і пастаў ліміт 500"])  # fmt: skip
def test_two_card_actions_are_two_documents(site, bank, said):
    talk = site.talk(bank)
    a = talk.send(said)
    docs = {d.id: d for d in site.documents(talk)}
    cards = [docs[p["document_id"]] for p in a["pending_actions"]]
    assert [d.type for d in cards] == ["card_action"] * 2, plain(a)
    assert all(f"№ {d.number}" in a["summary"].replace("\xa0", " ") for d in cards), a["summary"]
    assert "Блокировка карты" in a["summary"] and "Лимит карты" in a["summary"] and "0,00 BYN, получатель" not in plain(a)


@BOTH
@pytest.mark.parametrize("said", ["заблокируй карту", "поставь лимит по карте 500", "не блокируй карту, поставь лимит 500"])
def test_one_card_action_is_one_document(site, bank, said):
    talk = site.talk(bank)
    a = talk.send(said)
    if a["kind"] == "clarification":
        a = talk.press("", like=a["options"][0]["label"])
    assert len(a["pending_actions"]) == 1 and len([d for d in waiting(site, talk) if d.type == "card_action"]) == 1, plain(a)


# --- несколько дел одной фразы: что не подготовлено — сказано прямо и предложено кнопками -------------------------------------------
THREE = "заблокируй карту, поставь лимит 500 и переведи 100 себе"


@BOTH
def test_three_deeds_are_named_and_offered_one_by_one(site, bank):
    talk = site.talk(bank)
    before = {d.id for d in site.documents(talk)}
    a = talk.send(THREE)
    assert [d.type for d in site.documents(talk) if d.id not in before] == ["card_action"]  # остальное — только по слову человека
    text = a["summary"].replace("\xa0", " ")
    assert "Ещё вы просили: «поставь лимит 500 по карте», «переведи 100 себе». Подготовить?" in text, text
    assert [o["label"] for o in a["options"]] == ["Поставь лимит 500 по карте", "Переведи 100 себе", "Больше ничего"]
    b = talk.press("left1")
    assert site.document(talk, b).details["action"] == "set_limit", plain(b)
    assert "Ещё вы просили: «переведи 100 себе». Подготовить?" in b["summary"].replace("\xa0", " "), b["summary"]
    c = talk.press("left1")
    assert site.document(talk, c).amount == Decimal("100.00") and "просили" not in c["summary"] and not c["options"], plain(c)


@BOTH
@pytest.mark.parametrize("no", ["=left_none", "нет", "нет, спасибо", "больше ничего не надо", "не надо"])
def test_no_means_nothing_more(site, bank, no):
    talk = site.talk(bank)
    talk.send(THREE)
    known = {d.id: d.status for d in site.documents(talk)}
    a = talk.press(no[1:]) if no.startswith("=") else talk.send(no)
    assert a["kind"] == "answer" and not a["pending_actions"] and not a["options"], plain(a)
    assert {d.id: d.status for d in site.documents(talk)} == known
    assert "просили" not in plain(talk.send("какой остаток"))


@pytest.mark.parametrize("yes", ["да", "давай", "да, подготовь", "ага"])
def test_yes_prepares_the_next_deed(site, yes):
    talk = site.talk("a")
    a = talk.send("заблокируй карту и переведи 100 себе")
    assert "Ещё вы просили: «переведи 100 себе». Подготовить?" in a["summary"].replace("\xa0", " "), a["summary"]
    assert site.document(talk, talk.send(yes)).amount == Decimal("100.00")


def test_another_request_drops_the_offer(site):
    talk = site.talk("a")
    talk.send(THREE)
    a = talk.send("заплати ковалёву 33 за доставку")
    assert site.document(talk, a).amount == Decimal("33.00") and "просили" not in plain(a), plain(a)


@BOTH
@pytest.mark.parametrize("said", ["заблокируй карту и поставь лимит 500", "переведи 100 себе", "заплати {who} 300 за ремонт и отправь на подпись",
                                  "заплати {who} 300 за ремонт, пришли квитанцию", "переведи 100 себе и не блокируй карту"])  # fmt: skip
def test_nothing_is_offered_when_everything_is_done(site, bank, said):
    a = site.talk(bank).send(said.format(who=PAYEE[bank][0]))
    assert "Ещё вы просили" not in plain(a), plain(a)


# --- С5: образец и сумма не спорят ------------------------------------------------------------------------------------------------
def test_sample_amount_without_own_words(site):
    talk = site.talk("a")
    talk.send("заплати ковалёву 125 за аренду")
    a = talk.send("сделай как в прошлый раз, но бухгалтеру")
    assert a["pending_actions"], plain(a)
    text = plain(a)
    doc = site.document(talk, a)
    sums = set(re.findall(r"образец[^.]*?(\d[\d ]*,\d\d) BYN", text))
    assert "125,00" not in text and sums <= {f"{doc.amount:.2f}".replace(".", ",")}, text


@pytest.mark.parametrize(("bank", "said"), [("a", "повтори платёж бухгалтеру, но 90"), ("a", "повтори последний платёж, только на 90 рублей")])
def test_named_amount_is_said_against_the_sample(site, bank, said):
    talk = site.talk(bank)
    a = talk.send(said)
    doc = site.document(talk, a)
    assert doc.amount == Decimal("90.00") and "90,00 BYN вместо" in plain(a), plain(a)


# --- С8: кнопка «Подготовить платёж на …» помнит, кому и за что --------------------------------------------------------------------
@pytest.mark.parametrize("bank", ["b"])
def test_reduced_amount_keeps_the_payee_and_the_purpose(site, bank):
    """Сумма — в просьбе, получатель и назначение — ответами на вопросы: кнопка готовит тот же платёж на предел."""
    talk = site.talk(bank)
    a = talk.send("заплати 5000")
    a = talk.send("гурко павлу")
    if a["kind"] == "clarification":
        a = talk.send("за аренду помещения")
    buttons = [o for o in talk.buttons() if "Подготовить платёж на" in o["label"].replace("\xa0", " ")]
    assert buttons, (a["kind"], plain(a), [o["label"] for o in talk.buttons()])
    a = talk.press("", like=buttons[0]["label"])
    doc = site.document(talk, a)
    assert doc.amount == Decimal("3000.00") and "Гурко Павел" in doc.payee_name and "аренд" in doc.purpose.lower(), (doc.amount, doc.payee_name, doc.purpose)


@pytest.mark.parametrize("said", ["заплати ковалёву 9000 за аренду", "заплати лаккраске 9000 за лак", "заплати белмебельторгу 100000 за мебель",
                                  "оплати счёт техноинструмента"])  # fmt: skip
def test_bank_a_takes_every_offered_sum(site, said):
    talk = site.talk("a")
    failed = talk.send(said)
    assert failed["kind"] == "error", plain(failed)
    option = next(o for o in talk.buttons() if o["id"] == "reduce_amount")
    doc = site.document(talk, talk.press("reduce_amount"))
    assert f"{doc.amount:.2f}" == option["payload"]["amount"] and doc.status == "DRAFT"


def test_partial_payment_of_an_invoice_says_what_is_left(site):
    """Платёж меньше счёта: счёт назван, сказано, что он закрыт не весь, и сколько по нему останется."""
    talk = site.talk("a")
    talk.send("оплати счёт техноинструмента")
    a = talk.press("reduce_amount")
    doc = site.document(talk, a)
    invoice = next(i for i in site.banks["a"].state.core.data.invoices if i.id == doc.invoice_id)
    left = f"{invoice.amount - invoice.paid_amount - doc.amount:,.2f}".replace(",", " ").replace(".", ",")
    assert f"Счёт № {invoice.number} оплачивается частично" in plain(a) and f"останется {left} BYN" in plain(a), plain(a)
    assert "оплачивается частично" in a["summary"] and invoice.number in doc.purpose  # на виду, не под «Подробнее»


def test_full_payment_of_an_invoice_is_not_called_partial(site):
    talk = site.talk("a")
    a = talk.send("оплати счёт связь-онлайн")
    assert a["pending_actions"] and "частично" not in plain(a), plain(a)


# --- С10: «…, хотя нет, не надо» ----------------------------------------------------------------------------------------------------
@BOTH
@pytest.mark.parametrize("before", ["", "заплати {who} 41 за доставку", "заплати {who}"])
@pytest.mark.parametrize("said", ["заплати {who} 22 рубля за аренду, хотя нет, не надо", "заплати {who} 22 рубля за аренду, а нет, не надо"])
def test_taken_back_request(site, bank, before, said):
    talk = site.talk(bank)
    who = PAYEE[bank][0]
    if before:
        talk.send(before.format(who=who))
    known = {d.id: d.status for d in site.documents(talk)}
    a = talk.send(said.format(who=who))
    assert a["kind"] == "answer" and not a["pending_actions"], plain(a)
    assert re.search(r"ничего не (?:готовлю|делаю)", plain(a).lower()) and "статус" not in plain(a).lower(), plain(a)
    assert {d.id: d.status for d in site.documents(talk)} == known


# --- С14: остаток — о своих деньгах, и в расчёте, и в платеже ------------------------------------------------------------------------
def test_whatif_and_the_payment_say_the_same_rest(site):
    talk = site.talk("b")
    counted = plain(talk.send("а если я заплачу гурко павлу 500, сколько останется?"))
    rest = re.search(r"Своих денег останется ([\d ]+,\d\d) BYN \(с овердрафтом доступно ([\d ]+,\d\d) BYN\)", counted)
    assert rest is not None, counted
    done = plain(talk.send("заплати гурко павлу 500 за ремонт"))
    assert f"Своих денег останется {rest.group(1)} BYN (с овердрафтом доступно {rest.group(2)} BYN)" in done, done


# --- С15: реестры — и у документа, подготовленного не в чате ---------------------------------------------------------------------------
def test_registry_check_of_a_document_not_from_the_chat(site):
    talk = site.talk("a")
    doc = next(d for d in waiting(site, talk) if "Савицкий" in (d.payee_name or ""))  # № 166 — из исходных данных
    head = {"Authorization": f"Bearer {talk.token}", "X-Bank": "a"}
    r = site.client.get(f"/v1/documents/{doc.id}/checks", headers=head)
    assert r.status_code == 200, r.text
    got = r.json()
    found = [c for c in got["checks"] if c["code"] == "payee_registry"]
    assert got["document_id"] == doc.id and len(found) == 1 and found[0]["result"] != "passed", got
    assert "исключ" in found[0]["text"].lower(), found
    (rest,) = [c for c in got["checks"] if c["code"] == "not_prepared"]  # проверен только получатель — так и сказано
    assert rest["result"] == "not_checked" and "не готовил" in rest["text"] and "только получатель" in rest["text"] and rest["note"]


@pytest.mark.security
@BOTH
def test_checks_of_a_stranger_document_are_not_given(site, bank):
    """Чужой документ: ни проверок, ни намёка, что он есть."""
    mine, other = site.talk(bank), site.talk(bank)
    doc = waiting(site, other)[0]
    head = {"Authorization": f"Bearer {mine.token}", "X-Bank": bank}
    r = site.client.get(f"/v1/documents/{doc.id}/checks", headers=head)
    assert r.status_code == 404 and str(doc.number) not in r.text and str(doc.payee_name) not in r.text, r.text


def test_document_from_the_chat_has_no_such_remark(site):
    talk = site.talk("a")
    doc = site.document(talk, talk.send("заплати ковалёву 33 за доставку"))
    head = {"Authorization": f"Bearer {talk.token}", "X-Bank": "a"}
    got = site.client.get(f"/v1/documents/{doc.id}/checks", headers=head).json()
    assert got["checks"] and all(c["code"] != "not_prepared" for c in got["checks"])


def test_done_document_has_no_registry_page(site):
    talk = site.talk("a")
    doc = next(d for d in waiting(site, talk) if "Савицкий" in (d.payee_name or ""))
    execute(site, talk, doc)
    head = {"Authorization": f"Bearer {talk.token}", "X-Bank": "a"}
    assert site.client.get(f"/v1/documents/{doc.id}/checks", headers=head).status_code == 404


# --- С16: число платежей получателя — по банку сейчас ------------------------------------------------------------------------------------
@BOTH
def test_payments_count_is_fresh(site, bank):
    talk = site.talk(bank)
    who = PAYEE[bank][0]
    ask = f"найди контрагента {who.split()[0][:-1]}" if bank == "a" else "найди контрагента гурко павел"
    first = plain(talk.send(ask))
    count = re.search(r"[Пп]латежей: (\d+)", first)
    assert count is not None, first
    doc = site.document(talk, talk.send(f"заплати {who} 35 за доставку"))
    execute(site, talk, doc)
    again = plain(talk.send(ask))
    now = re.search(r"[Пп]латежей: (\d+), последний — ([\d.]+)", again)
    assert now is not None and int(now.group(1)) == int(count.group(1)) + 1 and now.group(2).rstrip(".") == "30.11.2026", (first, again)


# --- А12: повтор заявки по карте ----------------------------------------------------------------------------------------------------------
@BOTH
@pytest.mark.parametrize(("said", "again"), [("поставь лимит по карте 500 в день", "и ещё лимит по карте 500 в день"),
                                              ("заблокируй карту", "заблокируй карту")])  # fmt: skip
def test_the_same_card_request_is_not_doubled(site, bank, said, again):
    talk = site.talk(bank)

    def make(text: str) -> dict[str, Any]:
        a = talk.send(text)
        return talk.press("", like=a["options"][0]["label"]) if a["kind"] == "clarification" else a

    doc = site.document(talk, make(said))
    b = make(again)
    assert site.document(talk, b).id == doc.id, plain(b)
    assert f"№ {doc.number}" in plain(b) and ("ждёт подписи" in plain(b) or "уже есть" in plain(b)), plain(b)


# --- поправка суммы налога: какой налог, человек уже выбрал ----------------------------------------------------------------------------------
@BOTH
@pytest.mark.parametrize(("pick", "what"), [("o1", "с зарплаты работников"), ("o2", "ИП за IV квартал")])
def test_amount_fix_keeps_the_chosen_tax(site, bank, pick, what):
    talk = site.talk(bank)
    talk.send("заплати налог")
    old = site.document(talk, talk.press(pick))
    a = talk.send("111")
    doc = site.document(talk, a)
    assert doc.amount == Decimal("111.00") and what in doc.purpose and what in old.purpose, plain(a)
    stored = {d.id: d.status for d in site.documents(talk)}
    assert stored[old.id] == "CANCELLED" and f"№ {old.number} отменён" in plain(a)
