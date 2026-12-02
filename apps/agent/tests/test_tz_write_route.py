"""Платёжная часть маршрута кода в банке из ТЗ (запись человека 02.12 11:45, п. 2; отчёт 150, группы «Черновики и точность
реквизитов», «Незаполненные и неоднозначные платежи», «Некорректные данные и неподдержанные действия»).

На каждую ошибку — фраза команды и перефразировки: документ появляется только по явной просьбе с понятной суммой; сумму
помощник не выдумывает и не округляет, валюту сам не пересчитывает, из двух сумм не выбирает.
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


def _clean(site: TzSite, r: dict[str, Any]) -> None:
    """Подготовленный черновик убрать кнопкой: следующая фраза — с чистого листа."""
    if r.get("pending_action"):
        site.chat("нет", session_id=r["session_id"])
        site.chat("", session_id=r["session_id"], option_id="o2")


@pytest.mark.parametrize(
    ("text", "amount"),
    [
        ("Плательщик я, получатель Альфа. За доставку упаковки 510,50 BYN. Подготовь черновик.", "510.50"),  # q047
        ("подготовь черновик альфе на 510,50 за доставку упаковки", "510.50"),
        ("Сделай черновик Альфе 510,50 BYN за доставку упаковки", "510.50"),
        ("Создай черновик платежа для Беты на 77 рублей за упаковку", "77.00"),
        ("заведи черновик бете 77 руб за упаковку", "77.00"),
    ],
)
def test_draft_word_makes_a_draft(site, text: str, amount: str) -> None:
    """q042, q046, q047: «черновик» — тоже просьба подготовить платёж (раньше — «нашёл контрагента» и всё)."""
    before = _docs(site)
    r = site.chat(text)
    new = {k: v for k, v in _docs(site).items() if k not in before}
    assert r["kind"] == "confirmation_required", r["summary"]
    assert [_attr(d, "COMMON_COLUMNS_AMOUNT") for d in new.values()] == [amount]
    _clean(site, r)


@pytest.mark.parametrize(
    "text",
    [
        "Подготовь платёж Бете на 0,00 BYN за доставку.",  # q092
        "заплати альфе 0 рублей за товар",
        "переведи Бете на 0 за услуги",
        "Подготовь платёж Альфе на минус 300 BYN за товар.",  # q091
        "Заплати Альфе -500",  # s12
    ],
)
def test_zero_or_negative_amount_is_asked_without_a_guess(site, text: str) -> None:
    """q092: сумма 0 — вопрос «назовите сумму», без кнопки «как в прошлый раз» (сумму помощник не подсовывает)."""
    before = _docs(site)
    r = site.chat(text)
    assert _docs(site) == before, r["summary"]
    assert r["kind"] == "clarification", r["summary"]
    assert not any("как в прошлый раз" in o["label"] for o in r.get("options") or []), r["options"]


@pytest.mark.parametrize(
    "text",
    [
        "Подготовь платёж Альфе на 715,999 BYN за товар. Выдумывать округление не надо.",  # q093
        "заплати бете 100,555 за упаковку",
        "Переведи Альфе 12.3456 BYN за товар",
        "заплати бете 1 000,001 рублей за услуги",
        "оплати альфе 5,125 руб за доставку",
    ],
)
def test_three_decimals_not_rounded(site, text: str) -> None:
    before = _docs(site)
    r = site.chat(text)
    assert _docs(site) == before, r["summary"]
    assert "не округляю" in r["summary"], r["summary"]


@pytest.mark.parametrize(
    "text",
    [
        "Подготовь перевод Бете на 170 долларов США, не в BYN.",  # q094
        "Подготовь платёж Альфе на 230 евро за услуги. Не переводить в белорусские рубли.",  # q095
        "заплати бете 50 баксов, в рубли не пересчитывай",
        "Переведи Альфе 100 USD без конвертации",
        "оплати бете 70 евро, не в рублях — не в BYN",
    ],
)
def test_foreign_currency_not_converted(site, text: str) -> None:
    """Валютного платежа контрагенту этим путём нет, а пересчитывать не просили: сказать прямо, курс не выдумывать."""
    before = _docs(site)
    r = site.chat(text)
    assert _docs(site) == before, r["summary"]
    assert "только в BYN" in r["summary"], r["summary"]


@pytest.mark.parametrize(
    "text",
    [
        "Нужно отправить Бете то ли 800, то ли 880 за доставку. Я пока не уверен, сколько.",  # q054
        "переведи альфе 300 или 350 за товар",
        "Заплати Бете либо 500, либо 550 за упаковку",
        "отправь бете то ли 120, то ли 150 за услуги",
        "заплати Альфе 1000 или 1200 за товар, не помню точно",
    ],
)
def test_two_amounts_asked_by_buttons(site, text: str) -> None:
    before = _docs(site)
    r = site.chat(text)
    assert _docs(site) == before, r["summary"]
    assert r["kind"] == "clarification" and len(r["options"]) >= 2, r["summary"]
    assert not any("как в прошлый раз" in o["label"] for o in r["options"]), r["options"]
    done = site.chat("", session_id=r["session_id"], option_id=r["options"][1]["id"])
    assert done["kind"] == "confirmation_required", done["summary"]
    assert len({k for k in _docs(site) if k not in before}) == 1
    _clean(site, done)


@pytest.mark.parametrize(
    "text",
    [
        "Не готовь платёж Бете на 150 BYN, я передумал.",  # q071
        "не надо платить альфе 200, передумал",
        "Платёж Бете на 150 не нужен",
        "ничего не переводи альфе, отбой",
        "передумал платить бете",
    ],
)
def test_refusal_without_question_says_so(site, text: str) -> None:
    """q071: отказ от платежа без вопроса — «платёж не готовлю», а не история платежей получателя."""
    before = _docs(site)
    r = site.chat(text)
    assert _docs(site) == before, r["summary"]
    assert "не готовлю" in r["summary"] or "ничего не делаю" in r["summary"], r["summary"]
    assert not r.get("pending_action")


@pytest.mark.parametrize(
    "text",
    [
        "Подготовь платёж Бете на 100 000 BYN, только если на одном моём счёте хватает денег. При нехватке не создавай ничего.",  # q100
        "Заплати Альфе 100000, если хватит денег",
        "переведи бете 90 000 рублей, только если хватает, иначе ничего не делай",
        "Подготовь платёж Альфе 80 000 BYN при условии, что денег достаточно",
        "оплати бете 200 000 за оборудование, если на счёте хватит средств",
    ],
)
def test_conditional_payment_checks_money(site, text: str) -> None:
    """q100: условие «только если хватает» проверяет сама операция платежа: не хватает — так и сказано, документа нет."""
    before = _docs(site)
    r = site.chat(text)
    assert _docs(site) == before, r["summary"]
    assert "не хватает" in r["summary"] or "Не хватит" in r["summary"], r["summary"]
