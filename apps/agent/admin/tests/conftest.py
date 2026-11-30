"""Пульт проверяется на том же сервисе, что и помощник: банк в памяти, встроенные правила, журнал во временном каталоге."""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи, тексты и таблицы

import pytest

from apps.agent.tests.conftest import *  # noqa: F403 — те же фикстуры, что у помощника
from apps.agent.tests.conftest import svc  # noqa: F401


@pytest.fixture(autouse=True)
def guests_write_fast(monkeypatch):
    """Пределы гостя (раз в две секунды, 60 сообщений в сутки) проверяются в своём месте; здесь гость пишет подряд."""
    monkeypatch.setenv("HW_GUEST_GAP_S", "0")
    monkeypatch.setenv("HW_GUEST_MESSAGES", "1000")
