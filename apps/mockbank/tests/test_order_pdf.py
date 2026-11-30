"""Платёжное поручение на бумаге (docs/20, часть 2, п. 5): поля бланка — из документа банка, сумма прописью, отметка —
из истории; чужой документ, «не платёж» и чужой пропуск — отказ; печать документ не меняет, кодов в файле нет."""

from __future__ import annotations

import io
import re
from datetime import date, datetime
from decimal import Decimal

import pytest
from pypdf import PdfReader

from apps.common.bank import Counterparty, DocStatus, Document, Payer, PaymentDraftInput, RejectReason
from apps.mockbank import order_pdf
from apps.mockbank.order_pdf import NotPrintable, amount_words, number_words, plural
from apps.mockbank.tests.conftest import Bank, key
from apps.mockbank.texts import text

D = Decimal


def words(content: bytes) -> str:
    """Весь текст файла одной строкой: так видно, что напечатано, а переносы строк не мешают."""
    reader = PdfReader(io.BytesIO(content))
    return re.sub(r"\s+", " ", " ".join(page.extract_text() for page in reader.pages))


def docs(bank: Bank, who) -> list[dict]:
    return bank.http.get("/v1/documents", headers=who.a, params={"limit": 200}).json()["items"]


def by_number(bank: Bank, who, number: str) -> dict:
    return next(d for d in docs(bank, who) if d["number"] == number)


def order(bank: Bank, who, doc: dict):
    return bank.http.get(f"/v1/documents/{doc['id']}/order.pdf", headers=who.a)


# --- сумма прописью ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("value", "said"),
    [
        ("0.00", "Ноль белорусских рублей 00 копеек"),
        ("0.01", "Ноль белорусских рублей 01 копейка"),
        ("1.00", "Один белорусский рубль 00 копеек"),
        ("2.02", "Два белорусских рубля 02 копейки"),
        ("4.21", "Четыре белорусских рубля 21 копейка"),
        ("5.11", "Пять белорусских рублей 11 копеек"),
        ("11.12", "Одиннадцать белорусских рублей 12 копеек"),
        ("14.00", "Четырнадцать белорусских рублей 00 копеек"),
        ("20.24", "Двадцать белорусских рублей 24 копейки"),
        ("21.00", "Двадцать один белорусский рубль 00 копеек"),
        ("40.00", "Сорок белорусских рублей 00 копеек"),
        ("90.90", "Девяносто белорусских рублей 90 копеек"),
        ("100.00", "Сто белорусских рублей 00 копеек"),
        ("111.00", "Сто одиннадцать белорусских рублей 00 копеек"),
        ("212.00", "Двести двенадцать белорусских рублей 00 копеек"),
        ("325.00", "Триста двадцать пять белорусских рублей 00 копеек"),
        ("1000.00", "Одна тысяча белорусских рублей 00 копеек"),
        ("1250.50", "Одна тысяча двести пятьдесят белорусских рублей 50 копеек"),
        ("2001.00", "Две тысячи один белорусский рубль 00 копеек"),
        ("5000.00", "Пять тысяч белорусских рублей 00 копеек"),
        ("11000.00", "Одиннадцать тысяч белорусских рублей 00 копеек"),
        ("21002.00", "Двадцать одна тысяча два белорусских рубля 00 копеек"),
        ("100000.00", "Сто тысяч белорусских рублей 00 копеек"),
        ("842516.07", "Восемьсот сорок две тысячи пятьсот шестнадцать белорусских рублей 07 копеек"),
        ("1000000.00", "Один миллион белорусских рублей 00 копеек"),
        ("2000001.00", "Два миллиона один белорусский рубль 00 копеек"),
        ("1000000000.00", "Один миллиард белорусских рублей 00 копеек"),
        ("5014000003.40", "Пять миллиардов четырнадцать миллионов три белорусских рубля 40 копеек"),
    ],
)
def test_amount_in_words(value: str, said: str) -> None:
    assert amount_words(D(value)) == said


@pytest.mark.parametrize(
    ("value", "currency", "said"),
    [
        ("1.01", "USD", "Один доллар США 01 цент"),
        ("502.00", "USD", "Пятьсот два доллара США 00 центов"),
        ("12.12", "EUR", "Двенадцать евро 12 евроцентов"),
        ("3.00", "EUR", "Три евро 00 евроцентов"),
        ("7.05", "PLN", "Семь PLN 05"),
    ],
)
def test_amount_in_words_other_currency(value: str, currency: str, said: str) -> None:
    assert amount_words(D(value), currency) == said


@pytest.mark.parametrize("value", ["-0.01", "-100", "1000000000000.00"])
def test_amount_out_of_range_is_not_printed(value: str) -> None:
    with pytest.raises(ValueError, match="пределов"):
        amount_words(D(value))


def test_every_number_has_its_own_words() -> None:
    seen = {number_words(n) for n in range(0, 12_000)} | {number_words(n * 997 + 12_000) for n in range(3000)}
    assert len(seen) == 12_000 + len({n * 997 + 12_000 for n in range(3000)})
    assert all("  " not in x and x == x.strip() for x in seen)


def test_plural_forms() -> None:
    forms = ("рубль", "рубля", "рублей")
    said = {n: plural(n, forms) for n in (0, 1, 2, 4, 5, 10, 11, 12, 14, 15, 20, 21, 22, 25, 101, 111, 112, 121)}
    assert [n for n, x in said.items() if x == "рубль"] == [1, 21, 101, 121]
    assert [n for n, x in said.items() if x == "рубля"] == [2, 4, 22]


# --- бланк ------------------------------------------------------------------------------------------------------------
def test_order_has_every_field_of_the_form(bank: Bank) -> None:
    me = bank.login()
    doc = by_number(bank, me, "58")
    r = order(bank, me, doc)
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"] == 'attachment; filename="payment-order-58.pdf"'
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.content.startswith(b"%PDF") and len(PdfReader(io.BytesIO(r.content)).pages) == 1
    said = words(r.content)
    for value in (
        "ПЛАТЁЖНОЕ ПОРУЧЕНИЕ № 58", "Платёж в бюджет", "05.03.2026",
        "Триста двадцать пять белорусских рублей 00 копеек", "325,00", "BYN",
        "Индивидуальный предприниматель Кравченко Ольга Николаевна", "991000016", "BY05 XUCB 3013 0000 0000 0000 0001",
        bank.core.bank_name, "XUCBBY2X",
        "Инспекция МНС по Ленинскому району г. Минска", "993000184", "BY94 XKAZ 3602 0000 0000 0000 0020",
        "Учебное казначейство", "XKAZBY2X",
        "Подоходный налог с заработной платы работников за февраль 2026",
        "Код назначения платежа не указан", "Очередность Платежи в бюджет", "Комиссия банка Не взимается",
        "Подписано в интернет-банке 05.03.2026 10:00", "Исполнено 05.03.2026 10:38",
    ):  # fmt: skip
        assert value in said, value
    assert doc["fingerprint_short"] in said


def test_order_says_it_is_a_training_form(bank: Bank) -> None:
    me = bank.login()
    said = words(order(bank, me, by_number(bank, me, "156")).content)
    assert said.lower().count("учебная форма") >= 3  # в шапке, на поле бланка и внизу страницы
    assert "Это не банковский документ" in said


def test_every_demo_payment_prints(bank: Bank) -> None:
    me = bank.login()
    printable = [d for d in docs(bank, me) if d["type"] in order_pdf.PRINTABLE]
    assert len(printable) >= 20
    for doc in printable[:40]:
        r = order(bank, me, doc)
        assert r.status_code == 200, (doc["number"], r.text)
        said = words(r.content)
        assert f"№ {doc['number']} " in said and doc["payer"]["unp"] in said, doc["number"]
        iban = doc["payee"]["iban"]
        assert " ".join(iban[i : i + 4] for i in range(0, len(iban), 4)) in said, doc["number"]
        assert amount_words(D(doc["amount"])) in said, doc["number"]


def test_fee_and_urgency_come_from_the_document(bank: Bank) -> None:
    me = bank.login()
    doc = bank.draft(me, counterparty_id="cp_steklodekor", amount="410.00", purpose="Стекло по счёту № 64", urgent=True)
    said = words(order(bank, me, doc).content)
    assert "Очередность Срочный платёж" in said
    assert f"Комиссия банка {doc['fee'].replace('.', ',')} BYN, за счёт плательщика" in said


def test_date_of_execution_is_printed_when_named(bank: Bank) -> None:
    me = bank.login()
    said = words(order(bank, me, bank.draft(me, execute_on="2026-11-30")).content)
    assert "Исполнить 30.11.2026" in said


# --- отметка банка и подпись: только то, что было ---------------------------------------------------------------------
def test_unsigned_draft_has_neither_signature_nor_bank_mark(bank: Bank) -> None:
    me = bank.login()
    said = words(order(bank, me, bank.draft(me)).content)
    assert "Не подписано" in said and "деньги не списаны" in said
    for word in ("Исполнено", "Принято", "Подписано в интернет-банке", "Отпечаток документа"):
        assert word not in said, word


def test_marks_follow_the_document(bank: Bank) -> None:
    me = bank.login()
    doc = bank.draft(me)
    ch = bank.request_code(me, doc)
    assert "Ждёт подписи" in words(order(bank, me, doc).content)
    assert bank.sign(me, doc, ch, bank.last_code(me)).status_code == 200
    signed = words(order(bank, me, doc).content)
    assert "Подписано в интернет-банке 25.11.2026 10:00" in signed and "Исполнено" not in signed
    bank.advance(60)
    bank.http.post("/_service/process", headers=bank.svc)
    assert bank.get_doc(me, doc["id"])["status"] == "EXECUTED"
    done = words(order(bank, me, doc).content)
    assert "Исполнено 25.11.2026" in done and doc["fingerprint_short"] in done
    assert "ждёт" not in done.lower()


def test_cancelled_draft_says_so(bank: Bank) -> None:
    me = bank.login()
    doc = bank.draft(me)
    r = bank.http.post(f"/v1/documents/{doc['id']}/cancel", json={}, headers={**me.a, **key()})
    assert r.status_code == 200, r.text
    said = words(order(bank, me, doc).content)
    assert "Отменено 25.11.2026 10:00" in said and "Подписано" not in said


def test_rejected_order_names_the_reason_of_the_bank(bank: Bank) -> None:
    me = bank.login()
    doc = by_number(bank, me, "165")
    said = words(order(bank, me, doc).content)
    assert "Отклонено 24.11.2026" in said and "Счёт получателя закрыт в банке получателя" in said
    assert "Исполнено" not in said


@pytest.mark.parametrize("status", list(DocStatus))
def test_every_status_has_its_mark(status: DocStatus) -> None:
    word, line = order_pdf.bank_mark(_document(status=status))
    assert word and line and "{" not in line and word == text(f"order_pdf.marks.{status.value}.word")


# --- чего печатать нельзя ---------------------------------------------------------------------------------------------
@pytest.mark.security
def test_foreign_document_is_not_found(bank: Bank) -> None:
    me, other = bank.login(), bank.login("second")
    doc = bank.draft(me)
    r = order(bank, other, doc)
    missing = bank.http.get("/v1/documents/doc_0000000000000000/order.pdf", headers=other.a)
    assert r.status_code == missing.status_code == 404
    assert r.json()["error"]["code"] == missing.json()["error"]["code"] == "NOT_FOUND"
    assert doc["payee"]["name"] not in r.text and doc["number"] not in r.json()["error"]["message"]


@pytest.mark.security
def test_only_the_reading_pass_prints(bank: Bank) -> None:
    me = bank.login()
    url = f"/v1/documents/{bank.draft(me)['id']}/order.pdf"
    for head in ({}, {"Authorization": "Bearer nothing"}, me.s, me.p):
        r = bank.http.get(url, headers=head)
        assert r.status_code == 403, r.text
        assert r.json()["error"]["code"] == "ACCESS_DENIED" and not r.content.startswith(b"%PDF")


@pytest.mark.security
def test_printing_changes_nothing_and_shows_no_codes(bank: Bank) -> None:
    me = bank.login()
    doc = bank.draft(me)
    ch = bank.request_code(me, doc)
    code, before, count = bank.last_code(me), bank.get_doc(me, doc["id"]), len(docs(bank, me))
    said = words(order(bank, me, doc).content)
    assert bank.get_doc(me, doc["id"]) == before and len(docs(bank, me)) == count
    assert code not in said and ch["challenge_id"] not in said
    for method in (bank.http.post, bank.http.put, bank.http.delete):
        assert method(f"/v1/documents/{doc['id']}/order.pdf", headers=me.a).status_code == 405


def test_not_a_payment_has_no_paper_form(bank: Bank) -> None:
    me = bank.login()
    others = [d for d in docs(bank, me) if d["type"] not in order_pdf.PRINTABLE]
    assert others
    for doc in others:
        r = order(bank, me, doc)
        assert r.status_code == 404 and r.json()["error"]["code"] == "NOT_FOUND", doc["type"]


def test_batch_has_no_paper_form(bank: Bank) -> None:
    me = bank.login()
    body = {"type": "payment_batch", "from_account_id": "acc_main_byn", "amount": "110.00", "details": {"items": [
        {"counterparty_id": "cp_stroydrev", "amount": "60.00", "purpose": "Плиты"},
        {"counterparty_id": "cp_kovalev", "amount": "50.00", "purpose": "Аренда"}]}}  # fmt: skip
    doc = bank.http.post("/v1/documents/draft", json=body, headers={**me.a, **key()}).json()
    assert order(bank, me, doc).status_code == 404


def _document(**over) -> Document:
    base = {
        "id": "doc_1", "number": "77", "type": "payment_order", "title": "Платёжное поручение", "status": "DRAFT",
        "fields": PaymentDraftInput(from_account_id="acc", counterparty_id="cp", amount=D("800.00"), purpose="Аренда"),
        "payer": Payer(account_id="acc", iban="BY97XUCB30130000000100010001", name="ИП Кравченко О. Н.",
                       unp="191234567"),
        "payee": Counterparty(id="cp", name="ИП Ковалёв С. М.", unp="991000029", iban="BY44XUCB30130000000200010001",
                              bic="XUCBBY2X", bank_name="Банк Вежа"),
        "amount": D("800.00"), "fingerprint": "fp", "created_at": datetime(2026, 11, 25, 10, 0),
    }  # fmt: skip
    return Document(**{**base, **over})


def _build(doc: Document) -> bytes:
    return order_pdf.build(doc, bank_name="Банк Вежа", bank_bic="XUCBBY2X", form_title="Платёжное поручение",
                           now=datetime(2026, 11, 25, 10, 0))  # fmt: skip


@pytest.mark.parametrize("missing", ["amount", "payer", "payee"])
def test_incomplete_document_is_not_printed(missing: str) -> None:
    with pytest.raises(NotPrintable):
        _build(_document(**{missing: None}))


@pytest.mark.parametrize("kind", ["payment_batch", "salary", "card_action", "request", "fx_order", "counterparty_card"])
def test_only_payments_are_printed(kind: str) -> None:
    with pytest.raises(NotPrintable):
        _build(_document(type=kind))


@pytest.mark.security
def test_text_of_the_document_is_only_text() -> None:
    """Невидимые и управляющие символы, разметка и ссылки в полях — не больше чем текст; код и ссылки в файл не идут."""
    nasty = "Оплата‮тек‬ ​по\u0007 счёту <b>№ 1</b> **жирно** [ссылка](http://evil.test) /JS (app.alert(1))"
    doc = _document(fields=PaymentDraftInput(from_account_id="a", counterparty_id="c", amount=D("1"), purpose=nasty))
    content = _build(doc)
    said = words(content)
    assert "<b>№ 1</b> **жирно**" in said and "‮" not in said and "​" not in said
    for name in (b"/JavaScript", b"/JS", b"/Launch", b"/URI", b"/Annots", b"/EmbeddedFile", b"/AcroForm", b"/AA"):
        assert not re.search(name + rb"[^A-Za-z]", content), name
    assert re.search(rb"/OpenAction \[\d+ 0 R /FitH", content)  # только «открыть по ширине», а не действие


def test_long_fields_stay_on_one_page() -> None:
    long = "Общество с ограниченной ответственностью «" + "Очень Длинное Название " * 6 + "»"
    doc = _document(
        status="REJECTED",
        payee=Counterparty(id="cp", name=long[:200], unp="991000029", iban="BY44XUCB30130000000200010001",
                           bic="XUCBBY2X", bank_name="Открытое акционерное общество «Учебный банк с именем подлиннее»"),
        fields=PaymentDraftInput(from_account_id="a", counterparty_id="c", amount=D("1"), purpose="слово " * 34),
        amount=D("987654321.99"),
        reject_reason=RejectReason(code="ACCOUNT_BLOCKED", bank_message="Причина словами банка, очень длинная. " * 5),
    )  # fmt: skip
    content = _build(doc)
    assert len(PdfReader(io.BytesIO(content)).pages) == 1
    assert "Причина словами банка" in words(content)
    assert long[:200].split()[-1] in words(content)  # название — целиком, как в документе


def test_belarusian_letters_are_printed() -> None:
    doc = _document(payee=Counterparty(id="cp", name="ЧУП «Ўсход і Захад»", unp="991000029", bic="XUCBBY2X",
                                       iban="BY44XUCB30130000000200010001", bank_name="Банк «Пуща»"))  # fmt: skip
    assert "ЧУП «Ўсход і Захад»" in words(_build(doc))


def test_names_are_printed_as_they_are_in_the_document() -> None:
    said = words(_build(_document()))
    assert "ИП Кравченко О. Н. УНП" in said and "ИП Ковалёв С. М. УНП" in said  # точка в конце имени не теряется


def test_code_of_purpose_is_printed_with_its_title() -> None:
    fields = PaymentDraftInput(from_account_id="a", counterparty_id="c", amount=D("1"), purpose="Аренда",
                               purpose_code="30401")  # fmt: skip
    said = words(_build(_document(fields=fields, details={"purpose_code_title": "Аренда имущества"})))
    assert "Код назначения платежа 30401 Аренда имущества" in said


def test_execution_date_is_a_date() -> None:
    fields = PaymentDraftInput(from_account_id="a", counterparty_id="c", amount=D("1"), purpose="Аренда",
                               execute_on=date(2026, 12, 1))  # fmt: skip
    assert "Исполнить 01.12.2026" in words(_build(_document(fields=fields)))
