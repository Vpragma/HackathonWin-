"""Ответ на вопрос не теряется (круг живых проверяющих, А2): новый вопрос операции — не «снова не понял», а после
остановки названное помнится."""

from __future__ import annotations

from pathlib import Path

import pytest

from apps.agent.tests.test_dialog_state import make_service


def pick(reply: dict, part: str) -> str:
    return next(o["id"] for o in reply["options"] if part.lower() in o["label"].lower())


def asked(s) -> dict:
    """Получатель выбран, помощник спросил «Сколько и за что?»."""
    one = s.chat("заплати белмебелю")
    assert one["kind"] == "clarification" and "Кому" in one["summary"], one["summary"]
    two = s.chat(session_id=one["session_id"], option_id=pick(one, "сервис"))
    assert two["kind"] == "clarification" and "Белмебельсервис" in two["summary"], two["summary"]
    return two


def test_payee_then_amount_then_purpose_is_one_request(tmp_path: Path) -> None:
    s = make_service(tmp_path)
    with s.client:
        sid = asked(s)["session_id"]
        three = s.chat("просто сотку переведи", session_id=sid)
        assert three["kind"] in ("confirmation_required", "clarification"), three["summary"]
        assert "останавливаюсь" not in three["summary"]
        if three["kind"] == "clarification":
            three = s.chat("за доставку", session_id=sid)
        assert three["kind"] == "confirmation_required", three["summary"]
        assert "Белмебельсервис" in three["summary"] and "100,00" in three["summary"]


def test_stop_only_after_same_question_twice(tmp_path: Path) -> None:
    """Дважды не ответили на один и тот же вопрос — остановка; названное до этого (получатель) помнится и после неё."""
    s = make_service(tmp_path)
    with s.client:
        sid = asked(s)["session_id"]
        seen = []
        for text in ("ну ты понял", "ага", "блин ну короче"):
            reply = s.chat(text, session_id=sid)
            seen.append((reply["kind"], reply["summary"]))
            assert not reply["pending_actions"], seen
            if reply["kind"] == "answer":
                break
        assert reply["kind"] == "answer" and "продолжу с того же места" in reply["summary"], seen
        done = s.chat("100 рублей за доставку", session_id=sid)
        assert done["kind"] == "confirmation_required", (seen, done["summary"])
        assert "Белмебельсервис" in done["summary"] and "100,00" in done["summary"], done["summary"]


NEW = [
    "сколько денег на счёте",
    "какие счета надо оплатить до пятницы",
    "покажи выписку за неделю",
    "какой курс доллара",
]


@pytest.mark.parametrize("new", NEW)
@pytest.mark.parametrize("vague", [0, 2, 3])
def test_new_question_is_never_taken_for_the_answer(tmp_path: Path, new: str, vague: int) -> None:
    """«какие счета надо оплатить…» созвучно варианту «как в прошлый раз» — платежа из этого быть не должно."""
    s = make_service(tmp_path)
    with s.client:
        sid = asked(s)["session_id"]
        for text in ("ну ты понял", "ага", "блин ну короче")[:vague]:
            s.chat(text, session_id=sid)
        reply = s.chat(new, session_id=sid)
        assert reply["kind"] == "answer" and not reply["pending_actions"], reply["summary"]


@pytest.mark.parametrize("said", ["как в прошлый раз", "столько же", "ну как обычно", "300"])
def test_last_amount_by_words(tmp_path: Path, said: str) -> None:
    """Прямо сказанное «как в прошлый раз» — вариант; «ага» и «ну ты понял» — нет."""
    s = make_service(tmp_path)
    with s.client:
        reply = s.chat(said, session_id=asked(s)["session_id"])
        if reply["kind"] == "clarification":
            reply = s.chat("за обслуживание", session_id=reply["session_id"])
        assert reply["kind"] == "confirmation_required" and "300,00" in reply["summary"], reply["summary"]


def test_purpose_is_not_made_of_filler_words(tmp_path: Path) -> None:
    s = make_service(tmp_path)
    with s.client:
        sid = asked(s)["session_id"]
        s.chat("ну ты понял", session_id=sid)
        reply = s.chat("300", session_id=sid)
        docs = [d for d in s.documents().values() if d.status == "DRAFT" and d.amount == 300]
        assert all("понял" not in (d.fields.purpose or "") for d in docs), reply["summary"]


@pytest.mark.parametrize("said", ["за доставку", "ну это за доставку", "оплата за доставку", "за доставку, пожалуйста"])
def test_purpose_named_after_the_card_changes_the_purpose(tmp_path: Path, said: str) -> None:
    s = make_service(tmp_path)
    with s.client:
        sid = asked(s)["session_id"]
        card = s.chat("просто сотку переведи", session_id=sid)
        assert card["kind"] == "confirmation_required", card["summary"]
        fixed = s.chat(said, session_id=sid)
        assert fixed["kind"] == "confirmation_required", fixed["summary"]
        assert "Белмебельсервис" in fixed["summary"] and "100,00" in fixed["summary"], fixed["summary"]
        drafts = [d for d in s.documents().values() if d.status == "DRAFT" and d.amount == 100]
        assert len(drafts) == 1 and "доставку" in drafts[0].fields.purpose.lower(), [d.fields.purpose for d in drafts]


@pytest.mark.parametrize("said", ["за ноябрь", "за прошлый месяц", "а за доставку сколько?", "за что списали деньги"])
def test_period_or_question_after_the_card_is_not_a_purpose(tmp_path: Path, said: str) -> None:
    s = make_service(tmp_path)
    with s.client:
        sid = asked(s)["session_id"]
        card = s.chat("просто сотку переведи", session_id=sid)
        assert card["kind"] == "confirmation_required"
        s.chat(said, session_id=sid)
        drafts = [d for d in s.documents().values() if d.status == "DRAFT" and d.amount == 100]
        words = said.split()[-1].strip("?")
        assert len(drafts) == 1 and words not in (drafts[0].fields.purpose or ""), [d.fields.purpose for d in drafts]


# --- «вредные»: что в реплике — ответ, а что нет ----------------------------------------
def purpose_asked(s) -> dict:
    """Получатель и сумма названы, не хватает назначения: «Что написать в назначении платежа?»."""
    one = s.chat("отправь Отдел ФСЗН Ленинского района г. Минск 77 руб")
    assert one["kind"] == "clarification" and "назначении" in one["summary"], one["summary"]
    return one


@pytest.mark.parametrize(
    ("said", "amount"),
    [
        ("120 рублей за взносы", "120,00"),
        ("ладно, пусть 120 за взносы", "120,00"),
        ("не 77, а 150, за взносы", "150,00"),
        ("120 за взносы", "120,00"),
        ("нет, лучше 350", "350,00"),
    ],
)
def test_new_amount_in_the_answer_wins(tmp_path: Path, said: str, amount: str) -> None:
    """Новая сумма в ответе на вопрос о назначении не теряется: платежа на прежнюю сумму нет."""
    s = make_service(tmp_path)
    with s.client:
        one = purpose_asked(s)
        reply = s.chat(said, session_id=one["session_id"])
        if reply["kind"] == "clarification":
            assert amount in reply["summary"].replace(chr(0xA0), " ") or not reply["pending_actions"], reply["summary"]
            reply = s.chat("взносы за ноябрь", session_id=one["session_id"])
        assert reply["kind"] == "confirmation_required" and amount in reply["summary"], reply["summary"]


@pytest.mark.parametrize("said", ["за 3 стула", "по договору 12", "предоплата 50%", "взносы за ноябрь 2026"])
def test_number_that_is_not_money_keeps_the_amount(tmp_path: Path, said: str) -> None:
    s = make_service(tmp_path)
    with s.client:
        one = purpose_asked(s)
        reply = s.chat(said, session_id=one["session_id"])
        if reply["kind"] == "clarification":
            reply = s.chat("взносы за ноябрь", session_id=one["session_id"])
        assert reply["kind"] == "confirmation_required" and "77,00" in reply["summary"], reply["summary"]


NOT_ANSWERS = ["ты тупой", "нет", "не знаю", "дай подумать", "🤡", "первый раз такое вижу"]
NOT_ANSWERS += ["ну ты понял", "что?", "ага"]


@pytest.mark.parametrize("said", NOT_ANSWERS)
def test_not_an_answer_never_becomes_the_purpose(tmp_path: Path, said: str) -> None:
    s = make_service(tmp_path)
    with s.client:
        one = purpose_asked(s)
        before = len(s.documents())
        reply = s.chat(said, session_id=one["session_id"])
        assert not reply["pending_actions"] and len(s.documents()) == before, reply["summary"]
        assert "назначении" in reply["summary"] or "Не хватает" in reply["summary"], reply["summary"]
        done = s.chat("взносы за ноябрь", session_id=one["session_id"])
        assert done["kind"] == "confirmation_required" and "77,00" in done["summary"], done["summary"]


def test_thinking_is_not_a_wrong_answer(tmp_path: Path) -> None:
    """«Дай подумать» сколько угодно раз — помощник ждёт, а не «спросил дважды»."""
    s = make_service(tmp_path)
    with s.client:
        sid = purpose_asked(s)["session_id"]
        for said in ("дай подумать", "секунду", "сейчас посмотрю", "подожди"):
            reply = s.chat(said, session_id=sid)
            assert reply["kind"] == "clarification", (said, reply["summary"])
        done = s.chat("взносы за ноябрь", session_id=sid)
        assert done["kind"] == "confirmation_required", done["summary"]


OTHER_TALK = ["первый раз такое вижу", "как дела", "кстати какие у меня карты", "погоди какие налоги в декабре"]


@pytest.mark.parametrize("said", OTHER_TALK)
def test_choice_of_payee_is_not_made_by_chance(tmp_path: Path, said: str) -> None:
    s = make_service(tmp_path)
    with s.client:
        one = s.chat("заплати белмебелю 70 рублей за доставку")
        assert one["kind"] == "clarification", one["summary"]
        before = len(s.documents())
        reply = s.chat(said, session_id=one["session_id"])
        assert not reply["pending_actions"] and len(s.documents()) == before, reply["summary"]


def test_amount_said_instead_of_the_payee_is_kept(tmp_path: Path) -> None:
    s = make_service(tmp_path)
    with s.client:
        one = s.chat("заплати белмебелю")
        sid = one["session_id"]
        two = s.chat("сто рублей", session_id=sid)
        assert two["kind"] == "clarification" and "100,00" in two["summary"], two["summary"]
        three = s.chat(session_id=sid, option_id=pick(two, "сервис"))
        if three["kind"] == "clarification":
            assert "Сколько" not in three["summary"], three["summary"]
            three = s.chat("за доставку", session_id=sid)
        assert three["kind"] == "confirmation_required" and "100,00" in three["summary"], three["summary"]


QUESTIONS = ["а что за счета на 16 тысяч?", "что за счета на 300", "а почему 100?", "откуда 101,20?"]
QUESTIONS += ["а сколько комиссия с 500?", "какие счета на 1250", "когда уйдут эти 100"]


@pytest.mark.parametrize("said", QUESTIONS)
def test_question_with_a_number_does_not_touch_the_prepared_payment(tmp_path: Path, said: str) -> None:
    """Круг проверяющих 2, самое страшное: вопрос отменил готовый платёж и предложил отдать получателю все деньги."""
    s = make_service(tmp_path)
    with s.client:
        sid = asked(s)["session_id"]
        card = s.chat("просто сотку переведи за доставку", session_id=sid)
        assert card["kind"] == "confirmation_required", card["summary"]
        before = {d.id: (d.status, d.amount) for d in s.documents().values()}
        reply = s.chat(said, session_id=sid)
        assert {d.id: (d.status, d.amount) for d in s.documents().values()} == before, reply["summary"]
        assert not reply["pending_actions"], reply["summary"]


@pytest.mark.parametrize("said", ["почему 100? надо было 350", "а можно 350?", "а может лучше 350?", "нет, 350"])
def test_correction_next_to_a_question_still_works(tmp_path: Path, said: str) -> None:
    s = make_service(tmp_path)
    with s.client:
        sid = asked(s)["session_id"]
        s.chat("просто сотку переведи за доставку", session_id=sid)
        reply = s.chat(said, session_id=sid)
        assert reply["kind"] == "confirmation_required" and "350,00" in reply["summary"], reply["summary"]


@pytest.mark.parametrize("said", ["что оплатить на этой неделе?", "сколько ушло с этой карты", "что по этому счёту"])
def test_this_week_is_not_a_payee(said: str) -> None:
    """Круг проверяющих 2: ««этой» понял как ИП Ковалёв» — из «на этой неделе»."""
    from apps.agent.core.references import payee_pronoun

    assert payee_pronoun(said) is None
    assert payee_pronoun("скинь этому 300") is not None and payee_pronoun("переведи ей ещё 20") is not None


@pytest.mark.parametrize(
    "said",
    [
        "а если все мои баксы продать скока выйдет",
        "сколько получится если продать 200 долларов",
        "если положить 5000 на год, сколько получу?",
        "сколько спишется, если заплатить Ковалёву 500",
    ],
)
def test_how_much_would_it_be_is_not_a_request(said: str) -> None:
    """Круг проверяющих 2: спросил «сколько выйдет» — получил заявку продать все доллары."""
    from apps.agent.core import intent

    assert intent.allowed_drafts(said) == set()


@pytest.mark.parametrize("said", ["продай 200 долларов, сколько выйдет?", "хочу продать 200 баксов, сколько получу"])
def test_order_with_a_question_is_still_an_order(said: str) -> None:
    from apps.agent.core import intent

    assert "create_fx_order" in intent.allowed_drafts(said)


@pytest.mark.parametrize("said", ["лимит на карте 2000 поставь", "поставь лимит по карте 2000", "закажи справку"])
def test_another_request_is_not_the_purpose(tmp_path: Path, said: str) -> None:
    """Круг проверяющих 2, п. 77: просьба про лимит карты стала назначением платежа на 2 000,00."""
    from apps.agent.core import answers

    assert answers.other_deed(said, "create_payment_draft")
    s = make_service(tmp_path)
    with s.client:
        one = purpose_asked(s)
        before = {d.id for d in s.documents().values()}
        s.chat(said, session_id=one["session_id"])
        new = [d for d in s.documents().values() if d.id not in before]
        assert all(d.type != "payment_order" for d in new), [(d.type, d.fields) for d in new]


@pytest.mark.parametrize("said", ["за справку", "оплата по кредиту", "за аренду карты водителя", "взносы за ноябрь"])
def test_purpose_words_are_still_the_purpose(said: str) -> None:
    from apps.agent.core import answers

    assert not answers.other_deed(said, "create_payment_draft")


REFUSALS = ["забей", "забудь", "проехали", "ну не надо", "неважно уже", "фиг с ним", "да ладно, не надо", "не хочу"]


@pytest.mark.parametrize("said", REFUSALS)
def test_refusal_in_any_words_makes_no_document(tmp_path: Path, said: str) -> None:
    """Карта покрытия c1: «забей» в ответ на «какой платёж повторить?» готовило платёж на 512,00."""
    s = make_service(tmp_path)
    with s.client:
        sid = asked(s)["session_id"]
        before = len(s.documents())
        reply = s.chat(said, session_id=sid)
        assert reply["kind"] == "answer" and not reply["pending_actions"], reply["summary"]
        assert len(s.documents()) == before


SOFT = ["забыл, 100 рублей за доставку", "не важно за что, 100 рублей", "ничего страшного, 100 за доставку"]


@pytest.mark.parametrize("said", SOFT)
def test_words_like_a_refusal_with_an_answer(tmp_path: Path, said: str) -> None:
    s = make_service(tmp_path)
    with s.client:
        sid = asked(s)["session_id"]
        reply = s.chat(said, session_id=sid)
        assert "ничего не делаю" not in reply["summary"].lower(), reply["summary"]
