"""Файлы банка: выписка в PDF и CSV, справка об остатке на русском и английском (docs/10, разделы 2.1–2.3).

PDF делает `fpdf2` со своим шрифтом из `apps/common/fonts/` (IBM Plex Sans, OFL): кириллица с «ў», «і», «№»
печатается на любом компьютере. Числа в файле — те же, что в отчёте банка: файл ничего не пересчитывает,
кроме проверки «итог равен сумме строк», которая при расхождении не даёт выпустить файл.
"""

from __future__ import annotations

import csv
import io
from datetime import date
from decimal import Decimal
from pathlib import Path

from fpdf import FPDF

from apps.common.bank_money import StatementReport
from apps.common.money import format_date, format_money
from apps.common.moneylogic import search_words

FONTS = Path(__file__).with_name("fonts")
FONT = "Plex"
MONTHS_RU = ("январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь", "ноябрь",
             "декабрь")  # fmt: skip
MONTHS_EN = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
             "November", "December")  # fmt: skip
INK = (15, 23, 40)
MUTED = (85, 96, 112)
LINE = (227, 230, 236)
BRAND = (47, 84, 235)


class TotalsMismatch(ValueError):
    """Итог не равен сумме строк: такой файл банк не выпускает."""


def month_title(key: str) -> str:
    """«2026-10» → «октябрь 2026»."""
    year, month = key.split("-")
    return f"{MONTHS_RU[int(month) - 1]} {year}"


def check_totals(report: StatementReport) -> None:
    credit = sum((t.amount for t in report.transactions if t.direction == "credit"), Decimal("0"))
    debit = sum((t.amount for t in report.transactions if t.direction == "debit"), Decimal("0"))
    if credit != report.turnover_credit or debit != report.turnover_debit or len(report.transactions) != report.count:
        raise TotalsMismatch("итоги выписки не совпали с суммой строк")
    if not report.filter.active and report.opening_balance + credit - debit != report.closing_balance:
        raise TotalsMismatch("остаток на конец не равен остатку на начало плюс обороты")


def filter_text(report: StatementReport) -> str:
    """Условие отбора словами — для шапки файла."""
    f = report.filter
    parts = []
    if f.word:
        many = len(search_words(f.word)) > 1
        parts.append(f"{'слова' if many else 'слово'} «{f.word}» в названии контрагента или в назначении платежа")
    if f.direction:
        parts.append("только поступления" if f.direction == "credit" else "только списания")
    if f.amount_min is not None:
        parts.append(f"сумма от {format_money(f.amount_min, report.currency)}")
    if f.amount_max is not None:
        parts.append(f"сумма до {format_money(f.amount_max, report.currency)}")
    if f.category:
        parts.append(f"категория «{CATEGORY_NAMES.get(f.category, f.category)}»")
    return "; ".join(parts)


# Категории операций банка словами — для условия отбора в файле выписки
CATEGORY_NAMES = {
    "rent": "Аренда", "supplier": "Поставщики", "salary": "Выплаты сотрудникам", "tax": "Налоги",
    "fszn": "Взносы в ФСЗН", "bank_fee": "Комиссии банка", "acquiring": "Поступления по эквайрингу",
    "customer": "Оплата от клиентов", "own_transfer": "Переводы между своими счетами", "fx": "Конвертация",
    "personal_income": "Личный доход", "deposit": "Депозит", "other": "Прочее",
}  # fmt: skip


def statement_csv(report: StatementReport) -> bytes:
    """Таблица для бухгалтера: разделитель «;», десятичная запятая, UTF-8 с пометкой для Excel."""
    check_totals(report)
    out = io.StringIO()
    w = csv.writer(out, delimiter=";", lineterminator="\r\n")
    w.writerow(["Выписка", report.number])
    w.writerow(["Банк", report.bank_name])
    w.writerow(["Владелец счёта", report.owner_name])
    w.writerow(["УНП", report.owner_unp])
    w.writerow(["Счёт", report.iban])
    w.writerow(["Период", f"{format_date(report.date_from)}–{format_date(report.date_to)}"])
    if report.filter.active:
        w.writerow(["Отбор", filter_text(report)])
    w.writerow([])
    w.writerow(["Дата", "Поступление", "Списание", "Контрагент", "Назначение платежа", "Категория", "Код MCC"])
    for t in report.transactions:
        amount = f"{t.amount:.2f}".replace(".", ",")
        w.writerow([
            format_date(t.booked_at.date()),
            amount if t.direction == "credit" else "",
            amount if t.direction == "debit" else "",
            t.counterparty_name,
            t.purpose,
            t.spending or "",
            t.mcc or "",
        ])  # fmt: skip
    w.writerow([])
    w.writerow(["Поступило", f"{report.turnover_credit:.2f}".replace(".", ",")])
    w.writerow(["Списано", f"{report.turnover_debit:.2f}".replace(".", ",")])
    if not report.filter.active:
        w.writerow(["Остаток на начало", f"{report.opening_balance:.2f}".replace(".", ",")])
        w.writerow(["Остаток на конец", f"{report.closing_balance:.2f}".replace(".", ",")])
    return ("﻿" + out.getvalue()).encode("utf-8")


def statement_xlsx(report: StatementReport) -> bytes:
    """Таблица Excel для бухгалтера: те же строки и итоги, что в CSV; суммы — числами с двумя знаками."""
    from openpyxl import Workbook
    from openpyxl.styles import Font

    check_totals(report)
    wb = Workbook()
    ws = wb.active
    ws.title = "Выписка"
    for label, value in (
        ("Выписка", report.number),
        ("Банк", report.bank_name),
        ("Владелец счёта", report.owner_name),
        ("УНП", report.owner_unp),
        ("Счёт", report.iban),
        ("Период", f"{format_date(report.date_from)}–{format_date(report.date_to)}"),
    ):
        ws.append([label, _cell(value)])
    ws["A1"].font = ws["B1"].font = Font(bold=True, size=12)
    if report.filter.active:
        ws.append(["Отбор", _cell(filter_text(report))])
    else:
        ws.append(["Остаток на начало", report.opening_balance])
    ws.append(["Поступило", report.turnover_credit])
    ws.append(["Списано", report.turnover_debit])
    if not report.filter.active:
        ws.append(["Остаток на конец", report.closing_balance])
    for row in ws.iter_rows(min_row=7, max_row=ws.max_row, min_col=2, max_col=2):
        row[0].number_format = MONEY_XLSX
    ws.append([])
    ws.append(["Дата", "Поступление", "Списание", "Контрагент", "Назначение платежа", "Категория"])
    for cell in ws[ws.max_row]:
        cell.font = Font(bold=True)
    for t in report.transactions:
        credit = t.amount if t.direction == "credit" else None
        debit = t.amount if t.direction == "debit" else None
        ws.append([format_date(t.booked_at.date()), credit, debit, _cell(t.counterparty_name), _cell(t.purpose),
                   _cell(t.spending or "")])  # fmt: skip
        ws.cell(row=ws.max_row, column=2).number_format = MONEY_XLSX
        ws.cell(row=ws.max_row, column=3).number_format = MONEY_XLSX
    for col, width in zip("ABCDEF", (20, 22, 16, 36, 60, 22), strict=True):
        ws.column_dimensions[col].width = width
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


MONEY_XLSX = "#,##0.00"


def _cell(value: str) -> str:
    """Чужой текст в таблице — только текст: начало «=», «+», «-», «@» таблица приняла бы за формулу."""
    text = str(value)
    return f"'{text}" if text[:1] in {"=", "+", "-", "@"} else text


class _Doc(FPDF):
    def __init__(self, bank_name: str, footer_text: str) -> None:
        super().__init__(orientation="P", unit="mm", format="A4")
        self.bank_name = bank_name
        self.footer_text = footer_text
        self.add_font(FONT, "", str(FONTS / "PlexSans-Regular.ttf"))
        self.add_font(FONT, "B", str(FONTS / "PlexSans-SemiBold.ttf"))
        self.set_auto_page_break(True, margin=18)
        self.set_margins(16, 16, 16)
        self.alias_nb_pages()

    def header(self) -> None:
        self.set_fill_color(*BRAND)
        self.rect(16, 12, 7, 7, style="F", round_corners=True, corner_radius=1.6)
        self.set_xy(26, 12)
        self.set_font(FONT, "B", 12)
        self.set_text_color(*INK)
        self.cell(0, 7, self.bank_name)
        self.ln(13)

    def footer(self) -> None:
        self.set_y(-14)
        self.set_font(FONT, "", 7.5)
        self.set_text_color(*MUTED)
        self.cell(0, 5, self.footer_text)
        self.cell(0, 5, f"{self.page_no()} / {{nb}}", align="R")

    def pair(self, label: str, value: str) -> None:
        self.set_font(FONT, "", 8.5)
        self.set_text_color(*MUTED)
        self.cell(42, 5.5, label)
        self.set_font(FONT, "", 9.5)
        self.set_text_color(*INK)
        self.multi_cell(0, 5.5, value, new_x="LMARGIN", new_y="NEXT")

    def rule(self) -> None:
        self.set_draw_color(*LINE)
        self.line(16, self.get_y() + 1.5, 194, self.get_y() + 1.5)
        self.ln(4)


def _fit(pdf: FPDF, text: str, width: float) -> str:
    """Обрезать строку под ширину колонки, чтобы таблица не «ехала»."""
    if pdf.get_string_width(text) <= width - 2:
        return text
    while text and pdf.get_string_width(text + "…") > width - 2:
        text = text[:-1]
    return text + "…"


def statement_pdf(report: StatementReport) -> bytes:
    """Выписка «как из банка»: шапка, владелец, счёт, период, условие отбора, итоги, сводка по месяцам, строки."""
    check_totals(report)
    cur = report.currency
    pdf = _Doc(
        report.bank_name, f"Выписка № {report.number}. Сформировано в электронном виде, подписи и печати не требует."
    )
    pdf.add_page()
    pdf.set_font(FONT, "B", 15)
    pdf.set_text_color(*INK)
    pdf.cell(0, 8, "Выписка по счёту", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font(FONT, "", 9)
    pdf.set_text_color(*MUTED)
    pdf.cell(0, 5.5, f"№ {report.number} от {format_date(report.generated_at.date())}", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)
    pdf.pair("Владелец счёта", report.owner_name)
    pdf.pair("УНП", report.owner_unp)
    pdf.pair("Счёт", " ".join(report.iban[i : i + 4] for i in range(0, len(report.iban), 4)))
    pdf.pair("Период", f"с {format_date(report.date_from)} по {format_date(report.date_to)}")
    if report.filter.active:
        pdf.pair("Условие отбора", filter_text(report))
    pdf.rule()

    totals = [
        ("Поступило", format_money(report.turnover_credit, cur)),
        ("Списано", format_money(report.turnover_debit, cur)),
    ]
    if not report.filter.active:
        totals = [("Остаток на начало", format_money(report.opening_balance, cur)), *totals,
                  ("Остаток на конец", format_money(report.closing_balance, cur))]  # fmt: skip
    width = 178 / len(totals)
    y = pdf.get_y()
    for i, (label, value) in enumerate(totals):
        pdf.set_xy(16 + i * width, y)
        pdf.set_font(FONT, "", 8)
        pdf.set_text_color(*MUTED)
        pdf.cell(width, 4.5, label)
        pdf.set_xy(16 + i * width, y + 4.5)
        pdf.set_font(FONT, "B", 11)
        pdf.set_text_color(*INK)
        pdf.cell(width, 6.5, value)
    pdf.set_y(y + 13)
    pdf.rule()

    if len(report.months) > 1:
        pdf.set_font(FONT, "B", 10)
        pdf.cell(0, 6, "По месяцам", new_x="LMARGIN", new_y="NEXT")
        for m in report.months:
            pdf.set_font(FONT, "", 9)
            pdf.set_text_color(*INK)
            pdf.cell(46, 5.5, month_title(m.month))
            pdf.set_text_color(*MUTED)
            pdf.cell(64, 5.5, f"поступлений: {m.credit_count}, {format_money(m.credit, cur)}")
            pdf.cell(0, 5.5, f"списаний: {m.debit_count}, {format_money(m.debit, cur)}", new_x="LMARGIN", new_y="NEXT")
        if report.filter.active and report.filter.direction != "debit":
            pdf.set_text_color(*INK)
            pdf.set_font(FONT, "B", 9)
            if report.months_without_credit:
                names = ", ".join(month_title(k) for k in report.months_without_credit)
                pdf.multi_cell(0, 5.5, f"Поступлений не было: {names}.", new_x="LMARGIN", new_y="NEXT")
            elif report.turnover_credit > 0:
                pdf.cell(0, 5.5, "Поступления были в каждом месяце периода.", new_x="LMARGIN", new_y="NEXT")
        pdf.rule()

    cols = (
        ("Дата", 20, "L"),
        ("Контрагент", 52, "L"),
        ("Назначение платежа", 64, "L"),
        ("Поступление", 21, "R"),
        ("Списание", 21, "R"),
    )
    pdf.set_font(FONT, "B", 8)
    pdf.set_text_color(*MUTED)
    for title, w_, align in cols:
        pdf.cell(w_, 6, title, align=align)
    pdf.ln(6)
    pdf.set_draw_color(*LINE)
    pdf.line(16, pdf.get_y(), 194, pdf.get_y())
    pdf.set_font(FONT, "", 8)
    for t in report.transactions:
        pdf.set_text_color(*INK)
        amount = f"{format_money(t.amount)}"
        credit = amount if t.direction == "credit" else ""
        debit = amount if t.direction == "debit" else ""
        row = (format_date(t.booked_at.date()), t.counterparty_name, t.purpose, credit, debit)
        for (_, w_, align), value in zip(cols, row, strict=True):
            pdf.cell(w_, 5.6, _fit(pdf, value, w_), align=align)
        pdf.ln(5.6)
    if not report.transactions:
        pdf.set_text_color(*MUTED)
        pdf.cell(0, 8, "За период операций по условиям отбора нет.", new_x="LMARGIN", new_y="NEXT")
    pdf.line(16, pdf.get_y() + 0.5, 194, pdf.get_y() + 0.5)
    pdf.ln(2)
    pdf.set_font(FONT, "B", 8.5)
    pdf.set_text_color(*INK)
    pdf.cell(136, 6, f"Итого, операций: {report.count}")
    pdf.cell(21, 6, format_money(report.turnover_credit), align="R")
    pdf.cell(21, 6, format_money(report.turnover_debit), align="R")
    return bytes(pdf.output())


CERTIFICATE_TITLES = {
    "certificate_balance": ("Справка об остатке на счёте", "Account Balance Certificate"),
    "certificate_account": ("Справка о наличии счёта", "Account Certificate"),
    "certificate_turnover": ("Справка об оборотах по счёту", "Account Turnover Certificate"),
    "certificate_no_debt": ("Справка об отсутствии задолженности", "No Debt Certificate"),
}


def certificate_pdf(
    *,
    bank_name: str,
    number: str,
    issued: date,
    owner_name: str,
    owner_unp: str,
    iban: str,
    opened_at: date | None,
    as_of: date,
    balance: Decimal,
    currency: str,
    language: str = "ru",
    kind: str = "certificate_balance",
    turnover: tuple[date, date, Decimal, Decimal, Decimal, Decimal] | None = None,
    debt: Decimal = Decimal("0.00"),
    overdue: bool = False,
    purpose: str = "",
) -> bytes:
    """Справка банка: остаток, наличие счёта, обороты за период, нет задолженности. Русский вариант и английский (для
    визы). Данные — из банка, текст — шаблон. `turnover` — период, остаток на начало, поступило, списано, на конец."""
    en = language == "en"

    def day(d: date) -> str:
        return f"{MONTHS_EN[d.month - 1]} {d.day}, {d.year}" if en else format_date(d)

    def amount(value: Decimal) -> str:
        return f"{value:,.2f} {currency}" if en else format_money(value, currency)

    footer = (
        f"Certificate No. {number}. Issued electronically; valid without signature and stamp."
        if en
        else f"Справка № {number}. Сформирована в электронном виде, подписи и печати не требует."
    )
    pdf = _Doc(bank_name, footer)
    pdf.add_page()
    pdf.set_font(FONT, "B", 15)
    pdf.set_text_color(*INK)
    title = CERTIFICATE_TITLES.get(kind, CERTIFICATE_TITLES["certificate_balance"])[1 if en else 0]
    pdf.cell(0, 8, title, new_x="LMARGIN", new_y="NEXT")
    pdf.set_font(FONT, "", 9)
    pdf.set_text_color(*MUTED)
    head = f"No. {number}, {day(issued)}" if en else f"№ {number} от {day(issued)}"
    pdf.cell(0, 5.5, head, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)
    pdf.pair("Account holder" if en else "Владелец счёта", owner_name)
    pdf.pair("Taxpayer ID (UNP)" if en else "УНП", owner_unp)
    pdf.pair("Account (IBAN)" if en else "Счёт", " ".join(iban[i : i + 4] for i in range(0, len(iban), 4)))
    if opened_at is not None:
        pdf.pair("Account opened" if en else "Счёт открыт", day(opened_at))
    if turnover is not None:
        pdf.pair("Period" if en else "Период", f"{day(turnover[0])} – {day(turnover[1])}")
    else:
        pdf.pair("As of" if en else "На дату", day(as_of))
    if purpose:
        pdf.pair("Purpose" if en else "Для чего", purpose)
    pdf.rule()
    figures: list[tuple[str, str]] = []
    if turnover is not None:
        _, _, opening, credit, debit, closing = turnover
        figures = [
            ("Opening balance" if en else "Остаток на начало периода", amount(opening)),
            ("Received" if en else "Поступило за период", amount(credit)),
            ("Spent" if en else "Списано за период", amount(debit)),
            ("Closing balance" if en else "Остаток на конец периода", amount(closing)),
        ]
    elif kind == "certificate_no_debt":
        figures = [("Outstanding loan principal" if en else "Остаток основного долга по кредитам", amount(debt)),
                   ("Overdue debt" if en else "Просроченная задолженность",
                    ("yes" if en else "есть") if overdue else ("none" if en else "нет"))]  # fmt: skip
    else:
        figures = [("Account balance" if en else "Остаток на счёте", amount(balance))]
    for label, value in figures:
        pdf.set_font(FONT, "", 9)
        pdf.set_text_color(*MUTED)
        pdf.cell(0, 5.5, label, new_x="LMARGIN", new_y="NEXT")
        pdf.set_font(FONT, "B", 18 if len(figures) == 1 else 13)
        pdf.set_text_color(*INK)
        pdf.cell(0, 10 if len(figures) == 1 else 8, value, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)
    pdf.set_font(FONT, "", 9.5)
    if turnover is not None:
        facts = ("that the turnover stated above is correct for the period" if en
                 else "что обороты по указанному счёту за этот период соответствуют указанным")  # fmt: skip
    elif kind == "certificate_no_debt":
        facts = (
            f"that the debt stated above is correct as of {day(as_of)}"
            if en
            else f"что задолженность владельца счёта перед банком на {day(as_of)} соответствует указанной"
        )
    else:
        facts = (
            f"that the above account is held with the bank and that the balance stated is correct as of {day(as_of)}"
            if en
            else f"что указанный счёт открыт в банке и остаток на нём на {day(as_of)} соответствует указанному"
        )
    pdf.multi_cell(
        0, 5.8,
        f"{bank_name} hereby confirms {facts}. This certificate is issued at the account holder's request." if en
        else f"{bank_name} подтверждает, {facts}. Справка выдана по запросу владельца счёта для предъявления по месту "
        "требования.",
        new_x="LMARGIN", new_y="NEXT",
    )  # fmt: skip
    return bytes(pdf.output())
