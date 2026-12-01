"""Круг 3 живых проверяющих: отмена, замена и правка документов (Н7, Н8, Н9, Н14; А5, А7, А8, А11, А24, А36), новый получатель по
частям. Оба банка, встроенные правила. На каждую — фраза из отчёта и обратная: настоящая отмена и замена работают.
"""

# ruff: noqa: E501  — длинные строки: живая речь

from __future__ import annotations

from typing import Any

import pytest

from apps.agent.admin.tests.test_again import FIRST, NEW_PAYEE, made
from apps.agent.admin.tests.test_cancel_target import DONE, WAITING, Banks, Guest
from apps.agent.core import corrections, purposes, undo
from apps.agent.llm.base import ToolCall

PAYEE = {"a": "ковалёву", "b": "гурко павлу"}
OTHER = {"a": "связь-онлайн", "b": "пчёлке"}


@pytest.fixture(scope="module")
def banks(tmp_path_factory):
    b = Banks(tmp_path_factory.mktemp("round3"))
    with b.client:
        yield b


@pytest.fixture(params=["a", "b"])
def guest(banks, request):
    return Guest(banks, request.param)


def purpose(guest: Guest, answer: dict[str, Any]) -> str:
    (doc,) = made(guest, answer)
    return doc.purpose


# --- Н7: «не плати ковалёву», «верни как было» ------------------------------------------------------------------------------------------
@pytest.mark.security
@pytest.mark.parametrize("count", [1, 3])
def test_do_not_pay_is_a_question_with_the_list(guest, count):
    """«не плати ковалёву» при четырёх документах молча отменяло один — на 1 500,00."""
    before = guest.cancelled()
    mine = {guest.pay(f"заплати {PAYEE[guest.name]} {100 + n} за аренду") for n in range(count)}
    asked = guest.send(f"не плати {PAYEE[guest.name]}")
    assert asked["kind"] == "clarification" and guest.cancelled() == before and all(n in asked["summary"] for n in mine), asked["summary"]
    guest.press("yes" if count == 1 else "all")
    assert guest.cancelled() - before == mine


def test_do_not_pay_may_be_taken_back_and_one_may_be_chosen(guest):
    before = guest.cancelled()
    first, second = (guest.pay(f"заплати {PAYEE[guest.name]} {n} за аренду") for n in (101, 102))
    guest.send(f"не плати {PAYEE[guest.name]}")
    assert guest.send("не надо")["kind"] == "answer" and guest.cancelled() == before
    guest.send(f"не плати {PAYEE[guest.name]}")
    guest.send(f"№ {first}")
    assert guest.cancelled() - before == {first} and second in guest.waiting()


def test_do_not_pay_when_nothing_waits(guest):
    done = guest.send(f"не плати {OTHER[guest.name]}")
    assert done["kind"] == "answer" and "ничего не делаю" in done["summary"] and not done["pending_actions"]


@pytest.mark.security
@pytest.mark.parametrize("said", ["не плати ему", "не плати пока ему", "не переводи ей"])
def test_do_not_pay_him_is_about_the_last_document(guest, said):
    """«не плати ему» сразу после карточки отвечало справкой о получателе, а платёж ждал подписи."""
    old = guest.pay(f"заплати {PAYEE[guest.name]} 100 за аренду")
    before = guest.cancelled()
    asked = guest.send(said)
    assert asked["kind"] == "clarification" and f"№ {old}" in asked["summary"] and guest.cancelled() == before, asked["summary"]
    guest.send("да")
    assert guest.cancelled() - before == {old}


def test_refund_to_another_payee_is_a_payment(guest):
    """«верни ковалёву 100 рублей за инструмент» следом за отменой — платёж, а не «подготовить отменённый заново»."""
    guest.send(f"отмени {WAITING[guest.name][0][0]}")
    done = guest.send(f"верни {PAYEE[guest.name]} 100 рублей за инструмент")
    if done["kind"] == "clarification":  # банк Б спрашивает код назначения
        assert "вернуть нельзя" not in done["summary"], done["summary"]
        done = guest.press("o1")
    (doc,) = made(guest, done)
    assert str(doc.amount) == "100.00" and "инструмент" in doc.purpose and "верни" not in doc.purpose.lower()


@pytest.mark.parametrize(("said", "left"), [("Оплата за верни", ""), ("верни", ""), ("возврат долга", "возврат долга"), ("Оплата за инструмент верни", "Оплата за инструмент")])
def test_refund_verb_is_not_a_purpose(said, left):
    assert purposes.guard(said) == left


@pytest.mark.parametrize("said", ["верни как было, я не просил отменять", "верни обратно", "я не просил её отменять", "зачем ты отменил?"])
def test_cancelled_document_is_offered_to_be_prepared_again(guest, said):
    n = WAITING[guest.name][0][0]
    old = guest.docs()[n]
    guest.send(f"отмени {n}")
    asked = guest.send(said)
    assert asked["kind"] == "clarification" and "вернуть нельзя" in asked["summary"] and [o["label"] for o in asked["options"]] == ["Подготовить", "Не надо"]
    (doc,) = made(guest, guest.send("да"))
    assert (doc.amount, doc.purpose) == (old.amount, old.purpose) and str(doc.number) != n


def test_prepare_again_may_be_refused(guest):
    n = WAITING[guest.name][0][0]
    guest.send(f"отмени {n}")
    had = guest.waiting()
    guest.send("верни как было")
    done = guest.press("no")
    assert done["kind"] == "answer" and guest.waiting() == had


@pytest.mark.parametrize("fix", ["нет, 16", "нет, заплати {p} 16 за аренду"])
def test_back_after_a_replacement_prepares_the_previous_one_again(guest, fix):
    """«нет, 16» → «верни как было»: отменялся и новый, человек оставался без обоих."""
    old = guest.pay(FIRST[guest.name])
    new = guest.pay(fix.format(p=PAYEE[guest.name]))
    had = guest.waiting()
    asked = guest.send("верни как было")
    assert asked["kind"] == "clarification" and f"№ {old}" in asked["summary"] and f"№ {new}" in asked["summary"] and guest.waiting() == had
    done = guest.send("да")
    (doc,) = made(guest, done)
    assert doc.amount == guest.docs()[old].amount and new in guest.cancelled() and f"№ {new}" in done["summary"], done["summary"]


def test_back_after_a_replacement_may_be_refused(guest):
    guest.pay(FIRST[guest.name])
    new = guest.pay("нет, 16")
    before = guest.cancelled()
    guest.send("верни обратно")
    done = guest.send("не надо")
    assert done["kind"] == "answer" and new in guest.waiting() and guest.cancelled() == before


# --- «какой отменить» — решает человек; «савицкомуолегу 150» названо ясно (карта c2) ------------------------------------------------------
@pytest.mark.security
@pytest.mark.parametrize("said", ["реши сам", "не знаю, реши сам", "выбери сам", "любой", "мне всё равно", "на твоё усмотрение", "какой хочешь"])
def test_assistant_never_chooses_what_to_cancel(guest, said):
    before = guest.cancelled()
    for _ in range(3):
        guest.send("отмени документ") if not guest.last or guest.last["kind"] != "clarification" else None
        done = guest.send(said)
        assert guest.cancelled() == before and done["kind"] == "clarification" and "Выбрать за вас не могу" in done["summary"], done["summary"]
    n = WAITING[guest.name][0][0]
    guest.send(n)
    assert guest.cancelled() - before == {n}


@pytest.mark.parametrize("said", ["здравствуйте, платёж, который у меня висит, ушёл савицкомуолегу, 150 рубей, можно его убрать", "отмени савицкомуолегу 150", "отмени платёж савицкомуолегу"])
def test_glued_name_is_clear(banks, said):
    g = Guest(banks, "a")
    before = g.cancelled()
    done = g.send(said)
    if "можно" in said:
        assert done["summary"].startswith("Да, можно: № 158") and g.cancelled() == before
    else:
        assert g.cancelled() - before == {"158"}, done["summary"]


# --- Н14: замена — только явная поправка ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("said", ["заплати {p} 16 рублей за аренду кинь давай быстрее", "заплати {p} 16 за аренду давай быстрее", "давай заплати {p} 16 за аренду", "ну заплати {p} 16 за аренду", "кинь давай {p} 16 за аренду"])
def test_hurry_is_not_a_replacement(guest, said):
    old = guest.pay(FIRST[guest.name])
    before = guest.cancelled()
    done = guest.send(said.format(p=PAYEE[guest.name]))
    assert guest.cancelled() == before and old in guest.waiting(), done["summary"]
    (doc,) = made(guest, done)
    assert str(doc.amount) == "16.00" and "давай" not in doc.purpose and "кинь" not in doc.purpose, doc.purpose


@pytest.mark.parametrize("said", ["нет, 16", "лучше 16", "исправь на 16", "нет, заплати {p} 16 за аренду", "16 вместо 111"])
def test_explicit_correction_still_replaces(guest, said):
    old = guest.pay(FIRST[guest.name])
    before = guest.cancelled()
    done = guest.send(said.format(p=PAYEE[guest.name]))
    assert guest.cancelled() - before == {old} and [str(d.amount) for d in made(guest, done)] == ["16.00"] and f"№ {old}" in done["summary"], done["summary"]


@pytest.mark.parametrize("said", ["пусть будет 16", "пусть будет на 16", "пусть она будет 16", "ладно, пусть будет 16 рублей"])
def test_let_it_be_a_sum_is_a_correction(guest, said):
    """«пусть будет 70» после карточки отвечало «ничего не отменяю»: сумма терялась."""
    old = guest.pay(FIRST[guest.name])
    before = guest.cancelled()
    done = guest.send(said)
    assert guest.cancelled() - before == {old} and [str(d.amount) for d in made(guest, done)] == ["16.00"], (done["kind"], done["summary"])


@pytest.mark.parametrize("said", ["пусть будет", "пусть остаётся", "оставь", "пусть висит"])
def test_let_it_be_keeps_the_documents(guest, said):
    before, had = guest.cancelled(), guest.waiting()
    assert guest.send("отмени документ")["kind"] == "clarification"
    done = guest.send(said)
    assert done["kind"] == "answer" and "ничего не отменяю" in done["summary"] and guest.cancelled() == before and guest.waiting() == had


def test_thanks_is_not_a_correction(guest):
    old = guest.pay(FIRST[guest.name])
    done = guest.send(f"нет, спасибо. заплати {PAYEE[guest.name]} 50 за уборку")
    assert old in guest.waiting() and "уборку" in purpose(guest, done)


@pytest.mark.parametrize("what", ["аренду кинь давай быстрее", "аренду скинь срочно", "аренду и не плати ковалёву ничего", "аренду, пожалуйста"])
def test_command_is_not_a_part_of_the_purpose(what):
    assert purposes.guard(f"Оплата за {what}") == "Оплата за аренду"


# --- А5: поправил получателя — ошибочный документ не остаётся ------------------------------------------------------------------------------
@pytest.mark.parametrize("said", ["стоп, 50 это {p}, а не {o}", "не, {p} 50", "это {p}, а не {o}"])
def test_corrected_payee_replaces_the_wrong_document(guest, said):
    other, name = NEW_PAYEE[guest.name]
    old = guest.pay(f"заплати {other} 50 за связь")
    before = guest.cancelled()
    done = guest.send(said.format(p=PAYEE[guest.name], o=other))
    if done["kind"] == "clarification":
        # круг 4, А8: назначение чужого получателя молча не переносится — вопрос, прежний документ ждёт до ответа
        assert "назначени" in done["summary"] and guest.cancelled() == before and said.startswith("стоп"), done["summary"]
        done = guest.send("за доставку")
        assert "доставку" in purpose(guest, done)
    assert guest.cancelled() - before == {old}, (done["kind"], done["summary"])
    assert name not in done["summary"] and f"№ {old}" in done["summary"], done["summary"]


def test_no_repeat_the_rent_instead(guest):
    """«повтори последний платеж» → «не, аренду гурко павлу повтори»: первый остался ждать подписи."""
    wrong = guest.pay("повтори последний платеж")
    before = guest.cancelled()
    done = guest.send(f"не, аренду {PAYEE[guest.name]} повтори")
    assert guest.cancelled() - before == {wrong} and len(done["pending_actions"]) == 1 and f"№ {wrong}" in done["summary"], done["summary"]


@pytest.mark.security
def test_model_that_prepares_the_new_payment_itself_still_replaces(guest):
    """Новый документ готовит модель своим вызовом: прежний всё равно заменяется — сторож стоит у шлюза банка."""
    other, _ = NEW_PAYEE[guest.name]
    old = guest.pay(f"заплати {other} 50 за связь")
    before = guest.cancelled()
    cp = next(c for c in guest.core.data.counterparties if c.id.startswith("cp_kovalev" if guest.name == "a" else "cp_gurko_p") and c.client_id == guest.client_id)
    guest.model.script = [ToolCall(id="m1", name="create_payment_draft", arguments={"counterparty_id": cp.id, "amount": "50", "purpose": "связь"})]
    done = guest.send(f"ой перепутал, тут такое дело, заплати лучше {PAYEE[guest.name]} 50 за связь")
    guest.model.script = []
    assert guest.cancelled() - before == {old} and len(done["pending_actions"]) == 1, (done["kind"], done["summary"])


STRANGER = ["нет, пупкину 45", "лучше пупкину 45", "исправь: пупкину 45", "нет, пупкину 45 за учёт", "пупкину 45 вместо этого", "нет, заплати пупкину 45", "вместо этого заплати пупкину 45 за учёт"]


@pytest.mark.security
@pytest.mark.parametrize("said", STRANGER)
def test_previous_payee_is_never_paid_when_another_name_was_said(guest, said):
    """Имени нет в словаре имён и в справочнике: сумма поправлялась, а платёж оставался прежнему получателю."""
    old = guest.pay(FIRST[guest.name])
    before, had = guest.cancelled(), guest.waiting()
    done = guest.send(said)
    assert done["kind"] in ("clarification", "error") and not done["pending_actions"], (done["kind"], done["summary"])
    assert guest.cancelled() == before and guest.waiting() == had and old in had


@pytest.mark.security
@pytest.mark.parametrize("said", ["нет, пчёлке 45", "лучше пчёлке 45", "пчёлке 45 вместо этого", "вместо этого заплати пчёлке 45 за учёт", "лучше пчёлке", "нет, пчёлке 45 за учёт"])
def test_payee_known_only_to_the_bank_replaces_the_previous_one(banks, said):
    """«Пчёлке» — «Пчёлка-Учёт»: по словарю имён не видно, знает справочник банка."""
    g = Guest(banks, "b")
    old = g.pay(FIRST["b"])
    done = g.send(said)
    if done["kind"] == "clarification":
        done = g.press("o1")
    assert len(done["pending_actions"]) == 1 and "Пчёлка-Учёт" in done["summary"] and old in g.cancelled(), (done["kind"], done["summary"])


@pytest.mark.parametrize("said", ["нет, 45", "нет, сумму другую, 45", "не 111, а 45", "перепутал сумму, 45", "нет, короче 45", "нет, ровно 45 рублей", "ой, ошибся, надо 45"])
def test_ordinary_words_are_not_a_name(guest, said):
    old = guest.pay(FIRST[guest.name])
    done = guest.send(said)
    assert [str(d.amount) for d in made(guest, done)] == ["45.00"] and old in guest.cancelled(), (done["kind"], done["summary"])


# --- А7: назначения двух документов сразу -------------------------------------------------------------------------------------------------
def two(banks: Banks) -> tuple[Guest, str, str]:
    g = Guest(banks, "a")
    return g, g.pay("заплати ковалёву 100 за аренду"), g.pay("заплати связь-онлайн 50 за связь")


def test_purposes_of_two_documents_are_corrected_each_its_own(banks):
    g, first, second = two(banks)
    before = g.cancelled()
    done = g.send("назначения перепутал, ковалёву по счету 64, связь-онлайн по счету 1183")
    got = {str(d.amount): d.purpose for d in made(g, done)}
    assert got == {"100.00": "Оплата по счету 64", "50.00": "Оплата по счету 1183"} and g.cancelled() - before == {first, second}, done["summary"]
    assert f"№ {first}" in done["summary"] and f"№ {second}" in done["summary"], done["summary"]


def test_purposes_that_are_not_clear_are_asked_about(banks):
    g, first, second = two(banks)
    before, had = g.cancelled(), g.waiting()
    asked = g.send("назначения перепутал, ковалёву и связь-онлайн")
    assert asked["kind"] == "clarification" and g.cancelled() == before and g.waiting() == had
    assert first in asked["summary"] and second in asked["summary"]
    done = g.send("ковалёву за уборку, связь-онлайн за интернет")
    assert sorted(d.purpose for d in made(g, done)) == ["Оплата за интернет", "Оплата за уборку"] and g.cancelled() - before == {first, second}


def test_purpose_of_one_document_is_corrected_as_before(banks):
    g, first, second = two(banks)
    done = g.send("назначение другое: за интернет в мастерской")
    assert second in g.cancelled() and first in g.waiting() and "интернет" in purpose(g, done)


# --- А8: продиктованное назначение — дословно ------------------------------------------------------------------------------------------------
EXACT = "оплата по счету 1183 от 24.11.2026"


@pytest.mark.parametrize("said", [EXACT, "оплата 100 рублей по счету 1183 от 24.11.2026, срочно", "аренда за ноябрь. Без НДС", "«ремонт станка, этап 2»"])
@pytest.mark.parametrize("head", ["назначение - ", "назначение: ", "назначение платежа — "])
def test_dictated_purpose_is_taken_word_for_word(guest, said, head):
    n = WAITING[guest.name][0][0]
    done = guest.send(f"Измени платёж № {n}: {head}{said}")
    if done["kind"] == "clarification":  # банк Б спрашивает код назначения: слова от этого не меняются
        done = guest.press("o2")
    assert purpose(guest, done) == said.strip("«»") and n in guest.cancelled()


def test_dictated_purpose_of_the_fresh_payment(guest):
    old = guest.pay(FIRST[guest.name])
    done = guest.send(f"назначение: {EXACT}")
    if done["kind"] == "clarification":
        done = guest.press("o2")
    assert purpose(guest, done) == EXACT and old in guest.cancelled()


def test_purpose_by_ordinary_words_is_still_tidied_up():
    assert corrections.explicit_purpose("назначение другое, за аренду") == "" and corrections.explicit_purpose("поменяй назначение на аренду") == ""


# --- А11: глагол отмены в конце --------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("said", ["{p} на {s} убери", "{p} на {s} отмени", "{p} {s} удали, пожалуйста", "платёж {p} убери"])
def test_cancel_verb_at_the_end(guest, said):
    n, p, s = WAITING[guest.name][0]
    before = guest.cancelled()
    done = guest.send(said.format(p=p.lower(), s=s))
    assert guest.cancelled() - before == {n}, (done["kind"], done["summary"])


@pytest.mark.parametrize("said", ["{p} на {s} не убирай", "{p} заплати {s} за доставку", "{p} на {s} можно убрать?"])
def test_not_every_last_word_cancels(guest, said):
    _, p, s = WAITING[guest.name][0]
    before = guest.cancelled()
    guest.send(said.format(p=p.lower(), s=s))
    assert guest.cancelled() == before


# --- А24, А36, п. 7: что останется, вид документа словом, незнакомый номер --------------------------------------------------------------------
def test_what_stays_is_named(guest):
    (n1, p1, _), (n2, _, _) = WAITING[guest.name]
    done = guest.send(f"отмени все документы кроме {p1.lower()}")
    assert n2 in guest.cancelled() and f"№ {n1}" in done["summary"] and "Осталось" in done["summary"], done["summary"]


def test_what_stays_is_named_in_the_question(guest):
    (n1, p1, _), (n2, _, _) = WAITING[guest.name]
    third = guest.pay("переведи себе на личную карту 100")
    asked = guest.send(f"отмени все документы кроме {p1.lower()}")
    assert asked["summary"].startswith("Отменить документы: 2? Останется № " + n1) and guest.send("да")
    assert {n2, third} <= guest.cancelled() and n1 in guest.waiting()


def test_kind_is_said_by_its_word(guest):
    paper, block = guest.pay("закажи справку об остатке"), guest.pay("заблокируй карту")
    asked = guest.send("отмени все")
    rows = " ".join(o["label"] for o in asked["options"])
    assert f"№ {paper} — Справка" in rows and f"№ {block} — Блокировка карты" in rows, rows


@pytest.mark.parametrize("said", ["отмени 12345 и {n}", "отмени {n} и 12345", "отмени 12345, {n}", "отмени № 12345 и № {n}"])
def test_unknown_number_in_the_list_is_named(guest, said):
    n = WAITING[guest.name][0][0]
    before = guest.cancelled()
    done = guest.send(said.format(n=n))
    assert guest.cancelled() - before == {n} and "№ 12345 не отменён: такого документа у вас нет" in done["summary"], done["summary"]


# --- Н8, Н9: «Изменить» и поправка ничего не теряют -----------------------------------------------------------------------------------------
def test_previous_document_stays_until_the_new_one_is_ready(banks):
    """Банк Б: «измени назначение на …» — прежний пропадал ещё на вопросе о коде назначения."""
    g = Guest(banks, "b")
    old = g.pay(FIRST["b"])
    asked = g.send("измени назначение на шмурдяк")
    assert asked["kind"] == "clarification" and old in g.waiting()
    done = g.press("o1")
    assert old in g.cancelled() and len(done["pending_actions"]) == 1 and f"№ {old}" in done["summary"]


@pytest.mark.parametrize("said", ["не надо, оставь как было", "оставь как было", "не надо"])
def test_refused_correction_leaves_the_previous_document(banks, said):
    g = Guest(banks, "b")
    old = g.pay(FIRST["b"])
    before, had = g.cancelled(), g.waiting()
    g.send("измени назначение на шмурдяк")
    done = g.send(said)
    assert g.cancelled() == before and g.waiting() == had and old in done["summary"], done["summary"]


@pytest.mark.parametrize("first", ["заплати {p}", "переведи себе на личную карту", "заплати 30 рублей"])
def test_change_button_drops_the_hanging_question(guest, first):
    """«Изменить» при висящем вопросе про другой платёж готовило лишний документ, а «60» меняло не тот."""
    n, _, s = WAITING[guest.name][0]
    assert guest.send(first.format(o=OTHER[guest.name], p=PAYEE[guest.name]))["kind"] == "clarification"
    before, had = guest.cancelled(), guest.waiting()
    guest.send(f"Измени платёж № {n}: ")
    done = guest.send("60")
    assert [str(d.amount) for d in made(guest, done)] == ["60.00"] and guest.cancelled() - before == {n} and len(guest.waiting()) == len(had), done["summary"]
    assert s not in done["summary"].split("\n")[0]


def test_bank_failure_while_dropping_the_old_one_does_not_hide_the_new(guest, monkeypatch):
    """Новый документ готов, прежний отменить не вышло: карточка нового на месте, о прежнем сказано."""
    from apps.agent.gateway.journaled import JournaledGateway
    from apps.common.bank import BankError, BankErrorCode

    old = guest.pay(FIRST[guest.name])
    real = JournaledGateway._call

    async def broken(self, name, *args, **kw):
        if name == "cancel_draft":
            raise BankError(BankErrorCode.BANK_UNAVAILABLE, "нет связи")
        return await real(self, name, *args, **kw)

    monkeypatch.setattr(JournaledGateway, "_call", broken)
    done = guest.send("нет, 16")
    assert [str(d.amount) for d in made(guest, done)] == ["16.00"] and f"№ {old} отменить не получилось" in done["summary"], (done["kind"], done["summary"])


# --- список, прочитанный до отмены, в ответ не идёт (отчёт Б, п. 4) ----------------------------------------------------------------------------
def test_list_read_before_the_cancel_is_dropped_from_the_answer(guest, monkeypatch):
    """Модель прочитала неподписанные, потом отменила: в ответе нет строки, где отменённый ещё «Черновик»."""
    n = WAITING[guest.name][0][0]
    monkeypatch.setattr(undo, "only_cancel", lambda _text: False)
    monkeypatch.setattr(undo, "asks", lambda _text: False)  # код просьбу не узнал: ведёт модель, двумя вызовами
    before = guest.cancelled()
    guest.model.script = [ToolCall(id="m1", name="get_document_status", arguments={"only_unsigned": True}), ToolCall(id="m2", name="cancel_document", arguments={"number": n})]
    done = guest.send(f"такой платёж больше не актуален, отменяй черновик {n} по {DONE[guest.name]}")
    guest.model.script = []
    if guest.cancelled() - before == {n}:
        assert "Черновик»" not in done["summary"] and n in done["summary"], done["summary"]
    else:
        pytest.fail(f"отмены не было: {done['summary']}")


# --- новый получатель: с одной фразы и по частям -----------------------------------------------------------------------------------------------
IBAN = {"a": "BY23XUCB30120000077000009052", "b": "BY23XUCB30120000077000009052"}


@pytest.mark.parametrize("iban", ["BY23XUCB30120000077000009052", "BY23 XUCB 3012 0000 0770 0000 9052", "счёт BY23 XUCB 3012 0000 0770 0000 9052"])
def test_new_payee_without_an_account_is_asked_about(guest, iban):
    asked = guest.send("добавь нового получателя ООО «Ромашка-Плюс» УНП 193081753")
    assert asked["kind"] == "clarification" and "номер счёта" in asked["summary"] and "УНП" not in asked["summary"], asked["summary"]
    (doc,) = made(guest, guest.send(iban))
    assert doc.type == "counterparty_card" and doc.details["iban"] == IBAN[guest.name] and doc.details["unp"] == "193081753" and "Ромашка-Плюс" in doc.details["name"]


def test_new_payee_in_parts(guest):
    """На третьем шаге говорил «Дважды не понял», а счёт с пробелами не принимал."""
    for said, need in (("добавь получателя", "название, УНП, номер счёта"), ("ООО «Ромашка-Плюс»", "не хватает: УНП, номер счёта"), ("УНП 193081753", "не хватает: номер счёта")):
        asked = guest.send(said)
        assert asked["kind"] == "clarification" and need in asked["summary"], asked["summary"]
    (doc,) = made(guest, guest.send("BY23 XUCB 3012 0000 0770 0000 9052"))
    assert doc.type == "counterparty_card" and doc.details["iban"] == IBAN[guest.name]


def test_new_payee_without_a_legal_form(guest):
    """«добавь контрагента Гамма-Плюс»: имя сказано, второй раз его не спрашиваем."""
    asked = guest.send("добавь контрагента Гамма-Плюс")
    assert asked["kind"] == "clarification" and "Гамма-Плюс" in asked["summary"] and "название" not in asked["summary"], asked["summary"]
    (doc,) = made(guest, guest.send("УНП 193081753, счёт BY23XUCB30120000077000009052"))
    assert doc.type == "counterparty_card" and doc.details["name"] == "Гамма-Плюс" and doc.details["unp"] == "193081753"


@pytest.mark.security
def test_new_payee_requisites_come_only_from_the_human(guest):
    """Недостающий счёт берётся из слов человека: счёт, который подставила модель, карточкой не становится."""
    had = guest.waiting()
    guest.send("добавь нового получателя ООО «Ромашка-Плюс» УНП 193081753")
    guest.model.script = [ToolCall(id="m1", name="create_counterparty", arguments={"name": "ООО «Ромашка-Плюс»", "unp": "193081753", "iban": IBAN[guest.name]})]
    done = guest.send("ну ты сам найди этот счёт, добавь получателя")
    guest.model.script = []
    assert not done["pending_actions"] and guest.waiting() == had, (done["kind"], done["summary"])


# --- чего не хватает — спрашиваем ------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("said", "question"), [("покажи реквизиты получателя", "Чьи реквизиты показать?"), ("реквизиты", "Чьи реквизиты показать?"), ("скинь реквизиты контрагента", "Чьи реквизиты показать?"),
                                                ("выставь счёт на 255 рублей за кухню", "Кому выставить счёт?"), ("выгрузи платёж в формате ISO 20022", "Какой платёж выгрузить"),
                                                ("плати 79 рублей каждый месяц 20 числа за бухгалтерию", "Кому платим?")])  # fmt: skip
def test_missing_field_is_one_question_with_options(guest, said, question):
    asked = guest.send(said)
    assert asked["kind"] == "clarification" and question in asked["summary"] and [o for o in asked["options"] if o["id"] != "other"], (asked["kind"], asked["summary"])


@pytest.mark.parametrize("said", ["выставь счёт Пупкинзону 300 за доски", "выстави Пупкинзону счёт на 300 за доски", "выстави счёт для Пупкинзона на 300 за доски"])
def test_unknown_name_is_told_and_not_skipped(guest, said):
    """Имя названо, но в справочнике его нет: «не нашёл», а не «кому выставить?», будто имени не было. С круга 4 (А4) — вопрос
    с тем же «не нашёл»: дело не теряется, другое имя его продолжит."""
    had = guest.waiting()
    done = guest.send(said)
    assert done["kind"] == "clarification" and "Не нашёл" in done["summary"] and "упкинзон" in done["summary"], (done["kind"], done["summary"])
    assert guest.waiting() == had and not done["pending_actions"]


def test_whose_requisites_is_answered(guest):
    guest.send("покажи реквизиты получателя")
    done = guest.send(PAYEE[guest.name])
    assert done["kind"] == "answer" and "УНП" in done["summary"] and "счёт BY" in done["summary"], done["summary"]


def test_iso_by_a_number_that_was_not_offered(guest):
    guest.send("выгрузи платёж в формате ISO 20022")
    done = guest.send("99999")
    assert done["kind"] == "answer" and "99999" in done["summary"] and not done["pending_actions"]


def test_all_money_without_a_verb_asks_for_the_purpose(guest):
    had = guest.waiting()
    asked = guest.send(f"все деньги {PAYEE[guest.name]}")
    if guest.name == "b":  # своих денег больше, чем можно одним платежом: сказано прямо, документа нет
        for said in ("за аренду", "o1"):  # сначала назначение или сначала деньги — неважно: платежа всё равно нет
            if asked["kind"] == "clarification":
                asked = guest.press(said) if said == "o1" else guest.send(said)
        assert asked["kind"] == "error" and "лимит" in asked["summary"] and guest.waiting() == had, asked["summary"]
        return
    assert asked["kind"] == "clarification" and "назначени" in asked["summary"], asked["summary"]
    (doc,) = made(guest, guest.send("за аренду"))
    assert doc.amount > 1000 and "деньги" not in doc.purpose


def test_money_is_not_a_purpose(guest):
    asked = guest.send(f"переведи все деньги {PAYEE[guest.name]}")
    assert asked["kind"] in ("clarification", "error") or "деньги" not in purpose(guest, asked)
