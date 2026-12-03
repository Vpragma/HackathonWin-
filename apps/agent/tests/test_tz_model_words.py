"""Банк из ТЗ: модель ответила словами, без операций (так GigaChat чаще всего отвечает на общий вопрос).

03.12 00:25: проверка с ключом показала, что GigaChat принимает запрос сайта и отвечает текстом, а экран показывал
«На общие вопросы не отвечаю» или «Не понял»: ответ модели выбрасывался дважды — правилом «нет банковских слов — отказ»
и пределом длины (две фразы и «Вот с чем помогу:» не влезали в две строки). Со стороны — «GigaChat не отвечает».
"""

from __future__ import annotations

import pytest

from apps.agent.core.offtopic import fitted
from apps.agent.llm.base import LLMResponse
from apps.agent.tests.tz_site import HAVE_DATA, NO_DATA, TzSite

pytestmark = pytest.mark.skipif(not HAVE_DATA, reason=NO_DATA)

WORDS = ("Могу подготовить платёж, проверить баланс, узнать реквизиты, подсказать по экономии или подобрать выгодную "
         "карту. Что конкретно нужно?")  # fmt: skip — настоящий ответ GigaChat на первый вопрос (03.12 00:21)


class Words:
    """Модель, которая на всё отвечает словами, без вызова операций."""

    name = "gigachat:GigaChat"

    def __init__(self) -> None:
        self.calls = 0

    async def complete(self, req):
        self.calls += 1
        return LLMResponse(text=WORDS, model="GigaChat:2.0.28.2")

    async def health(self):
        return "рабочий"


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    model = Words()
    s = TzSite(tmp_path_factory.mktemp("tz_words"), provider=model, HW_TZ_CLOUD_MODEL=True)
    s.model = model
    with s.http:
        yield s


@pytest.mark.parametrize("phrase", ["Привет! Чем ты можешь помочь моему бизнесу?", "Помоги разобраться с моими делами",
                                    "что ты умеешь для моего ИП?"])  # fmt: skip
def test_model_words_about_help_reach_the_screen(site, phrase):
    before = site.model.calls
    r = site.chat(phrase)
    assert site.model.calls > before  # вопрос дошёл до модели
    assert r["summary_source"] == "model", r["summary"]
    assert r["summary"].startswith("Могу подготовить платёж, проверить баланс"), r["summary"]
    assert "На общие вопросы не отвечаю" not in r["summary"] and "не помогу" not in r["summary"] and "Не понял" not in r["summary"]
    assert r.get("options"), "под ответом — кнопки «Вот с чем помогу»"


@pytest.mark.parametrize(("phrase", "said"), [("сколько стоят блины", "Цены в магазинах не подскажу"),
                                              ("помоги написать сочинение про лето", "Тексты не сочиняю")])  # fmt: skip
def test_off_topic_still_gets_a_clear_refusal(site, phrase, said):
    r = site.chat(phrase)
    assert r["summary"].startswith(said) and r["summary_source"] == "template", r["summary"]


def test_fitted_keeps_the_answer_within_two_lines():
    assert fitted(WORDS) == (
        "Могу подготовить платёж, проверить баланс, узнать реквизиты, подсказать по экономии или подобрать выгодную "
        "карту.\nВот с чем помогу:"
    )
    assert fitted("Да. Помогу с платежами.") == "Да. Помогу с платежами.\nВот с чем помогу:"
    long = "Слово " * 30 + "конец."  # одна длинная фраза: две строки сама, строка-предложение уже не влезает
    assert fitted(long) == " ".join(long.split())
