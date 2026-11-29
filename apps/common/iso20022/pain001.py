"""Выгрузка платёжного документа в сообщение ISO 20022 pain.001 (docs/15, раздел 4; work/ISO20022.md).

Учебная выгрузка: версия pain.001.001.09 (версия национального стандарта не подтверждена), пути УНП, кода
назначения и срочности — по СПР 3.02-1-2022 в редакции постановления Правления Нацбанка № 255 от 16.08.2024.
Документ не меняется; кодов подписи в файле нет. Таблица соответствия `mapping()` — та же, что в паспорте платежа.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from apps.common.bank import Document

VERSION = "pain.001.001.09"
NS = f"urn:iso:std:iso:20022:tech:xsd:{VERSION}"
HERE = Path(__file__).parent
SCHEMA = HERE / f"{VERSION}.subset.xsd"  # учебная схема по описанию сообщения
OFFICIAL = HERE / "official" / f"{VERSION}.xsd"  # официальный файл ISO, если человек его положит
EXPORTABLE = frozenset({"payment_order", "budget_payment", "own_transfer"})
USTRD_MAX = 140


@dataclass(frozen=True)
class Row:
    """Строка таблицы «поле документа → элемент pain.001»."""

    field: str  # как поле называется в карточке документа
    element: str  # путь элемента в сообщении
    value: str
    rule: str  # «СПР 3.02-1-2022» — национальное правило; «ISO 20022» — базовая схема, правило не найдено


class NotExportable(ValueError):
    """Документ не платёж: в pain.001 не выгружается."""


def _bic(iban: str) -> str:
    """БИК банка по коду банка в IBAN Беларуси: BYkk XXXX … → XXXXBY2X."""
    return f"{iban[4:8]}BY2X" if len(iban) >= 8 else ""


def _amount(value: Decimal) -> str:
    return f"{value:.2f}"


def mapping(doc: Document) -> list[Row]:
    if doc.type not in EXPORTABLE or doc.amount is None or doc.payer is None or doc.payee is None:
        raise NotExportable(doc.type)
    f = doc.fields
    payer, payee = doc.payer, doc.payee
    when = (f.execute_on if f and f.execute_on else doc.created_at.date()).isoformat()
    urgent = bool(f and f.urgent)
    spr = "СПР 3.02-1-2022"
    iso = "ISO 20022"
    rows = [
        Row("Номер документа", "PmtInf/PmtInfId; CdtTrfTxInf/PmtId/EndToEndId", doc.number, iso),
        Row("Дата исполнения", "PmtInf/ReqdExctnDt/Dt", when, iso),
        Row("Срочность", "PmtInf/PmtTpInf/InstrPrty", "HIGH" if urgent else "NORM", spr),
        Row("Плательщик", "PmtInf/Dbtr/Nm", payer.name, iso),
        Row("УНП плательщика", "PmtInf/Dbtr/Id/OrgId/Othr/Id", payer.unp, spr),
        Row("Счёт списания", "PmtInf/DbtrAcct/Id/IBAN", payer.iban, iso),
        Row("Банк плательщика", "PmtInf/DbtrAgt/FinInstnId/BICFI", _bic(payer.iban), iso),
        Row("Сумма", "CdtTrfTxInf/Amt/InstdAmt @Ccy", f"{_amount(doc.amount)} {doc.currency.value}", iso),
        Row("Банк получателя", "CdtTrfTxInf/CdtrAgt/FinInstnId/BICFI", payee.bic or _bic(payee.iban or ""), iso),
        Row("Получатель", "CdtTrfTxInf/Cdtr/Nm", payee.name, iso),
        Row("УНП получателя", "CdtTrfTxInf/Cdtr/Id/OrgId/Othr/Id", payee.unp or "", spr),
        Row("Счёт получателя", "CdtTrfTxInf/CdtrAcct/Id/IBAN", payee.iban or "", iso),
        Row("Код назначения платежа", "CdtTrfTxInf/Purp/Prtry", (f.purpose_code if f else None) or "", spr),
        Row("Назначение платежа", "CdtTrfTxInf/RmtInf/Ustrd", (f.purpose if f else "") or "", iso),
    ]
    return rows


def _el(parent: ET.Element, name: str, text: str | None = None, **attrs: str) -> ET.Element:
    node = ET.SubElement(parent, f"{{{NS}}}{name}", attrs)
    if text is not None:
        node.text = text
    return node


def _party(parent: ET.Element, name: str, title: str, unp: str | None) -> None:
    party = _el(parent, name)
    _el(party, "Nm", title[:140])
    if unp:
        other = _el(_el(_el(party, "Id"), "OrgId"), "Othr")
        _el(other, "Id", unp)


def build(doc: Document, *, now: datetime) -> bytes:
    """Сообщение pain.001 по документу банка: UTF-8, с объявлением XML."""
    rows = {r.field: r.value for r in mapping(doc)}
    payer, payee = doc.payer, doc.payee
    assert payer is not None and payee is not None and doc.amount is not None
    ET.register_namespace("", NS)
    root = ET.Element(f"{{{NS}}}Document")
    init = _el(root, "CstmrCdtTrfInitn")
    hdr = _el(init, "GrpHdr")
    _el(hdr, "MsgId", f"HW-{doc.number}-{now:%Y%m%d%H%M%S}"[:35])
    _el(hdr, "CreDtTm", now.replace(microsecond=0).isoformat())
    _el(hdr, "NbOfTxs", "1")
    _el(hdr, "CtrlSum", _amount(doc.amount))
    _party(hdr, "InitgPty", payer.name, payer.unp)
    pmt = _el(init, "PmtInf")
    _el(pmt, "PmtInfId", doc.number[:35])
    _el(pmt, "PmtMtd", "TRF")
    _el(pmt, "NbOfTxs", "1")
    _el(pmt, "CtrlSum", _amount(doc.amount))
    _el(_el(pmt, "PmtTpInf"), "InstrPrty", rows["Срочность"])
    _el(_el(pmt, "ReqdExctnDt"), "Dt", rows["Дата исполнения"])
    _party(pmt, "Dbtr", payer.name, payer.unp)
    debtor_acct = _el(pmt, "DbtrAcct")
    _el(_el(debtor_acct, "Id"), "IBAN", payer.iban)
    _el(debtor_acct, "Ccy", doc.currency.value)
    _el(_el(_el(pmt, "DbtrAgt"), "FinInstnId"), "BICFI", rows["Банк плательщика"])
    tx = _el(pmt, "CdtTrfTxInf")
    _el(_el(tx, "PmtId"), "EndToEndId", doc.number[:35])
    _el(_el(tx, "Amt"), "InstdAmt", _amount(doc.amount), Ccy=doc.currency.value)
    if rows["Банк получателя"]:
        _el(_el(_el(tx, "CdtrAgt"), "FinInstnId"), "BICFI", rows["Банк получателя"])
    _party(tx, "Cdtr", payee.name, payee.unp)
    _el(_el(_el(tx, "CdtrAcct"), "Id"), "IBAN", payee.iban or "")
    code = rows["Код назначения платежа"]
    if code:
        _el(_el(tx, "Purp"), "Prtry", code[:35])
    purpose = rows["Назначение платежа"]
    if purpose:
        info = _el(tx, "RmtInf")
        for i in range(0, len(purpose), USTRD_MAX):
            _el(info, "Ustrd", purpose[i : i + USTRD_MAX])
    ET.indent(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def validate(xml: bytes, schema: Path = SCHEMA) -> list[str]:
    """Ошибки проверки по схеме XSD; пусто — сообщение проходит схему."""
    import xmlschema  # noqa: PLC0415 — тяжёлая библиотека нужна только проверке

    xsd = xmlschema.XMLSchema(str(schema))
    return [str(e.reason or e) for e in xsd.iter_errors(xml.decode("utf-8"))]


def label() -> str:
    """Честная подпись на экране: что это и в какой части учтены национальные правила."""
    return (
        f"Учебная выгрузка по стандарту ISO 20022 ({VERSION}). Национальные правила (СПР 3.02-1-2022) учтены в "
        "части: УНП плательщика и получателя, код назначения платежа, срочность. Не подтверждено: версия "
        "сообщения в национальном стандарте, официальная схема XSD, справочник вида платежа."
    )
