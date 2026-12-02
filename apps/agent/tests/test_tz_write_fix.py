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
    assert "отменён" in gone["summary"] and "нельзя удалить совсем" in gone["summary"], gone["summary"]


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
    """q147+148: удалить документ совсем банк не даёт — помощник говорит это до действия и очищает только по кнопке
    (иначе в банке молча оставался пустой черновик, а в ответе — «Убрал»)."""
    first = site.chat("Подготовь платёж Альфе на 575 BYN за доставку принтера.")
    kept = _docs(site)
    r = site.chat(drop, session_id=first["session_id"])
    assert _docs(site) == kept, r["summary"]
    assert r["kind"] == "clarification" and "не даёт" in r["summary"], r["summary"]
    assert [o["label"] for o in r["options"]] == ["Оставить черновик", "Очистить черновик"]
    gone = site.chat("", session_id=first["session_id"], option_id="o2")
    assert "отменён" in gone["summary"] and "нельзя удалить совсем" in gone["summary"], gone["summary"]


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
