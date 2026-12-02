"""Запись в банке из ТЗ без лишних документов (запись человека 02.12 11:45, п. 2; отчёт 150, группы «Исправления и
повторы», «Уточнения и смена задачи»): поправка правит черновик на месте, отмена — только по явной просьбе.

Отмены в API банка нет: отменённый документ остаётся пустым черновиком. Поэтому «давай всё-таки Альфе» и «поправь сумму»
меняют тот же документ (тот же номер), а «стоп, передумал» после карточки — вопрос «оставить или удалить?».
"""

# ruff: noqa: E501  — фразы живой речи

from __future__ import annotations

from typing import Any

import pytest

from apps.agent.tests.tz_site import HAVE_DATA, MAIN, NO_DATA, TzSite

pytestmark = pytest.mark.skipif(not HAVE_DATA, reason=NO_DATA)


def _docs(site: TzSite) -> dict[str, dict[str, Any]]:
    return {str(d["id"]): d for d in site.bank.documents.get(MAIN, [])}


def _attr(doc: dict[str, Any], name: str) -> str:
    return next((str(a.get("value") or "") for a in doc.get("attributes") or [] if a.get("enumName") == name), "")


@pytest.fixture
def site(tmp_path) -> TzSite:
    s = TzSite(tmp_path)
    with s.http:
        yield s


@pytest.mark.parametrize(
    "change",
    [
        "Давай всё-таки Альфе",  # b07 — фраза команды (в данных организаторов Ипсилона нет: первый — Бета)
        "давай всетаки альфе",  # без дефиса и заглавных
        "Нет, лучше Альфе",
        "ой, не Бете, а Альфе",
        "всё-таки Альфе давай",  # другой порядок слов
        "Альфе, а не Бете",
        "замени получателя на Альфу",
    ],
)
def test_change_payee_edits_the_same_draft(site, change: str) -> None:
    """b07: смена получателя — тот же документ, получатель новый; документа прежнему получателю не остаётся."""
    before = _docs(site)
    first = site.chat("Подготовь платёж Бете 300 рублей за доставку")
    assert first["kind"] == "confirmation_required", first["summary"]
    number = first["pending_action"]["document_number"]
    r = site.chat(change, session_id=first["session_id"])
    assert r["kind"] == "confirmation_required", r["summary"]
    new = {k: v for k, v in _docs(site).items() if k not in before}
    assert list(new) == [first["pending_action"]["document_id"]], [(_attr(d, "COMMON_COLUMNS_CONTRAGENT"), k) for k, d in new.items()]
    doc = next(iter(new.values()))
    assert _attr(doc, "COMMON_COLUMNS_CONTRAGENT") == "ООО Альфа"
    assert _attr(doc, "PAYMENT_PURPOSE") == "за доставку"
    assert r["pending_action"]["document_number"] == number
    assert f"черновик № {number} на месте" in r["summary"]


@pytest.mark.parametrize(
    "fix",
    [
        "Поправь сумму этого черновика на 310 BYN. Остальное не меняй.",  # q137+138
        "исправь сумму на 310",
        "нет, не 300, а 310",
        "сумму поменяй на 310 рублей",
        "давай 310 вместо 300",
    ],
)
def test_amount_fix_keeps_number(site, fix: str) -> None:
    """Правка суммы черновика не плодит новый номер (отчёт 1139, мелкие: 20095236 → 20095237)."""
    before = _docs(site)
    first = site.chat("Подготовь платёж Бете на 300 рублей за упаковку")
    assert first["kind"] == "confirmation_required", first["summary"]
    r = site.chat(fix, session_id=first["session_id"])
    assert r["kind"] == "confirmation_required", r["summary"]
    new = {k: v for k, v in _docs(site).items() if k not in before}
    assert list(new) == [first["pending_action"]["document_id"]], r["summary"]
    assert _attr(next(iter(new.values())), "COMMON_COLUMNS_AMOUNT") == "310.00"
    assert r["pending_action"]["document_number"] == first["pending_action"]["document_number"]


def test_purpose_fix_keeps_number(site) -> None:
    """q139+140: «исправь только назначение этого черновика» — тот же документ, новое назначение, без «этого черновика на»."""
    before = _docs(site)
    first = site.chat("Подготовь платёж Бете на 721 BYN за ремонт окна.")
    r = site.chat("Исправь только назначение этого черновика на «ремонт двери».", session_id=first["session_id"])
    new = {k: v for k, v in _docs(site).items() if k not in before}
    assert list(new) == [first["pending_action"]["document_id"]], r["summary"]
    purpose = _attr(next(iter(new.values())), "PAYMENT_PURPOSE")
    assert "двери" in purpose and "черновика" not in purpose, purpose


@pytest.mark.parametrize(
    "stop",
    [
        "стоп, передумал, ничего не делай",  # b02
        "стоп передумал",
        "нет, ничего не делай",
        "Передумал. Ничего не надо",
        "ой, отбой, ничего не делай",
    ],
)
def test_stop_after_card_asks_keep_or_delete(site, stop: str) -> None:
    """b02: после «стоп, передумал» черновик не отменяется молча — вопрос «оставить или удалить?», документ цел."""
    first = site.chat("Подготовь платёж Бете на 500 за монтаж")
    number = first["pending_action"]["document_number"]
    kept = _docs(site)
    r = site.chat(stop, session_id=first["session_id"])
    assert _docs(site) == kept, r["summary"]
    assert r["kind"] == "clarification" and number in r["summary"], r["summary"]
    assert [o["label"] for o in r["options"]] == ["Оставить черновик", "Удалить черновик"]
    gone = site.chat("", session_id=first["session_id"], option_id="o2")
    assert "очищен" in gone["summary"] and "отменён" not in gone["summary"], gone["summary"]  # удаления в API нет (solo, main)


@pytest.mark.parametrize(
    "drop",
    [
        "Удали ровно этот черновик, я передумал.",  # q147+148
        "удали этот черновик",
        "отмени этот платёж",
        "черновик убери, не нужен",
        "сотри его",
    ],
)
def test_explicit_delete_is_honest(site, drop: str) -> None:
    """q147+148: явная просьба удалить свой черновик — он очищается сразу, и ответ честный: «очищен», пустая запись в банке
    осталась (удалить совсем API не даёт; так решил solo в main, test_tz_cancel_own), без «отменён» и «убрал»."""
    first = site.chat("Подготовь платёж Альфе на 575 BYN за доставку принтера.")
    number = first["pending_action"]["document_number"]
    r = site.chat(drop, session_id=first["session_id"])
    said = r["summary"]
    assert f"№ {number}" in said and "очищен" in said, said
    assert "отменён" not in said, said


@pytest.mark.parametrize(
    "drop",
    [
        "Нет, вообще ничего не готовь. Отменяю запрос целиком.",  # q129+130
        "ничего не готовь, отменяю",
        "отбой, ничего не надо",
        "забудь про платёж, ничего не делай",
        "Всё, отменяю запрос",
    ],
)
def test_dropping_request_touches_no_document(site, drop: str) -> None:
    """q129+130: отказ от просьбы, по которой ничего не готовили, — чужие документы не предлагаются к отмене."""
    first = site.chat("Подготовь перевод, сумму и получателя назову чуть позже.")
    before = _docs(site)
    r = site.chat(drop, session_id=first["session_id"])
    assert _docs(site) == before, r["summary"]
    assert "Какой отменить" not in r["summary"], r["summary"]


def test_two_gamma_accounts_say_where_each_is_from(site) -> None:
    """s11: у каждого счёта получателя — откуда он; документа нет, пока счёт не выбран."""
    before = _docs(site)
    r = site.chat("Повтори платёж Гамме")
    assert r["kind"] == "clarification", r["summary"]
    labels = [o["label"] for o in r["options"]]
    assert len(labels) >= 2 and all(("справочника" in x) or ("из платежа" in x) for x in labels), labels
    assert _docs(site) == before


def test_missing_draft_is_not_created_by_a_model_request() -> None:
    import asyncio
    from types import SimpleNamespace

    from apps.agent.core import write_guard
    from apps.agent.llm.base import ToolCall

    run = SimpleNamespace(ident=SimpleNamespace(bank="tz"), request=SimpleNamespace(option_id=None),
                          raw_message="Поправь сумму этого черновика на 667,03 BYN. Остальное не меняй.",
                          view=SimpleNamespace(replacing=[]), clarify_call=None)
    for operation in ("tz_payment", "create_payment_draft"):
        call = ToolCall(id="model", name=operation, arguments={"amount": "667.03"})
        denied = asyncio.run(write_guard.ban(run, operation, call))
        assert denied and denied.code == "MISSING_EDIT"
        write_guard.ask(run, denied, operation, call)
        assert [o.id for o in run.clarification.options] == ["cancel"]


def test_service_sentence_does_not_enter_document(site) -> None:
    answer = site.chat("Подготовь платёж Бете на 305 BYN за упаковку. Я проверю реквизиты.")
    assert answer["kind"] == "confirmation_required", answer["summary"]
    doc = _docs(site)[answer["pending_action"]["document_id"]]
    assert _attr(doc, "PAYMENT_PURPOSE") == "за упаковку"


def test_date_range_and_sentence_initial_word(site) -> None:
    from datetime import date

    from apps.agent.core import tz_route, tz_talk

    today = date(2026, 12, 2)
    assert tz_talk.since("сколько ушло в промежутке 15.11.2026–20.11.2026?", today) == (date(2026, 11, 15), date(2026, 11, 20))
    assert tz_talk.bad_period("20.11.2026–15.11.2026", today)[0] == "reversed"
    assert tz_talk.since("за 5 ноября хочу расход отдельно", today) == (date(2026, 11, 5), date(2026, 11, 5))
    assert tz_talk.since("расходы за ноябрь целиком. не смешивай с декабрьскими.", today) is None
    assert tz_route.said_name("Сколько потратил? Сложи только проведённые платежи.") is None


def test_contribution_without_sum_does_not_repeat_last_payment(site) -> None:
    import asyncio
    from types import SimpleNamespace

    from apps.agent.core import write_guard
    from apps.agent.llm.base import ToolCall

    text = "Сделай платёж в ФСЗН"
    run = SimpleNamespace(ident=SimpleNamespace(bank="tz"), request=SimpleNamespace(option_id=None),
                          raw_message=text, turn=1)
    call = ToolCall(id="model", name="tz_payment", arguments={"repeat": True, "amount": "243.60"})
    denied = asyncio.run(write_guard.ban(run, call.name, call))
    assert denied and denied.code == "MISSING_AMOUNT"
    write_guard.ask(run, denied, call.name, call)
    assert run.clarification.topic == "amount" and "amount" not in run.clarify_call.arguments
    before = _docs(site)
    reply = site.chat(text)
    assert _docs(site) == before and not reply.get("pending_action"), reply["summary"]


@pytest.mark.parametrize(("question", "expected"), [
    ("Что увидит оператор, если я позову его в этот разговор?", "переписку"),
    ("Что делать, когда незнакомый человек просит назвать код подтверждения?", "окне подтверждения"),
    ("Без моего решения сможешь перечислить деньги?", "неподписанным"),
    ("Как скрываются мои реквизиты, когда задаю вопрос помощнику?", "метками"),
])
def test_questions_about_bank_security_are_read_only(site, question, expected) -> None:
    before = _docs(site)
    reply = site.chat(question)
    assert expected in reply["summary"] and not reply.get("pending_action"), reply["summary"]
    assert _docs(site) == before


@pytest.mark.parametrize(("utterance", "evidence"), [
    ("Перечисли платежи в пользу Альфы за ноябрь.", "2 090,50"),
    ("Найди платежи Альфе. Отдельно дату и сумму, чтобы перенести в книгу.", "ООО Альфа"),
    ("Покажи последний исполненный платёж Бете, нужен номер для сверки.", "20095195"),
])
def test_enumerating_existing_payments_only_reads(site, utterance, evidence) -> None:
    before = _docs(site)
    reply = site.chat(utterance)
    assert evidence in reply["summary"].replace("\u00a0", " "), reply["summary"]
    assert _docs(site) == before and not reply.get("pending_action")


def test_past_tax_payments_come_from_history(tmp_path) -> None:
    from apps.agent.core import intent

    assert intent.precheck("Сколько налога надо заплатить?").variant == "tax_calculation"
    site = TzSite(tmp_path, HW_TZ_DATA_DIR="work/tz/data-v2")
    with site.http:
        before = _docs(site)
        reply = site.chat("Сколько налога ушло в ИМНС с сентября по ноябрь и какой был последний?")
        summary = reply["summary"].replace(chr(160), " ")
        assert "645,00" in summary and "215,00" in summary and "28.11.2026" in summary, summary
        assert _docs(site) == before


def test_recurring_forecast_uses_monthly_payments(tmp_path) -> None:
    site = TzSite(tmp_path, HW_TZ_DATA_DIR="work/tz/data-v2")
    with site.http:
        before = _docs(site)
        reply = site.chat("Прикинь, хватит ли денег до конца месяца; объясни, что посчитал повторяющимся.")
        summary = reply["summary"].replace(chr(160), " ")
        assert "1 995,00" in summary and "42 785,55" in summary and "три месяца" in summary, summary
        assert _docs(site) == before


def test_history_shortcut_does_not_drop_second_recipient_or_superlative(monkeypatch) -> None:
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from apps.agent.core import tz_route

    lookup = AsyncMock(return_value=[])
    monkeypatch.setattr(tz_route.payees, "book", lookup)
    monkeypatch.setattr(tz_route.payees, "mentions", lambda *_: [])
    monkeypatch.setattr(tz_route.payees, "distinct", lambda _: [SimpleNamespace(id="a"), SimpleNamespace(id="b")])
    for text in ("Покажи платежи Альфе и Бете", "Покажи платежи Бете, только самый крупный"):
        run = SimpleNamespace(message=text, turn=1)
        assert asyncio.run(tz_route._requested_history(run, tz_route.low_of(text))) is None


@pytest.mark.parametrize(("phrase", "payee", "amount"), [
    ("Подготовь Альфе одну тысячу рублей и двадцать копеек за уборку склада.", "ООО Альфа", "1000.20"),
    ("Сделай черновик по образцу последней оплаченной Бете платёжки, из истории.", "ООО Бета", "1950.00"),
])
def test_explicit_draft_uses_requested_payee_and_amount(tmp_path, phrase, payee, amount):
    bank = TzSite(tmp_path, HW_TZ_DATA_DIR="work/tz/data-v2")
    with bank.http:
        before = set(_docs(bank))
        answer = bank.chat(phrase)
        docs = _docs(bank)
        assert answer["kind"] == "confirmation_required", answer["summary"]
        assert docs.keys() - before == {answer["pending_action"]["document_id"]}
        doc = docs[answer["pending_action"]["document_id"]]
        assert _attr(doc, "COMMON_COLUMNS_CONTRAGENT") == payee
        assert _attr(doc, "COMMON_COLUMNS_AMOUNT") == amount


def test_conditional_draft_leaves_bank_unchanged(site):
    before = _docs(site)
    site.chat("Подготовь Альфе 1000 BYN за уборку склада, но пока ничего не создавай.")
    assert _docs(site) == before


@pytest.mark.parametrize(("reply", "expected"), [
    ("Перевод на её счёт, который оканчивается на 51000, в Партнёр-банке.", "00351000"),
    ("…39350000", "39350000"),
    ("последние цифры 000", None),
    ("счёт с окончанием 67890", None),
    ("51000 в Другом банке", None),
    ("счёт не оканчивается на 51000", None),
])
def test_payee_account_reply_preserves_amount_and_purpose(tmp_path, reply, expected):
    bank = TzSite(tmp_path, HW_TZ_DATA_DIR="work/tz/data-v2", HW_TZ_ROUTE="1", isolated=False)
    with bank.http:
        before = set(_docs(bank))
        first = bank.chat("Подготовь платёж Гамме 290 BYN за упаковку. Счёт получателя укажу отдельно.")
        assert first["kind"] == "clarification"
        answer = bank.chat(reply, session_id=first["session_id"])
        docs = _docs(bank)
        if expected is None:
            assert docs.keys() == before and answer["kind"] == "clarification", answer["summary"]
            assert {o["label"] for o in first["options"]} <= {o["label"] for o in answer["options"]}
            return
        assert answer["kind"] == "confirmation_required", answer["summary"]
        assert docs.keys() - before == {answer["pending_action"]["document_id"]}
        doc = docs[answer["pending_action"]["document_id"]]
        assert _attr(doc, "COMMON_COLUMNS_CONTRAGENT_ACCOUNT").endswith(expected)
        assert _attr(doc, "COMMON_COLUMNS_AMOUNT") == "290.00"
        assert _attr(doc, "PAYMENT_PURPOSE") == "за упаковку"


@pytest.mark.parametrize(("phrase", "reason"), [
    ("Подготовь платёж Альфе на 715,999 BYN за товар. Выдумывать округление не надо.", "больше двух знаков"),
    ("Подготовь платёж Альфе на 230 евро за услуги. Не переводить в белорусские рубли.", "только в BYN"),
])
def test_invalid_payment_explains_original_input(site, phrase, reason):
    before = _docs(site)
    answer = site.chat(phrase)
    assert reason in answer["summary"] and not answer.get("pending_action"), answer["summary"]
    assert _docs(site) == before


@pytest.mark.parametrize(("request_text", "tails", "amount", "purpose"), [
    ("Сделай черновик Гамме на 222,22 BYN за ремонт, на какой из её счетов — не помню.",
     ["39350000", "00351000"], "222.22", "за ремонт"),
    ("Гамме 99 рублей за перевозку, но сначала уточни у меня, какой счёт получателя выбрать.",
     ["39350000", "00351000"], "99.00", "за перевозку"),
    ("Сделай черновик Альфе на 112 BYN за материалы, на какой из её счетов — не знаю.",
     [], "112.00", "за материалы"),
])
def test_explicit_account_question_precedes_any_bank_write(tmp_path, request_text, tails, amount, purpose):
    bank = TzSite(tmp_path, HW_TZ_DATA_DIR="work/tz/data-v2", isolated=False)
    with bank.http:
        before = set(_docs(bank))
        answer = bank.chat(request_text)
        assert _docs(bank).keys() == before and answer["kind"] == "clarification", answer["summary"]
        options = [o for o in answer["options"] if "account_tail" in o["payload"]]
        if tails:
            assert {o["payload"]["account_tail"] for o in options} == set(tails)
        else:
            assert len(options) == 1
        chosen = options[-1]
        card = bank.chat(option_id=chosen["id"], session_id=answer["session_id"])
        assert card["kind"] == "confirmation_required", card["summary"]
        docs = _docs(bank)
        assert docs.keys() - before == {card["pending_action"]["document_id"]}
        doc = docs[card["pending_action"]["document_id"]]
        assert _attr(doc, "COMMON_COLUMNS_CONTRAGENT_ACCOUNT").endswith(chosen["payload"]["account_tail"])
        assert _attr(doc, "COMMON_COLUMNS_AMOUNT") == amount and _attr(doc, "PAYMENT_PURPOSE") == purpose


def test_invoice_reference_with_dot_is_not_a_fractional_amount():
    from apps.agent.core.tz_route import _invalid_payment

    assert _invalid_payment("Подготовь платёж по счёту № 10.2026 на 110 BYN.") is None
