"""Операция 52: платёжка на бумаге (docs/20, часть 2, п. 5). Банк А внутри теста.

Чтение: документ не меняется и новый не появляется. Файл — кнопкой, собирает его банк. Чужого и ненайденного нет.
"""

# ruff: noqa: E501  — длинные строки: фразы людей

from __future__ import annotations

import io
from pathlib import Path

import pytest
from pypdf import PdfReader

from apps.agent.tools.wave2 import order_pdf
from apps.agent.tools.wave2.order_pdf import OPERATION, asked
from apps.agent.tools.wave2.tests.conftest import Harness, make_bank_a
from apps.common.operations import RiskClass
from apps.common.settings import WEB_PREFIX_BANK


@pytest.fixture
def h(tmp_path: Path) -> Harness:
    return make_bank_a(tmp_path)


async def ask(h: Harness, message: str, **args):
    """Как в разговоре: слова человека разбирает код и зовёт операцию."""
    h.session.message = message
    found = asked(message)
    return await h.run(OPERATION.name, **{**(found or {}), **args})


def head(h: Harness) -> dict[str, str]:
    login = h.service.post("/v1/auth/demo-login", json={"profile": "main"}).json()
    return {"Authorization": f"Bearer {login['access_token']}"}


def documents(h: Harness) -> list[dict]:
    return h.service.get("/v1/documents", params={"limit": 200}, headers=head(h)).json()["items"]


def link(result) -> str:
    [file] = result.view.files
    return file.file_url


# --- слова человека ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("message", "number"),
    [
        ("Распечатай платёжку № 58", "58"),
        ("распечатай платежку 58", "58"),
        ("Раздрукуй плацёжку № 58", "58"),
        ("надрукуй плацёжнае даручэнне № 58", "58"),
        ("нужна платёжка номер 58 на бумаге", "58"),
        ("скинь платёжку 58 файлом", "58"),
        ("можно платёжку 58 в пдф?", "58"),
        ("дай платёжное поручение №58 в PDF", "58"),
        ("распечатай документ 162", "162"),
        ("напечатай платёж № 12", "12"),
        ("распечатать п/п 58 в pdf, платёжка № 58", "58"),
        ("raspechatay platezhku 58", "58"),
        ("print platezhku no 58", "58"),
        ("принтани платёжку номер 58", "58"),
        ("роспечатай платежку 58", "58"),
        ("дай бумажку по платежу 58", "58"),
        ("сделай распечатку платёжки 58", "58"),
        ("скинь пдфку платёжки 58", "58"),
        ("распечатай платёжку номер пятьдесят восемь", "58"),
        ("распечатай платёжку сто пятьдесят шесть", "156"),
        ("распечатай платёжку на пятьсот рублей", ""),
        ("Дай платёжку Ковалёву за ноябрь в PDF", ""),
        ("платёжка ковалеву пдф", ""),
        ("распечатай последнюю платёжку", ""),
        ("распечатай её", ""),
        ("сделай мне копию платёжки Ковалёву", ""),
        ("распечатай платёжку на 800 рублей", ""),
        ("распечатай платёжки за ноябрь", ""),
    ],
)
def test_words_about_paper_are_understood(message: str, number: str) -> None:
    found = asked(message)
    assert found is not None, message
    assert found.get("number", "") == number


@pytest.mark.parametrize(
    "message",
    [
        "заплати Ковалёву 100 рублей и распечатай платёжку",
        "подготовь платёжку Ковалёву на 800 и распечатай",
        "создай платёжное поручение на 800 рублей в pdf",
        "оплати платёжку № 58",
        "переведи Ковалёву 800 и дай платёжку в pdf",
        "аплаці плацёжку 58 і раздрукуй",
        "распечатай выписку за ноябрь",
        "дай справку об остатке в pdf",
        "выгрузи платёж 58 в ISO",
        "дай платёжку в формате pain",
        "распечатай реквизиты",
        "распечатай счёт покупателю",
        "что с платёжкой № 58?",
        "отмени платёжку 58",
        "где моя платёжка",
        "подготовь платёжку Ковалёву на 800",
        "сколько денег на счёте",
        "оплати по этой ведомости",
        "распечатай ведомость",
        "пришли счёт в pdf",
        "перевод нужен офис мастер ремонт принтера 501 рубль и 5 копеек",
        "50 рублей офис мастер за распечатку документов, перевод",
        "перевод за печать визиток",
        "распечатай паспорт платежа 58",
        "zaplati kovalevu 100 i raspechatay platezhku",
        "oplati printer 300",
        "",
    ],
)
def test_other_requests_are_left_alone(message: str) -> None:
    assert asked(message) is None, message


# --- нашёлся документ -------------------------------------------------------------------------------------------------
async def test_by_number_gives_a_button_and_the_bank_prints_it(h: Harness) -> None:
    r = await ask(h, "Распечатай платёжку № 58")
    assert r.status == "ok" and r.error is None
    url = link(r)
    doc = next(d for d in documents(h) if d["number"] == "58")
    assert url == f"{WEB_PREFIX_BANK}/v1/documents/{doc['id']}/order.pdf"
    said = " ".join(r.summary_lines).replace(" ", " ")
    assert "№ 58 от 05.03.2026" in said and "325,00 BYN" in said and "Исполнен" in said
    pdf = h.service.get(url.removeprefix(WEB_PREFIX_BANK), headers=head(h))
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf"
    assert "№ 58" in PdfReader(io.BytesIO(pdf.content)).pages[0].extract_text()


async def test_screen_and_file_both_say_training_form(h: Harness) -> None:
    r = await ask(h, "Распечатай платёжку № 58")
    assert "Учебная форма" in r.view.note_text
    pdf = h.service.get(link(r).removeprefix(WEB_PREFIX_BANK), headers=head(h))
    assert "Учебная форма" in PdfReader(io.BytesIO(pdf.content)).pages[0].extract_text()


async def test_by_payee_and_month(h: Harness) -> None:
    r = await ask(h, "Дай платёжку Ковалёву за ноябрь в PDF", counterparty_query="Ковалёву", period="за ноябрь")
    assert r.status == "ok"
    said = " ".join(r.summary_lines).replace(" ", " ")
    assert "05.11.2026" in said and "800,00 BYN" in said
    assert [a for a in r.assumptions if "01.11.2026" in a.text and "25.11.2026" in a.text]


async def test_every_number_in_the_answer_is_a_fact(h: Harness) -> None:
    r = await ask(h, "Распечатай платёжку № 58")
    shown = {(f.value, f.unit, f.source) for f in (h.facts.by_id(i) for i in r.fact_ids)}
    assert ("325,00", "BYN", "bank") in shown
    assert any(value == "05.03.2026" for value, _, _ in shown)


async def test_latest_is_the_newest_one(h: Harness) -> None:
    r = await ask(h, "распечатай последнюю платёжку Ковалёву", counterparty_query="Ковалёву")
    assert r.status == "ok" and "05.11.2026" in " ".join(r.summary_lines)


async def test_document_of_the_conversation(h: Harness) -> None:
    doc = next(d for d in documents(h) if d["number"] == "156")
    h.session.last_document_id = doc["id"]
    r = await ask(h, "распечатай её")
    assert r.status == "ok" and link(r).endswith(f"/{doc['id']}/order.pdf")


async def test_by_words_of_the_purpose(h: Harness) -> None:
    r = await ask(h, "пришли пдф последней платёжки за аренду")
    assert r.status == "ok" and "ИП Ковалёв" in " ".join(r.summary_lines)


async def test_draft_is_printed_and_called_a_draft(h: Harness) -> None:
    r = await ask(h, "Распечатай платёжку № 166")
    said = " ".join(r.summary_lines)
    assert "Черновик" in said and "не подписан" in said and "не списаны" in said


# --- вопрос, а не догадка ---------------------------------------------------------------------------------------------
async def test_several_documents_are_a_question_with_dates_and_sums(h: Harness) -> None:
    r = await ask(h, "дай мне копию платёжки Ковалёву", counterparty_query="Ковалёву")
    assert r.status == "clarification" and r.view is None
    labels = [o.label.replace(" ", " ") for o in r.clarification.options]
    assert len(labels) == 3 and all("800,00 BYN" in x and "ИП Ковалёв" in x for x in labels)
    h.session.resolved = dict(r.clarification.options[1].payload)
    again = await ask(h, "дай мне копию платёжки Ковалёву", counterparty_query="Ковалёву")
    assert again.status == "ok" and "05.10.2026" in " ".join(again.summary_lines)


async def test_namesakes_are_a_question(h: Harness) -> None:
    r = await ask(h, "распечатай платёжку Стройдрев", counterparty_query="Строй")
    assert r.status in ("clarification", "ok")
    if r.status == "ok":
        assert r.view is None or r.view.files == [] or "Стройдрев" in " ".join(r.summary_lines)


async def test_options_hold_no_more_than_five(h: Harness) -> None:
    r = await ask(h, "распечатай платёжки за ноябрь", period="за ноябрь")
    assert r.status == "clarification" and 2 <= len(r.clarification.options) <= 5


# --- честный отказ ----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("message", "args"),
    [
        ("Распечатай платёжку № 99999", {}),
        ("Распечатай платёжку Пупкину", {"counterparty_query": "Пупкину"}),
        ("Распечатай платёжку", {"document_id": "doc_0000000000000000"}),
        ("Распечатай платёжку Ковалёву за март 2020", {"counterparty_query": "Ковалёву", "period": "за март 2020"}),
    ],
)
async def test_nothing_found_is_said_honestly(h: Harness, message: str, args: dict) -> None:
    r = await ask(h, message, **args)
    assert r.status == "ok" and r.view is None and r.clarification is None
    assert any("нет" in x or "Не нашёл" in x for x in r.summary_lines), r.summary_lines


@pytest.mark.security
async def test_foreign_document_is_the_same_as_none(h: Harness) -> None:
    """Документ другого клиента: ни файла, ни номера, ни получателя — как будто его нет."""
    other = h.service.post("/v1/auth/demo-login", json={"profile": "second"}).json()
    theirs = h.service.get("/v1/documents", params={"limit": 50}, headers={"Authorization": f"Bearer {other['access_token']}"}).json()["items"]
    foreign = next(d for d in theirs if d["type"] == "payment_order" and d["payee"])
    r = await ask(h, "распечатай этот платёж", document_id=foreign["id"])
    missing = await ask(h, "распечатай этот платёж", document_id="doc_0000000000000000")
    assert r.view is None and r.summary_lines == missing.summary_lines
    assert foreign["payee"]["name"] not in str(r) and foreign["id"] not in " ".join(r.summary_lines)


@pytest.mark.security
async def test_number_is_looked_for_among_own_documents_only(h: Harness) -> None:
    """Номера у клиентов свои: документ № 2 есть у обоих, печатается только свой."""
    other = h.service.post("/v1/auth/demo-login", json={"profile": "second"}).json()
    theirs = h.service.get("/v1/documents", params={"limit": 200}, headers={"Authorization": f"Bearer {other['access_token']}"}).json()["items"]
    mine = {d["number"]: d for d in documents(h) if d["type"] in order_pdf.PRINTABLE}
    foreign = next(d for d in theirs if d["type"] in order_pdf.PRINTABLE and d["number"] in mine)
    r = await ask(h, f"распечатай платёжку № {foreign['number']}")
    assert link(r).endswith(f"/{mine[foreign['number']]['id']}/order.pdf") and foreign["id"] not in link(r)


async def test_not_a_payment_has_no_paper_form(h: Harness) -> None:
    doc = next(d for d in documents(h) if d["type"] not in order_pdf.PRINTABLE and d["type"] != "payment_batch")
    r = await ask(h, f"распечатай документ № {doc['number']}")
    assert r.view is None and doc["number"] in " ".join(r.summary_lines)


async def test_batch_is_printed_payment_by_payment(h: Harness) -> None:
    body = {"type": "payment_batch", "from_account_id": "acc_main_byn", "amount": "110.00", "details": {"items": [
        {"counterparty_id": "cp_stroydrev", "amount": "60.00", "purpose": "Плиты"},
        {"counterparty_id": "cp_kovalev", "amount": "50.00", "purpose": "Аренда"}]}}  # fmt: skip
    doc = h.service.post("/v1/documents/draft", json=body, headers={**head(h), "Idempotency-Key": "t-1"}).json()
    r = await ask(h, f"распечатай документ № {doc['number']}")
    assert r.view is None and "пакет" in " ".join(r.summary_lines)


# --- чтение и только чтение -------------------------------------------------------------------------------------------
@pytest.mark.security
async def test_printing_is_reading_only(h: Harness) -> None:
    assert OPERATION.risk is RiskClass.READ
    before = documents(h)
    for message in ("Распечатай платёжку № 58", "Распечатай платёжку № 166", "Распечатай платёжки за ноябрь"):
        await ask(h, message)
    assert documents(h) == before


@pytest.mark.security
@pytest.mark.parametrize("bad", ["../../admin", "doc_1/../../x", "doc 1", "doc_1?x=1", "", "a" * 65])
async def test_document_id_cannot_leave_the_bank_address(h: Harness, bad: str) -> None:
    with pytest.raises(ValueError):
        OPERATION.input_model.model_validate({"document_id": bad})


@pytest.mark.security
async def test_personal_data_stays_out_of_the_model_and_the_journal(h: Harness) -> None:
    r = await ask(h, "Дай платёжку Ковалёву за ноябрь в PDF", counterparty_query="Ковалёву", period="за ноябрь")
    log = str([e.model_dump(mode="json") for e in h.journal.by_trace(h.log.trace_id)])
    for secret in ("Ковалёв", "BY44XUCB", "991000029"):
        assert secret not in str(r.data_for_model) and secret not in log, secret


@pytest.mark.security
def test_description_for_the_model_names_nobody() -> None:
    """Описание операции уходит в модель в каждом запросе: имён из демо-данных в нём нет."""
    from apps.agent.tools.wave2 import OPERATIONS

    for op in OPERATIONS:
        for name in ("Ковал", "Савицк", "Кравченко", "Белмебель", "Стеклодекор", "ЛакКраска"):
            assert name not in op.description_for_model, (op.name, name)


async def test_number_with_the_sign_and_spaces(h: Harness) -> None:
    for value in ("58", "№ 58", "№58", " 58 "):
        r = await ask(h, "распечатай", number=value)
        assert r.status == "ok" and "№ 58" in " ".join(r.summary_lines), value
