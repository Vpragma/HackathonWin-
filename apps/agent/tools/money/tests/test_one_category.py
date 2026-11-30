"""Одна категория трат: разбор именно названной, одинаковый вид ответа, ссылка на ту же категорию (проверяющий, п. 7, 9, 11)."""

# ruff: noqa: E501  — длинные строки: живая речь

from __future__ import annotations

from collections.abc import Iterator

import pytest

from apps.agent.core.plain import NEXT_SPEND_RE, REVIEW_RE, spend_category
from apps.agent.core.references import spoken
from apps.agent.tests.test_bank_caps import Stand
from apps.agent.tools.money.reads import named_category


@pytest.fixture(scope="module")
def stand(tmp_path_factory) -> Iterator[Stand]:  # noqa: ANN001
    s = Stand(str(tmp_path_factory.mktemp("one")))
    with s.agent, s.banks["a"], s.banks["b"]:
        yield s


@pytest.mark.parametrize(("text", "key"), [
    ("Разбери траты на «Топливо» за октябрь 2026: что выросло и почему", "fuel"), ("траты на «Налоги и взносы»", "taxes"),
    ("выставь счёт «Белмебельторгу»", None), ("на что я трачу больше", None),
])  # fmt: skip
def test_category_in_quotes(text: str, key: str | None) -> None:
    assert named_category(text) == key


@pytest.mark.parametrize(("text", "review"), [
    ("Разбери траты на «Топливо» за октябрь 2026: что выросло и почему", True), ("почему выросли расходы на рекламу", True),
    ("топливо подорожало, почему", True), ("разбери почту", False), ("почему не прошёл платёж", False),
])  # fmt: skip
def test_words_of_the_review(text: str, review: bool) -> None:
    assert bool(REVIEW_RE.search(spoken(text))) is review


@pytest.mark.parametrize(("text", "key"), [
    ("а на аренду?", "rent"), ("и на топливо", "fuel"), ("а за связь", "telecom"), ("ну а на рекламу сколько", "ads"), ("а на карту", None),
    ("заплати за аренду", None),
])  # fmt: skip
def test_next_category(text: str, key: str | None) -> None:
    m = NEXT_SPEND_RE.match(spoken(text).strip())
    assert (spend_category(m.group("what")) if m else None) == key


def test_review_is_about_the_named_category(stand: Stand) -> None:
    reply = stand.say("a", "Разбери траты на «Топливо» за октябрь 2026: что выросло и почему")
    first = reply.text.splitlines()[0]
    assert first.startswith("Топливо за октябрь 2026") and "обычно" in first and "Налоги" not in reply.text
    view = reply.body["view"]
    assert view["more_text"] and all("BYN" in line and ".10.2026" in line for line in view["more_text"])
    assert view["link_url"] == "/analytics?from=2026-10-01&to=2026-10-31&category=fuel"


def test_no_operations_is_said(stand: Stand) -> None:
    reply = stand.say("a", "разбери траты на «Наличные» за октябрь 2026: что выросло и почему")
    assert "нет" in reply.text.splitlines()[0] and not (reply.body.get("view") or {}).get("more_text")


def test_next_category_has_the_same_look(stand: Stand) -> None:
    """«скок на рекламу ушло» и «а на аренду?»: фраза, карточка и ссылка на ту же категорию и период."""
    first = stand.say("a", "сколько ушло на рекламу в ноябре")
    second = stand.say("a", "а на аренду?", session=first.body["session_id"])
    for reply, key in ((first, "ads"), (second, "rent")):
        assert reply.kind == "answer" and reply.text.startswith("Расходы на ") and "операций" in reply.text
        view = reply.body["view"]
        assert view["headline_fact_id"] and view["chart"]["kind"] == "compare"
        assert view["link_url"] == f"/analytics?from=2026-11-01&to=2026-11-25&category={key}"


def test_cashflow_about_one_category_looks_the_same(stand: Stand) -> None:
    """Модель отвечает о той же аренде другой операцией (analyze_cashflow) — вид ответа тот же."""
    reply = stand.say("a", "сколько ушло на аренду в ноябре")
    assert reply.text.startswith("Расходы на аренду") and "800,00" in reply.text
    assert reply.body["view"]["link_url"] == "/analytics?from=2026-11-01&to=2026-11-25&category=rent"


def test_growth_card_names_its_category(stand: Stand) -> None:
    """Карточка «Выросшие расходы»: о какой категории речь, сказано в ней самой."""
    reply = stand.say("a", "Как мне сэкономить?")
    items = [i for i in reply.body["view"]["items"] if i["key"] == "category_growth"]
    assert items and "«" in items[0]["note_text"] and "в этой категории" not in items[0]["note_text"]
