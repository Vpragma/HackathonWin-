"""Круг 4: «убери» с предметом-документом — отмена ждущего подписи, а не новый платёж; «измени и отмени» одно — вопрос."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from apps.agent.tests.test_bank_caps import Stand


@pytest.fixture
def stand(tmp_path) -> Iterator[Stand]:  # noqa: ANN001
    s = Stand(str(tmp_path))
    with s.agent, s.banks["a"], s.banks["b"]:
        yield s


@pytest.mark.parametrize("text", [
    "ковалёву на 50 убери", "убери платёж ковалёву на 50", "сними ковалёву на 50", "выкинь ковалёву на 50", "ковалёву на 50 не надо",
])  # fmt: skip
def test_remove_by_name_cancels_waiting_document(stand: Stand, text: str) -> None:
    doc = stand.say("a", "заплати Ковалёву 50 рублей за доски").doc
    r = stand.say("a", text)
    assert "Кому платим" not in r.text and "ещё один" not in r.text, r.text
    assert doc["number"] in r.text or "Отмен" in r.text, r.text


def test_remove_by_name_among_several_waiting(stand: Stand) -> None:
    stand.say("a", "заплати Савицкому 50 рублей за доски")
    stand.say("a", "заплати Ковалёву 70 рублей за доски")
    r = stand.say("a", "савицкому на 50 убери")
    assert "Кому платим" not in r.text and "ещё один" not in r.text, r.text
    assert any(w in r.text for w in ("отменён", "Отменить", "отменить?")), r.text


@pytest.mark.parametrize("text", ["убери рекламу из отчёта", "убери автоплатёж", "убери напоминание"])
def test_remove_other_things_is_not_cancel_of_document(stand: Stand, text: str) -> None:
    stand.say("a", "заплати Ковалёву 50 рублей за доски")
    r = stand.say("a", text)
    assert "Черновик №" not in r.text or "отменён" not in r.text, r.text


@pytest.mark.parametrize("phrase", ["измени {n} на 200 и отмени {n}", "поменяй сумму на 200 и отмени его"])
def test_change_and_cancel_same_document_asks(stand: Stand, phrase: str) -> None:
    doc = stand.say("a", "заплати Ковалёву 50 рублей за доски").doc
    r = stand.say("a", phrase.format(n=doc["number"]))
    assert r.kind == "clarification", r.text
    assert "изменить, и отменить" in r.text, r.text
    assert "Изменить" in str(r.body) and "Отменить" in str(r.body)
    assert "Подготовил" not in r.text and "отменён" not in r.text
