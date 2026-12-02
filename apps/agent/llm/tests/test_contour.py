"""Контур банка из ТЗ: его данные не уходят во внешнюю модель, пока человек явно не включил её (ТЗ, раздел 5)."""

# ruff: noqa: E501  — длинные строки: тексты для экрана

from __future__ import annotations

import pytest
from pydantic import SecretStr

from apps.agent.llm import contour
from apps.agent.llm.base import LLMRequest, LLMResponse
from apps.agent.llm.budget import BudgetGuard, SpendLedger
from apps.agent.llm.gigachat import GigaChatProvider
from apps.agent.llm.openai_compat import OpenAICompatProvider
from apps.agent.llm.stub import StubProvider
from apps.common.settings import load_settings

pytestmark = pytest.mark.security


class Cloud:
    """Внешняя модель: любой провайдер, которого нет в белом списке."""

    name = "claude-haiku-5-5"

    def __init__(self) -> None:
        self.calls = 0

    async def complete(self, req: LLMRequest) -> LLMResponse:
        self.calls += 1
        return LLMResponse(text="ок", model=self.name)

    async def health(self) -> str:
        return "рабочий"


def test_closed_by_default_and_only_for_the_tz_bank():
    settings = load_settings()
    assert contour.closed(settings, "tz") is True
    assert contour.closed(settings, "a") is False
    assert contour.closed(settings, "b") is False
    assert contour.closed(settings, None) is False
    # включает только явная настройка человека
    assert contour.closed(load_settings(HW_TZ_CLOUD_MODEL=True), "tz") is False


def test_cloud_model_is_replaced_by_rules_for_the_tz_bank(tmp_path):
    settings, rules, cloud = load_settings(), StubProvider(), Cloud()
    assert contour.provider_for(settings, "tz", cloud, rules) == (rules, True)
    assert contour.provider_for(settings, "a", cloud, rules) == (cloud, False)
    # обёртки не прячут внешнюю модель: предохранитель расхода вокруг неё — всё равно наружу
    guarded = BudgetGuard(cloud, rules, SpendLedger(tmp_path / "spend.json"), settings.llm_budget_usd)
    assert contour.provider_for(settings, "tz", guarded, rules) == (rules, True)
    giga = GigaChatProvider(SecretStr("k"))
    assert contour.in_contour(giga) is False


def test_local_model_and_rules_stay():
    settings, rules = load_settings(), StubProvider()
    assert contour.provider_for(settings, "tz", rules, rules) == (rules, False)
    local = OpenAICompatProvider("http://127.0.0.1:11434/v1", "qwen")
    assert contour.provider_for(settings, "tz", local, rules) == (local, False)
    lan = OpenAICompatProvider("http://192.168.1.20:8000/v1", "qwen")
    assert contour.in_contour(lan) is True
    outside = OpenAICompatProvider("https://api.example.com/v1", "gpt")
    assert contour.provider_for(settings, "tz", outside, rules) == (rules, True)


@pytest.mark.parametrize(
    ("url", "local"),
    [
        ("http://localhost:1234/v1", True),
        ("http://[::1]:8080/v1", True),
        ("http://10.0.0.5/v1", True),
        ("https://gigachat.devices.sberbank.ru/api/v1", False),
        ("https://127.0.0.1.example.com/v1", False),
        ("http://8.8.8.8/v1", False),
        ("", False),
    ],
)
def test_local_url(url, local):
    assert contour.local_url(url) is local


def test_line_for_the_screen():
    settings = load_settings()
    assert contour.line(settings, "tz", "stub-rules") == "Отвечают встроенные правила. Данные банка не покидают контур."
    assert contour.line(settings, "tz", "qwen") == "Отвечает ИИ внутри банка. Данные банка не покидают контур."
    assert contour.line(settings, "a", "claude-haiku-5-5") is None


NAMES = ("claude", "haiku", "sonnet", "anthropic", "gigachat")


def test_model_line_is_always_on_the_tz_screen():
    """Строка о модели у банка из ТЗ есть всегда: кто отвечает и что уходит наружу. У других банков её нет.
    Названия модели и поставщика клиент не видит (запись 07:30, блок 1): только «ИИ» или «встроенные правила»."""
    closed = load_settings()
    opened = load_settings(HW_TZ_CLOUD_MODEL=True)
    assert contour.model_line(closed, "tz", "claude-haiku-5-5") == "Отвечает ИИ внутри банка. Данные банка не покидают контур."
    assert contour.model_line(closed, "tz", "stub-rules") == "Отвечают встроенные правила. Данные банка не покидают контур."
    photo = "Отвечает ИИ. В него уходят метки вместо имён, УНП и счетов, кроме фото счёта: его ИИ читает целиком."
    assert contour.model_line(opened, "tz", "claude-haiku-5-5") == photo
    assert contour.model_line(opened, "tz", "claude:claude-haiku-5-5") == photo  # вид провайдера впереди — на экране его нет
    assert contour.model_line(opened, "tz", "gigachat:GigaChat-2") == "Отвечает ИИ. В него уходят метки вместо имён, УНП и счетов."
    assert contour.model_line(opened, "tz", "GigaChat-2") == "Отвечает ИИ. В него уходят метки вместо имён, УНП и счетов."
    assert contour.model_line(opened, "tz", "stub-rules") == "Отвечают встроенные правила. Данные банка наружу не уходят."
    # модель настроена, но предел расхода выбран — отвечают правила, и строка говорит это же
    assert contour.model_line(opened, "tz", "claude-haiku-5-5", rules=True) == "Отвечают встроенные правила. Данные банка наружу не уходят."
    assert contour.model_line(opened, "a", "claude-haiku-5-5") is None
    for model in ("claude-haiku-5-5", "claude-sonnet-5-5", "claude:claude-haiku-5-5", "GigaChat-2", "gigachat:GigaChat-2"):
        for settings in (closed, opened):
            shown = (contour.model_line(settings, "tz", model) or "") + contour.title(model)
            assert not any(n in shown.lower() for n in NAMES), shown
