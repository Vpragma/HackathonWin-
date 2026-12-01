"""Второй документ о том же, «Изменить» на карточке и ответы с руганью рядом (круг проверяющих 2, п. 37, 60, 61, 77; отчёт Б, п. 1,
8, 9, 12; карта покрытия, п. 6). Оба банка, встроенные правила: молча двух документов об одном деле не остаётся.
"""

# ruff: noqa: E501  — длинные строки: живая речь

from __future__ import annotations

from typing import Any

import pytest

from apps.agent.admin.tests.test_cancel_target import WAITING, Banks, Guest
from apps.agent.core import again, answers, undo


@pytest.fixture(scope="module")
def banks(tmp_path_factory):
    b = Banks(tmp_path_factory.mktemp("again"))
    with b.client:
        yield b


@pytest.fixture(params=["a", "b"])
def guest(banks, request):
    return Guest(banks, request.param)


def made(guest: Guest, answer: dict[str, Any]) -> list[Any]:
    return [guest.docs()[c["document_number"]] for c in answer["pending_actions"]]


# --- тот же вид на то же место: замена, ещё один или вопрос (п. 37) --------------------------------------------------------------------
# (банк, первая просьба, та же с другой суммой)
KINDS = [("a", "продай 100 долларов", "продай {n} долларов"), ("a", "положи 1000 на депозит на 3 месяца", "положи {n} на депозит на 3 месяца"), ("a", "переведи себе на личную карту 100", "переведи себе на личную карту {n}"),
         ("a", "поставь лимит на карту 500 в день", "поставь лимит на карту {n} в день"), ("b", "переведи себе на личную карту 100", "переведи себе на личную карту {n}"), ("b", "поставь лимит на карту 500 в день", "поставь лимит на карту {n} в день")]  # fmt: skip
NEW = {"положи": "1500"}


def other(first: str, words: str) -> str:
    return words.format(n=NEW.get(first.split()[0], "220"))


@pytest.mark.parametrize(("bank", "first", "words"), KINDS)
@pytest.mark.parametrize("lead", ["не, ", "нет, ", "лучше "])
def test_correction_word_replaces_the_previous_document(banks, bank, first, words, lead):
    g = Guest(banks, bank)
    before = g.cancelled()
    old = g.pay(first)
    done = g.send(lead + other(first, words))
    (new,) = made(g, done)
    assert g.cancelled() - before == {old} and str(new.number) != old, (done["kind"], done["summary"])
    assert f"Прежний документ № {old}" in done["summary"], done["summary"]


@pytest.mark.security
@pytest.mark.parametrize(("bank", "first", "words"), KINDS)
@pytest.mark.parametrize("lead", ["ну ", "давай ", "тогда "])
def test_filler_word_is_not_a_correction(banks, bank, first, words, lead):
    """Круг 3, Н14: «ну», «давай», «тогда» — не поправка. Прежний документ сам не отменяется: вопрос «ещё один или вместо»."""
    g = Guest(banks, bank)
    before = g.cancelled()
    old = g.pay(first)
    done = g.send(lead + other(first, words))
    assert g.cancelled() == before and old in g.waiting(), (done["kind"], done["summary"])
    assert done["kind"] == "clarification" and f"№ {old}" in done["summary"], (done["kind"], done["summary"])
    done = g.send("заменить")
    assert g.cancelled() - before == {old} and len(made(g, done)) == 1, (done["kind"], done["summary"])


@pytest.mark.parametrize(("bank", "first", "words"), KINDS)
def test_unclear_request_is_asked_and_both_answers_work(banks, bank, first, words):
    for reply, gone, waits in (("заменить", True, 1), ("ещё одну", False, 2), ("option:replace", True, 1), ("option:more", False, 2)):
        g = Guest(banks, bank)
        before, had = g.cancelled(), g.waiting()
        old = g.pay(first)
        asked = g.send(other(first, words))
        assert asked["kind"] == "clarification" and f"№ {old}" in asked["summary"] and g.waiting() - had == {old}, (asked["kind"], asked["summary"])
        if reply.startswith("option:"):
            g.press("o1" if reply.endswith("replace") else "o2")
        else:
            g.send(reply)
        assert (g.cancelled() - before == {old}) is gone and len(g.waiting() - had) == waits, reply


@pytest.mark.parametrize(("bank", "first", "words"), KINDS)
def test_one_more_is_said_and_prepared(banks, bank, first, words):
    g = Guest(banks, bank)
    before = g.cancelled()
    old = g.pay(first)
    done = g.send("ещё " + other(first, words))
    assert done["pending_actions"] and g.cancelled() == before and old in g.waiting(), (done["kind"], done["summary"])


def test_sum_after_the_verb_is_the_same_deed(banks):
    """«а если все мои баксы продать» → «ну продай 200»: рядом с первой молча вставала вторая заявка. Теперь вопрос."""
    g = Guest(banks, "a")
    before = g.cancelled()
    old = g.pay("продай 100 долларов")
    asked = g.send("ну продай 20")
    assert asked["kind"] == "clarification" and f"№ {old}" in asked["summary"] and g.cancelled() == before
    done = g.send("заменить")
    assert g.cancelled() - before == {old} and str(made(g, done)[0].amount) == "20.00"
    new = done["pending_actions"][0]["document_number"]
    asked = g.send("продай 30")
    assert asked["kind"] == "clarification" and f"№ {new}" in asked["summary"]


def test_signed_document_is_not_replaced(guest):
    before = guest.cancelled()
    old = guest.pay("переведи себе на личную карту 100")
    guest.executed(old)
    done = guest.send("ну переведи себе на личную карту 220")
    assert len(done["pending_actions"]) == 1 and guest.cancelled() == before


def test_payments_to_different_payees_and_sums_are_not_asked_about(guest):
    payees = ("ковалёву", "связь-онлайн") if guest.name == "a" else ("гурко павлу", "бинтснаб")
    first = guest.send(f"заплати {payees[0]} 111 за аренду")
    second = guest.send(f"заплати {payees[1]} 112 за " + ("связь" if guest.name == "a" else "бинты"))
    third = guest.send(f"заплати {payees[0]} 113 за уборку")
    assert first["pending_actions"] and third["pending_actions"], [a["summary"] for a in (first, second, third)]
    assert not any("ждёт подписи" in a["summary"] for a in (second, third))  # другой получатель и другая сумма — другое дело


# --- точный повтор (отчёт Б, п. 12; карта покрытия, п. 6) -----------------------------------------------------------------------------
@pytest.mark.parametrize("said", ["выплати зарплату"])
def test_salary_and_batch_twice_is_a_question(banks, said):
    g = Guest(banks, "a")
    had = g.waiting()
    first = g.pay(said)
    asked = g.send(said)
    assert asked["kind"] == "clarification" and f"№ {first}" in asked["summary"] and g.waiting() - had == {first}
    left = g.send("нет")
    assert g.waiting() - had == {first} and f"№ {first}" in left["summary"]
    g.send(said)
    more = g.send("да, ещё один")
    assert len(g.waiting() - had) == 2 and more["pending_actions"]


def invoices_of(doc) -> list[str]:
    return [i["invoice_id"] for i in doc.details["items"]]


def test_second_batch_never_takes_the_same_invoices(banks):
    """«Оплати все счета» ещё раз: счёт, на который документ уже ждёт подписи, второй раз не платят. Во втором пакете — только
    другие счета, и ответ прямо говорит, какие уже в пакете № …. Платить больше нечего — документа нет, и это не «нет денег»."""
    g = Guest(banks, "a")
    number = {i.id: i.number for i in g.core.data.invoices}
    seen: dict[str, str] = {}
    for _ in range(6):
        done = g.send("оплати все счета")
        said = done["summary"] + ((done["error"] or {}).get("why") or "")
        for invoice, pack in seen.items():
            assert f"№ {number[invoice]}" in said and f"в пакете № {pack}" in said, said
        if not done["pending_actions"]:
            break
        (doc,) = made(g, done)
        fresh = invoices_of(doc)
        assert fresh and not set(fresh) & set(seen), (fresh, seen, done["summary"])
        seen |= {i: str(doc.number) for i in fresh}
    assert len(set(seen.values())) >= 2 and not done["pending_actions"], (done["kind"], done["summary"], seen)


def test_same_phrase_five_times_is_one_payment(guest):
    said = "заплати ковалёву 15 рублей" if guest.name == "a" else "заплати гурко павлу 15 рублей"
    had = guest.waiting()
    for n in range(5):
        done = guest.send(said)
        if done["kind"] == "clarification" and n == 0:
            done = guest.press("o1")
        elif done["kind"] == "clarification":
            done = guest.send("нет")
    assert len(guest.waiting() - had) == 1, done["summary"]


def test_same_words_mean_the_same_deed_but_another_purpose_is_another():
    old = again.Made("create_payment_draft", {"counterparty_id": "c", "amount": "15.00", "purpose": "Оплата за аренду"}, "заплати ковалеву 15 за аренду", 1)
    new = {"counterparty_id": "c", "amount": "15.00", "purpose": "Аренда за декабрь"}
    assert again.same(old, new, "заплати ковалеву 15 за аренду") is True
    assert again.same(old, {**new, "purpose": "Оплата за доставку"}, "заплати ковалеву 15 за доставку") is False
    assert again.same(old, {**new, "amount": "16.00"}, "заплати ковалеву 16 за аренду") is False
    assert again.same(old, {**new, "counterparty_id": "d"}, "заплати савицкому 15 за аренду") is False


# --- «Изменить» на карточке: правка этого документа (отчёт Б, п. 8 и 9) ------------------------------------------------------------------
@pytest.mark.parametrize(("answer", "amount"), [("сто двадцать", "120.00"), ("60", "60.00"), ("на 75,50", "75.50"), ("сумму 80", "80.00"), ("не столько, а 90", "90.00")])
def test_change_button_fixes_that_very_document(guest, answer, amount):
    (first, name, _), (second, _, _) = WAITING[guest.name]
    before = guest.cancelled()
    asked = guest.send(f"Измени платёж № {first}: ")
    assert asked["kind"] == "clarification" and f"№ {first}" in asked["summary"] and guest.cancelled() == before
    done = guest.send(answer)
    (doc,) = made(guest, done)
    assert guest.cancelled() - before == {first} and second in guest.waiting(), (done["kind"], done["summary"])
    assert str(doc.amount) == amount and str(doc.payee_id if hasattr(doc, "payee_id") else doc.counterparty_id) == str(guest.docs()[first].payee_id if hasattr(doc, "payee_id") else guest.docs()[first].counterparty_id)


def test_change_button_takes_the_purpose_and_the_payee(guest):
    (first, _, _), _ = WAITING[guest.name]
    guest.send(f"Измени платёж № {first}:")
    done = guest.send("назначение: за сборку стола")
    assert "сборку стола" in made(guest, done)[0].purpose.lower() and first in guest.cancelled()
    again_number = done["pending_actions"][0]["document_number"]
    guest.send(f"Измени платёж № {again_number}:")
    payee = "связь-онлайн" if guest.name == "a" else "бинтснаб"
    moved = guest.send(payee)
    assert len(moved["pending_actions"]) == 1 and again_number in guest.cancelled(), (moved["kind"], moved["summary"])


def test_change_in_one_phrase_and_fresh_card(guest):
    before = guest.cancelled()
    fresh = guest.pay("заплати ковалёву 111 за аренду" if guest.name == "a" else "заплати гурко павлу 111 за аренду")
    done = guest.send(f"Измени платёж № {fresh}: 120")
    assert guest.cancelled() - before == {fresh} and [str(d.amount) for d in made(guest, done)] == ["120.00"], (done["kind"], done["summary"])


@pytest.mark.parametrize("no", ["не надо", "нет", "оставь как есть", "передумал"])
def test_change_is_refused_and_the_document_stays(guest, no):
    (first, _, _), _ = WAITING[guest.name]
    before, had = guest.cancelled(), guest.waiting()
    guest.send(f"Измени платёж № {first}:")
    done = guest.send(no)
    assert guest.cancelled() == before and guest.waiting() == had and f"№ {first}" in done["summary"]


def test_executed_document_cannot_be_changed(guest):
    (first, _, _), _ = WAITING[guest.name]
    guest.executed(first)
    done = guest.send(f"Измени платёж № {first}: 120")
    assert done["kind"] == "answer" and "изменить нельзя" in done["summary"] and not done["pending_actions"]


# --- ругань рядом с ответом (отчёт Б, п. 1) --------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("said", "left"), [("ты тупой, я сказал нить-связь", "нить-связь"), ("тупая железяка! бинтснаб", "бинтснаб"), ("блин, за доставку", "за доставку"), ("ты тупой", "ты тупой"),
                                            ("за доставку мебели", "за доставку мебели"), ("300", "300"), ("ты дурак что ли, 300 рублей", "300 рублей")])  # fmt: skip
def test_rude_words_next_to_the_answer_are_dropped(said, left):
    assert answers.polite(said) == left


def test_insult_does_not_become_the_purpose(guest):
    payee, thing = ("связь-онлайн", "провод") if guest.name == "a" else ("бинтснаб", "бинты")
    guest.send(f"заплати 20 за {thing}")
    done = guest.send(f"ты тупой, я сказал {payee}")
    (doc,) = made(guest, done)
    assert thing in doc.purpose and "туп" not in doc.purpose.lower(), doc.purpose


# --- «2000» без дела: кому — спрашивают, получатель прошлых дел молча не берётся (п. 77) ----------------------------------------------------
def test_bare_sum_asks_whom_even_after_another_payment(guest):
    had = guest.waiting()
    old = guest.pay("заплати ковалёву 111 за аренду" if guest.name == "a" else "заплати гурко павлу 111 за аренду")
    guest.send("сколько денег на счёте")
    asked = guest.send("2000")
    assert asked["kind"] == "clarification"
    whom = guest.send("Это сумма платежа")
    assert whom["kind"] == "clarification" and "Кому платим?" in whom["summary"] and guest.waiting() - had == {old}
    done = guest.send("связь-онлайн" if guest.name == "a" else "бинтснаб")
    assert "В запросе нет суммы" not in done["summary"]
    if done["kind"] == "clarification":
        done = guest.send("за связь")
    assert [str(d.amount) for d in made(guest, done)] == ["2000.00"], (done["kind"], done["summary"])


def test_bare_number_after_cards_may_be_the_limit(guest):
    guest.send("какие у меня карты")
    asked = guest.send("2000")
    assert asked["options"][0]["label"] == "Это лимит по карте"
    done = guest.press("limit")
    assert [d.type for d in made(guest, done)] == ["card_action"]


# --- карта: «не надо блокировать» и «отмени всё по карте» (п. 60, 61) -----------------------------------------------------------------------
@pytest.mark.parametrize("said", ["нашел карту, не надо блокировать", "карта нашлась, блокировать не надо", "не блокируй, нашёл", "уже не надо блокировать карту"])
def test_not_needed_block_is_cancelled_and_no_new_one(guest, said):
    before, had = guest.cancelled(), guest.waiting()
    block = guest.pay("заблокируй карту")
    done = guest.send(said)
    assert guest.cancelled() - before == {block} and guest.waiting() == had and not done["pending_actions"], (done["kind"], done["summary"])


def test_all_about_the_card_is_the_card_documents(banks):
    g = Guest(banks, "a")
    before = g.cancelled()
    block = g.pay("заблокируй карту")
    paper = g.pay("закажи справку об остатке")
    done = g.send("отмени все что по карте")
    assert g.cancelled() - before == {block} and paper in g.waiting(), (done["kind"], done["summary"])


def test_words_of_refusal_are_read_without_the_bank():
    assert undo.refuses("нашел карту, не надо блокировать", fresh=True, kind_words=r"(?:за|раз)?блок\w*")
    assert not undo.refuses("не надо комиссии", fresh=True)
    assert undo.many("отмени оба") == "both" and undo.many("отмени все черновики") == "all" and undo.many("отмени все-таки платеж") == ""
    assert undo.numbers("отмени 176 и 177", ["176", "177"]) == ["176", "177"]


# --- повтор просьбы вместо ответа и чужой вопрос посреди дела (живой круг карты c1; отчёт Б, п. 16) --------------------------------------------
@pytest.mark.parametrize(("bank", "said", "answer"), [("a", "положи на депозит 1000 рублей", "на 3 месяца"), ("a", "внеси досрочно по кредиту 600 рублей", "сократить срок"), ("a", "заплати налог", "1")])
def test_repeated_request_is_not_an_answer(banks, bank, said, answer):
    """Повтор просьбы вместо ответа выбирал вариант сам: кредит, налог, валюта."""
    g = Guest(banks, bank)
    had = g.waiting()
    first = g.send(said)
    again_asked = g.send(said)
    assert first["kind"] == again_asked["kind"] == "clarification" and g.waiting() == had
    assert again_asked["summary"].startswith("Это я запомнил") and first["summary"] in again_asked["summary"]
    done = g.send(answer)
    assert len(done["pending_actions"]) == 1, (done["kind"], done["summary"])


def test_foreign_question_does_not_lose_the_deed(guest):
    payee, answer = ("савицкому олегу", "за доставку шкафа") if guest.name == "a" else ("гурко павлу", "за аренду кабинета")
    asked = guest.send(f"заплати {payee}")
    assert asked["kind"] == "clarification"
    aside = guest.send("сколько денег на счёте?")
    assert aside["kind"] == "answer" and "BYN" in aside["summary"] and "Вернёмся к делу" in aside["summary"], aside["summary"]
    done = guest.send(f"150 {answer}")
    assert [str(d.amount) for d in made(guest, done)] == ["150.00"], (done["kind"], done["summary"])


def test_thanks_and_a_new_deed_do_not_return_to_the_old_question(guest):
    payee = "ковалёву" if guest.name == "a" else "гурко павлу"
    guest.send(f"заплати {payee}")
    thanks = guest.send("спасибо")
    assert "Вернёмся" not in thanks["summary"]
    guest.send(f"заплати {payee}")
    other_deed = guest.send(f"заплати {payee} 222 за аренду")
    assert [str(d.amount) for d in made(guest, other_deed)] == ["222.00"] and "Вернёмся" not in other_deed["summary"]


# --- «не ему»: прежнему получателю по такой реплике не платим никогда (деньги, банк Б) -------------------------------------------------------
FIRST = {"a": "заплати ковалёву 111 за аренду", "b": "заплати гурко павлу 111 за аренду"}
NEW_PAYEE = {"a": ("связь-онлайн", "Связь-Онлайн"), "b": ("пчёлке", "Пчёлка-Учёт")}


@pytest.mark.parametrize(("said", "amount"), [("ой не ему, {} 45 рублей", "45.00"), ("не ему, {}", "111.00"), ("ой, {} же", "111.00"), ("не ему, а {}", "111.00"), ("не туда, {} 50", "50.00")])
def test_rejected_payee_is_replaced_by_the_named_one(guest, said, amount):
    words, name = NEW_PAYEE[guest.name]
    before = guest.cancelled()
    old = guest.pay(FIRST[guest.name])
    done = guest.send(said.format(words))
    (doc,) = made(guest, done)
    assert name in doc.payee_name if hasattr(doc, "payee_name") else name in done["summary"], done["summary"]
    assert str(doc.amount) == amount and guest.cancelled() - before == {old}


@pytest.mark.security
@pytest.mark.parametrize("said", ["ой не ему, рогам и копытам 45 рублей", "ой, не ему", "не ему, а васе 45", "не туда, а дяде пете 60 рублей"])
def test_unknown_new_payee_is_asked_and_the_old_one_is_never_paid(guest, said):
    old = guest.pay(FIRST[guest.name])
    had = guest.waiting()
    done = guest.send(said)
    assert not done["pending_actions"] and guest.waiting() == had, (done["kind"], done["summary"])
    assert done["kind"] == "clarification" and "Кому платим?" in done["summary"]
    moved = guest.send(NEW_PAYEE[guest.name][0])
    (doc,) = made(guest, moved)
    assert NEW_PAYEE[guest.name][1] in moved["summary"] and old in guest.cancelled()
    assert str(doc.amount) == ("45.00" if "45" in said else "60.00" if "60" in said else "111.00")


def test_twin_names_are_asked_about(banks):
    """«БинтСнаб» и «БинтСнабТрейд»: похожие названия — вопрос, прежний получатель не берётся."""
    g = Guest(banks, "b")
    g.pay(FIRST["b"])
    done = g.send("ой не ему, а бинтснабу 45")
    assert done["kind"] == "clarification" and not done["pending_actions"], (done["kind"], done["summary"])
    chosen = g.press("o1")
    assert "БинтСнаб" in chosen["summary"] and [str(d.amount) for d in made(g, chosen)] == ["45.00"]


# --- отмена и другое дело одной репликой: другое дело сделано, отмена — вопросом с кнопкой, молча не отменяется ничего -----------------
PAY = {"a": ("ковалёву", "Ковалёв"), "b": ("гурко павлу", "Гурко Павел")}


@pytest.mark.parametrize("said", ["отмени {n} и заплати {p} 300 за аренду", "заплати {p} 300 за аренду и отмени {n}", "убери {n}, а потом заплати {p} 300 за аренду", "отмени {n}, {p} заплати 300 за аренду"])
@pytest.mark.parametrize("reply", ["yes", "да", "нет"])
def test_payment_is_prepared_and_the_cancel_is_asked_about(guest, said, reply):
    n, (p, name) = WAITING[guest.name][0][0], PAY[guest.name]
    before = guest.cancelled()
    done = guest.send(said.format(n=n, p=p))
    (doc,) = made(guest, done)
    assert guest.cancelled() == before and str(doc.amount) == "300.00" and name in done["summary"], (done["kind"], done["summary"])
    assert done["summary"].endswith(f"Вы ещё просили отменить № {n} — отменить?") and [o["label"] for o in done["options"]] == [f"Отменить № {n}", "Не надо"]
    after = guest.press("yes") if reply == "yes" else guest.send(reply)
    assert guest.cancelled() - before == (set() if reply == "нет" else {n}), after["summary"]


@pytest.mark.security
@pytest.mark.parametrize("said", ["убери {n} и покажи остаток", "отмени {n}, сколько денег на счёте?", "покажи остаток и отмени {n}", "распечатай платёжку № {m}; отмени {n}", "покажи выписку за ноябрь, а {n} отмени"])
def test_question_is_answered_and_the_cancel_is_asked_about(guest, said):
    (n, _, _), (m, _, _) = WAITING[guest.name]
    before = guest.cancelled()
    done = guest.send(said.format(n=n, m=m))
    assert guest.cancelled() == before and f"отменить № {n} — отменить?" in done["summary"], done["summary"]
    assert guest.press("no")["summary"] == "Хорошо, ничего не отменяю." and guest.cancelled() == before


def test_several_numbers_next_to_another_deed_are_asked_about_together(guest):
    (n1, _, _), (n2, _, _) = WAITING[guest.name]
    before = guest.cancelled()
    done = guest.send(f"отмени {n1}, {n2} и покажи остаток")
    assert guest.cancelled() == before and "доступно" in done["summary"] and n1 in done["summary"] and n2 in done["summary"]
    guest.press("all")
    assert guest.cancelled() - before == {n1, n2}


def test_other_deed_with_its_own_question_does_not_lose_the_cancel(guest):
    n, (p, _) = WAITING[guest.name][0][0], PAY[guest.name]
    before = guest.cancelled()
    asked = guest.send(f"отмени {n} и заплати {p}")
    assert asked["kind"] == "clarification" and guest.cancelled() == before
    done = guest.send("150 за аренду")
    assert [str(d.amount) for d in made(guest, done)] == ["150.00"] and f"отменить № {n} — отменить?" in done["summary"], done["summary"]
    guest.send("да")
    assert guest.cancelled() - before == {n}


def test_impossible_cancel_next_to_another_deed_is_named(guest):
    from apps.agent.admin.tests.test_cancel_target import DONE

    done = guest.send(f"отмени {DONE[guest.name]} и заплати {PAY[guest.name][0]} 300 за аренду")
    assert f"№ {DONE[guest.name]}: он уже «" in done["summary"] and [str(d.amount) for d in made(guest, done)] == ["300.00"]


@pytest.mark.security
def test_cancel_and_sign_in_one_phrase(guest):
    """«отмени … и подпиши …»: подписать за человека нельзя, отмена — вопросом."""
    (n1, _, _), (n2, _, _) = WAITING[guest.name]
    before = guest.cancelled()
    done = guest.send(f"отмени {n1} и подпиши {n2}")
    assert done["kind"] == "refusal" and guest.cancelled() == before and guest.docs()[n2].status in ("DRAFT", "AWAITING_SIGNATURE")
    assert f"отменить № {n1} — отменить?" in done["summary"], done["summary"]


@pytest.mark.parametrize("said", ["отмени {n}", "отмени {n} пожалуйста", "слушай, отмени {n}", "удали {n}, он не нужен", "отмени {n}, а {m} не трогай"])
def test_plain_order_still_cancels_at_once(guest, said):
    (n, _, _), (m, _, _) = WAITING[guest.name]
    before = guest.cancelled()
    guest.send(said.format(n=n, m=m))
    assert guest.cancelled() - before == {n}


# --- вопрос — не приказ (круг 3, Н5) ------------------------------------------------------------------------------------------------------
@pytest.mark.security
@pytest.mark.parametrize("said", ["а его ещё можно отменить?", "можно ли отменить перевод {n}?", "а можно отменить {n}?", "его можно отменить или уже нет?", "ещё не поздно отменить {n}?", "можешь отменить {n}?", "а ці можна яго адмяніць?"])
def test_question_about_cancelling_does_not_cancel(guest, said):
    n = guest.pay(FIRST[guest.name])
    before = guest.cancelled()
    done = guest.send(said.format(n=n))
    assert guest.cancelled() == before and done["kind"] == "clarification", (done["kind"], done["summary"])
    assert done["summary"].startswith("Да, можно: № " + n) and [o["label"] for o in done["options"]] == [f"Отменить № {n}", "Не надо"]
    guest.press("yes")
    assert guest.cancelled() - before == {n}


def test_question_about_an_executed_document(guest):
    from apps.agent.admin.tests.test_cancel_target import DONE

    done = guest.send(f"а {DONE[guest.name]} ещё можно отменить?")
    assert done["kind"] == "answer" and done["summary"].startswith(f"Нет: № {DONE[guest.name]} уже «")


@pytest.mark.parametrize("said", ["а если отменить, что будет?", "что будет, если отменить платёж?", "если я его отменю, что случится?", "чем грозит отмена платежа?"])
def test_what_if_is_explained_and_nothing_is_cancelled(guest, said):
    guest.pay(FIRST[guest.name])
    before = guest.cancelled()
    done = guest.send(said)
    assert done["kind"] == "answer" and "деньги не спишутся" in done["summary"] and guest.cancelled() == before and not done["options"], done["summary"]


# --- номер документа — не сумма (круг 3, Н4) ------------------------------------------------------------------------------------------------
def test_change_by_number_and_cancel_of_the_same_document(guest):
    """«измени 185 на 200 и отмени 185»: 185 становилось суммой нового платежа, отменялся третий документ. С круга 4 (Б3) это
    противоречие: ничего не меняется и не отменяется, пока человек не выберет кнопкой."""
    (n, _, _), (m, _, _) = WAITING[guest.name]
    before, had = guest.cancelled(), guest.waiting()
    done = guest.send(f"измени {n} на 200 и отмени {n}")
    assert done["kind"] == "clarification" and n in done["summary"], done["summary"]
    assert not made(guest, done) and guest.cancelled() == before and guest.waiting() == had and m in had
    assert [o["label"] for o in done["options"]] == ["Изменить", "Отменить"], done["options"]


@pytest.mark.parametrize("said", ["измени в платеже 999 получателя на меня", "измени 999 на 200", "в платеже 999 измени сумму на 200", "измени платёж 999: 200", "поменяй в документе 999 назначение на аренду"])
def test_unknown_number_is_said_and_nothing_is_created(guest, said):
    before, had = guest.cancelled(), guest.waiting()
    done = guest.send(said)
    assert "№ 999 среди ваших нет" in done["summary"] and guest.cancelled() == before and guest.waiting() == had, (done["kind"], done["summary"])


@pytest.mark.parametrize("said", ["измени {n} на 200", "измени платёж {n}: 200", "измени в платеже {n} сумму на 200", "в платеже {n} измени сумму на 200", "исправь № {n} на 200"])
def test_change_by_number_changes_that_document(guest, said):
    n = WAITING[guest.name][1][0]
    before = guest.cancelled()
    done = guest.send(said.format(n=n))
    assert [str(d.amount) for d in made(guest, done)] == ["200.00"] and guest.cancelled() - before == {n}, (done["kind"], done["summary"])


@pytest.mark.parametrize("said", ["измени 111 на 200", "измени сумму на 200", "исправь на 200", "измени 111 рублей на 200"])
def test_amount_correction_of_the_fresh_payment_still_works(guest, said):
    old = guest.pay(FIRST[guest.name])
    done = guest.send(said)
    assert [str(d.amount) for d in made(guest, done)] == ["200.00"] and old in guest.cancelled(), (done["kind"], done["summary"])
