"""Гость сайта (docs/21, раздел 1.1): учебный предприниматель без пароля, свой у каждого посетителя."""

from __future__ import annotations

GUEST_PROFILE = "guest"  # профиль клиента в банке: guest12
GUEST_ID_PREFIX = "cl_guest"  # номер клиента: cl_guest12 (у второго банка помощник добавляет «-b»)


def is_guest(client_id: str) -> bool:
    """Гость ли этот клиент банка. Одно место на весь проект: пределы, выгрузка, журнал смотрят сюда."""
    tail = client_id.removeprefix(GUEST_ID_PREFIX)
    return tail != client_id and tail.split("-", 1)[0].isdigit()
