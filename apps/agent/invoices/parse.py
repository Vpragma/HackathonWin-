"""Разбор полей счёта из текста: текстовый PDF (код) или текст, который вернула модель со снимка.

Ищутся: получатель, УНП, счёт (IBAN), банк и БИК, сумма к оплате и валюта, назначение, номер и дата счёта.
Каждое поле помнит, откуда взято (строка счёта) — карточка подписи показывает «из счёта» и подсвечивает место.
Не нашлось — поле пустое: помощник спросит одно это поле, а не придумает его.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

FIELDS = ("payee_name", "unp", "iban", "bank", "bic", "amount", "currency", "purpose", "number", "date")

IBAN_RE = re.compile(r"\bBY\s?\d{2}(?:\s?[A-Z0-9]{4}){6}\b")
UNP_RE = re.compile(r"\bУНП[:\s]*(\d{9})\b", re.IGNORECASE)
BIC_RE = re.compile(r"\bБИК[:\s]*([A-Z]{4}BY[A-Z0-9]{2}(?:[A-Z0-9]{3})?)\b", re.IGNORECASE)
NUMBER_RE = re.compile(r"сч[её]т(?:-фактура)?(?:\s+на\s+оплату)?\s*№\s*([A-ZА-ЯЁ0-9][\w/-]{0,15})", re.IGNORECASE)
DATE_RE = re.compile(r"\bот\s+(\d{2}\.\d{2}\.\d{4})\b")
TOTAL_RE = re.compile(
    r"(?:всего\s+к\s+оплате|итого\s+к\s+оплате|к\s+оплате|сумма\s+к\s+оплате)[^\d\n]{0,24}?"
    r"(\d{1,3}(?:[   ]\d{3})*(?:[.,]\d{2})|\d+(?:[.,]\d{2}))",
    re.IGNORECASE,
)
TOTAL_FALLBACK_RE = re.compile(
    r"(?:^|\n)\s*итого[^\d\n]{0,24}?(\d{1,3}(?:[   ]\d{3})*(?:[.,]\d{2})|\d+(?:[.,]\d{2}))", re.IGNORECASE
)
CURRENCY_RE = re.compile(r"\b(BYN|USD|EUR|RUB)\b|бел(?:орусских)?\.?\s*руб", re.IGNORECASE)
PURPOSE_RE = re.compile(
    r"назначение\s+платежа[:\s]+(.+?)(?:\n\s*\n|\n(?=[А-ЯЁ][а-яё]+\s*[:_])|$)", re.IGNORECASE | re.S
)
SUPPLIER_HEAD_RE = re.compile(r"(поставщик|получатель|исполнитель|продавец)", re.IGNORECASE)
BANK_RE = re.compile(r"банк[:\s]+(.+?)(?:,\s*БИК|\n|$)", re.IGNORECASE)
LEGAL_NAME_RE = re.compile(r"^(?:ООО|ОДО|ОАО|ЗАО|ЧУП|ЧТУП|УП|ИП|ЧУО|СООО|ИООО)\s+.+", re.MULTILINE)


@dataclass
class Found:
    value: str
    line: int  # номер строки текста счёта, откуда взято поле (с нуля)
    confident: bool = True


@dataclass
class InvoiceFields:
    fields: dict[str, Found] = field(default_factory=dict)
    text: str = ""

    def get(self, name: str) -> str | None:
        f = self.fields.get(name)
        return f.value if f else None

    @property
    def amount(self) -> Decimal | None:
        raw = self.get("amount")
        if not raw:
            return None
        try:
            return Decimal(re.sub(r"[   ]", "", raw).replace(",", "."))
        except InvalidOperation:
            return None

    @property
    def missing(self) -> list[str]:
        """Без чего платёж не подготовить: получатель, счёт, сумма."""
        return [n for n in ("payee_name", "iban", "amount") if not self.get(n)]

    @property
    def uncertain(self) -> list[str]:
        return [n for n, f in self.fields.items() if not f.confident]

    def looks_like_invoice(self) -> bool:
        """Похоже на счёт: есть хотя бы два из трёх — счёт (IBAN), УНП, сумма к оплате."""
        return sum(bool(self.get(n)) for n in ("iban", "unp", "amount")) >= 2


def _line_of(text: str, pos: int) -> int:
    return text.count("\n", 0, pos)


def parse_text(text: str) -> InvoiceFields:
    """Поля счёта из его текста. Реквизиты получателя берутся из блока поставщика, а не покупателя."""
    text = (text or "").replace("\r", "")
    out = InvoiceFields(text=text)
    supplier_start = 0
    buyer = re.search(r"(покупател|плательщик|заказчик)", text, re.IGNORECASE)
    head = SUPPLIER_HEAD_RE.search(text)
    if head:
        supplier_start = head.start()
    supplier_end = buyer.start() if buyer and buyer.start() > supplier_start else len(text)
    supplier = text[supplier_start:supplier_end]

    def put(name: str, value: str | None, pos: int) -> None:
        if value and name not in out.fields:
            out.fields[name] = Found(value=value.strip(), line=_line_of(text, pos))

    m = NUMBER_RE.search(text)
    if m:
        put("number", m.group(1).rstrip(".,"), m.start())
        d = DATE_RE.search(text, m.end(), m.end() + 40)
        if d:
            put("date", d.group(1), d.start())
    name = LEGAL_NAME_RE.search(supplier)
    if name:
        put("payee_name", name.group(0).strip(), supplier_start + name.start())
    m = UNP_RE.search(supplier)
    if m:
        put("unp", m.group(1), supplier_start + m.start())
    m = IBAN_RE.search(supplier)
    if m:
        put("iban", re.sub(r"\s", "", m.group(0)).upper(), supplier_start + m.start())
    m = BIC_RE.search(supplier)
    if m:
        put("bic", m.group(1).upper(), supplier_start + m.start())
    m = BANK_RE.search(supplier)
    if m:
        put("bank", m.group(1).strip(" ,."), supplier_start + m.start())
    m = TOTAL_RE.search(text) or TOTAL_FALLBACK_RE.search(text)
    if m:
        put("amount", m.group(1), m.start(1))
    m = CURRENCY_RE.search(text[m.start() : m.end() + 20] if m else text) if m else CURRENCY_RE.search(text)
    currency = (m.group(1) or "BYN").upper() if m else "BYN"
    out.fields.setdefault(
        "currency", Found(value=currency, line=out.fields["amount"].line if "amount" in out.fields else 0)
    )
    m = PURPOSE_RE.search(text)
    if m:
        put("purpose", re.sub(r"\s+", " ", m.group(1)).strip()[:210], m.start(1))
    return out
