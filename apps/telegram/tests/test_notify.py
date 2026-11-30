"""Помощник пишет первым в Telegram (docs/20, часть 2, п. 3): поводы, «не дважды», ночь, предел суток, настройка,
доставка, выключатели. Безопасность — в test_notify_security.py, настоящие имитации банков — в test_notify_banks.py.
"""

from __future__ import annotations

import asyncio
import sys
from collections.abc import Iterator
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from apps.agent import texts as tx
from apps.agent.gateway.demo_data import MAIN, SECOND
from apps.agent.tests.conftest import make_service
from apps.common.bank import BankErrorCode, DocStatus
from apps.common.clock import MINSK
from apps.common.settings import ROOT, load_settings
from apps.telegram import install
from apps.telegram import notify as n
from apps.telegram.bot import Bot
from apps.telegram.reset import reset
from apps.telegram.tests.notify_env import OPEN, Env
from apps.telegram.tests.test_bot import CHAT, OTHER_CHAT, TOKEN, FakeTelegram


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return Env(tmp_path)


# --- четыре повода -------------------------------------------------------------------------------------------------


def test_money_came(env: Env) -> None:
    env.link()
    assert env.tick() == []  # ничего не случилось — молчим
    env.money("1250.00", "ООО «Тихий двор»")
    assert env.tick() == [
        f"Пришли деньги — 1 250,00 BYN. Отправитель: ООО «Тихий двор», 25.11.2026.\n{OPEN}/statement"
    ]


def test_sums_have_hard_spaces_like_everywhere(env: Env) -> None:
    env.link()
    env.money("1250.00")
    env.tick()
    assert "1 250,00 BYN" in env.tg.sent[-1]["text"]


@pytest.mark.parametrize("category", ["own_transfer", "fx", "deposit", "loan", "personal_income"])
def test_own_money_is_not_news(env: Env, category: str) -> None:
    """Перевод между своими счетами, обмен, депозит, выданный кредит — деньги не «пришли»."""
    env.link()
    env.money(category=category)
    assert env.tick() == []


def test_debit_is_not_news(env: Env) -> None:
    env.link()
    env.money(direction="debit", category="supplier")
    assert env.tick() == []


def test_due_tomorrow_obligation(env: Env) -> None:
    env.link()
    env.obligation(2)
    env.obligation(0)
    env.obligation(1, status="paid")
    assert env.tick() == []
    env.obligation(1)
    assert env.tick() == [
        "Завтра, 26.11.2026, срок платежа: Подоходный налог с зарплаты работников за ноябрь, 325,00 BYN."
        f"\n{OPEN}/documents"
    ]


def test_due_tomorrow_invoice(env: Env) -> None:
    env.link()
    env.invoice(2)
    env.invoice(0)
    env.invoice(1, direction="outgoing")
    env.invoice(1, status="paid", paid_amount=Decimal("1840.00"))
    env.invoice(1, status="cancelled")
    assert env.tick() == []
    env.invoice(1)
    assert env.tick() == [
        f"Завтра, 26.11.2026, срок оплаты счёта № 2051: ООО «Белмебельторг», 1 840,00 BYN.\n{OPEN}/documents"
    ]


def test_partly_paid_invoice_names_the_rest(env: Env) -> None:
    env.link()
    env.invoice(1, status="partially_paid", paid_amount=Decimal("840.50"))
    assert "999,50 BYN" in env.tick()[0]


def test_invoice_of_unknown_counterparty_has_no_name(env: Env) -> None:
    env.link()
    env.invoice(1, counterparty_id="cp_gone")
    assert env.tick()[0].startswith("Завтра, 26.11.2026, срок оплаты счёта № 2051: 1 840,00 BYN.")


def test_payment_rejected(env: Env) -> None:
    env.link()
    doc = env.reject()
    assert env.tick() == [
        "Платёж № 51 отклонён, деньги не списаны: ООО «Белмебельсервис», 300,00 BYN. "
        f"Причина: счёт получателя закрыт.\n{OPEN}/documents/{doc.id}"
    ]


@pytest.mark.parametrize(
    ("code", "details", "said"),
    [
        ("INSUFFICIENT_FUNDS", {"available": "10.00", "required": "301.20", "fee": "1.20"}, "не хватило денег"),
        ("LIMIT_EXCEEDED", {"limit_kind": "daily"}, "превышен лимит"),
        ("ACCOUNT_BLOCKED", {"reason": "arrest"}, "на деньги на счёте наложен арест"),
        ("INVALID_REQUISITES", {"reason": "iban_length"}, "ошибка в реквизитах получателя"),  # нужны подстановки
        ("INVALID_REQUISITES", {"reason": "../errors"}, "ошибка в реквизитах получателя"),
        ("COMPLIANCE_HOLD", {"document_id": "doc_draft1"}, "банк не пропустил платёж после проверки"),
    ],
)
def test_reject_reason_is_our_words_by_code(env: Env, code: str, details: dict, said: str) -> None:
    env.link()
    env.reject(code=code, **details)
    text = env.tick()[0]
    assert f"Причина: {said}" in text
    assert "Позвоните" not in text  # текст банка — чужие слова, человеку не показываем


def test_rejected_without_reason(env: Env) -> None:
    env.link()
    env.reject().reject_reason = None
    assert "Причина: банк её не назвал." in env.tick()[0]


def test_rejected_not_a_payment(env: Env) -> None:
    env.link()
    doc = env.reject()
    doc.type, doc.title, doc.payee = "salary", "Выплата сотрудникам", None
    assert "Документ № 51 отклонён: Выплата сотрудникам, 300,00 BYN. Причина:" in env.tick()[0]


def test_document_waits_second_day(env: Env) -> None:
    env.link()
    env.no_drafts("doc_draft1")
    assert env.tick() == []  # создан сегодня
    env.clock.advance(days=1)
    assert env.tick() == [
        "Документ № 51 ждёт подписи с 25.11.2026: ООО «Белмебельсервис», 300,00 BYN.\n"
        f"Подписать можно только в интернет-банке.\n{OPEN}/documents/doc_draft1"
    ]


def test_code_was_asked_but_document_still_waits(env: Env) -> None:
    env.link()
    env.no_drafts("doc_draft1")
    env.data.documents["doc_draft1"].status = DocStatus.AWAITING_SIGNATURE
    env.clock.advance(days=1)
    assert "№ 51 ждёт подписи" in env.tick()[0]


@pytest.mark.parametrize("status", [DocStatus.CANCELLED, DocStatus.EXECUTED, DocStatus.EXPIRED, DocStatus.SIGNED])
def test_finished_document_does_not_wait(env: Env, status: DocStatus) -> None:
    env.link()
    env.no_drafts("doc_draft1")
    env.data.documents["doc_draft1"].status = status
    env.clock.advance(days=1)
    assert env.tick() == []


def test_request_to_operator_does_not_wait_for_signature(env: Env) -> None:
    """Запись об обращении к сотруднику подписывать не обязательно — не напоминаем."""
    env.link()
    env.no_drafts("doc_draft1")
    doc = env.data.documents["doc_draft1"]
    doc.type, doc.fields, doc.payee, doc.details = "request", None, None, {"kind": "operator"}
    env.clock.advance(days=1)
    assert env.tick() == []


def test_not_a_payment_is_named_by_its_title(env: Env) -> None:
    env.link()
    env.no_drafts("doc_draft1")
    doc = env.data.documents["doc_draft1"]
    doc.type, doc.title, doc.fields, doc.payee = "request", "Справка об остатке", None, None
    doc.amount, doc.details = None, {}
    env.clock.advance(days=1)
    assert "Документ № 51 ждёт подписи с 25.11.2026: Справка об остатке." in env.tick()[0]


def test_what_was_before_linking_is_not_news(env: Env) -> None:
    env.money("500.00")
    env.reject()
    env.link()
    assert env.tick() == []


def test_several_at_once_is_one_message(env: Env) -> None:
    env.link()
    env.money("1250.00", "ООО «Тихий двор»")
    env.obligation(1)
    env.reject()
    got = env.tick()
    assert len(got) == 1
    lines = got[0].splitlines()
    assert lines[0] == "Что нового:"
    assert [line.split(",")[0] for line in lines[1:4]] == [
        "• Платёж № 51 отклонён", "• Завтра", "• Пришли деньги — 1 250",
    ]  # fmt: skip
    assert lines[4:] == [f"{OPEN}/"]  # поводы разные — на главную


def test_long_list_is_cut_and_counted(env: Env) -> None:
    env.link()
    for i in range(9):
        env.money(f"{100 + i}.00")
    text = env.tick()[0]
    assert text.count("• Пришли деньги") == n.MAX_LINES
    assert "Ещё событий: 3. Они — в интернет-банке." in text
    assert env.tick() == []  # остальные три названы числом — второй раз о них не пишем


# --- не дважды ------------------------------------------------------------------------------------------------------


def test_same_thing_is_not_sent_twice(env: Env) -> None:
    env.link()
    env.money()
    env.invoice(1)
    assert len(env.tick()) == 1
    for _ in range(3):
        env.clock.advance(minutes=1)
        assert env.tick() == []


def test_not_twice_after_restart(env: Env) -> None:
    env.link()
    env.invoice(1)
    env.clock.advance(hours=1)
    assert len(env.tick()) == 1
    again = env.restarted()
    again.link()
    assert again.tick() == []  # тот же счёт, тот же срок — уже присылали
    again.money("77.00")
    assert "77,00 BYN" in again.tick()[0]  # новое — присылаем


def test_day_limit_survives_restart(env: Env) -> None:
    env.link()
    for _ in range(n.PER_DAY):
        env.money()
        assert len(env.tick()) == 1
    again = env.restarted()
    again.link()
    again.money()
    assert again.tick() == []


def test_relinking_does_not_repeat(env: Env) -> None:
    env.link()
    env.invoice(1)
    assert len(env.tick()) == 1
    env.link()
    assert env.tick() == []


def test_waiting_is_said_once_not_every_day(env: Env) -> None:
    env.link()
    env.no_drafts("doc_draft1")
    env.clock.advance(days=1)
    assert len(env.tick()) == 1
    env.clock.advance(days=1)
    assert env.tick() == []


def test_deadline_is_said_once_tomorrow_and_not_again_on_the_day(env: Env) -> None:
    env.link()
    env.no_drafts()
    env.invoice(1)
    env.obligation(1)
    assert len(env.tick()) == 1
    env.clock.advance(days=1)
    assert env.tick() == []


# --- ночь и предел суток ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("moment", "night"),
    [("21:59:59", False), ("22:00:00", True), ("23:30:00", True), ("00:00:00", True), ("07:59:59", True),
     ("08:00:00", False), ("12:00:00", False)],
)  # fmt: skip
def test_quiet_hours(moment: str, night: bool) -> None:
    assert n.quiet(datetime.fromisoformat(f"2026-11-25T{moment}+03:00")) is night


def test_quiet_hours_are_minsk_hours() -> None:
    assert n.quiet(datetime.fromisoformat("2026-11-25T19:30:00+00:00")) is True  # 22:30 в Минске
    assert n.quiet(datetime.fromisoformat("2026-11-25T05:30:00+00:00")) is False  # 08:30 в Минске


def test_night_is_silent_and_morning_is_one_message(env: Env) -> None:
    env.link()
    env.clock.set("2026-11-25T22:30:00+03:00")
    env.money("100.00")
    calls = len(env.bank.calls)
    assert env.tick() == []
    env.clock.set("2026-11-26T03:00:00+03:00")
    env.money("200.00")
    env.reject()
    assert env.tick() == []
    assert len(env.bank.calls) == calls  # ночью банк и не читаем
    env.clock.set("2026-11-26T08:00:00+03:00")
    got = env.tick()
    assert len(got) == 1
    for part in ("Платёж № 51 отклонён", "100,00 BYN", "200,00 BYN", "Документ № 52 ждёт подписи"):
        assert part in got[0]
    assert env.tick() == []


def test_deadline_hidden_by_night_is_said_in_the_morning(env: Env) -> None:
    """Вечером «завтра срок» сказать не успели (ночь) — утром скажем, что срок сегодня."""
    env.no_drafts()
    env.clock.set("2026-11-25T22:30:00+03:00")
    env.link()
    env.invoice(1)
    env.obligation(1)
    assert env.tick() == []
    env.clock.set("2026-11-26T08:05:00+03:00")
    text = env.tick()[0]
    assert "Сегодня, 26.11.2026, срок оплаты счёта № 2051: ООО «Белмебельторг», 1 840,00 BYN." in text
    assert "Сегодня, 26.11.2026, срок платежа: Подоходный налог" in text


def test_overdue_is_not_a_reason(env: Env) -> None:
    env.no_drafts()
    env.invoice(1)
    env.clock.advance(days=3)
    env.link()
    assert env.tick() == []
    env.clock.advance(days=1)
    assert env.tick() == []


def test_no_more_than_five_a_day_rest_in_the_morning(env: Env) -> None:
    env.link()
    env.no_drafts()
    texts = []
    for i in range(8):
        env.money(f"{i + 1}.00")
        texts += env.tick()
        env.clock.advance(minutes=1)
    assert len(texts) == n.PER_DAY == 5
    assert "Сегодня больше не пишу, остальное пришлю утром." in texts[4]
    assert all("больше не пишу" not in t for t in texts[:4])
    env.clock.set("2026-11-26T09:00:00+03:00")
    morning = env.tick()
    assert len(morning) == 1
    for amount in ("6,00", "7,00", "8,00"):
        assert f"Пришли деньги — {amount} BYN" in morning[0]


def test_deadline_hidden_by_the_limit_is_said_in_the_morning(env: Env) -> None:
    env.link()
    env.no_drafts()
    for _ in range(n.PER_DAY):
        env.money()
        env.tick()
    env.invoice(1)
    assert env.tick() == []
    env.clock.set("2026-11-26T08:00:00+03:00")
    assert env.tick()[0].startswith("Сегодня, 26.11.2026, срок оплаты счёта № 2051")


def test_tick_that_lasted_till_night_stops(env: Env) -> None:
    """Обход затянулся до десяти вечера — следующему клиенту пишем уже утром."""
    env.link()
    env.link_second(OTHER_CHAT)
    env.clock.set("2026-11-25T21:59:00+03:00")
    env.money()
    env.money(client=SECOND)
    original = env.notifier._one

    async def long(chat_id, binding, now):  # noqa: ANN001, ANN202
        done = await original(chat_id, binding, now)
        env.clock.advance(minutes=2)
        return done

    env.notifier._one = long
    assert [chat for chat, _ in env.tick_all()] == [CHAT]


def test_limit_is_for_a_person_not_for_a_chat(env: Env) -> None:
    """Перепривязал телефон — предел суток прежний; у другого клиента свой."""
    env.link()
    for _ in range(n.PER_DAY):
        env.money()
        env.tick()
    env.link(chat=OTHER_CHAT)
    env.money()
    assert env.tick_all() == []
    env.link_second(CHAT)
    env.money(client=SECOND)
    assert [chat for chat, _ in env.tick_all()] == [CHAT]


# --- отписка, подписка, «что присылать» -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "words",
    ["/stop", "/off", "Не присылать", "не присылай", "Не присылайте мне больше ничего…", "больше не присылай",
     "не пиши первым", "Отпишите меня", "отписаться", "выключи уведомления", "/stop@uch_bank_bot"],
)  # fmt: skip
def test_unsubscribe_by_command_and_words(env: Env, words: str) -> None:
    env.link()
    assert env.say(words) == [tx.t("notify.off")]
    assert env.said == []  # это настройка, помощника не зовём
    env.money()
    env.reject()
    calls = len(env.bank.calls)
    assert env.tick() == [] and len(env.bank.calls) == calls  # и банк не читаем


def test_unsubscribe_by_button_under_message(env: Env) -> None:
    env.link()
    env.money()
    env.tick()
    assert env.press(env.key("Не присылать")) == [tx.t("notify.off")]
    env.money()
    assert env.tick() == []
    assert [b["text"] for b in env.keys()] == ["Присылать"]
    assert env.press(env.key("Присылать"))[0].startswith("Пишу первым: ")
    env.money("33.00")
    assert "33,00 BYN" in env.tick()[0]


@pytest.mark.parametrize("words", ["/on", "присылать", "Присылай", "снова присылай", "включи уведомления"])
def test_subscribe_again(env: Env, words: str) -> None:
    env.link()
    env.say("/stop")
    env.money("44.00")
    assert env.say(words)[0].startswith("Пишу первым: пришли деньги, завтра срок платежа, платёж отклонён, документ ")
    assert env.tick() == []  # что пришло, пока было выключено, — не новость
    env.money("55.00")
    assert "55,00 BYN" in env.tick()[0]


def test_unsubscribed_stays_unsubscribed_after_relink_and_restart(env: Env) -> None:
    env.link()
    env.say("/stop")
    assert "вы это выключили" in env.link()
    again = env.restarted()
    assert "вы это выключили" in again.link()
    again.money()
    assert again.tick() == []


def test_choose_what_to_send_by_buttons(env: Env) -> None:
    env.link()
    screen = env.say("/notify")[0]
    assert "• пришли деньги — да" in screen and "с 22:00 до 08:00" in screen and "не больше 5" in screen
    assert env.press(env.key("Не присылать: поступления")) == []  # новое сообщение не нужно: заменили прежнее
    edited = env.tg.edited[-1]
    assert "• пришли деньги — нет" in edited["text"] and edited["message_id"] == 7
    env.money()
    assert env.tick() == []
    env.invoice(1)
    assert "срок оплаты счёта" in env.tick()[0]  # остальные поводы работают
    rows = edited["reply_markup"]["inline_keyboard"]
    env.press(next(b["callback_data"] for row in rows for b in row if b["text"] == "Присылать: поступления"))
    assert env.tick() == []  # пропущенное не догоняем
    env.money("66.00")
    assert "66,00 BYN" in env.tick()[0]


def test_setup_button_under_message_opens_the_choice(env: Env) -> None:
    env.link()
    env.money()
    env.tick()
    assert env.press(env.key("Что присылать"))[0].startswith("Что присылаю первым:")
    assert env.press(env.key("Не присылать ничего")) == []
    assert env.kinds() == ()
    assert "• платёж отклонён — нет" in env.tg.edited[-1]["text"]


def test_choose_by_words(env: Env) -> None:
    env.link()
    assert "• пришли деньги — нет" in env.say("не присылай про деньги")[0]
    assert "• завтра срок платежа — нет" in env.say("Не присылать про сроки")[0]
    env.money()
    env.invoice(1)
    assert env.tick() == []
    assert "• пришли деньги — да" in env.say("присылай про поступления")[0]
    assert "• платёж отклонён — нет" in env.say("не присылай отказы")[0]
    assert "• документ ждёт подписи второй день — нет" in env.say("не присылайте мне больше про подписи")[0]
    assert env.kinds() == ("money",)


def test_only_this_after_stop(env: Env) -> None:
    """Всё выключено, человек просит одно — включается только оно."""
    env.link()
    env.say("/stop")
    screen = env.say("присылай про деньги")[0]
    assert "• пришли деньги — да" in screen and screen.count("— нет") == 3
    assert env.kinds() == ("money",)


def test_all_off_one_by_one_then_on_means_everything(env: Env) -> None:
    env.link()
    for kind in n.KINDS:
        env.press(f"notify:{kind}:off")
    assert env.kinds() == ()
    env.say("/on")
    assert env.kinds() == n.KINDS


def test_stop_and_on_keep_the_choice(env: Env) -> None:
    env.link()
    env.press("notify:money:off")
    env.say("/stop")
    env.say("/on")
    assert env.kinds() == ("due", "rejected", "waiting")


def test_setting_is_kept_after_restart(env: Env) -> None:
    env.link()
    env.press("notify:money:off")
    again = env.restarted()
    answer = again.link()
    assert "пришли деньги" not in answer and "платёж отклонён" in answer
    again.money()
    assert again.tick() == []


def test_setting_is_own_for_each_client(env: Env) -> None:
    env.link()
    env.link_second(OTHER_CHAT)
    env.say("/stop")
    env.money()
    env.money("88.00", client=SECOND)
    assert [chat for chat, _ in env.tick_all()] == [OTHER_CHAT]


def test_words_to_the_assistant_stay_with_the_assistant(env: Env) -> None:
    """«Присылай», когда и так присылаем, и ответ на вопрос помощника — не настройка; слеш-команда — всегда она."""
    env.link()
    assert env.say("присылай", "не присылай деньги Ковалёву") == ["ответ помощника"] * 2
    session = env.agent.store.session(None, MAIN)
    env.binding().session_id = session.id
    session.pending = object()  # помощник задал вопрос и ждёт ответа
    assert env.say("не присылай") == ["ответ помощника"]
    assert env.said == ["присылай", "не присылай деньги Ковалёву", "не присылай"]
    assert env.kinds() == n.KINDS
    assert env.say("/stop") == [tx.t("notify.off")]


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("/stop", ("off", None)), ("/on", ("on", None)), ("/notify", ("setup", None)), ("/start", None),
        ("/help", None), ("/stop сейчас", None), ("Не присылать.", ("off", None)), ("что присылать", ("setup", None)),
        ("уведомления", ("setup", None)), ("не присылать про подписи", ("off", "waiting")),
        ("присылай сроки", ("on", "due")), ("не присылай отказы банка", ("off", "rejected")),
        ("не присылай мне больше уведомления про отказы", ("off", "rejected")), ("пришли выписку", None),
        ("не присылай Ковалёву счёт", None), ("стоп", None), ("", None),
    ],
)  # fmt: skip
def test_command_words(message: str, expected: tuple[str, str | None] | None) -> None:
    assert n.command_of(message) == expected


def test_link_and_help_tell_about_first_messages(env: Env) -> None:
    answer = env.link()
    said = "Сам напишу первым: пришли деньги, завтра срок платежа, платёж отклонён, документ ждёт подписи второй день."
    assert answer.splitlines()[-1].startswith(said)
    assert "/stop" in answer and "/notify" in answer
    assert "Сам напишу первым" in env.say("/help")[0]


def test_setting_change_is_in_journal(env: Env) -> None:
    env.link()
    env.say("/stop")
    event = env.journal.by_trace("notify")[-1]
    assert (event.tool, event.actor, event.channel, event.input) == ("notify_setup", "user", "telegram", {"kinds": []})


# --- банк молчит, банк не умеет -------------------------------------------------------------------------------------


def test_bank_is_down_then_up(env: Env) -> None:
    """Банк не ответил — не конец и не потеря: через минуту прочитаем снова."""
    env.link()
    env.money("15.00")
    env.bank.inject("list_accounts", BankErrorCode.BANK_UNAVAILABLE, mode="once")
    assert env.tick() == []
    assert "15,00 BYN" in env.tick()[0]


def test_bank_is_down_while_linking(env: Env) -> None:
    """Начало отсчёта при привязке не снято — его снимет первое удачное чтение: старое всё равно не новость."""
    env.money("500.00")
    env.bank.inject("list_accounts", BankErrorCode.BANK_UNAVAILABLE, mode="once")
    assert "привязан" in env.link()  # ответ человеку от этого не зависит
    assert env.tick() == []
    env.money("16.00")
    assert "16,00 BYN" in env.tick()[0]


def test_bank_cannot_one_thing_others_work(env: Env) -> None:
    """Обязательств банк не знает — счета, деньги и отказы приходят; документы вспомнил позже — старое не вывалится."""
    env.reject()
    env.bank.inject("list_obligations", BankErrorCode.NOT_FOUND, mode="always")
    env.bank.inject("list_documents", BankErrorCode.STATUS_UNKNOWN, mode="once")
    env.link()
    env.money("17.00")
    env.invoice(1)
    text = env.tick()[0]
    assert "17,00 BYN" in text and "срок оплаты счёта" in text
    assert "отклонён" not in text  # отказ был до привязки, хотя при ней банк о документах промолчал
    env.reject("doc_draft2")
    assert "Платёж № 52 отклонён" in env.tick()[0]


def test_one_client_does_not_stop_others(env: Env) -> None:
    env.link()
    env.link_second(OTHER_CHAT)
    env.money(client=SECOND)
    original = env.notifier._one

    async def shaky(chat_id, binding, now):  # noqa: ANN001, ANN202
        if binding.client_id == MAIN:
            raise RuntimeError("сбой")
        return await original(chat_id, binding, now)

    env.notifier._one = shaky
    assert [chat for chat, _ in env.tick_all()] == [OTHER_CHAT]


# --- доставка ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("code", [400, 429])
def test_refused_message_is_sent_later(env: Env, code: int) -> None:
    env.link()
    env.money("18.00")
    env.tg.refuse = code
    assert env.tick() == []
    env.tg.refuse = None
    assert "18,00 BYN" in env.tick()[0]
    # неудача в пределе суток не считается
    assert env.notifier.store.sent_today(env.binding().user_label, env.clock.now()) == 1


def test_link_button_refused_goes_as_text(env: Env) -> None:
    """Кнопку с таким адресом Telegram не принял — сообщение уходит со ссылкой строкой, а не пропадает."""
    env.public()
    env.link()
    env.money("18.50")
    env.tg.refuse_links = True
    assert env.tick() == [
        "Пришли деньги — 18,50 BYN. Отправитель: ООО «Тихий двор», 25.11.2026.\n"
        "Открыть в банке: https://bank.example/statement"
    ]
    assert [b["text"] for b in env.keys()] == ["Не присылать", "Что присылать"]
    assert env.tick() == []
    assert env.notifier.store.sent_today(env.binding().user_label, env.clock.now()) == 1


@pytest.mark.parametrize("broken", [httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout])
def test_no_connection_is_not_a_loss(env: Env, broken: type[httpx.HTTPError]) -> None:
    env.link()
    env.money("19.00")
    env.tg.broken = broken
    assert env.tick() == []
    env.tg.broken = None
    assert "19,00 BYN" in env.tick()[0]


@pytest.mark.parametrize("broken", [httpx.ReadTimeout, httpx.ReadError, httpx.RemoteProtocolError])
def test_unknown_delivery_is_never_repeated(env: Env, broken: type[httpx.HTTPError]) -> None:
    """Telegram не ответил: могло и дойти. Второй раз не шлём — лучше один раз не дошло, чем дважды."""
    env.link()
    env.money("20.00")
    env.tg.broken = broken
    assert env.tick() == []
    env.tg.broken = None
    assert env.tick() == []


def test_server_error_is_never_repeated(env: Env) -> None:
    env.link()
    env.money("21.00")
    env.tg.refuse = 502
    assert env.tick() == []
    env.tg.refuse = None
    assert env.tick() == []


def test_person_stopped_the_bot_in_telegram(env: Env) -> None:
    """Бот остановлен в Telegram (403): молчим, пока человек сам не напишет."""
    env.link()
    env.money("22.00")
    env.tg.refuse = 403
    assert env.tick() == []
    env.tg.refuse = None
    assert env.tick() == []
    env.say("/help")
    assert "22,00 BYN" in env.tick()[0]


def test_failure_is_written_to_journal_once(env: Env) -> None:
    env.link()
    env.money()
    env.tg.refuse = 400
    for _ in range(4):
        env.tick()
    events = [e for e in env.journal.by_trace("notify") if e.tool == "notify"]
    assert [(e.status, e.error_code) for e in events] == [("warning", "400")]


# --- память на диске ------------------------------------------------------------------------------------------------


def test_old_keys_are_pruned_settings_stay(tmp_path: Path) -> None:
    store = n.NotifyStore(tmp_path / "x" / n.DB_NAME)
    old = datetime(2026, 5, 1, 12, 0, tzinfo=MINSK)
    now = datetime(2026, 11, 25, 12, 0, tzinfo=MINSK)
    assert store.claim("user_1", ["money:old"], old)
    assert store.claim("user_1", ["money:new"], now)
    store.set_prefs("user_1", n.Prefs(off=frozenset({"money"})))
    store.prune(now)
    assert not store.known("user_1", "money:old") and store.known("user_1", "money:new")
    assert store.prefs("user_1").kinds == ("due", "rejected", "waiting")
    assert store.sent_today("user_1", now) == 1 and store.sent_today("user_1", old) == 0
    store.close()


def test_broken_memory_switches_first_messages_off_and_nothing_else(tmp_path: Path) -> None:
    """База испорчена: «не дважды» не выполнить — первым не пишем, а бот и помощник работают."""
    (tmp_path / "telegram").mkdir()
    (tmp_path / "telegram" / n.DB_NAME).write_bytes(b"not a database at all" * 50)
    env = Env(tmp_path)
    assert env.notifier.on is False
    assert "привязан" in env.link()
    assert env.say("привет") == ["ответ помощника"]
    env.money()
    assert env.tick() == []


def test_memory_lost_on_the_way_does_not_break_the_bot(env: Env) -> None:
    env.link()
    env.money()
    env.notifier.store.close()
    assert env.tick() == []  # не смогли запомнить — не шлём
    assert "привязан" in env.link()
    assert env.say("/help")[0] == tx.t("telegram.help")


def test_reset_before_the_show(env: Env) -> None:
    """Сброс демо-данных: отрепетированное присылается снова, «Не присылать» с репетиции не остаётся."""
    env.link()
    env.invoice(1)
    assert len(env.tick()) == 1
    env.say("/stop")
    done = reset(env.tmp_path / "telegram")  # можно и на работающем сервисе: файл не удаляется
    assert "к началу" in done
    again = env.restarted()
    assert "Сам напишу первым" in again.link()
    assert len(again.tick()) == 1
    assert reset(env.tmp_path / "nowhere") == "помощник первым ещё не писал"


def test_reset_is_found_by_the_reset_command() -> None:
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import hwcommon
        import reset_demo

        found = {name: path for name, _, path, _ in reset_demo.app_dirs()}
        assert "telegram" in found
        assert hwcommon.module_candidates(found["telegram"], ("reset.py",))[0][0] == "apps.telegram.reset"
    finally:
        sys.path.remove(str(ROOT / "scripts"))


def test_store_keeps_clients_apart() -> None:
    store = n.NotifyStore()
    now = datetime(2026, 11, 25, 12, 0, tzinfo=MINSK)
    store.mark("user_1", ["money:tx_1"], now)
    assert not store.known("user_2", "money:tx_1")
    for i in range(n.PER_DAY):
        assert store.claim("user_1", [f"k{i}"], now)
    assert not store.claim("user_1", ["k_more"], now)
    assert not store.known("user_1", "k_more")  # не поместилось в предел — событие остаётся новым
    assert store.claim("user_2", ["k0"], now)


def test_day_is_minsk_day() -> None:
    store = n.NotifyStore()
    late = datetime.fromisoformat("2026-11-25T21:30:00+00:00")  # 00:30 26.11 в Минске
    assert store.claim("user_1", ["k"], late)
    assert store.sent_today("user_1", datetime(2026, 11, 26, 9, 0, tzinfo=MINSK)) == 1
    assert store.sent_today("user_1", datetime(2026, 11, 25, 21, 0, tzinfo=MINSK)) == 0


# --- гость и часы ---------------------------------------------------------------------------------------------------


def test_idle_guest_is_not_read_forever(env: Env) -> None:
    """Гость сутки ничего не делал: чтения следящей задачи не должны держать его в банке (docs/21, раздел 1.2)."""
    env.link()
    env.no_drafts()
    env.binding().client_id = "cl_guest7"
    env.clock.set("2026-11-26T09:00:00+03:00")
    env.money("23.00")
    assert "23,00 BYN" in env.tick()[0]
    env.clock.set("2026-11-26T10:01:00+03:00")
    env.money("24.00")
    calls = len(env.bank.calls)
    assert env.tick() == [] and len(env.bank.calls) == calls
    env.say("/notify")  # вернулся — снова следим
    assert "24,00 BYN" in env.tick()[0]


def test_client_is_read_after_a_day_without_messages(env: Env) -> None:
    """У готового клиента срок — только срок пропуска: молчит он в боте или нет, следим."""
    env.link()
    env.no_drafts()
    env.clock.advance(hours=48)
    env.money("25.00")
    assert "25,00 BYN" in env.tick()[0]


def test_time_is_the_service_clock() -> None:
    """Время — из часов сервиса: иначе сценарии и показ с остановленным временем разойдутся с банком."""
    source = Path(n.__file__).read_text(encoding="utf-8")
    assert "datetime.now(" not in source and "date.today(" not in source and "time.time(" not in source


# --- выключатель и фоновая задача (сервис целиком) ------------------------------------------------------------------


def test_setting_default_is_where_the_bot_is_polled() -> None:
    assert n.enabled(load_settings()) is False  # дома бот выключен
    assert n.enabled(load_settings(HW_PUBLIC=True)) is True  # на сайте опрашивает сервер
    assert n.enabled(load_settings(HW_TELEGRAM_BOT=True)) is True
    assert n.enabled(load_settings(HW_PUBLIC=True, HW_NOTIFY=False)) is False
    assert n.enabled(load_settings(HW_NOTIFY=True)) is True
    assert n.enabled(load_settings(HW_PUBLIC=True, HW_NOTIFY="")) is True  # пустая строка — не задано
    assert n.enabled(load_settings(HW_NOTIFY="0", HW_TELEGRAM_BOT="1")) is False


def test_switched_off_leaves_no_trace(tmp_path: Path) -> None:
    env = Env(tmp_path, on=False)
    answer = env.link()
    assert "привязан" in answer and "первым" not in answer and "/stop" not in answer
    env.money()
    assert env.tick() == []
    assert env.say("/stop", "/notify", "/on") == [tx.t("notify.disabled")] * 3
    assert env.say("не присылай") == ["ответ помощника"]
    assert env.press("notify:off") == []
    assert "первым" not in env.say("/help")[0]
    assert not (tmp_path / "telegram").exists()


@pytest.fixture
def service(tmp_path: Path) -> Iterator[tuple]:
    s = make_service(tmp_path)
    tg = FakeTelegram()
    yield s, tg, {"token": TOKEN, "transport": httpx.MockTransport(tg.handler)}


def test_whole_service_link_tick_unlink(service: tuple) -> None:
    """Сервис целиком: привязка и отвязка — маршрутами, следящая задача — та, что ставит install."""
    s, tg, how = service
    install(s.app, **how, autostart=False, notify=True)
    state = s.app.state.telegram
    with s.client:
        code = s.client.post("/v1/channels/telegram/link", headers=s.auth(s.main.access_token)).json()["code"]
        tg.say(CHAT, f"/start {code}")
        asyncio.run(state.bot.poll_once(timeout=0))
        assert "Сам напишу первым" in tg.sent[-1]["text"]
        s.clock.advance(days=1)
        asyncio.run(state.notifier.tick())
        assert "ждёт подписи с 25.11.2026" in tg.sent[-1]["text"]
        gone = s.client.delete("/v1/channels/telegram/link", headers=s.auth(s.main.access_token))
        assert gone.json() == {"unlinked": 1}
        before = len(tg.sent)
        s.bank.clients[MAIN].obligations["obl_fszn"].due_date = s.clock.today().replace(day=27)
        asyncio.run(state.notifier.tick())
        assert len(tg.sent) == before


def test_in_tests_and_at_home_it_is_off_by_default(service: tuple) -> None:
    s, _, how = service
    install(s.app, **how, autostart=False)
    assert s.app.state.telegram.notifier.on is False


@pytest.mark.parametrize(("on", "expected"), [(True, ["начал", "кончил"]), (False, [])])
def test_background_task_lives_with_the_service(
    service: tuple, monkeypatch: pytest.MonkeyPatch, on: bool, expected: list[str]
) -> None:
    s, _, how = service
    log: list[str] = []

    async def bot_run(self, stop):  # noqa: ANN001, ANN202
        await stop.wait()

    async def watch_run(self, stop):  # noqa: ANN001, ANN202
        log.append("начал")
        try:
            await stop.wait()
        finally:
            log.append("кончил")

    monkeypatch.setattr(Bot, "run", bot_run)
    monkeypatch.setattr(n.Notifier, "run", watch_run)
    install(s.app, **how, notify=on)
    with s.client:
        assert s.client.get("/health").status_code == 200
    assert log == expected


def test_run_polls_every_minute_and_survives_errors(env: Env) -> None:
    assert n.POLL_S == 60.0 == env.notifier.poll_s
    seen: list[int] = []
    env.notifier.poll_s = 0.01

    async def tick() -> int:
        seen.append(1)
        if len(seen) == 1:
            raise RuntimeError("сбой обхода")
        return 0

    env.notifier.tick = tick

    async def go() -> None:
        stop = asyncio.Event()
        task = asyncio.create_task(env.notifier.run(stop))
        for _ in range(300):
            await asyncio.sleep(0.01)
            if len(seen) >= 3:
                break
        stop.set()
        await asyncio.wait_for(task, timeout=5)

    asyncio.run(go())
    assert len(seen) >= 3  # первый обход упал, следующие идут
