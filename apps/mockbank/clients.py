"""Готовые учебные клиенты банка: кого можно выбрать на экране входа (docs/21, раздел 1.1, пункт 2; 17.3).

Одна функция — `ready_clients`: логин, имя, дело одной строкой и профиль в данных банка. Паролей здесь нет и быть не
может: их проверяет вход (`/v1/auth/*`) по настройкам окружения сервера. Гость сюда не входит: его клиент создаётся при
входе (`stand.py`).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ReadyClient:
    login: str  # под этим именем клиент входит; им же названы настройки пароля
    profile: str  # профиль в данных банка: BankCore.login(profile)
    name: str
    business: str  # дело одной строкой
    city: str


# Первый в списке — клиент показа: на нём построены сценарии и корпус. Второй учебный ИП (`second`) нужен проверкам
# «чужое не видно» и на экран входа не выводится.
_BANK_A = (
    ReadyClient("mebel", "main", "ИП Кравченко О. Н.", "Корпусная мебель на заказ", "Минск"),
    ReadyClient("kofe", "coffee", "ИП Дорохович И. В.", "Кофейня", "Брест"),
    ReadyClient("gruz", "cargo", "ИП Ярошевич В. П.", "Грузоперевозки", "Могилёв"),
)
_BANK_B = (ReadyClient("vet", "main", "ИП Жданович Е. С.", "Ветеринарный кабинет", "Гродно"),)


def ready_clients(variant: str | None = None) -> list[ReadyClient]:
    """Готовые клиенты банка: `None` — банк А, `"b"` — банк Б (`core.variant`)."""
    return list(_BANK_B if variant == "b" else _BANK_A)


def ready_client(login: str, variant: str | None = None) -> ReadyClient | None:
    """Клиент по логину; нет такого — None (вход ответит тем же отказом, что и на неверный пароль)."""
    key = (login or "").strip().lower()
    return next((c for c in ready_clients(variant) if c.login == key), None)
