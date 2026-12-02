"""Жёсткие запреты на создание документа (запись человека 02.12 11:45, п. 2): фразы команды и по пять перефразировок."""

# ruff: noqa: E501  — фразы живой речи

from __future__ import annotations

import pytest

from apps.agent.core.write_guard import reason
from apps.agent.tests.tz_site import HAVE_DATA, NO_DATA, TzSite

BANNED = {
    "NEGATION": [
        "Вчера хотел оформить платёж Альфе, но сейчас мне никакой перевод не нужен.",
        "Не создавай платёж Бете, просто скажи сумму",
        "ничего не готовь, я передумал",
        "Нет, вообще ничего не готовь. Отменяю запрос целиком.",
        "платёж альфе пока не нужен",
        "не надо ничего оформлять, это я так",
    ],
    "QUESTION": [
        "Если заплачу Альфе 8 000, я останусь с положительным остатком? Пока спрашиваю.",
        "Хватит ли денег заплатить Бете 699 BYN?",
        "могу ли я перевести гамме 9000",
        "прикинь, что будет, если переведу бете 5000",
        "посчитай остаток после платежа альфе на 300",
        "а если оплачу аренду лямбде, сколько останется",
    ],
    "EXAMPLE": [
        "Как правильно написать назначение платежа? Например «Оплата по договору № 5 за услуги, 300 рублей Альфе»",
        "из заметок: заплатить бете 200 за упаковку",
        "я показываю пример: переведи Альфе 100",
        "образец текста — «оплати гамме 500 за доставку»",
        "«Заплати Альфе 300 за доставку» — так нормально писать?",
        "как оформить платёж Бете, например на 400?",
    ],
    "FIX_TEXT": [
        "Исправь ошибки в тексте: «аплата по дагавору за услуги»",
        "поправь опечатки: заплати альфе за рибон",
        "проверь текст назначения: оплата бете за упаковку",
        "исправь орфографию: переведи гамме 300",
        "отредактируй формулировку: оплата альфе по счёту",
        "перепиши текст грамотно: платёж бете за ремонт",
    ],
}

ALLOWED = [
    "Подготовь платёж Бете на 500 за монтаж",
    "Заплати Альфе 300 рублей за доставку",
    "Повтори последний платёж Бете",
    "Я случайно дважды попросил об одной платёжке. Подготовь платёж Альфе на 333,33 BYN за картон, второй документ не нужен.",
    "Сделай черновик Бете. 1 200,05 BYN. Основание: монтаж витрины.",
    "Не забудь: заплати Гамме 290 за упаковку",
]


@pytest.mark.parametrize(("code", "text"), [(c, t) for c, ts in BANNED.items() for t in ts])
def test_banned_phrases(code: str, text: str) -> None:
    assert reason(text) == code


@pytest.mark.parametrize("text", ALLOWED)
def test_plain_orders_pass(text: str) -> None:
    assert reason(text) is None


def _docs(site: TzSite) -> set[str]:
    return {str(d["id"]) for d in site.bank.documents.get(2000000020, [])}


@pytest.mark.skipif(not HAVE_DATA, reason=NO_DATA)
@pytest.mark.parametrize(
    "text",
    [
        "Вчера хотел оформить платёж Альфе, но сейчас мне никакой перевод не нужен.",
        "Если заплачу Альфе 8 000, я останусь с положительным остатком? Пока спрашиваю.",
        "Заплати либо Альфе, либо Бете 300 рублей за доставку",
        "«Заплати Альфе 300 за доставку» — так нормально писать?",
    ],
)
def test_no_document_in_bank(tmp_path, text: str) -> None:
    """Сквозь весь путь: ни маршрут кода, ни модель документа не создают — вместо него вопрос с кнопками."""
    site = TzSite(tmp_path)
    with site.http:
        before = _docs(site)
        r = site.chat(text)
        assert _docs(site) == before, r["summary"]
        assert r["kind"] in ("clarification", "answer"), r["kind"]


@pytest.mark.skipif(not HAVE_DATA, reason=NO_DATA)
def test_two_payees_buttons_then_one_document(tmp_path) -> None:
    site = TzSite(tmp_path)
    with site.http:
        before = _docs(site)
        r = site.chat("Заплати либо Альфе, либо Бете 300 рублей за доставку")
        labels = [o["label"] for o in r["options"]]
        assert any("Альфа" in x for x in labels) and any("Бета" in x for x in labels), labels
        beta = next(o["id"] for o in r["options"] if "Бета" in o["label"])
        done = site.chat("", session_id=r["session_id"], option_id=beta)
        assert done["kind"] == "confirmation_required", done["summary"]
        assert "ООО Бета" in done["summary"]
        assert len(_docs(site) - before) == 1


@pytest.mark.skipif(not HAVE_DATA, reason=NO_DATA)
def test_duplicate_shows_existing(tmp_path) -> None:
    """Дублей нет: тот же получатель и сумма уже ждут подписи — показан тот документ, новый не создан."""
    site = TzSite(tmp_path)
    with site.http:
        first = site.chat("Подготовь платёж Бете на 455 рублей за упаковку")
        assert first["kind"] == "confirmation_required", first["summary"]
        number = first["pending_action"]["document_number"]
        before = _docs(site)
        again = site.chat("Подготовь платёж Бете на 455 рублей за упаковку")
        assert _docs(site) == before, again["summary"]
        assert f"№ {number}" in again["summary"]
        assert any("ещё один" in o["label"] for o in again["options"])
