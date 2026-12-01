"""Контур банка: данные банка из ТЗ не уходят во внешнюю модель (ТЗ хакатона, раздел 5; TZ-ANALYSIS, раздел 2).

Правило одно и стоит в коде, а не в настройке по умолчанию: для банков из `CLOSED_BANKS` отвечает только модель
внутри контура — встроенные правила, записанные ответы или сервер модели на этом же компьютере (в своей сети).
Облачная модель для такого банка включается одной явной настройкой `HW_TZ_CLOUD_MODEL=1`, и ставит её человек
после разрешения организаторов. Список разрешённого — белый: незнакомый провайдер считается внешним.
"""

from __future__ import annotations

import ipaddress
from typing import Any
from urllib.parse import urlsplit

from apps.agent.llm.cassette import ReplayProvider
from apps.agent.llm.openai_compat import OpenAICompatProvider
from apps.agent.llm.replay import MeaningReplayProvider
from apps.agent.llm.stub import StubProvider
from apps.common.settings import Settings

CLOSED_BANKS = frozenset({"tz"})  # банки, данные которых не покидают контур
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
WRAP_DEPTH = 6  # обёрток вокруг модели немного: запись ответов, предохранитель расхода


def closed(settings: Settings, bank: str | None) -> bool:
    """Закрыт ли контур для этого банка: банк из списка и человек не включил облачную модель."""
    return (bank or "") in CLOSED_BANKS and not settings.tz_cloud_model


def local_url(url: str) -> bool:
    """Адрес сервера модели — этот компьютер или своя сеть (10.*, 172.16–31.*, 192.168.*). Имя в интернете — нет."""
    host = (urlsplit(url if "//" in url else f"//{url}").hostname or "").lower()
    if host in LOCAL_HOSTS:
        return True
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return False
    return addr.is_loopback or addr.is_private


def innermost(provider: Any) -> Any:
    """Сама модель под обёртками (предохранитель расхода, запись ответов)."""
    seen = provider
    for _ in range(WRAP_DEPTH):
        inner = seen.__dict__.get("inner") if hasattr(seen, "__dict__") else None
        if inner is None:
            break
        seen = inner
    return seen


def in_contour(provider: Any) -> bool:
    """Модель не отправляет данные наружу: правила, записи или сервер модели по местному адресу."""
    model = innermost(provider)
    if isinstance(model, StubProvider | ReplayProvider | MeaningReplayProvider):
        return True
    if isinstance(model, OpenAICompatProvider):
        return local_url(model.base_url)
    return False


def provider_for(settings: Settings, bank: str | None, provider: Any, rules: Any) -> tuple[Any, bool]:
    """Модель для запроса этого банка и признак «внешняя модель заменена».

    Контур закрыт, а настроенная модель внешняя — отвечают встроенные правила; иначе модель остаётся прежней."""
    if closed(settings, bank) and not in_contour(provider):
        return rules, True
    return provider, False


def line(settings: Settings, bank: str | None, model: str | None) -> str | None:
    """Строка для экрана банка с закрытым контуром: какая модель отвечает и что данные остаются внутри."""
    if not closed(settings, bank):
        return None
    name = model or "stub-rules"
    shown = "встроенные правила" if name.startswith("stub") else name
    return f"Модель: {shown}. Данные банка не покидают контур."
