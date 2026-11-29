"""Благодарность и приветствие — не ответ на вопрос (класс К11 разбора корпуса 29.11, диалог D-79).

«дзякуй» в ответ на «Что написать в назначении платежа?» стало назначением, и помощник подготовил платёж.
Теперь «спасибо», «дзякуй», «привет», «пока» на любом из трёх языков снимают вопрос, а не отвечают на него:
платежа по такой реплике нет.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from apps.agent.core import intent
from apps.agent.tests.conftest import make_service


@pytest.mark.parametrize(
    "said",
    ["спасибо", "Спасибо большое!", "спс", "дзякуй", "Дзякую вялікі", "thanks", "thank you", "привет", "Прывітанне",
     "Добрый день", "пока", "до свидания"],
)  # fmt: skip
def test_social_phrase_is_not_an_answer(said: str) -> None:
    assert intent.is_social(said)
    assert intent.new_request(said, free_topic=True)


@pytest.mark.parametrize("said", ["за аренду", "да", "ок", "второй", "500", "доставка плит"])
def test_real_answers_stay_answers(said: str) -> None:
    assert not intent.is_social(said)


def test_thanks_to_purpose_question_creates_no_payment(tmp_path: Path) -> None:
    svc = make_service(tmp_path)
    with svc.client:
        before = len(svc.documents())
        asked = svc.chat("Заплати Белмебельторгу 300")
        assert asked["kind"] == "clarification", asked["summary"]
        thanks = svc.chat("дзякуй", session_id=asked["session_id"])
        assert thanks["kind"] != "confirmation_required", thanks["summary"]
        assert len(svc.documents()) == before
