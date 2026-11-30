"""Платёжное поручение на бумаге: PDF в привычном белорусском виде (docs/20, часть 2, п. 5). Форма учебная.

Печатает банк и только из своих данных: поля — те же, что подписал человек, отметка о статусе — из истории документа.
Документ от печати не меняется, кодов подписи в файле нет. Неподписанный документ так и назван: ни отметки банка, ни
подписи на нём нет. Тексты — `texts/ui.ru.json`, раздел `order_pdf`.
"""

from __future__ import annotations

import unicodedata
from datetime import datetime
from decimal import Decimal

from apps.common.bank import DocStatus, Document
from apps.common.docfiles import FONT, FONTS, INK, MUTED
from apps.common.money import format_amount, format_date, format_datetime, q
from apps.mockbank.texts import text

PRINTABLE = frozenset({"payment_order", "budget_payment", "own_transfer"})
LEFT, RIGHT, WIDTH, PAD = 15.0, 195.0, 180.0, 2.4
RULE = (120, 128, 140)
WATERMARK = (236, 239, 244)
TONES = {"EXECUTED": (21, 115, 71), "REJECTED": (176, 42, 42), "CANCELLED": (176, 42, 42), "EXPIRED": (176, 42, 42)}


class NotPrintable(ValueError):
    """Документ не платёжное поручение: бумажной формы у него нет."""


# --- сумма прописью ---------------------------------------------------------------------------------------------------
ONES = ("", "один", "два", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять", "десять", "одиннадцать",
        "двенадцать", "тринадцать", "четырнадцать", "пятнадцать", "шестнадцать", "семнадцать", "восемнадцать",
        "девятнадцать")  # fmt: skip
TENS = ("", "", "двадцать", "тридцать", "сорок", "пятьдесят", "шестьдесят", "семьдесят", "восемьдесят", "девяносто")
HUNDREDS = ("", "сто", "двести", "триста", "четыреста", "пятьсот", "шестьсот", "семьсот", "восемьсот", "девятьсот")
GROUPS = (
    (("", "", ""), False),
    (("тысяча", "тысячи", "тысяч"), True),
    (("миллион", "миллиона", "миллионов"), False),
    (("миллиард", "миллиарда", "миллиардов"), False),
)
UNITS = {
    "BYN": (("белорусский рубль", "белорусских рубля", "белорусских рублей"), ("копейка", "копейки", "копеек")),
    "USD": (("доллар США", "доллара США", "долларов США"), ("цент", "цента", "центов")),
    "EUR": (("евро", "евро", "евро"), ("евроцент", "евроцента", "евроцентов")),
}


def plural(n: int, forms: tuple[str, str, str]) -> str:
    """1 рубль, 2 рубля, 5 рублей, 11 рублей, 21 рубль."""
    tail, ten = n % 10, n % 100
    if tail == 1 and ten != 11:
        return forms[0]
    return forms[1] if 2 <= tail <= 4 and not 12 <= ten <= 14 else forms[2]


def _hundreds(n: int, female: bool) -> list[str]:
    out = [HUNDREDS[n // 100]]
    rest = n % 100
    if rest < 20:
        out.append({1: "одна", 2: "две"}.get(rest, ONES[rest]) if female else ONES[rest])
    else:
        out.append(TENS[rest // 10])
        last = rest % 10
        out.append({1: "одна", 2: "две"}.get(last, ONES[last]) if female else ONES[last])
    return [w for w in out if w]


def number_words(n: int) -> str:
    """Целое число словами: 1250 → «одна тысяча двести пятьдесят». Ноль — «ноль»."""
    if n == 0:
        return "ноль"
    words: list[str] = []
    for i in range(len(GROUPS) - 1, -1, -1):
        forms, female = GROUPS[i]
        part = n // 1000**i % 1000
        if part:
            words += _hundreds(part, female)
            if forms[0]:
                words.append(plural(part, forms))
    return " ".join(words)


def amount_words(value: Decimal, currency: str = "BYN") -> str:
    """Сумма прописью: 1250.50 → «Одна тысяча двести пятьдесят белорусских рублей 50 копеек». Считает Decimal."""
    amount = q(value)
    if amount < 0 or amount >= Decimal(1000 ** len(GROUPS)):
        raise ValueError("сумма вне пределов")
    whole = int(amount)
    cents = int((amount - whole) * 100)
    unit, small = UNITS.get(currency, ((currency,) * 3, ("", "", "")))
    words = number_words(whole)
    tail = f"{cents:02d} {plural(cents, small)}".strip()
    return f"{words[:1].upper()}{words[1:]} {plural(whole, unit)} {tail}"


# --- текст полей ------------------------------------------------------------------------------------------------------
def _t(key: str, **values: str) -> str:
    return text(f"order_pdf.{key}", **values)


def _clean(value: str | None) -> str:
    """Текст поля без управляющих и невидимых символов: на бумаге видно ровно то, что напечатано."""
    raw = "".join(ch for ch in value or "" if unicodedata.category(ch) not in ("Cf", "Cc", "Co", "Cs"))
    return " ".join(raw.split())


def _iban(value: str | None) -> str:
    raw = (value or "").replace(" ", "")
    return " ".join(raw[i : i + 4] for i in range(0, len(raw), 4))


def _at(doc: Document, status: DocStatus) -> datetime | None:
    return next((h.at for h in reversed(doc.status_history) if h.status is status), None)


def bank_mark(doc: Document) -> tuple[str, str]:
    """Отметка банка: слово штампа и строка под ним — из статуса и истории документа, ничего от себя."""
    when = _at(doc, doc.status) or doc.updated_at or doc.created_at
    note = ""
    if doc.status is DocStatus.REJECTED and doc.reject_reason is not None:
        note = _clean(doc.reject_reason.bank_message)
    line = _t(f"marks.{doc.status.value}.line", at=format_datetime(when), reason=note.rstrip(".") or "—")
    return _t(f"marks.{doc.status.value}.word"), line


# --- бланк ------------------------------------------------------------------------------------------------------------
def build(doc: Document, *, bank_name: str, bank_bic: str, form_title: str, now: datetime) -> bytes:
    """PDF платёжного поручения. `form_title` — как этот банк называет бланк («Платёжное поручение»). Документ без
    плательщика, получателя или суммы — NotPrintable."""
    if doc.type not in PRINTABLE or doc.amount is None or doc.payer is None or doc.payee is None:
        raise NotPrintable(doc.type)
    from fpdf import FPDF

    f = doc.fields
    payer, payee = doc.payer, doc.payee
    currency = doc.currency.value if hasattr(doc.currency, "value") else str(doc.currency)
    urgent = bool(f and f.urgent)
    priority = "urgent" if urgent else "budget" if doc.type == "budget_payment" else "regular"
    footer = _t("footer", bank_name=bank_name, at=format_datetime(now))

    class Page(FPDF):
        def header(self) -> None:
            with self.rotation(34, 105, 150):
                self.set_font(FONT, "B", 54)
                self.set_text_color(*WATERMARK)
                self.text(34, 160, _t("training").upper())

        def footer(self) -> None:
            self.set_y(-18)
            self.set_font(FONT, "", 7.5)
            self.set_text_color(*MUTED)
            self.multi_cell(0, 3.8, footer, align="L", new_x="LMARGIN", new_y="NEXT")

    pdf = Page(orientation="P", unit="mm", format="A4")
    pdf.add_font(FONT, "", str(FONTS / "PlexSans-Regular.ttf"))
    pdf.add_font(FONT, "B", str(FONTS / "PlexSans-SemiBold.ttf"))
    pdf.set_margins(LEFT, 14, 210 - RIGHT)
    pdf.set_auto_page_break(True, margin=20)
    pdf.set_title(f"{_clean(form_title)} {doc.number}")
    pdf.c_margin = 0  # текст стоит ровно по краю бланка
    pdf.add_page()
    pdf.set_draw_color(*RULE)
    pdf.set_line_width(0.25)

    def small(x: float, y: float, value: str, width: float = 0, align: str = "L") -> None:
        pdf.set_xy(x, y)
        pdf.set_font(FONT, "", 7.5)
        pdf.set_text_color(*MUTED)
        pdf.cell(width, 3.6, value, align=align)

    def big(x: float, y: float, value: str, width: float, *, size: float = 10, bold: bool = False) -> float:
        """Значение поля; возвращает, где оно кончилось."""
        pdf.set_xy(x, y)
        pdf.set_font(FONT, "B" if bold else "", size)
        pdf.set_text_color(*INK)
        pdf.multi_cell(width, size * 0.47, value or "—", align="L", new_x="LEFT", new_y="NEXT")
        return pdf.get_y()

    # шапка: название, номер, дата, срочность, пометка «учебная форма»
    small(LEFT, 12, bank_name)
    pdf.set_xy(RIGHT - 34, 11)
    pdf.set_font(FONT, "B", 8)
    pdf.set_text_color(*MUTED)
    pdf.cell(34, 6, _t("training"), border=1, align="C")
    big(LEFT, 21, _t("heading", title=_clean(form_title).upper(), number=doc.number), 128, size=14, bold=True)
    small(RIGHT - 48, 19.5, _t("date"))
    big(RIGHT - 48, 23, format_date(doc.created_at), 48, size=11, bold=True)
    y = 33.0
    for i, (key, on) in enumerate((("urgent", urgent), ("regular", not urgent))):
        x = LEFT + i * 34
        pdf.rect(x, y, 3.6, 3.6)
        if on:
            pdf.line(x + 0.7, y + 0.7, x + 2.9, y + 2.9)
            pdf.line(x + 0.7, y + 2.9, x + 2.9, y + 0.7)
        pdf.set_xy(x + 5, y - 0.6)
        pdf.set_font(FONT, "", 9)
        pdf.set_text_color(*INK)
        pdf.cell(28, 5, _t(key))
    # вид платежа, если он не обычный, и дата исполнения, если её назвал человек
    extra = [doc.title] if doc.type != "payment_order" else []
    if f is not None and f.execute_on is not None:
        extra.append(_t("execute_on", date=format_date(f.execute_on)))
    if extra:
        big(LEFT + 72, y - 0.2, _clean(". ".join(extra)), WIDTH - 72, size=9)
    top = y + 7

    def row(cells: list[tuple[float, str, str]], at: float, *, bold: bool = False, size: float = 10) -> float:
        """Строка бланка: ячейки «подпись сверху, значение под ней» одной высоты, с рамкой."""
        x, bottom = LEFT, at + 10
        for width, label, value in cells:
            small(x + PAD, at + 1.2, label)
            bottom = max(bottom, big(x + PAD, at + 5, value, width - 2 * PAD, size=size, bold=bold) + 1.6)
            x += width
        x = LEFT
        for width, _, _ in cells:
            pdf.rect(x, at, width, bottom - at)
            x += width
        return bottom

    y = row([(WIDTH, _t("amount_words"), amount_words(doc.amount, currency))], top)
    y = row([(120, _t("amount"), format_amount(doc.amount)), (60, _t("currency"), currency)], y, bold=True, size=12)
    y = row([(134, _t("payer"), _clean(payer.name)), (46, _t("unp"), payer.unp)], y)
    y = row([(WIDTH, _t("payer_account"), _iban(payer.iban))], y)
    y = row([(134, _t("payer_bank"), bank_name), (46, _t("bic"), bank_bic)], y)
    y = row([(134, _t("payee"), _clean(payee.name)), (46, _t("unp"), payee.unp or "")], y)
    y = row([(WIDTH, _t("payee_account"), _iban(payee.iban))], y)
    y = row([(134, _t("payee_bank"), _clean(payee.bank_name)), (46, _t("bic"), payee.bic or "")], y)
    y = row([(WIDTH, _t("purpose"), _clean(f.purpose if f else ""))], y)
    code = (f.purpose_code if f else None) or _t("none")
    title = _clean(str((doc.details or {}).get("purpose_code_title") or ""))
    fee = _t("fee_by", fee=f"{format_amount(doc.fee)} {currency}") if doc.fee > 0 else _t("fee_none")
    y = row(
        [
            (60, _t("purpose_code"), f"{code} {title}".strip()),
            (60, _t("priority"), _t(f"priority_{priority}")),
            (60, _t("fee"), fee),
        ],
        y,
    )
    # низ: подпись плательщика и отметка банка — только то, что было на самом деле
    word, line = bank_mark(doc)
    signed = _at(doc, DocStatus.SIGNED)
    sign = (
        _t("signed", at=format_datetime(signed), fingerprint=doc.fingerprint_short or "—")
        if signed is not None
        else _t("unsigned")
    )
    y += 6
    half = WIDTH / 2 - 3
    x = LEFT + half + 6
    sign_end = big(LEFT + PAD, y + 7, sign, half - 2 * PAD, size=9)
    mark_end = big(x + PAD, y + 17, f"{bank_name}. {line}", half - 2 * PAD, size=8.5)
    height = max(30.0, sign_end - y + 3, mark_end - y + 3)
    for at, label in ((LEFT, _t("sign")), (x, _t("bank_mark"))):
        pdf.rect(at, y, half, height)
        small(at + PAD, y + 1.2, label)
    pdf.set_text_color(*TONES.get(doc.status.value, INK))
    pdf.set_draw_color(*TONES.get(doc.status.value, RULE))
    pdf.set_line_width(0.6)
    pdf.set_font(FONT, "B", 11)
    pdf.set_xy(x + PAD, y + 7)
    pdf.cell(half - 2 * PAD, 8, word, border=1, align="C")
    return bytes(pdf.output())
