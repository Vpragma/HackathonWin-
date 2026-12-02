"""Контур банка: данные банка из ТЗ не уходят во внешнюю модель (ТЗ хакатона, раздел 5; TZ-ANALYSIS, раздел 2).

Правило одно и стоит в коде, а не в настройке по умолчанию: для банков из `CLOSED_BANKS` отвечает только модель
внутри контура — встроенные правила, записанные ответы или сервер модели на этом же компьютере (в своей сети).
Облачная модель для такого банка включается одной явной настройкой `HW_TZ_CLOUD_MODEL=1`, и ставит её человек
после разрешения организаторов. Список разрешённого — белый: незнакомый провайдер считается внешним.
"""

from __future__ import annotations

import ipaddress
import re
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


PROVIDER_PREFIX = re.compile(r"^(?:claude|gigachat|openai_compat|local):")
MODEL_TITLE = re.compile(r"^claude-([a-z]+)-(\d+)-(\d+)$")


RULES = "встроенные правила"


def title(model: str | None) -> str:
    """Кто отвечает — для клиента: «ИИ» или «встроенные правила». Название модели и её поставщика клиент не видит
    (запись 07:30, блок 1); оно есть только в пульте сотрудника (`admin.controls.model_title`)."""
    name = PROVIDER_PREFIX.sub("", (model or "stub-rules").strip())  # «claude:claude-haiku-5-5» → без вида провайдера
    return RULES if name.startswith(("stub", "replay", "record")) else "ИИ"


def reads_photo(model: str | None) -> bool:
    """Фото счёта читает модель с распознаванием картинок (сейчас — только из семейства claude-*)."""
    name = PROVIDER_PREFIX.sub("", (model or "").strip())
    return MODEL_TITLE.match(name) is not None


def model_line(settings: Settings, bank: str | None, model: str | None, rules: bool = False) -> str | None:
    """Строка на экране банка из ТЗ — всегда: кто отвечает сейчас и что уходит за пределы банка.
    `rules` — модель настроена, но сейчас отвечают правила (исчерпан предел расхода)."""
    if (bank or "") not in CLOSED_BANKS:
        return None
    if closed(settings, bank):
        return line(settings, bank, model)
    if rules or title(model) == RULES:
        return "Отвечают встроенные правила. Данные банка наружу не уходят."
    # фото счёта уходит целиком: имена и счета на снимке метками не заменить
    photo = ", кроме фото счёта: его ИИ читает целиком" if reads_photo(model) else ""
    return f"Отвечает ИИ. В него уходят метки вместо имён, УНП и счетов{photo}."


def line(settings: Settings, bank: str | None, model: str | None) -> str | None:
    """Строка для экрана банка с закрытым контуром: кто отвечает и что данные остаются внутри."""
    if not closed(settings, bank):
        return None
    who = "Отвечают встроенные правила" if title(model) == RULES else "Отвечает ИИ внутри банка"
    return f"{who}. Данные банка не покидают контур."
