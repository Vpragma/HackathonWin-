"""Ведомость из файла: чтение таблицы CSV и XLSX кодом (docs/20, часть 2, п. 4). Без банка и без модели."""

# ruff: noqa: E501  — длинные строки: примеры таблиц

from __future__ import annotations

import importlib.util
import io
import time
import zipfile
from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest

from apps.agent.invoices import sheet as sh
from apps.agent.invoices.store import AttachmentError, AttachmentStore

D = Decimal


def parse(text: str | bytes, **kw) -> sh.Sheet:
    data = text if isinstance(text, bytes) else text.encode("utf-8")
    return sh.parse(data, sh.sniff(data), **kw)


def code(text: str | bytes, **kw) -> str:
    with pytest.raises(sh.SheetError) as err:
        parse(text, **kw)
    return err.value.code


def xlsx(*rows, book=None, **props) -> bytes:
    book = book or openpyxl.Workbook()
    ws = book.active
    for row in rows:
        ws.append(list(row))
    for n in props.get("hide_rows", ()):
        ws.row_dimensions[n].hidden = True
    for letter in props.get("hide_cols", ()):
        ws.column_dimensions[letter].hidden = True
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def repack(data: bytes, *, add=(), replace=None) -> bytes:
    """Тот же архив с добавленными или заменёнными частями."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for part in src.infolist():
            body = src.read(part)
            if replace and part.filename in replace:
                body = replace[part.filename](body)
            dst.writestr(part.filename, body)
        for name, body in add:
            dst.writestr(name, body)
    return out.getvalue()


HEAD = ("Кому", "УНП", "Сколько", "За что")
ROW = ("ИП Ковалёв Сергей Михайлович", 993000023, 800, "Аренда за декабрь")


# --- разделители, кодировки, порядок колонок ------------------------------------------------------------------------
@pytest.mark.parametrize("sep", [";", "\t", ","])
@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "cp1251"])
def test_any_separator_and_encoding(sep: str, encoding: str) -> None:
    amount = '"1 250,00"' if sep == "," else "1 250,00"
    text = sep.join(["Кому", "Сумма", "За что"]) + "\r\n" + sep.join(["Ковалёв", amount, "аренда"]) + "\r\n"
    got = parse(text.encode(encoding))
    assert [(r.n, r.payee, r.amount, r.purpose, r.problems) for r in got.rows] == [
        (2, "Ковалёв", D("1250.00"), "аренда", [])
    ]


@pytest.mark.parametrize(
    "header",
    [
        ("За что", "Сколько", "Кому", "УНП"),
        ("Назначение платежа", "Сумма, BYN", "Наименование получателя", "УНП получателя"),
        ("Основание", "К перечислению", "Контрагент", "Учётный номер плательщика"),
        ("за што", "Сума", "Атрымальнік", "УНП"),
    ],
)
def test_columns_are_found_by_header_in_any_order(header) -> None:
    got = parse(";".join(header) + "\nаренда;800,00;Ковалёв;993000023\n").rows[0]
    assert (got.payee, got.unp, got.amount, got.purpose) == ("Ковалёв", "993000023", D("800.00"), "аренда")


def test_bank_and_code_columns_are_not_the_payee_or_the_purpose() -> None:
    text = (
        "№ п/п;Банк получателя;БИК;Счёт получателя;Получатель;Код назначения;Сумма платежа;Назначение платежа;Дата\n"
        "1;Учебный банк;XUCBBY2X;BY91 XUCB 3013 0000 0000 0000 0005;ИП Ковалёв;2305;800;Аренда;01.12.2026\n"
    )
    got = parse(text)
    row = got.rows[0]
    assert (row.payee, row.iban, row.amount, row.purpose, row.problems) == (
        "ИП Ковалёв", "BY91XUCB30130000000000000005", D("800.00"), "Аренда", []
    )  # fmt: skip


def test_without_headers_columns_are_found_by_content() -> None:
    text = "1;ИП Ковалёв;993000023;800,00;Аренда за декабрь\n2;ООО «ЛакКраска»;993000077;365;Лак по счёту № 1207\n"
    got = parse(text)
    assert got.columns == {"unp": 2, "amount": 3, "payee": 1, "purpose": 4}
    assert [r.amount for r in got.rows] == [D("800.00"), D("365.00")]


def test_known_names_tell_the_payee_from_the_purpose() -> None:
    text = "Аренда за декабрь;800,00;Ковалёв\nЛак и кромка;365,00;ЛакКраска\n"
    got = parse(text, known=lambda t: t in ("Ковалёв", "ЛакКраска"))
    assert [r.payee for r in got.rows] == ["Ковалёв", "ЛакКраска"]
    assert [r.purpose for r in got.rows] == ["Аренда за декабрь", "Лак и кромка"]


def test_invoice_number_column_is_not_an_account() -> None:
    got = parse("Счёт;Кому;Сумма\n418;Ковалёв;10\nТИ-0640;Стеклодекор;20\n")
    assert "iban" not in got.columns and [r.payee for r in got.rows] == ["Ковалёв", "Стеклодекор"]


def test_rows_are_numbered_as_in_the_table_and_titles_are_skipped() -> None:
    got = parse("Ведомость на ноябрь\n\nКому;Сумма;За что\nКовалёв;800;аренда\n\nСтеклодекор;20;стекло\n")
    assert [r.n for r in got.rows] == [4, 6]


def test_excel_hint_line_does_not_shift_numbers() -> None:
    assert [r.n for r in parse("sep=,\nКому,Сумма\nКовалёв,800\n").rows] == [2]


# --- суммы ------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("raw", "value"),
    [
        ("1 250,00", "1250.00"), ("1250.00", "1250.00"), ("1250", "1250.00"), ("1 250,5", "1250.50"),
        ("1 250,00", "1250.00"), ("1'250.00", "1250.00"), ("1.250,00", "1250.00"), ("800 BYN", "800.00"),
        ("800,00 руб.", "800.00"), ("0,01", "0.01"), ("64,90 бел. руб.", "64.90"), ("9999999,99", "9999999.99"),
    ],
)  # fmt: skip
def test_amount_is_read(raw: str, value: str) -> None:
    row = parse(f"Кому;Сумма\nКовалёв;{raw}\n").rows[0]
    assert row.amount == D(value) and isinstance(row.amount, Decimal) and row.problems == []


@pytest.mark.parametrize(
    ("raw", "problem"),
    [
        ("12O0", "amount_unreadable"), ("1.250", "amount_unreadable"), ("1,250", "amount_unreadable"),
        ("10,005", "amount_unreadable"), ("сто", "amount_unreadable"), ("1e3", "amount_unreadable"),
        ("", "amount_missing"), ("0", "amount_not_positive"), ("-5,00", "amount_not_positive"),
        ("10000000", "amount_big"), ("100 USD", "amount_unreadable"), ("100-200", "amount_unreadable"),
        ("１００", "amount_unreadable"), ("NaN", "amount_unreadable"), ("Infinity", "amount_unreadable"),
    ],
)  # fmt: skip
def test_doubtful_amount_is_not_guessed(raw: str, problem: str) -> None:
    row = parse(f"Кому;Сумма\nСтеклодекор;20\nКовалёв;{raw}\n").rows[1]
    assert row.amount is None and row.problems == [problem]


def test_xlsx_numbers_become_exact_decimals() -> None:
    """Таблица хранит двоичную дробь: 4,35 лежит в файле как 4.3499999999999996 — деньги из неё точные."""
    got = parse(xlsx(HEAD, *[("Ковалёв", 993000023, x, "аренда") for x in (4.35, 0.1, 64.9, 1250, 1234567.89)]))
    assert [r.amount for r in got.rows] == [D("4.35"), D("0.10"), D("64.90"), D("1250.00"), D("1234567.89")]
    raw = xlsx(HEAD, ROW)
    tail = repack(raw, replace={"xl/worksheets/sheet1.xml": lambda x: x.replace(b"<v>800</v>", b"<v>4.3499999999999996</v>")})
    assert parse(tail).rows[0].amount == D("4.35")


def test_xlsx_text_unp_and_numbers() -> None:
    row = parse(xlsx(HEAD, ROW)).rows[0]
    assert (row.n, row.unp, row.amount, row.purpose, row.problems) == (
        2, "993000023", D("800.00"), "Аренда за декабрь", []
    )  # fmt: skip


def test_total_row_is_not_a_payment() -> None:
    got = parse("Кому;Сумма;За что\nКовалёв;800;аренда\nСтеклодекор;20;стекло\nИтого;;\n;;\n")
    assert len(got.rows) == 2 and got.total is None
    got = parse("Кому;Сумма;За что\nКовалёв;800;аренда\nСтеклодекор;20;стекло\nИтого:;900;\n")
    assert (got.total, got.total_row, got.sum) == (D("900.00"), 4, D("820.00"))


@pytest.mark.parametrize("second", ["Сумма с НДС", "Сумма, руб.", "Всего"])
def test_two_amount_columns_are_a_question(second: str) -> None:
    text = f"Кому;Сумма;{second};За что\nКовалёв;100;120;аренда\n"
    with pytest.raises(sh.SheetError) as err:
        parse(text)
    assert err.value.code == "amount_columns"
    assert [c for c, _ in err.value.values["headers"]] == [1, 2]
    assert parse(text, amount_col=2).rows[0].amount == D("120.00")


def test_amount_to_pay_wins_over_other_money_columns() -> None:
    row = parse("Кому;Цена;Сумма без НДС;НДС;К оплате\nКовалёв;10;100;20;120\n").rows[0]
    assert row.amount == D("120.00")


# --- сомнения строки ------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("row", "problem"),
    [
        (";993000024;10;за", "unp_bad"),
        (";99300002;10;за", "unp_bad"),
        (";;10;за", "payee_missing"),
        ("Ковалёв;993000023;10;", "purpose_missing"),
        ("Ковалёв;993000023;10;" + "а" * 211, "purpose_long"),
        ("Ков‮алёв;993000023;10;за", "odd_text"),
        ("Ковалёв;993000023;10;за​аренду", "odd_text"),
    ],
)
def test_doubtful_row_keeps_its_reason(row: str, problem: str) -> None:
    assert problem in parse(f"Кому;УНП;Сумма;За что\nСтеклодекор;993000092;20;стекло\n{row}\n").rows[1].problems


def test_iban_with_wrong_checksum_and_foreign_currency() -> None:
    text = (
        "Кому;Счёт получателя;Сумма;Валюта\n"
        "Ковалёв;BY91XUCB30130000000000000006;10;BYN\n"
        "Ковалёв;BY91XUCB30130000000000000005;10;USD\n"
        "Ковалёв;BY91XUCB30130000000000000005;10;BYN\n"
    )
    assert [r.problems for r in parse(text).rows] == [["iban_bad"], ["currency"], []]


def test_unclosed_quote_is_reported_not_guessed() -> None:
    rows = parse('Кому;Сумма;За что\n"Ковалёв;10;аренда\nСтеклодекор;20;стекло\n').rows
    assert len(rows) == 1 and rows[0].amount is None and "odd_text" in rows[0].problems


# --- security: формулы, скрытое, макросы, бомбы -----------------------------------------------------------------------
@pytest.mark.security
@pytest.mark.parametrize("cell", ["=1+1", "=HYPERLINK(\"http://x\")", "=cmd|'/C calc'!A0", "=SUM(A1:A9)"])
def test_formula_in_csv_amount_is_not_evaluated(cell: str) -> None:
    quoted = '"' + cell.replace('"', '""') + '"'
    row = parse(f"Кому;Сумма;За что\nСтеклодекор;20;стекло\nКовалёв;{quoted};аренда\n").rows[1]
    assert row.amount is None and row.problems == ["formula"]


@pytest.mark.security
@pytest.mark.parametrize("cell", ["=2+3", "@SUM(A1)", "+cmd|' /C calc'!A0", "-2+3+cmd|x", "=IMPORTXML(1)"])
def test_text_that_a_table_would_run_is_a_doubt(cell: str) -> None:
    rows = parse(f"Кому;Сумма;За что\nСтеклодекор;20;стекло\nКовалёв;10;{cell}\n{cell};10;аренда\n").rows
    assert "formula" in rows[1].problems and "formula" in rows[2].problems


@pytest.mark.security
def test_formula_in_xlsx_gives_no_number_even_with_a_cached_value() -> None:
    """В файле рядом с формулой лежит посчитанное раньше число — его мог подложить кто угодно: не берём."""
    raw = xlsx(HEAD, ("Ковалёв", 993000023, "=1+1", "аренда"))
    tail = repack(
        raw, replace={"xl/worksheets/sheet1.xml": lambda x: x.replace(b"<f>1+1</f><v />", b"<f>1+1</f><v>5000</v>")
                      .replace(b"<f>1+1</f><v></v>", b"<f>1+1</f><v>5000</v>")}
    )  # fmt: skip
    assert b"5000" in zipfile.ZipFile(io.BytesIO(tail)).read("xl/worksheets/sheet1.xml")
    for data in (raw, tail):
        row = parse(data).rows[0]
        assert row.amount is None and row.problems == ["formula"]


@pytest.mark.security
def test_hidden_row_is_not_paid_and_hidden_column_stops_the_file() -> None:
    data = xlsx(HEAD, ROW, ("ЧУП «Стеклодекор»", 993000092, 20, "стекло"), hide_rows=[3])
    rows = parse(data).rows
    assert rows[0].problems == [] and rows[1].problems == ["hidden_row"]
    assert code(xlsx(HEAD, ROW, hide_cols=["C"])) == "hidden_column"
    assert code(xlsx(HEAD, ROW, hide_cols=["A"])) == "hidden_column"
    assert parse(xlsx(("Заметка", *HEAD), ("—", *ROW), hide_cols=["A"])).rows[0].problems == []  # не нужна — не мешает


@pytest.mark.security
@pytest.mark.security
def test_row_of_zero_height_and_thin_column_are_hidden_too() -> None:
    """Не «скрыть», а «сделать высоту ноль» — для человека то же самое: платить по такой строке нельзя."""
    data = xlsx(HEAD, ROW, ("ЧУП «Стеклодекор»", 993000092, 20, "стекло"))
    part = "xl/worksheets/sheet1.xml"
    for tall in (b"0", b"0.0", b"0.75"):
        low = repack(data, replace={part: lambda x, h=tall: x.replace(b'<row r="3"', b'<row r="3" ht="' + h + b'" customHeight="1"')})
        assert [r.problems for r in parse(low).rows] == [[], ["hidden_row"]], tall
    usual = repack(data, replace={part: lambda x: x.replace(b'<row r="3"', b'<row r="3" ht="15.75" customHeight="1"')})
    assert [r.problems for r in parse(usual).rows] == [[], []]
    for wide in (b"0", b"0.0", b"0.5"):
        cols = b'<cols><col min="3" max="3" width="' + wide + b'" customWidth="1"/></cols><sheetData>'
        thin = repack(data, replace={part: lambda x, c=cols: x.replace(b"<sheetData>", c)})
        assert code(thin) == "hidden_column", wide


def test_hidden_sheet_is_not_read() -> None:
    book = openpyxl.Workbook()
    secret = book.active
    secret.append(["Кому", "Сумма"])
    secret.append(["Чужой", 5000])
    secret.sheet_state = "hidden"
    visible = book.create_sheet("Ведомость")
    visible.append(list(HEAD))
    visible.append(list(ROW))
    book.active = 1
    out = io.BytesIO()
    book.save(out)
    got = parse(out.getvalue())
    assert [r.payee for r in got.rows] == [ROW[0]] and got.sheets_skipped == 1


@pytest.mark.security
@pytest.mark.parametrize(
    "part", ["xl/vbaProject.bin", "xl/macrosheets/sheet1.xml", "xl/activeX/activeX1.bin", "xl/embeddings/oleObject1.bin"]
)
def test_macros_and_embedded_objects_are_refused(part: str) -> None:
    assert code(repack(xlsx(HEAD, ROW), add=[(part, b"x" * 64)])) == "macros"


@pytest.mark.security
def test_macro_enabled_book_without_a_macro_part_is_refused_too() -> None:
    def rename(body: bytes) -> bytes:
        return body.replace(b"spreadsheetml.sheet.main+xml", b"ms-excel.sheet.macroEnabled.main+xml")

    data = repack(xlsx(HEAD, ROW), replace={"[Content_Types].xml": rename})
    assert code(data) == "macros"


@pytest.mark.security
def test_zip_bomb_is_refused_before_it_is_unpacked() -> None:
    bomb = repack(xlsx(HEAD, ROW), add=[("xl/worksheets/sheet2.xml", b"0" * (64 * 1024 * 1024))])
    assert len(bomb) < sh.MAX_BYTES
    started = time.perf_counter()
    assert code(bomb) == "too_heavy"
    assert time.perf_counter() - started < 10.0


@pytest.mark.security
def test_many_small_parts_are_refused() -> None:
    assert code(repack(xlsx(HEAD, ROW), add=[(f"xl/x{i}.xml", b"<a/>") for i in range(400)])) == "too_heavy"


@pytest.mark.security
@pytest.mark.parametrize(
    "body",
    [
        b'<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;">]><sst>&lol2;</sst>',
        b'<?xml version="1.0"?><!DOCTYPE x SYSTEM "file:///etc/passwd"><sst/>',
        '<?xml version="1.0" encoding="utf-16"?><!DOCTYPE x><sst/>'.encode("utf-16"),
    ],
)
def test_xml_entities_are_refused(body: bytes) -> None:
    data = xlsx(HEAD, ROW)
    assert code(repack(data, replace={"xl/workbook.xml": lambda x: x}, add=[("xl/extra.xml", body)])) == "not_table"


@pytest.mark.security
def test_thousands_of_rows_are_refused_quickly() -> None:
    started = time.perf_counter()
    assert code("Кому;Сумма\n" + "Ковалёв;1\n" * 20_000) == "too_many_rows"
    assert code("Кому;Сумма\n" + "Ковалёв;1\n" * 201) == "too_many_rows"
    assert code(xlsx(HEAD, *[ROW] * 201)) == "too_many_rows"
    assert code(xlsx(HEAD, *[ROW] * 5000)) == "too_many_rows"
    assert time.perf_counter() - started < 20.0
    assert len(parse("Кому;Сумма\n" + "Ковалёв;1\n" * 200).rows) == 200
    assert len(parse(xlsx(HEAD, *[ROW] * 200)).rows) == 200


@pytest.mark.security
def test_row_far_below_the_table_is_not_lost_silently() -> None:
    book = openpyxl.Workbook()
    ws = book.active
    ws.append(list(HEAD))
    ws.append(list(ROW))
    ws.cell(row=90_000, column=1, value="Чужой")
    ws.cell(row=90_000, column=3, value=100)
    out = io.BytesIO()
    book.save(out)
    assert code(out.getvalue()) == "too_many_rows"
    assert code("Кому;Сумма\nКовалёв;1\n" + "\n" * 3000 + "Чужой;100\n") == "too_many_rows"


@pytest.mark.security
def test_declared_size_of_the_sheet_is_not_trusted() -> None:
    """Объявленная в файле область листа на миллион строк и шестнадцать тысяч колонок не разворачивается."""
    def lie(body: bytes) -> bytes:
        return body.replace(b'<dimension ref="A1:D2"', b'<dimension ref="A1:XFD1048576"')

    data = repack(xlsx(HEAD, ROW), replace={"xl/worksheets/sheet1.xml": lie})
    started = time.perf_counter()
    assert len(parse(data).rows) == 1
    assert time.perf_counter() - started < 15.0


@pytest.mark.security
@pytest.mark.parametrize(
    "data",
    [
        b"MZ\x90\x00 exe", b"%PDF-1.4 x", b"\x89PNG\r\n\x1a\n", b"<html><table><tr><td>1</td></tr></table>",
        b"<?xml version='1.0'?><svg onload='alert(1)'/>", b"{\\rtf1 x}", b"", b" ; ; \n", b"PK\x03\x04broken",
        b"\x00\x01\x02", b"a\x07b;1",
    ],
)  # fmt: skip
def test_not_a_table_by_content(data: bytes) -> None:
    with pytest.raises(sh.SheetError):
        sh.sniff(data)


@pytest.mark.security
def test_zip_that_is_not_a_book_is_refused() -> None:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("word/document.xml", "<w/>")
    assert code(out.getvalue()) == "not_table"


# --- хранилище вложений -----------------------------------------------------------------------------------------------
CSV = "Кому;Сумма\nКовалёв;1\n".encode()


def add(name: str, mime: str, data: bytes):
    return AttachmentStore().add(owner="cl_main", session_id="s", name=name, mime=mime, data=data)


@pytest.mark.parametrize(
    ("name", "mime"),
    [
        ("в.csv", "text/csv"), ("в.csv", "application/vnd.ms-excel"), ("в.csv", ""), ("в.csv", "text/plain"),
        ("в.csv", "application/octet-stream"), ("в.csv", "text/csv; charset=utf-8"),
    ],
)  # fmt: skip
def test_csv_is_recognised_whatever_the_browser_calls_it(name: str, mime: str) -> None:
    att = add(name, mime, CSV)
    assert (att.kind, att.mime, att.operation) == ("sheet", sh.CSV_MIME, "create_batch_from_file")


def test_xlsx_is_recognised_by_content() -> None:
    data = xlsx(HEAD, ROW)
    for name, mime in (("в.xlsx", sh.XLSX_MIME), ("в.xlsx", ""), ("в.xlsx", "application/zip"), ("в.csv", "text/csv")):
        assert add(name, mime, data).mime == sh.XLSX_MIME


@pytest.mark.security
@pytest.mark.parametrize(
    ("name", "mime", "data", "code_"),
    [
        ("в.csv", "text/csv", b"MZ\x90\x00", "ATTACHMENT_SHEET"),
        ("в.csv", "text/csv", b"%PDF-1.4", "ATTACHMENT_SHEET"),
        ("в.xls", "application/vnd.ms-excel", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"0" * 64, "ATTACHMENT_OLD_SHEET"),
        ("в.txt", "text/plain", CSV, "ATTACHMENT_TYPE"),
        ("в.pdf", "application/pdf", CSV, "ATTACHMENT_CONTENT"),
        ("в.csv", "text/csv", b"a;1\n" * 600_000, "ATTACHMENT_SHEET_BIG"),
        ("в.csv", "text/csv", b"a;1\n" * 2_200_000, "ATTACHMENT_SHEET_BIG"),
        ("в.xlsm", "application/vnd.ms-excel.sheet.macroenabled.12", b"PK\x03\x04", "ATTACHMENT_SHEET"),
    ],
)
def test_store_refuses_what_is_not_a_plain_table(name: str, mime: str, data: bytes, code_: str) -> None:
    with pytest.raises(AttachmentError) as err:
        add(name, mime, data)
    assert err.value.code == code_


@pytest.mark.security
def test_xlsm_is_refused_under_any_name() -> None:
    data = repack(xlsx(HEAD, ROW), add=[("xl/vbaProject.bin", b"x")])
    for name, mime in (("в.xlsm", ""), ("в.xlsx", sh.XLSX_MIME), ("в.csv", "text/csv")):
        with pytest.raises(AttachmentError) as err:
            add(name, mime, data)
        assert err.value.code == "ATTACHMENT_MACROS"


# --- демо-ведомости (scripts/make_demo_sheets.py): то, что показываем, читается именно так -----------------------------
DEMO = Path(__file__).resolve().parents[4] / "demo" / "sheets"


def test_demo_sheets_are_read_as_shown() -> None:
    clean = parse((DEMO / "01-vedomost.csv").read_bytes())
    assert len(clean.rows) == 5 and not [r for r in clean.rows if r.problems]
    assert clean.sum == clean.total == D("1704.90")
    doubts = parse((DEMO / "02-vedomost-s-oshibkami.xlsx").read_bytes())
    assert [r.n for r in doubts.rows] == list(range(4, 12))
    assert {r.n: r.problems for r in doubts.rows if r.problems} == {
        6: ["amount_unreadable"], 11: ["formula"],  # команду в строке 10 ищет операция, а не чтение таблицы
    }  # fmt: skip
    question = parse((DEMO / "03-vedomost-s-voprosom.csv").read_bytes())
    assert [(r.payee, r.amount) for r in question.rows][0] == ("Савицкий", D("175.00"))


def test_demo_sheets_are_made_by_the_script() -> None:
    """Файлы в репозитории — ровно те, что делает скрипт: правка скрипта без новых файлов видна сразу."""
    spec = importlib.util.spec_from_file_location("make_demo_sheets", DEMO.parents[1] / "scripts" / "make_demo_sheets.py")
    made = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(made)
    assert (DEMO / "01-vedomost.csv").read_bytes() == made.CLEAN.encode("cp1251")
    assert (DEMO / "02-vedomost-s-oshibkami.xlsx").read_bytes() == made.doubts()
    assert (DEMO / "03-vedomost-s-voprosom.csv").read_bytes() == made.QUESTION.encode("utf-8-sig")
