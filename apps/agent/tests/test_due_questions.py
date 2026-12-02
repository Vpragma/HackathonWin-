"""Вопрос о сроке — не поручение (переписка тестировщиков 01.12, снимки 01 и 02, банк «Вежа»), и слова не по теме там же."""

# ruff: noqa: E501

from __future__ import annotations

import pytest


def text(r: dict) -> str:
    return (r["summary"] or (r.get("refusal") or {}).get("text") or "").replace(" ", " ")


def unpaid(svc) -> tuple[str, str, str]:
    """Неоплаченный счёт из данных банка: кто выставил, номер и срок."""
    mine = svc.bank.clients[svc.main.client.id]
    inv = next(i for i in mine.invoices.values() if i.direction == "incoming" and i.status == "unpaid")
    cp = mine.counterparties[inv.counterparty_id]
    return cp.name, inv.number, inv.due_date.strftime("%d.%m.%Y")


@pytest.mark.parametrize("phrase", ["до какого числа нужно оплатить счёт {0}", "какой срок оплаты счёта {0}", "когда мне нужно заплатить {0} по счёту"])
def test_01_due_date_of_an_invoice(svc, phrase):
    name, number, when = unpaid(svc)
    r = svc.chat(phrase.format(name))
    assert r["kind"] == "answer" and not r["pending_action"], text(r)
    assert when in text(r) and f"№ {number}" in text(r) and "BYN" in text(r)
    assert [o["label"] for o in r["options"]] == ["Подготовить платёж"]


def test_02_what_to_pay_on_a_day(svc):
    name, number, when = unpaid(svc)
    r = svc.chat(f"что нужно оплатить {when[:2]} числа")
    assert r["kind"] == "answer" and not r["pending_action"], text(r)
    assert text(r).startswith(f"{when} — срок по счетам") and number in text(r), text(r)
    assert r["options"] and r["options"][0]["label"].startswith("Подготовить")
    r = svc.chat("что нужно оплатить 31 декабря")
    assert r["kind"] == "answer" and "На 31.12.2026 счетов к оплате нет" in text(r) and "ещё счетов" in text(r)


@pytest.mark.parametrize("phrase", ["какая завтра погода", "напиши стих про осень", "мне грустно", "ты тупой", "сколько будет 2+2", "что такое инфляция", "как готовить пельмени"])
def test_off_topic_in_our_bank(svc, phrase):
    r = svc.chat(phrase)
    assert r["kind"] in ("answer", "refusal") and not r["pending_action"] and not r["steps"]
    assert len(r["options"]) == 4 and len([x for x in text(r).split(". ") if x]) <= 3, text(r)
