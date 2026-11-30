"""Документ всегда называется своим видом (круг живых проверяющих, А4): по всем видам документов обоих банков."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from apps.agent import doc_words, texts
from apps.agent.explain.errors import explain_bank_error
from apps.common import bank as c
from apps.common.bank import BankError, BankErrorCode
from apps.common.settings import ROOT
from apps.mockbank.variants import RULES_B

PAYMENT_WORDS = ("платёж", "платеж")
MONEY_TYPES = {"payment_order", "budget_payment", "payment_batch", "payment_schedule"}
TYPES = sorted({t for t in texts.node("doc_words.forms") if not t.startswith("request_")})
KINDS = ["certificate_balance", "certificate_account", "certificate_turnover", "card_order", "tariff_change",
         "overdraft_change", ""]  # fmt: skip


def doc(doc_type: str, title: str = "", kind: str = "") -> SimpleNamespace:
    return SimpleNamespace(type=doc_type, title=title, details={"kind": kind} if kind else {}, number="167")


@pytest.mark.parametrize("doc_type", TYPES)
def test_every_type_has_all_forms(doc_type: str) -> None:
    w = doc_words.forms(doc(doc_type))
    assert all(w[f] for f in doc_words.FORMS) and w["gender"] in {"m", "f", "n"}


def test_every_bank_document_type_is_known() -> None:
    """Ни один вид документа обоих банков не остаётся безымянным «документом»."""
    ui = json.loads((ROOT / "texts" / "ui.ru.json").read_text(encoding="utf-8"))
    first = {k: v for k, v in ui["sign"]["doc_types"].items() if k != "other" and not k.startswith("_")}
    for titles in (first, RULES_B.doc_titles):
        assert titles
        for doc_type, title in titles.items():
            assert doc_words.key(doc(doc_type, title)) != "other", (doc_type, title)


@pytest.mark.parametrize("doc_type", [t for t in TYPES if t not in MONEY_TYPES])
@pytest.mark.parametrize("kind", KINDS)
def test_not_a_payment_is_never_called_a_payment(doc_type: str, kind: str) -> None:
    d = doc(doc_type, kind=kind)
    for text in (
        explain_bank_error(
            BankError(BankErrorCode.ALREADY_PROCESSED, details={"status": "EXECUTED"}),
            values={"doc_number": d.number, **doc_words.values(d)},
        ).what,
        texts.t("summary.status", doc_number=d.number, status="Исполнен", **doc_words.values(d)),
    ):
        assert not any(w in text.lower() for w in PAYMENT_WORDS), (doc_type, kind, text)
        assert "№ 167" in text.replace(" ", " ")


def test_second_bank_words() -> None:
    assert doc_words.values(doc("payment_order", "Платёжная инструкция"))["doc_cap"] == "Инструкция"
    assert doc_words.values(doc("budget_payment", "Инструкция в бюджет"))["doc_acc"] == "инструкцию"
    assert doc_words.values(doc("salary", "Зарплатный реестр"))["doc_gen"] == "реестра"
    assert doc_words.values(doc("request", "Обращение в банк"))["doc_unsigned"] == "не подписано"
    # банк называет все заявки обращениями — и карточка, и ответ, и кнопка говорят одинаково
    for kind in ("certificate_balance", "overdraft_change", "card_order"):
        assert doc_words.values(doc("request", "Обращение в банк", kind))["doc"] == "обращение"


def test_request_for_tariff_is_a_request() -> None:
    """Снимок 1: про заявку на пакет услуг сказали «Платёж № 167 уже в статусе „Исполнен“»."""
    d = doc("request", "Заявка", "tariff_change")
    info = explain_bank_error(
        BankError(BankErrorCode.ALREADY_PROCESSED, details={"status": "EXECUTED"}),
        values={"doc_number": d.number, **doc_words.values(d)},
    )
    assert info.what.startswith("Заявка на пакет услуг № 167") and "Исполнен" in info.what
    assert "плат" not in (info.what + info.why).lower()


def test_unknown_document_is_a_document() -> None:
    info = explain_bank_error(
        BankError(BankErrorCode.ALREADY_PROCESSED, details={"status": "EXECUTED"}), values={"doc_number": "57"}
    )
    assert info.what.startswith("Документ № 57")
    for code in (BankErrorCode.LIMIT_EXCEEDED, BankErrorCode.SIGNATURE_INVALID, BankErrorCode.BANK_UNAVAILABLE):
        signed = explain_bank_error(BankError(code), stage="sign")
        assert "латёж" not in " ".join([signed.what, *signed.done])


@pytest.mark.parametrize("status", list(c.DocStatus))
def test_status_line_speaks_the_kind(status: c.DocStatus) -> None:
    words = doc_words.values(doc("payment_order", "Платёжная инструкция"))
    line = texts.t("summary.status", doc_number="57", status=status.value, **words)
    assert line.startswith("Инструкция № 57")


@pytest.mark.parametrize("status", list(c.DocStatus))
def test_status_hint_of_a_request_is_not_about_a_payment(status: c.DocStatus) -> None:
    """«Что с заявкой № 167» → «Банк провёл платёж: деньги отправлены получателю» — про заявку на карту так нельзя."""
    hint = texts.t(f"doc_status.{status.value}.hint_doc")
    assert hint and not any(w in hint.lower() for w in ("платёж", "платеж", "получател"))


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("status", ["EXECUTED", "SIGNED", "CANCELLED", "EXPIRED", "REJECTED"])
def test_refusal_to_cancel_a_request_has_no_words_about_money(kind: str, status: str) -> None:
    """Отказ отменить исполненную заявку: «попросите получателя вернуть деньги» и «Новый платёж» — не про неё."""
    d = doc("request", kind=kind)
    info = explain_bank_error(
        BankError(BankErrorCode.ALREADY_PROCESSED, details={"status": status}), stage="doc",
        values={"doc_number": d.number, **doc_words.values(d)},
    )  # fmt: skip
    said = " ".join([info.what, info.why, info.next_text or "", *info.done, *(o.label for o in info.next)]).lower()
    assert not any(w in said for w in ("платёж", "платеж", "получател")), said
